"""Platform administration. Every route requires the authenticated ``admin``
role (``AdminUser``), and every change is written to the admin audit log in the
same transaction as the change itself."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased

from app.api.deps import AdminUser, DbSession
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.models import USER_ROLES, AdminAuditLog, LawyerProfile, User
from app.schemas.admin import (
    AdminAuditListResponse,
    AdminOverview,
    AdminRejectRequest,
    AdminReviewRequest,
    AdminUserListResponse,
    AdminUserRow,
)
from app.services.account_access import (
    APPROVAL_REQUIRED_ROLES,
    APPROVED,
    PENDING,
    REJECTED,
)
from app.services.admin import record_admin_action
from app.services.users import revoke_user_sessions

router = APIRouter(prefix="/admin", tags=["admin"])

ACCOUNT_STATUS_FILTERS = (PENDING, APPROVED, REJECTED)


def _row(user: User, profile: LawyerProfile | None) -> dict:
    row = {
        "id": user.id,
        "email": user.email,
        "username": user.username,
        "full_name": user.full_name,
        "role": user.role,
        "organization_name": user.organization_name,
        "is_active": user.is_active,
        "account_status": user.account_status,
        "account_review_note": user.account_review_note,
        "account_reviewed_at": user.account_reviewed_at,
        "company_id": user.company_id,
        "company_role": user.company_role,
        "created_at": user.created_at,
    }
    if profile is not None:
        row.update(
            bar_registration_number=profile.bar_registration_number,
            jurisdiction=profile.jurisdiction,
            years_experience=profile.years_experience,
            practice_areas=profile.practice_areas or [],
        )
    return row


def _list_users(db, *, roles, account_status, active, q, limit, offset) -> dict:
    stmt = select(User, LawyerProfile).outerjoin(
        LawyerProfile, LawyerProfile.user_id == User.id
    )
    if roles:
        stmt = stmt.where(User.role.in_(roles))
    if account_status:
        stmt = stmt.where(User.account_status == account_status)
    if active is not None:
        stmt = stmt.where(User.is_active.is_(active))
    needle = (q or "").strip().lower()
    if needle:
        like = f"%{needle}%"
        stmt = stmt.where(
            or_(
                func.lower(User.email).like(like),
                func.lower(User.username).like(like),
                func.lower(func.coalesce(User.full_name, "")).like(like),
                func.lower(func.coalesce(User.organization_name, "")).like(like),
            )
        )
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = db.execute(
        stmt.order_by(User.created_at.desc(), User.id.desc()).limit(limit).offset(offset)
    ).all()
    return {"items": [_row(user, profile) for user, profile in rows], "total": total}


def _audit_entries(db, *, limit: int, offset: int = 0) -> tuple[list[dict], int]:
    actor = aliased(User)
    target = aliased(User)
    rows = db.execute(
        select(AdminAuditLog, actor.username, target.email)
        .outerjoin(actor, actor.id == AdminAuditLog.actor_user_id)
        .outerjoin(target, target.id == AdminAuditLog.target_user_id)
        .order_by(AdminAuditLog.created_at.desc(), AdminAuditLog.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    total = db.scalar(select(func.count(AdminAuditLog.id))) or 0
    items = [
        {
            "id": entry.id,
            "action": entry.action,
            "actor_user_id": entry.actor_user_id,
            "actor_username": actor_username,
            "target_user_id": entry.target_user_id,
            "target_email": target_email,
            "details": entry.details,
            "created_at": entry.created_at,
        }
        for entry, actor_username, target_email in rows
    ]
    return items, total


def _get_user(db, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError(
            f"User {user_id} was not found.",
            code="user_not_found",
            details={"user_id": user_id},
        )
    return user


def _ensure_not_admin(target: User) -> None:
    if target.role == "admin":
        raise ForbiddenError(
            "Administrator accounts cannot be changed from the admin dashboard.",
            code="admin_account_protected",
        )


def _ensure_reviewable(target: User) -> None:
    _ensure_not_admin(target)
    if target.role not in APPROVAL_REQUIRED_ROLES:
        raise ConflictError(
            "Only lawyer and company registrations require approval.",
            code="not_reviewable",
        )


def _profile(db, user: User) -> LawyerProfile | None:
    return db.scalar(select(LawyerProfile).where(LawyerProfile.user_id == user.id))


@router.get("/overview", response_model=AdminOverview)
def overview(db: DbSession, admin: AdminUser) -> dict:
    by_role = dict(
        db.execute(select(User.role, func.count(User.id)).group_by(User.role)).all()
    )

    def count(*conditions) -> int:
        return db.scalar(select(func.count(User.id)).where(*conditions)) or 0

    recent, _ = _audit_entries(db, limit=8)
    return {
        "users_total": count(),
        "users_by_role": {role: by_role.get(role, 0) for role in USER_ROLES},
        "active_users": count(User.is_active.is_(True)),
        "inactive_users": count(User.is_active.is_(False)),
        "pending_lawyers": count(User.role == "lawyer", User.account_status == PENDING),
        "pending_companies": count(User.role == "company", User.account_status == PENDING),
        "rejected_registrations": count(
            User.role.in_(APPROVAL_REQUIRED_ROLES), User.account_status == REJECTED
        ),
        "recent_actions": recent,
    }


@router.get("/users", response_model=AdminUserListResponse)
def list_users(
    db: DbSession,
    admin: AdminUser,
    role: str | None = Query(default=None, max_length=16),
    account_status: str | None = Query(default=None, max_length=16),
    active: bool | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    roles = [role] if role in USER_ROLES else None
    status_filter = account_status if account_status in ACCOUNT_STATUS_FILTERS else None
    return _list_users(
        db, roles=roles, account_status=status_filter, active=active, q=q,
        limit=limit, offset=offset,
    )


@router.get("/registrations", response_model=AdminUserListResponse)
def list_registrations(
    db: DbSession,
    admin: AdminUser,
    role: str | None = Query(default=None, max_length=16),
    account_status: str | None = Query(default=PENDING, max_length=16),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    """Lawyer and company registration requests (PENDING by default; pass
    ``account_status=all`` for every status)."""

    roles = [role] if role in APPROVAL_REQUIRED_ROLES else list(APPROVAL_REQUIRED_ROLES)
    status_filter = account_status if account_status in ACCOUNT_STATUS_FILTERS else None
    return _list_users(
        db, roles=roles, account_status=status_filter, active=None, q=None,
        limit=limit, offset=offset,
    )


@router.post("/users/{user_id}/approve", response_model=AdminUserRow)
def approve_registration(
    db: DbSession, admin: AdminUser, user_id: int, payload: AdminReviewRequest | None = None
) -> dict:
    target = _get_user(db, user_id)
    _ensure_reviewable(target)
    previous = target.account_status
    target.account_status = APPROVED
    target.account_review_note = (payload.reason.strip() if payload and payload.reason else None)
    target.account_reviewed_at = datetime.now(timezone.utc)
    record_admin_action(
        db, admin, "registration.approved", target=target,
        details={"role": target.role, "previous_status": previous},
    )
    db.commit()
    db.refresh(target)
    return _row(target, _profile(db, target))


@router.post("/users/{user_id}/reject", response_model=AdminUserRow)
def reject_registration(
    db: DbSession, admin: AdminUser, user_id: int, payload: AdminRejectRequest
) -> dict:
    target = _get_user(db, user_id)
    _ensure_reviewable(target)
    previous = target.account_status
    reason = payload.reason.strip()
    target.account_status = REJECTED
    target.account_review_note = reason
    target.account_reviewed_at = datetime.now(timezone.utc)
    record_admin_action(
        db, admin, "registration.rejected", target=target,
        details={"role": target.role, "previous_status": previous, "reason": reason},
    )
    db.commit()
    db.refresh(target)
    return _row(target, _profile(db, target))


@router.post("/users/{user_id}/deactivate", response_model=AdminUserRow)
def deactivate_user(
    db: DbSession, admin: AdminUser, user_id: int, payload: AdminReviewRequest | None = None
) -> dict:
    target = _get_user(db, user_id)
    _ensure_not_admin(target)
    if not target.is_active:
        raise ConflictError("This account is already deactivated.", code="already_inactive")
    target.is_active = False
    reason = payload.reason.strip() if payload and payload.reason else None
    record_admin_action(
        db, admin, "user.deactivated", target=target,
        details={"reason": reason} if reason else None,
    )
    # Commits the deactivation and the audit entry, and signs the user out of
    # every session immediately.
    revoke_user_sessions(db, target)
    return _row(target, _profile(db, target))


@router.post("/users/{user_id}/reactivate", response_model=AdminUserRow)
def reactivate_user(db: DbSession, admin: AdminUser, user_id: int) -> dict:
    target = _get_user(db, user_id)
    _ensure_not_admin(target)
    if target.is_active:
        raise ConflictError("This account is already active.", code="already_active")
    target.is_active = True
    record_admin_action(db, admin, "user.reactivated", target=target)
    db.commit()
    db.refresh(target)
    return _row(target, _profile(db, target))


@router.get("/audit-log", response_model=AdminAuditListResponse)
def audit_log(
    db: DbSession,
    admin: AdminUser,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    items, total = _audit_entries(db, limit=limit, offset=offset)
    return {"items": items, "total": total}


__all__ = ["router"]
