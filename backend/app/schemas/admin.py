from datetime import datetime

from pydantic import BaseModel, Field


class AdminUserRow(BaseModel):
    id: int
    email: str
    username: str
    full_name: str | None
    role: str
    organization_name: str | None
    is_active: bool
    account_status: str
    account_review_note: str | None
    account_reviewed_at: datetime | None
    company_id: int | None
    company_role: str | None
    created_at: datetime
    # Lawyer registrations only.
    bar_registration_number: str | None = None
    jurisdiction: str | None = None
    years_experience: int | None = None
    practice_areas: list[str] = Field(default_factory=list)


class AdminUserListResponse(BaseModel):
    items: list[AdminUserRow]
    total: int


class AdminReviewRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class AdminRejectRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class AdminAuditEntry(BaseModel):
    id: int
    action: str
    actor_user_id: int | None
    actor_username: str | None
    target_user_id: int | None
    target_email: str | None
    details: dict | None
    created_at: datetime


class AdminAuditListResponse(BaseModel):
    items: list[AdminAuditEntry]
    total: int


class AdminOverview(BaseModel):
    users_total: int
    users_by_role: dict[str, int]
    active_users: int
    inactive_users: int
    pending_lawyers: int
    pending_companies: int
    rejected_registrations: int
    recent_actions: list[AdminAuditEntry]
