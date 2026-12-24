"""People: invites, roles, disabling accounts and password reset links."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import security
from app.api.auth import user_out
from app.api.common import get_or_404, pick
from app.db import get_db
from app.models import AuditLog, Invite, User, now
from app.services import audit
from app.settings import get_settings

router = APIRouter(prefix="/api", tags=["people"])
Role = Literal["viewer", "annotator", "developer", "admin"]


class NewInvite(BaseModel):
    email: str = Field(max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")
    role: Role


class UserChange(BaseModel):
    role: Role | None = None
    is_active: bool | None = None


def _link(db: Session, invite: Invite) -> str:
    token = security.new_token()
    invite.token_hash = security.hash_token(token)
    invite.expires_at = now() + timedelta(hours=get_settings().invite_hours)
    db.add(invite)
    return f"{get_settings().public_url.rstrip('/')}/join/{token}"


@router.get("/users")
def list_users(
    db: Session = Depends(get_db), _: User = Depends(security.admin)
) -> list[dict[str, Any]]:
    return [user_out(u) for u in db.scalars(select(User).order_by(User.created_at))]


@router.patch("/users/{user_id}")
def change_user(
    user_id: uuid.UUID,
    body: UserChange,
    db: Session = Depends(get_db),
    me: User = Depends(security.admin),
) -> dict[str, Any]:
    # Lock all admins so two requests cannot each remove the other one.
    list(db.scalars(select(User).where(User.role == "admin").with_for_update()))
    user = get_or_404(db, User, user_id, "User")
    db.refresh(user)
    stops_being_admin = user.role == "admin" and (
        (body.role not in (None, "admin")) or body.is_active is False
    )
    others = db.scalar(
        select(func.count()).where(User.role == "admin", User.is_active, User.id != user.id)
    )
    if stops_being_admin and not others:
        raise HTTPException(409, "This is the only administrator. Make someone else one first.")
    if body.role and body.role != user.role:
        audit.record(db, me, "user.role", f"{user.email}: {user.role} to {body.role}")
        user.role = body.role
    if body.is_active is not None and body.is_active != user.is_active:
        audit.record(db, me, "user.enable" if body.is_active else "user.disable", user.email)
        user.is_active = body.is_active
        if not user.is_active:
            security.end_sessions(db, user.id)
    db.commit()
    return user_out(user)


@router.post("/users/{user_id}/reset-link", status_code=201)
def reset_link(
    user_id: uuid.UUID, db: Session = Depends(get_db), me: User = Depends(security.admin)
) -> dict[str, str]:
    user = get_or_404(db, User, user_id, "User")
    invite = Invite(email=user.email, role=user.role, user_id=user.id, created_by=me.id)
    url = _link(db, invite)
    audit.record(db, me, "user.reset_link", user.email)
    db.commit()
    return {"url": url}


@router.get("/invites")
def list_invites(
    db: Session = Depends(get_db), _: User = Depends(security.admin)
) -> list[dict[str, Any]]:
    waiting = select(Invite).where(
        Invite.used_at.is_(None), Invite.expires_at > now(), Invite.user_id.is_(None)
    )
    return [
        pick(i, "id", "email", "role", "created_at", "expires_at")
        for i in db.scalars(waiting.order_by(Invite.created_at.desc()))
    ]


@router.post("/invites", status_code=201)
def invite(
    body: NewInvite, db: Session = Depends(get_db), me: User = Depends(security.admin)
) -> dict[str, str]:
    email = body.email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "This person already has an account.")
    for old in db.scalars(select(Invite).where(Invite.email == email, Invite.used_at.is_(None))):
        db.delete(old)
    url = _link(db, Invite(email=email, role=body.role, created_by=me.id))
    audit.record(db, me, "user.invite", f"{email} as {body.role}")
    db.commit()
    return {"url": url}


@router.delete("/invites/{invite_id}", status_code=204)
def withdraw(
    invite_id: uuid.UUID, db: Session = Depends(get_db), me: User = Depends(security.admin)
) -> None:
    row = get_or_404(db, Invite, invite_id, "Invite")
    audit.record(db, me, "user.invite_withdraw", row.email)
    db.delete(row)
    db.commit()


@router.get("/audit")
def audit_log(
    before: int | None = None, db: Session = Depends(get_db), _: User = Depends(security.admin)
) -> list[dict[str, Any]]:
    query = select(AuditLog).order_by(AuditLog.id.desc()).limit(100)
    if before:
        query = query.where(AuditLog.id < before)
    return [pick(a, "id", "at", "actor", "action", "detail") for a in db.scalars(query)]
