"""Email one-time-code password reset.

* Codes are 6 random digits from :mod:`secrets`; only a salted SHA-256 hash is
  stored, compared in constant time.
* A code expires after ``PASSWORD_RESET_CODE_TTL_MINUTES``, allows
  ``PASSWORD_RESET_MAX_ATTEMPTS`` wrong guesses and is single use. Requesting a
  new code supersedes older ones; one new code per account per minute.
* Requests return the same result whether or not the address is registered,
  so the endpoint cannot be used to discover accounts.
* A successful reset revokes every existing session for the account.
* Platform admin accounts are excluded: they are recovered operationally with
  ``python -m app.cli.create_admin --reset``.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.core.logging import logger
from app.core.security import hash_password
from app.models import PasswordResetCode, User
from app.services.email import send_email
from app.services.users import normalize_email, revoke_user_sessions

CODE_DIGITS = 6
RESEND_INTERVAL = timedelta(seconds=60)


class InvalidResetCode(Exception):
    """The code is wrong, expired, used up, or the account is not eligible."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    # SQLite returns naive datetimes even for timezone-aware columns.
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _hash_code(code: str, salt: str) -> str:
    digest = hashlib.sha256(f"{salt}:{code}".encode("utf-8")).hexdigest()
    return f"{salt}${digest}"


def _code_matches(code: str, stored: str) -> bool:
    salt, _, _digest = stored.partition("$")
    return hmac.compare_digest(_hash_code(code, salt), stored)


def _eligible_user(db: Session, email: str) -> User | None:
    user = db.scalar(select(User).where(func.lower(User.email) == normalize_email(email)))
    if user is None or not user.is_active or user.role == "admin":
        return None
    return user


def request_password_reset(db: Session, email: str) -> None:
    """Create and email a reset code if ``email`` belongs to an eligible account."""

    user = _eligible_user(db, email)
    if user is None:
        return

    now = _now()
    latest = db.scalar(
        select(PasswordResetCode)
        .where(PasswordResetCode.user_id == user.id)
        .order_by(PasswordResetCode.created_at.desc(), PasswordResetCode.id.desc())
        .limit(1)
    )
    if latest is not None and now - _aware(latest.created_at) < RESEND_INTERVAL:
        return  # Throttled: the previous code is still on its way.

    db.execute(
        update(PasswordResetCode)
        .where(
            PasswordResetCode.user_id == user.id,
            PasswordResetCode.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )
    code = f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}d}"
    ttl = settings.password_reset_code_ttl_minutes
    db.add(
        PasswordResetCode(
            user_id=user.id,
            code_hash=_hash_code(code, secrets.token_hex(16)),
            expires_at=now + timedelta(minutes=ttl),
            created_at=now,
        )
    )
    db.commit()

    try:
        send_email(
            user.email,
            "Your JurisScan-AI password reset code",
            (
                f"Your password reset code is {code}.\n\n"
                f"It expires in {ttl} minutes and can be used once. If you did not "
                "request a password reset, you can ignore this email; your password "
                "has not been changed."
            ),
        )
    except Exception:  # pragma: no cover - depends on the SMTP server
        # Do not reveal to the caller that this address is registered.
        logger.exception("Password reset email could not be sent (user_id=%s)", user.id)


def confirm_password_reset(db: Session, email: str, code: str, new_password: str) -> User:
    """Set a new password using a valid code; revokes all existing sessions."""

    user = _eligible_user(db, email)
    record = None
    if user is not None:
        record = db.scalar(
            select(PasswordResetCode)
            .where(
                PasswordResetCode.user_id == user.id,
                PasswordResetCode.consumed_at.is_(None),
            )
            .order_by(PasswordResetCode.created_at.desc(), PasswordResetCode.id.desc())
            .limit(1)
        )
    if user is None or record is None:
        # Spend the same hashing work as a real comparison.
        _code_matches(code, _hash_code("000000", secrets.token_hex(16)))
        raise InvalidResetCode()

    now = _now()
    if _aware(record.expires_at) <= now:
        record.consumed_at = now
        db.commit()
        raise InvalidResetCode()

    if not _code_matches(code.strip(), record.code_hash):
        record.attempts += 1
        if record.attempts >= settings.password_reset_max_attempts:
            record.consumed_at = now
        db.commit()
        raise InvalidResetCode()

    record.consumed_at = now
    user.hashed_password = hash_password(new_password)
    user.must_change_password = False
    # Commits the password, the consumed code and the new session generation.
    revoke_user_sessions(db, user)
    return user


__all__ = [
    "InvalidResetCode",
    "confirm_password_reset",
    "request_password_reset",
]
