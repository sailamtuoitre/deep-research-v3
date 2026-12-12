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
            item = finding.model_dump(mode="json")
            item["evidence_ids"] = list(dict.fromkeys(item["evidence_ids"]))
            data.append(item)

        existing = repository.find_findings(db, snapshot_id=snapshot.id)
        if existing is not None:
            if existing.findings != data:
                raise SynthesisConflict("This snapshot already has a different set of findings.")
            return _response(existing, "current"), False

        row = repository.insert_findings(db, ResearchFindings(
            run_id=run.id, plan_id=snapshot.plan_id, evidence_snapshot_id=snapshot.id, findings=data,
        ))
        return _response(row, "current"), True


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
