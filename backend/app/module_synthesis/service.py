from uuid import UUID

from sqlalchemy.orm import Session

from app.module_Approval.domain import ApprovalConflict
from app.module_Approval.evidence import get_approved_snapshot
from app.module_runs import service as runs

from . import repository
from .domain import SynthesisConflict, verify_claim
from .models import ResearchFindings
from .schemas import Finding, FindingsCreate, FindingsResponse, FindingsStatus


def _response(row: ResearchFindings, status: FindingsStatus) -> FindingsResponse:
    return FindingsResponse(
        id=row.id, run_id=row.run_id, plan_id=row.plan_id,
        evidence_snapshot_id=row.evidence_snapshot_id, status=status,
        findings=row.findings, created_at=row.created_at,
    )


def create_findings(
    db: Session, *, caller_id: UUID, run_id: UUID, request: FindingsCreate,
) -> tuple[FindingsResponse, bool]:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        snapshot = get_approved_snapshot(db, run=run, snapshot_id=request.evidence_snapshot_id)
        excerpts = {item.id: item.excerpt for item in snapshot.evidence}
        findings = request.findings
        if findings is None:
            findings = [
                Finding(extracted_result=excerpt, evidence_ids=[item_id])
                for item_id, excerpt in excerpts.items()
            ]

        data = []
        for finding in findings:
            verify_claim(finding.extracted_result, finding.evidence_ids, excerpts)
            item = finding.model_dump(mode="json", exclude_computed_fields=True)
            item["evidence_ids"] = list(dict.fromkeys(item["evidence_ids"]))
            data.append(item)

        existing = repository.find_findings(db, snapshot_id=snapshot.id)
        if existing is not None:
            if existing.findings != data:
                raise SynthesisConflict("synthesis_findings_conflict")
            return _response(existing, "current"), False

        row = repository.insert_findings(db, ResearchFindings(
            run_id=run.id, plan_id=snapshot.plan_id, evidence_snapshot_id=snapshot.id, findings=data,
        ))
        return _response(row, "current"), True


def get_current_findings(
    db: Session, *, caller_id: UUID, run_id: UUID, finding_id: UUID,
    expected_snapshot_id: UUID | None = None,
) -> FindingsResponse:
    """Read one finding set under the caller's transaction and run lock."""
    run = runs.get_run(db, caller_id=caller_id, run_id=run_id)
    row = repository.get_findings(db, run_id=run_id, finding_id=finding_id)
    if row is None or (expected_snapshot_id is not None and row.evidence_snapshot_id != expected_snapshot_id):
        raise SynthesisConflict("report_findings_mismatch")
    snapshot = get_approved_snapshot(db, run=run, snapshot_id=row.evidence_snapshot_id)
    if row.plan_id != snapshot.plan_id:
        raise SynthesisConflict("report_findings_mismatch")
    return _response(row, "current")


def list_findings(db: Session, *, caller_id: UUID, run_id: UUID) -> list[FindingsResponse]:
    run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
    rows = repository.list_findings(db, run_id=run_id)
    if not rows:
        return []

    try:
        current_snapshot_id = get_approved_snapshot(db, run=run).id
    except ApprovalConflict:
        current_snapshot_id = None

    return [
        _response(row, "current" if row.evidence_snapshot_id == current_snapshot_id else "stale")
        for row in rows
    ]
