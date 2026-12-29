"""Signing in and out, and accepting one-time links."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import security
from app.api.common import pick
from app.db import get_db
from app.models import Invite, User, UserSession, now
from app.services import audit

router = APIRouter(prefix="/api/auth", tags=["auth"])


class Login(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=1000)


class Accept(BaseModel):
    name: str = Field("", max_length=200)
    password: str = Field(max_length=1000)


class ChangePassword(BaseModel):
    current: str = Field(max_length=1000)
    new: str = Field(max_length=1000)


def user_out(user: User) -> dict[str, Any]:
    return pick(user, "id", "email", "name", "role", "is_active", "created_at", "last_login_at")


@router.post("/login")
def login(
    body: Login, request: Request, response: Response, db: Session = Depends(get_db)
) -> dict[str, Any]:
    email = body.email.strip().lower()
    keys = security.throttle_keys(request, email)
    security.check_throttle(db, keys)
    user = db.scalar(select(User).where(User.email == email))
    if not security.verify_password(body.password, user) or user is None:
        security.record_failure(db, keys)
        raise HTTPException(401, "Wrong email or password.")
    security.clear_failures(db, keys)
    security.start_session(db, response, user)
    return user_out(user)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> None:
    if token := request.cookies.get(security.COOKIE):
        db.execute(delete(UserSession).where(UserSession.token_hash == security.hash_token(token)))
        db.commit()
    response.delete_cookie(security.COOKIE, path="/")


@router.get("/me")
def me(user: User = Depends(security.viewer)) -> dict[str, Any]:
    return user_out(user)


@router.post("/password", status_code=204)
def change_password(
    body: ChangePassword,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(security.viewer),
) -> None:
    keys = security.throttle_keys(request, user.email)
    security.check_throttle(db, keys)
    if not security.verify_password(body.current, user):
        security.record_failure(db, keys)
        raise HTTPException(400, "Your current password is not right.")
    security.check_password_rules(body.new)
    user.password_hash = security.hash_password(body.new)
    current = security.hash_token(request.cookies[security.COOKIE])
    security.end_sessions(db, user.id, keep=current)
    audit.record(db, user, "password.change")
    db.commit()


def _open_invite(db: Session, token: str) -> Invite:
    invite = db.scalar(
        select(Invite).where(Invite.token_hash == security.hash_token(token)).with_for_update()
    )
    if invite is None or invite.used_at is not None or invite.expires_at < now():
        raise HTTPException(404, "This link has expired or was already used. Ask for a new one.")
    return invite


@router.get("/links/{token}")
def read_link(token: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    invite = _open_invite(db, token)
    return {"email": invite.email, "kind": "reset" if invite.user_id else "invite"}


@router.post("/links/{token}")
def use_link(
    token: str, body: Accept, response: Response, db: Session = Depends(get_db)
) -> dict[str, Any]:
    invite = _open_invite(db, token)
    security.check_password_rules(body.password)
    if invite.user_id:
        user = db.get_one(User, invite.user_id)
        if not user.is_active:
            raise HTTPException(403, "This account is disabled.")
        user.password_hash = security.hash_password(body.password)
        security.end_sessions(db, user.id)
        audit.record(db, user, "password.reset")
    else:
        if db.scalar(select(User.id).where(User.email == invite.email)):
            raise HTTPException(409, "There is already an account for this email. Sign in instead.")
        if not body.name.strip():
            raise HTTPException(422, "Enter your name.")
        user = User(
            email=invite.email,
            name=body.name.strip(),
            role=invite.role,
            password_hash=security.hash_password(body.password),
        )
        db.add(user)
        db.flush()
        audit.record(db, user, "user.join", f"as {user.role}")
    invite.used_at = now()
    security.start_session(db, response, user)
    return user_out(user)
