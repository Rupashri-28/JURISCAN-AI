"""Platform administrator account and audit-log helpers."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.core.logging import logger
from app.core.security import hash_password
from app.models import AdminAuditLog, User

ADMIN_USERNAME = "ADMIN"
ADMIN_EMAIL = "admin@juriscan.ai"
DEV_INITIAL_ADMIN_PASSWORD = "admin"


def record_admin_action(
    db: Session,
    actor: User | None,
    action: str,
    *,
    target: User | None = None,
    details: dict | None = None,
) -> AdminAuditLog:
    """Add an audit entry to the session. The caller commits it together with
    the change it describes, so the log can never disagree with the data."""

    entry = AdminAuditLog(
        actor_user_id=actor.id if actor is not None else None,
        action=action,
        target_user_id=target.id if target is not None else None,
        details=details or None,
    )
    db.add(entry)
    return entry


def find_admin(db: Session) -> User | None:
    return db.scalar(
        select(User).where(User.role == "admin", User.username == ADMIN_USERNAME)
    )


def ensure_dev_admin(db: Session) -> User | None:
    """Create the development ADMIN account if no admin exists yet.

    Only in APP_ENV=development with DEV_BOOTSTRAP_ADMIN enabled. The bootstrap
    password ``admin`` is flagged ``must_change_password``, so the account can do
    nothing but change it until a real password is set.
    """

    if settings.app_env != "development" or not settings.dev_bootstrap_admin:
        return None
    if db.scalar(select(User.id).where(User.role == "admin").limit(1)) is not None:
        return None
    if db.scalar(select(User.id).where(User.email == ADMIN_EMAIL)) is not None:
        logger.warning(
            "Cannot bootstrap the ADMIN account: %s is already registered.", ADMIN_EMAIL
        )
        return None

    admin = User(
        email=ADMIN_EMAIL,
        username=ADMIN_USERNAME,
        full_name="Platform Administrator",
        role="admin",
        hashed_password=hash_password(DEV_INITIAL_ADMIN_PASSWORD),
        must_change_password=True,
        is_active=True,
    )
    db.add(admin)
    db.flush()
    record_admin_action(db, None, "admin.bootstrap", target=admin, details={"env": "development"})
    db.commit()
    logger.warning(
        "DEVELOPMENT: created platform admin '%s' with the initial password 'admin'. "
        "It must be changed at first sign-in.",
        ADMIN_USERNAME,
    )
    return admin


__all__ = [
    "ADMIN_EMAIL",
    "ADMIN_USERNAME",
    "DEV_INITIAL_ADMIN_PASSWORD",
    "ensure_dev_admin",
    "find_admin",
    "record_admin_action",
]
