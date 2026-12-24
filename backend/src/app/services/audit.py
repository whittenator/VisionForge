from __future__ import annotations

import structlog
from sqlalchemy.orm import Session

from app.models import AuditLog, User

log = structlog.get_logger()


def record(db: Session, user: User | None, action: str, detail: str = "") -> None:
    """Note an important action. Saved with the caller's own commit."""
    actor = user.email if user else "system"
    db.add(AuditLog(actor=actor, action=action, detail=detail))
    log.info("audit", actor=actor, action=action, detail=detail)
