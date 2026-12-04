"""Who may use the platform beyond their own session.

Lawyer and company accounts created through public sign-up start PENDING and
must be approved by a platform admin before they can use role features. Every
other role (and every account that existed before approvals were introduced)
is APPROVED. Any account flagged ``must_change_password`` is limited to the
session endpoints until the password is changed.

Blocked accounts can still sign in, read ``/auth/me``, change their password
and sign out, so the UI can explain the situation; everything else rejects them.
"""

from __future__ import annotations

from app.models import User

PENDING = "PENDING"
APPROVED = "APPROVED"
REJECTED = "REJECTED"

# Roles whose public sign-ups need an administrator's approval.
APPROVAL_REQUIRED_ROLES = ("lawyer", "company")


def initial_account_status(role: str) -> str:
    return PENDING if role in APPROVAL_REQUIRED_ROLES else APPROVED


def account_block(user: User) -> tuple[str, str] | None:
    """(error code, message) if ``user`` may not use role features, else None."""

    if user.must_change_password:
        return (
            "password_change_required",
            "You must change your password before continuing.",
        )
    if user.role in APPROVAL_REQUIRED_ROLES:
        if user.account_status == PENDING:
            return (
                "account_pending_approval",
                "Your account is waiting for approval by a platform administrator.",
            )
        if user.account_status == REJECTED:
            return (
                "account_rejected",
                "Your registration was not approved by a platform administrator.",
            )
    return None


__all__ = [
    "APPROVAL_REQUIRED_ROLES",
    "APPROVED",
    "PENDING",
    "REJECTED",
    "account_block",
    "initial_account_status",
]
