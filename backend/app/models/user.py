from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    false,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin

# Workspace roles a user can hold. This is a plain string column rather than a
# database enum so the SQLite test database and PostgreSQL share one definition.
USER_ROLES = ("individual", "company", "lawyer", "admin")

# Role inside a company team. ``company_role`` is null for non-company accounts
# and is always enforced server-side; it is independent of ``role`` above.
COMPANY_ROLES = ("COMPANY_ADMIN", "MANAGER", "MEMBER", "VIEWER")

# Platform approval of self-registered lawyer and company accounts. Existing
# accounts and every other role are APPROVED; see app/services/account_access.py.
ACCOUNT_STATUSES = ("PENDING", "APPROVED", "REJECTED")


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(
        String(320), unique=True, index=True, nullable=False
    )
    username: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    hashed_password: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Company accounts store their organisation name here; null for other roles.
    organization_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Monotonic session generation. Every issued token carries the value it was
    # created with; logout and password changes increment this column so older
    # tokens are rejected immediately without a per-token blocklist.
    token_version: Mapped[int] = mapped_column(
        Integer, default=1, server_default=text("1"), nullable=False
    )
    # Workspace role. Authorization is enforced server-side against this value.
    # It is set from the authenticated account (see app/api/deps.py); outside
    # production an unauthenticated request still falls back to a shared demo
    # user for backwards compatibility.
    role: Mapped[str] = mapped_column(
        String(16), default="individual", server_default="individual", nullable=False
    )

    company_id: Mapped[int | None] = mapped_column(
        ForeignKey("companies.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    company_role: Mapped[str | None] = mapped_column(String(16), nullable=True)

    account_status: Mapped[str] = mapped_column(
        String(16), default="APPROVED", server_default="APPROVED", nullable=False
    )
    # Reason an administrator gave when rejecting (or approving) the account.
    account_review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    account_reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Set for a bootstrap credential (the development ADMIN account); every
    # endpoint except the session ones refuses to work until it is changed.
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )

    documents: Mapped[list["Document"]] = relationship(
        back_populates="user", passive_deletes=True
    )
    company: Mapped["Company | None"] = relationship(
        back_populates="members", foreign_keys=[company_id]
    )

    __table_args__ = (
        CheckConstraint("email <> ''", name="ck_users_email_not_empty"),
        CheckConstraint("username <> ''", name="ck_users_username_not_empty"),
        CheckConstraint(
            "role IN ('individual', 'company', 'lawyer', 'admin')",
            name="ck_users_role",
        ),
        CheckConstraint(
            "company_role IS NULL OR company_role IN "
            "('COMPANY_ADMIN', 'MANAGER', 'MEMBER', 'VIEWER')",
            name="ck_users_company_role",
        ),
        CheckConstraint(
            "account_status IN ('PENDING', 'APPROVED', 'REJECTED')",
            name="ck_users_account_status",
        ),
    )

    def __repr__(self) -> str:
        return f"<User id={self.id} username={self.username!r}>"