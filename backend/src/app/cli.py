"""Server maintenance commands, used by the scripts in ./scripts.

python -m app.cli backup-files DIR | restore-files DIR | mark-backup
python -m app.cli reset-password EMAIL | makemigration MESSAGE
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import select

from app import security, storage
from app.db import SessionLocal
from app.models import SystemState, User


def backup_files(folder: str) -> None:
    """Copy stored files. Files never change, so those already copied are skipped."""
    root = Path(folder)
    wanted, copied = set(), 0
    for key, size in storage.list_objects():
        target = root / key
        wanted.add(target)
        if target.exists() and target.stat().st_size == size:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".partial")
        with partial.open("wb") as file:
            storage.copy_to(key, file)
        partial.rename(target)
        copied += 1
    for path in root.rglob("*"):
        if path.is_file() and path not in wanted:
            path.unlink()
    print(f"{len(wanted)} files in the backup, {copied} new")


def restore_files(folder: str) -> None:
    root = Path(folder)
    storage.ensure_bucket()
    count = 0
    for path in root.rglob("*"):
        if path.is_file():
            with path.open("rb") as file:
                storage.put_file(path.relative_to(root).as_posix(), file)
            count += 1
    print(f"Restored {count} files")


def mark_backup() -> None:
    with SessionLocal() as db:
        db.merge(SystemState(key="last_backup", value=str(time.time())))
        db.commit()


def reset_password(email: str) -> None:
    """For an administrator who is locked out. Reads the new password from stdin."""
    password = sys.stdin.readline().rstrip("\n")
    security.check_password_rules(password)
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email.lower()))
        if user is None:
            sys.exit(f"No account for {email}")
        user.password_hash, user.is_active = security.hash_password(password), True
        security.end_sessions(db, user.id)
        db.commit()
    print("Password changed")


def makemigration(message: str) -> None:
    from alembic import command

    from app.startup import alembic_config

    command.revision(alembic_config(), message=message, autogenerate=True)


COMMANDS: dict[str, Callable[..., None]] = {
    "backup-files": backup_files,
    "restore-files": restore_files,
    "mark-backup": mark_backup,
    "reset-password": reset_password,
    "makemigration": makemigration,
}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]](*sys.argv[2:])
