from uuid import UUID

from sqlalchemy.orm import Session

from app.module_Approval.service import get_approved_plan
from app.module_Gap_Check import service as gap_check
from app.module_Gap_Check.domain import GapCheckConflict, NextAction
from app.module_Gap_Check.queries import read_latest_assessment
from app.module_Reading import service as reading
from app.module_runs import service as runs
from app.module_synthesis import service as synthesis

from . import repository
from .domain import ReportConflict
from .models import ResearchReport
from .schemas import Reference, ReportContent, ReportCreate, ReportResponse


def create_report(
    db: Session, *, caller_id: UUID, run_id: UUID, request: ReportCreate,
) -> tuple[ReportResponse, bool]:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        plan = get_approved_plan(db, run=run)
        scope = {"caller_id": caller_id, "run_id": run_id}
        latest_assessment = read_latest_assessment(db, plan_id=plan.id)
        if latest_assessment is None:
            raise ReportConflict("A report requires a Gap Check for the current approved plan.")
        assessment = latest_assessment.assessment
        try:
            gap_check.require_current_assessment(db, run=run, plan=plan, assessment_id=assessment.id)
        except GapCheckConflict as error:
            raise ReportConflict(str(error)) from error

        limitations = [f"Gap Check: {assessment.reason}"]
        limitations.extend(f"Missing evidence: {item}" for item in assessment.missing_evidence)
        limitations.extend(f"Contradiction: {item}" for item in assessment.contradictions)
        findings = []
        snapshot_id = None
        evidence_ids = assessment.evidence_ids
        if request.status == "draft":
            if assessment.next_action != NextAction.CREATE_DRAFT:
                raise ReportConflict("The latest Gap Check must select create_draft.")
            limitations.append("Draft evidence has not been approved at A2 for this assessment.")
        else:
            finding_sets = synthesis.list_findings(db, **scope)
            selected = next((item for item in finding_sets if item.id == request.finding_id), None)
            if selected is None or selected.status != "current" or selected.plan_id != plan.id:
                raise ReportConflict("A reviewed report requires findings from the current A2-approved snapshot.")
            snapshot_id = selected.evidence_snapshot_id
            findings = selected.findings
            evidence_ids = list(dict.fromkeys(
                evidence_id for finding in findings for evidence_id in finding.evidence_ids
            ))
            limitations.append("A2 approval covers the evidence snapshot. Final expert review is separate.")
            if any(finding.interpretation is not None for finding in findings):
                limitations.append("Interpretations are unverified.")

        evidence = {
            item.id: item for item in reading.list_evidence(db, **scope)
            if item.plan_id == plan.id and item.plan_version == plan.version
        }
        if not evidence.keys() >= set(evidence_ids):
            raise ReportConflict("Report evidence must belong to the current approved plan.")

        references = []
        for evidence_id in evidence_ids:
            source = evidence[evidence_id]
            references.append(Reference(
                evidence_id=source.id, paper_id=source.paper_id, source_url=source.source_url,
                source_version=source.source_version, source_hash=source.source_hash, locator=source.locator,
            ).model_dump(mode="json"))

        data = {
            "plan_id": plan.id,
            "finding_id": request.finding_id,
            "status": request.status,
            "content": ReportContent(
                gap_assessment_id=assessment.id, evidence_snapshot_id=snapshot_id, findings=findings,
            ).model_dump(mode="json", exclude_computed_fields=True),
            "references": references,
            "limitations": list(dict.fromkeys([*limitations, *request.limitations])),
        }
        latest = repository.find_report(db, run_id=run_id)
        if latest is not None and all(getattr(latest, key) == value for key, value in data.items()):
            return ReportResponse.model_validate(latest), False
        version = latest.version + 1 if latest else 1
        row = repository.insert_report(db, ResearchReport(run_id=run.id, version=version, **data))
        return ReportResponse.model_validate(row), True


def get_report(
    db: Session, *, caller_id: UUID, run_id: UUID, version: int | None,
) -> ReportResponse | None:
    runs.get_run(db, caller_id=caller_id, run_id=run_id)
    row = repository.find_report(db, run_id=run_id, version=version)
    return ReportResponse.model_validate(row) if row is not None else None
