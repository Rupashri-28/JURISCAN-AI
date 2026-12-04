from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin

SEVERITIES = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
# Where a finding came from: the deterministic rule engine or an approved
# InLegalBERT classifier. Kept separate so reports can explain each finding.
FINDING_SOURCES = ("RULE", "ML")


class RiskFinding(Base, TimestampMixin):
    __tablename__ = "risk_findings"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    analysis_id: Mapped[int] = mapped_column(
        ForeignKey("analyses.id", ondelete="CASCADE"), index=True, nullable=False
    )
    clause_id: Mapped[int | None] = mapped_column(
        ForeignKey("clauses.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    rule_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    recommendation: Mapped[str | None] = mapped_column(Text, nullable=True)
    citation: Mapped[str | None] = mapped_column(Text, nullable=True)
    requires_review: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    review_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocr_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(
        String(8), nullable=False, default="RULE", server_default="RULE"
    )
    # Softmax confidence of the ML prediction behind an ML finding; NULL for
    # rule findings (rules are deterministic and have no confidence).
    model_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)

    analysis: Mapped["Analysis"] = relationship(back_populates="risk_findings")
    clause: Mapped["Clause"] = relationship(back_populates="risk_findings")

    __table_args__ = (
        CheckConstraint(
            "severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name="ck_risk_findings_severity",
        ),
        CheckConstraint(
            "source IN ('RULE', 'ML')",
            name="ck_risk_findings_source",
        ),
        Index("ix_risk_findings_analysis_severity", "analysis_id", "severity"),
    )

    def __repr__(self) -> str:
        return f"<RiskFinding id={self.id} analysis_id={self.analysis_id} severity={self.severity!r}>"