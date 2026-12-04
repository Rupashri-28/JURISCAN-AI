"""remove lawyer verification

Revision ID: b3c4d5e6f7a8
Revises: e6b7c8d9f0a1
Create Date: 2026-12-04 00:00:00.000000

Lawyer verification was removed from the product: every authenticated lawyer
account can use lawyer features immediately. This drops the now-unused
``lawyer_profiles.verification_status`` / ``verification_notes`` columns and
their CHECK constraint. No other lawyer profile data is touched.

Downgrade restores the columns and constraint, but the previous per-profile
statuses cannot be recovered: every profile comes back as ``UNVERIFIED``.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b3c4d5e6f7a8"
down_revision: Union[str, None] = "e6b7c8d9f0a1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CHECK_NAME = "ck_lawyer_profiles_verification_status"
_CHECK_SQL = "verification_status IN ('UNVERIFIED', 'PENDING', 'VERIFIED', 'REJECTED')"


def upgrade() -> None:
    with op.batch_alter_table("lawyer_profiles") as batch_op:
        batch_op.drop_constraint(_CHECK_NAME, type_="check")
        batch_op.drop_column("verification_notes")
        batch_op.drop_column("verification_status")


def downgrade() -> None:
    with op.batch_alter_table("lawyer_profiles") as batch_op:
        batch_op.add_column(
            sa.Column(
                "verification_status",
                sa.String(length=16),
                server_default="UNVERIFIED",
                nullable=False,
            )
        )
        batch_op.add_column(sa.Column("verification_notes", sa.Text(), nullable=True))
        batch_op.create_check_constraint(_CHECK_NAME, _CHECK_SQL)
