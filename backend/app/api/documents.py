"""Document upload, listing, detail and overview-statistics endpoints."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import selectinload

from app.api.deps import CurrentUser, DbSession
from app.config import settings
from app.core.exceptions import ForbiddenError, NotFoundError, ValidationFailed
from app.models import (
    Analysis,
    Case,
    CaseDocument,
    Clause,
    Company,
    Document,
    RiskFinding,
    User,
)
from app.schemas.documents import (
    AnalysisDetail,
    ClauseRead,
    DeleteAllResult,
    DocumentDetail,
    DocumentListResponse,
    DocumentSummary,
    OverviewStats,
    RiskFindingRead,
)
from app.services.analysis import LEGACY_RULE_CATEGORIES, RULES
from app.services.company import (
    can_manage_company_documents,
    can_upload_company_documents,
)
from app.services.document_content import (
    clause_plaintext,
    document_dek_if_encrypted,
    document_plaintext,
    plaintext_clauses,
)
from app.services.processing import delete_all_documents as delete_all_documents_service
from app.services.processing import delete_document as delete_document_service
from app.services.processing import process_upload_async
from app.services.report import build_report_pdf

router = APIRouter(tags=["documents"])

RULE_CATEGORY = {
    **LEGACY_RULE_CATEGORIES,
    **{rule.code: rule.category for rule in RULES},
}
RISK_ORDER = ("LOW", "MEDIUM", "HIGH", "CRITICAL")


def _risk_band(score: float | None) -> str | None:
    if score is None:
        return None
    if score >= 75:
        return "CRITICAL"
    if score >= 50:
        return "HIGH"
    if score >= 25:
        return "MEDIUM"
    return "LOW"


def _safety_score(score: float | None) -> float | None:
    """Derive an explainable legal-safety score (0-100, higher = lower risk).

    The rule-based risk score is the capped sum of severity weights
    (LOW 4, MEDIUM 10, HIGH 20, CRITICAL 35). Safety is its inverse: a clean
    document without findings scores 100 and every finding reduces it by its
    weight, floored at 0. Computed at serialization time so it applies to both
    new and already-stored analyses without a schema change.
    """

    if score is None:
        return None
    return round(max(0.0, min(100.0, 100.0 - score)), 1)


def _document_query():
    return select(Document).options(
        selectinload(Document.clauses),
        selectinload(Document.analyses).selectinload(Analysis.risk_findings),
    )


def _latest_analysis(document: Document) -> Analysis | None:
    if not document.analyses:
        return None
    return max(document.analyses, key=lambda analysis: (analysis.created_at, analysis.id))


def _summary_payload(document: Document) -> dict:
    analysis = _latest_analysis(document)
    findings = analysis.risk_findings if analysis else []
    clauses_requiring_verification = sum(
        1
        for clause in document.clauses
        if (clause.ocr_quality or {}).get("requires_verification")
    )
    return {
        "id": document.id,
        "title": document.title,
        "filename": document.filename,
        "file_type": document.file_type,
        "status": document.status,
        "page_count": document.page_count,
        "word_count": document.word_count,
        "language": document.language,
        "extracted_at": document.extracted_at,
        "error_message": document.error_message,
        "legal_hold": document.legal_hold,
        "retention_until": document.retention_until,
        "created_at": document.created_at,
        "updated_at": document.updated_at,
        "analysis_id": analysis.id if analysis else None,
        "analysis_status": analysis.status if analysis else None,
        "model_name": analysis.model_name if analysis else None,
        "risk_score": analysis.risk_score if analysis else None,
        "risk_level": _risk_band(analysis.risk_score) if analysis else None,
        "safety_score": _safety_score(analysis.risk_score) if analysis else None,
        "finding_count": len(findings),
        "high_risk_count": sum(
            1 for finding in findings if finding.severity in ("HIGH", "CRITICAL")
        ),
        "clauses_requiring_verification": clauses_requiring_verification,
        "unverified_findings": sum(
            1 for finding in findings if finding.requires_review
        ),
    }


def _finding_payload(finding: RiskFinding, clause: Clause | None) -> dict:
    return {
        "id": finding.id,
        "analysis_id": finding.analysis_id,
        "clause_id": finding.clause_id,
        "rule_code": finding.rule_code,
        "severity": finding.severity,
        "title": finding.title,
        "description": finding.description,
        "recommendation": finding.recommendation,
        "citation": finding.citation,
        "source": finding.source or "RULE",
        "model_confidence": finding.model_confidence,
        "requires_review": finding.requires_review,
        "review_reason": finding.review_reason,
        "ocr_confidence": finding.ocr_confidence,
        "clause_number": clause.clause_number if clause else None,
        "clause_heading": clause.heading if clause else None,
        "clause_page": clause.page_number if clause else None,
        "clause_label": clause.label if clause else None,
        "clause_level": clause.level if clause else None,
        "created_at": finding.created_at,
        "updated_at": finding.updated_at,
    }


def _analysis_payload(analysis: Analysis, clauses_by_id: dict[int, Clause]) -> dict:
    return {
        "id": analysis.id,
        "document_id": analysis.document_id,
        "model_name": analysis.model_name,
        "status": analysis.status,
        "risk_score": analysis.risk_score,
        "safety_score": _safety_score(analysis.risk_score),
        "summary": analysis.summary,
        "ml_metadata": analysis.ml_metadata,
        "started_at": analysis.started_at,
        "completed_at": analysis.completed_at,
        "created_at": analysis.created_at,
        "updated_at": analysis.updated_at,
        "findings": [
            _finding_payload(finding, clauses_by_id.get(finding.clause_id or -1))
            for finding in analysis.risk_findings
        ],
    }


def _page_payloads(document: Document, text: str | None) -> list[dict]:
    """Return persisted source-page ranges, falling back for legacy documents.

    New documents persist every page span, including blank pages. Legacy rows
    predate that column, so their spans are derived from clause page numbers as
    before. The fallback keeps old documents readable without reprocessing.
    """

    text = text or ""
    if not text:
        return []

    if document.page_spans:
        pages: list[dict] = []
        for span in document.page_spans:
            if not isinstance(span, dict):
                continue
            try:
                number = int(span["page_number"])
                start = max(0, min(len(text), int(span["start_offset"])))
                end = max(start, min(len(text), int(span["end_offset"])))
            except (KeyError, TypeError, ValueError):
                continue
            pages.append(
                {
                    "page_number": number,
                    "start_offset": start,
                    "end_offset": end,
                    "source": span.get("source") or "native",
                    "ocr_confidence": span.get("ocr_confidence"),
                }
            )
        if pages:
            pages.sort(key=lambda page: page["page_number"])
            # The API has always exposed contiguous ranges so the client can
            # slice text without gaps; the persisted spans remain exact.
            for index in range(len(pages) - 1):
                pages[index]["end_offset"] = pages[index + 1]["start_offset"]
            return pages

    return _legacy_page_payloads(document, text)


def _legacy_page_payloads(document: Document, text: str) -> list[dict]:
    """Derive page ranges from clause page numbers for pre-migration rows."""

    paginated = [clause for clause in document.clauses if clause.page_number is not None]
    paginated.sort(
        key=lambda clause: (clause.start_offset or 0, clause.id)
    )

    transitions: list[tuple[int, int]] = []
    for clause in paginated:
        offset = clause.start_offset or 0
        if not transitions or transitions[-1][0] != clause.page_number:
            transitions.append((clause.page_number, offset))
    if not transitions:
        return []

    pages: list[dict] = []
    for index, (number, start) in enumerate(transitions):
        end = transitions[index + 1][1] if index + 1 < len(transitions) else len(text)
        pages.append(
            {
                "page_number": number,
                "start_offset": 0 if index == 0 else start,
                "end_offset": end,
            }
        )
    return pages


def _clause_payload(
    document: Document, clause: Clause, dek: bytes | None
) -> dict:
    payload = ClauseRead.model_validate(clause).model_dump()
    payload["text"] = clause_plaintext(document, clause, dek=dek)
    payload["normalized_text"] = clause_plaintext(
        document, clause, dek=dek, normalized=True
    )
    return payload


def _detail_payload(document: Document) -> dict:
    clauses = sorted(document.clauses, key=lambda clause: clause.clause_number)
    clauses_by_id = {clause.id: clause for clause in clauses}
    analysis = _latest_analysis(document)
    dek = document_dek_if_encrypted(document)
    text = document_plaintext(document, dek=dek)
    payload = _summary_payload(document)
    payload["text_content"] = text
    payload["pages"] = _page_payloads(document, text)
    payload["ocr_quality"] = document.ocr_quality
    payload["quality_warnings"] = document.quality_warnings or []
    payload["clauses"] = [
        _clause_payload(document, clause, dek) for clause in clauses
    ]
    payload["analysis"] = (
        _analysis_payload(analysis, clauses_by_id) if analysis else None
    )
    return payload


def _shared_document_ids(user: User):
    """Document ids the user may read because they are linked to a case they
    posted or are the assigned lawyer for. This is the authorization rule that
    lets an accepted lawyer open a client's attached documents without granting
    access to any other document.
    """

    return (
        select(CaseDocument.document_id)
        .join(Case, Case.id == CaseDocument.case_id)
        .where(
            or_(
                Case.posted_by_user_id == user.id,
                Case.assigned_lawyer_id == user.id,
            )
        )
    )


def _company_scope_id(user) -> int | None:
    if user.role == "company" and user.company_id is not None:
        return user.company_id
    return None


def _owned_document_condition(user):
    """Documents the user uploaded and may still see.

    Personal documents stay visible after joining or leaving a company. A
    company document is only visible to its uploader while they are a member of
    that same company, so leaving a workspace revokes access to its documents
    without touching the user's personal ones.
    """

    company_id = _company_scope_id(user)
    if company_id is None:
        return and_(
            Document.user_id == user.id,
            Document.company_id.is_(None),
        )
    return and_(
        Document.user_id == user.id,
        or_(Document.company_id.is_(None), Document.company_id == company_id),
    )


def _readable_document_conditions(user) -> list:
    conditions = [
        Document.id.in_(_shared_document_ids(user)),
        _owned_document_condition(user),
    ]
    company_id = _company_scope_id(user)
    if company_id is not None:
        conditions.append(Document.company_id == company_id)
    return conditions


def _listed_document_conditions(user) -> list:
    conditions = [_owned_document_condition(user)]
    company_id = _company_scope_id(user)
    if company_id is not None:
        conditions.append(Document.company_id == company_id)
    return conditions


def _get_document_or_404(db: DbSession, document_id: int, user) -> Document:
    document = db.scalar(
        _document_query().where(
            Document.id == document_id,
            or_(*_readable_document_conditions(user)),
        )
    )
    if document is None:
        raise NotFoundError(
            f"Document {document_id} was not found.",
            code="document_not_found",
            details={"document_id": document_id},
        )
    return document


def _ensure_can_delete(user, document: Document) -> None:
    if user.role == "company" and user.company_role == "VIEWER":
        raise ForbiddenError(
            "Viewers cannot delete documents.",
            code="insufficient_company_role",
        )
    company_id = _company_scope_id(user)
    if document.company_id is not None:
        # Company records outlive the employee who uploaded them. Only the
        # company's administrators/managers may delete them, regardless of who
        # originally uploaded the document.
        if (
            document.company_id == company_id
            and can_manage_company_documents(user)
        ):
            return
        raise ForbiddenError(
            "Only a company administrator or manager of the document's "
            "workspace can delete it.",
            code="document_delete_forbidden",
            details={"document_id": document.id},
        )
    if document.user_id == user.id:
        return
    raise ForbiddenError(
        "Only the document owner can delete it.",
        code="document_delete_forbidden",
        details={"document_id": document.id},
    )


async def _read_upload(file: UploadFile, max_bytes: int) -> bytes:
    """Read an upload while enforcing the size limit to avoid buffering
    unbounded data in memory before validation."""

    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ValidationFailed(
                f"The file exceeds the maximum size of "
                f"{max_bytes // (1024 * 1024)} MB.",
                code="file_too_large",
                details={"max_size_mb": max_bytes // (1024 * 1024)},
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/documents", response_model=DocumentDetail, status_code=201)
async def upload_document(
    db: DbSession,
    user: CurrentUser,
    file: UploadFile = File(...),
    title: str | None = Form(default=None, max_length=255),
    force: bool = Form(default=False),
) -> dict:
    filename = Path(file.filename or "document").name
    max_bytes = settings.max_upload_size_mb * 1024 * 1024

    company_id = None
    if user.role == "company":
        if not can_upload_company_documents(user):
            raise ForbiddenError(
                "Your company role cannot upload documents.",
                code="insufficient_company_role",
                details={"actual": user.company_role},
            )
        if user.company_id is None:
            comp_name = (user.organization_name or user.full_name or "Workspace").strip()
            company = Company(name=comp_name)
            db.add(company)
            db.flush()
            user.company_id = company.id
            user.company_role = user.company_role or "COMPANY_ADMIN"
            db.commit()
        company_id = user.company_id

    data = await _read_upload(file, max_bytes)
    if not data:
        raise ValidationFailed("The uploaded file is empty.", code="empty_file")

    user_id = user.id
    document_id = await process_upload_async(
        user_id=user_id,
        data=data,
        filename=filename,
        content_type=file.content_type,
        title=title,
        max_size_bytes=max_bytes,
        force=force,
        company_id=company_id,
    )

    # The worker committed in its own session. End this request transaction so
    # the re-query sees the committed document rather than a stale snapshot.
    db.rollback()
    document = _get_document_or_404(db, document_id, user)
    return _detail_payload(document)


@router.get("/documents", response_model=DocumentListResponse)
def list_documents(
    db: DbSession,
    user: CurrentUser,
    q: str | None = Query(default=None, max_length=200),
    status: str | None = Query(default=None, max_length=16),
    file_type: str | None = Query(default=None, max_length=16),
    risk_level: str | None = Query(default=None, max_length=16),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    stmt = _document_query().where(or_(*_listed_document_conditions(user)))
    if q and q.strip():
        pattern = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Document.title).like(pattern),
                func.lower(Document.filename).like(pattern),
            )
        )
    if status:
        stmt = stmt.where(Document.status == status.upper())
    if file_type:
        stmt = stmt.where(Document.file_type == file_type.lower())

    stmt = stmt.order_by(Document.created_at.desc(), Document.id.desc())
    documents = list(db.scalars(stmt).all())

    summaries = [_summary_payload(document) for document in documents]
    if risk_level:
        wanted = risk_level.upper()
        summaries = [summary for summary in summaries if summary["risk_level"] == wanted]

    total = len(summaries)
    page = summaries[offset : offset + limit]
    return {"items": page, "total": total}


@router.get("/documents/{document_id}", response_model=DocumentDetail)
def get_document(db: DbSession, user: CurrentUser, document_id: int) -> dict:
    document = _get_document_or_404(db, document_id, user)
    return _detail_payload(document)


@router.delete("/documents", response_model=DeleteAllResult)
def delete_all_documents(db: DbSession, user: CurrentUser) -> dict:
    if user.role == "company" and user.company_role == "VIEWER":
        raise ForbiddenError(
            "Viewers cannot delete documents.",
            code="insufficient_company_role",
        )
    company_id = (
        _company_scope_id(user)
        if can_manage_company_documents(user)
        else None
    )
    deleted = delete_all_documents_service(db, user.id, company_id=company_id)
    return {"deleted": deleted}


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(
    db: DbSession,
    user: CurrentUser,
    document_id: int,
) -> Response:
    document = _get_document_or_404(db, document_id, user)
    # Reading a document (owner, case-share or company scope) is not enough
    # to delete it: only the owner or a company admin/manager of the
    # document's company workspace may remove it.
    _ensure_can_delete(user, document)
    delete_document_service(db, document)
    return Response(status_code=204)


@router.get("/documents/{document_id}/report")
def get_analysis_report(
    db: DbSession,
    user: CurrentUser,
    document_id: int,
) -> Response:
    document = _get_document_or_404(db, document_id, user)
    if document.status != "PROCESSED":
        raise ValidationFailed(
            "The report is only available once the document has been analyzed.",
            code="report_not_available",
            details={"document_id": document_id, "status": document.status},
        )
    analysis = _latest_analysis(document)
    if analysis is None:
        raise ValidationFailed(
            "No analysis exists for this document yet.",
            code="report_not_available",
            details={"document_id": document_id},
        )
    clauses = sorted(document.clauses, key=lambda clause: clause.clause_number)
    report_clauses = plaintext_clauses(document, clauses)
    clauses_by_id = {clause.id: clause for clause in report_clauses}
    payload = build_report_pdf(document, analysis, clauses_by_id)
    return Response(
        content=payload,
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f'attachment; filename="juriscan-analysis-{document.id}.pdf"'
            )
        },
    )


@router.get("/analyses/{analysis_id}", response_model=AnalysisDetail)
def get_analysis(db: DbSession, user: CurrentUser, analysis_id: int) -> dict:
    analysis = db.scalar(
        select(Analysis)
        .options(selectinload(Analysis.risk_findings))
        .join(Document, Analysis.document_id == Document.id)
        .where(
            Analysis.id == analysis_id,
            or_(*_readable_document_conditions(user)),
        )
    )
    if analysis is None:
        raise NotFoundError(
            f"Analysis {analysis_id} was not found.",
            code="analysis_not_found",
            details={"analysis_id": analysis_id},
        )
    clauses = db.scalars(
        select(Clause).where(Clause.document_id == analysis.document_id)
    ).all()
    clauses_by_id = {clause.id: clause for clause in clauses}
    return _analysis_payload(analysis, clauses_by_id)


@router.get("/stats/overview", response_model=OverviewStats)
def overview_stats(db: DbSession, user: CurrentUser) -> dict:
    documents = list(
        db.scalars(_document_query().where(_owned_document_condition(user))).all()
    )
    total = len(documents)
    processed = sum(1 for document in documents if document.status == "PROCESSED")
    processing = sum(
        1
        for document in documents
        if document.status in ("PENDING", "PROCESSING")
    )
    failed = sum(1 for document in documents if document.status == "FAILED")

    latest = [_latest_analysis(document) for document in documents]
    risk_scores = [
        analysis.risk_score
        for analysis in latest
        if analysis is not None and analysis.risk_score is not None
    ]
    avg_risk = round(sum(risk_scores) / len(risk_scores), 1) if risk_scores else 0.0

    risk_distribution = {level: 0 for level in RISK_ORDER}
    findings: list[RiskFinding] = []
    for analysis in latest:
        if analysis is None:
            continue
        if analysis.risk_score is not None:
            band = _risk_band(analysis.risk_score)
            if band is not None:
                risk_distribution[band] += 1
        findings.extend(analysis.risk_findings)

    high_risk_findings = sum(
        1 for finding in findings if finding.severity in ("HIGH", "CRITICAL")
    )
    category_counter = Counter(
        RULE_CATEGORY.get(
            finding.rule_code,
            "ML-flagged (unverified)" if finding.source == "ML" else "Other",
        )
        for finding in findings
    )
    category_counts = [
        {"category": category, "count": count}
        for category, count in category_counter.most_common()
    ]

    today = datetime.now(timezone.utc).date()
    per_day = Counter(
        document.created_at.date()
        for document in documents
        if document.created_at is not None
    )
    upload_trend = [
        {
            "date": (today - timedelta(days=offset)).isoformat(),
            "count": per_day.get(today - timedelta(days=offset), 0),
        }
        for offset in range(6, -1, -1)
    ]

    return {
        "total_documents": total,
        "processed": processed,
        "processing": processing,
        "failed": failed,
        "avg_risk_score": avg_risk,
        "high_risk_findings": high_risk_findings,
        "risk_distribution": risk_distribution,
        "category_counts": category_counts,
        "upload_trend": upload_trend,
    }


__all__ = ["router"]
