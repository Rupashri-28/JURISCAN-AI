"""add ML provenance to findings, clauses and analyses

Revision ID: d6e7f8a9b0c1
Revises: c4d5e6f7a8b9
Create Date: 2026-12-04 00:00:00.000000

Adds the columns that keep InLegalBERT output separate from, and explainable
next to, the rule-based baseline:

* ``risk_findings.source`` (``RULE`` | ``ML``) and ``model_confidence``.
  Every existing finding came from the rule engine, so the server default
  ``RULE`` backfills them correctly.
* ``clauses.ml_predictions`` – per-clause model labels and confidences.
* ``analyses.ml_metadata`` – checkpoint gate status and provenance per run.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d6e7f8a9b0c1"
down_revision: Union[str, None] = "c4d5e6f7a8b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SOURCE_CHECK = "ck_risk_findings_source"


def upgrade() -> None:
    with op.batch_alter_table("risk_findings") as batch_op:
        batch_op.add_column(
            sa.Column(
                "source",
                sa.String(length=8),
                server_default="RULE",
                nullable=False,
            )
        )
        batch_op.add_column(sa.Column("model_confidence", sa.Float(), nullable=True))
        batch_op.create_check_constraint(_SOURCE_CHECK, "source IN ('RULE', 'ML')")
    with op.batch_alter_table("clauses") as batch_op:
        batch_op.add_column(sa.Column("ml_predictions", sa.JSON(), nullable=True))
    with op.batch_alter_table("analyses") as batch_op:
        batch_op.add_column(sa.Column("ml_metadata", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("analyses") as batch_op:
        batch_op.drop_column("ml_metadata")
    with op.batch_alter_table("clauses") as batch_op:
        batch_op.drop_column("ml_predictions")
    with op.batch_alter_table("risk_findings") as batch_op:
        batch_op.drop_constraint(_SOURCE_CHECK, type_="check")
        batch_op.drop_column("model_confidence")
        batch_op.drop_column("source")
