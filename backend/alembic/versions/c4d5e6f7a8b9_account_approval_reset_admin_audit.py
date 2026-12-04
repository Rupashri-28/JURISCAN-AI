"""account approval, password reset codes and admin audit log

Revision ID: c4d5e6f7a8b9
Revises: b3c4d5e6f7a8
Create Date: 2026-12-04 00:00:00.000000

* ``users.account_status`` (PENDING / APPROVED / REJECTED) plus review note and
  timestamp. Every existing account is backfilled as APPROVED by the server
  default, so nobody who could sign in before loses access.
* ``users.must_change_password``: false for every existing account.
* ``password_reset_codes``: salted hashes of one-time reset codes.
* ``admin_audit_logs``: append-only record of administrative actions.

Downgrade drops the new tables and columns; no pre-existing data is touched.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c4d5e6f7a8b9"
down_revision: Union[str, None] = "b3c4d5e6f7a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(
            sa.Column(
                "account_status",
                sa.String(length=16),
                server_default="APPROVED",
                nullable=False,
            )
        )
        batch_op.add_column(sa.Column("account_review_note", sa.Text(), nullable=True))
        batch_op.add_column(
            sa.Column("account_reviewed_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "must_change_password",
                sa.Boolean(),
                server_default=sa.false(),
                nullable=False,
            )
        )
        batch_op.create_check_constraint(
            "ck_users_account_status",
            "account_status IN ('PENDING', 'APPROVED', 'REJECTED')",
        )

    op.create_table(
        "password_reset_codes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("code_hash", sa.String(length=128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_password_reset_codes_user_id"),
        "password_reset_codes",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "admin_audit_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("target_user_id", sa.Integer(), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["target_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in ("actor_user_id", "action", "target_user_id", "created_at"):
        op.create_index(
            op.f(f"ix_admin_audit_logs_{column}"),
            "admin_audit_logs",
            [column],
            unique=False,
        )


def downgrade() -> None:
    for column in ("created_at", "target_user_id", "action", "actor_user_id"):
        op.drop_index(op.f(f"ix_admin_audit_logs_{column}"), table_name="admin_audit_logs")
    op.drop_table("admin_audit_logs")
    op.drop_index(
        op.f("ix_password_reset_codes_user_id"), table_name="password_reset_codes"
    )
    op.drop_table("password_reset_codes")
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint("ck_users_account_status", type_="check")
        batch_op.drop_column("must_change_password")
        batch_op.drop_column("account_reviewed_at")
        batch_op.drop_column("account_review_note")
        batch_op.drop_column("account_status")
