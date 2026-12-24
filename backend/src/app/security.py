"""Passwords, sessions, roles, one-time links and sign-in throttling."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta

import bcrypt
from fastapi import Depends, Header, HTTPException, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import ROLES, LoginFailure, User, UserSession, Worker, now
from app.settings import get_settings

COOKIE = "vf_session"
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_BYTES = 72  # bcrypt ignores anything longer
FAILURE_WINDOW = timedelta(minutes=15)
MAX_FAILURES_PER_ACCOUNT = 5
MAX_FAILURES_PER_ADDRESS = 30
_DUMMY_HASH = bcrypt.hashpw(b"no such user", bcrypt.gensalt(12))


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(12)).decode()


def check_password_rules(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(422, f"Use a password of at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password.encode()) > MAX_PASSWORD_BYTES:
        raise HTTPException(422, f"Use a password of at most {MAX_PASSWORD_BYTES} bytes.")


def verify_password(password: str, user: User | None) -> bool:
    """Check a password, taking as long for unknown users as for known ones."""
    stored = user.password_hash.encode() if user else _DUMMY_HASH
    matches = bcrypt.checkpw(password.encode()[:MAX_PASSWORD_BYTES], stored)
    return matches and user is not None and user.is_active


def _failures(db: Session, key: str) -> int:
    since = now() - FAILURE_WINDOW
    query = select(func.count()).where(LoginFailure.key == key, LoginFailure.at > since)
    return db.scalar(query) or 0


def client_address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def throttle_keys(request: Request, email: str) -> tuple[str, str]:
    address = client_address(request)
    return f"account:{email}:{address}", f"address:{address}"


def check_throttle(db: Session, keys: tuple[str, str]) -> None:
    account, address = keys
    if (
        _failures(db, account) >= MAX_FAILURES_PER_ACCOUNT
        or _failures(db, address) >= MAX_FAILURES_PER_ADDRESS
    ):
        raise HTTPException(
            429,
            "Too many failed sign-in attempts. Try again in 15 minutes.",
            headers={"Retry-After": str(int(FAILURE_WINDOW.total_seconds()))},
        )


def record_failure(db: Session, keys: tuple[str, str]) -> None:
    db.add_all(LoginFailure(key=key) for key in keys)
    db.commit()


def clear_failures(db: Session, keys: tuple[str, str]) -> None:
    db.execute(delete(LoginFailure).where(LoginFailure.key == keys[0]))


def start_session(db: Session, response: Response, user: User) -> None:
    settings = get_settings()
    token = new_token()
    lifetime = timedelta(hours=settings.session_hours)
    db.add(UserSession(token_hash=hash_token(token), user_id=user.id, expires_at=now() + lifetime))
    user.last_login_at = now()
    db.commit()
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(lifetime.total_seconds()),
        httponly=True,
        secure=settings.public_url.startswith("https"),
        samesite="strict",
        path="/",
    )


def end_sessions(db: Session, user_id: uuid.UUID, keep: str | None = None) -> None:
    """Sign a user out everywhere, optionally keeping the current browser."""
    query = delete(UserSession).where(UserSession.user_id == user_id)
    if keep:
        query = query.where(UserSession.token_hash != keep)
    db.execute(query)


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(COOKIE)
    session = db.get(UserSession, hash_token(token)) if token else None
    if session is None or session.expires_at < now() or not session.user.is_active:
        raise HTTPException(401, "Please sign in.")
    # Browsers cannot add this header to a cross-site form or link.
    if request.method not in ("GET", "HEAD") and "x-requested-with" not in request.headers:
        raise HTTPException(403, "Missing X-Requested-With header.")
    return session.user


class Needs:
    """Dependency: the signed-in user must have at least this role."""

    def __init__(self, role: str) -> None:
        self.role = role

    def __call__(self, user: User = Depends(current_user)) -> User:
        if ROLES.index(user.role) < ROLES.index(self.role):
            raise HTTPException(403, f"This needs the {self.role} role.")
        return user


viewer = Needs("viewer")
annotator = Needs("annotator")
developer = Needs("developer")
admin = Needs("admin")


def current_worker(authorization: str = Header(""), db: Session = Depends(get_db)) -> Worker:
    token = authorization.removeprefix("Bearer ").strip()
    worker = db.scalar(select(Worker).where(Worker.token_hash == hash_token(token)))
    if not token or worker is None:
        raise HTTPException(401, "Unknown worker token.")
    return worker


def purge_expired(db: Session, at: datetime) -> None:
    db.execute(delete(UserSession).where(UserSession.expires_at < at))
    db.execute(delete(LoginFailure).where(LoginFailure.at < at - FAILURE_WINDOW))
