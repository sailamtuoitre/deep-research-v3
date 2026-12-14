from uuid import UUID

from sqlalchemy.orm import Session

from app.module_Approval.a1_queries import get_approved_plan
from app.module_Gap_Check import service as gap_check
from app.module_Gap_Check.domain import GapCheckConflict, NextAction
from app.module_Approval.domain import ApprovalConflict
from app.module_Approval.evidence import read_approved_snapshot_metadata
from app.module_Reading import service as reading
from app.module_runs import service as runs
from app.module_synthesis import service as synthesis
from app.module_synthesis.domain import SynthesisConflict
from app.module_screening import service as screening
from app.module_screening.domain import Decision

from . import repository
from .domain import ReportConflict
from .models import ResearchReport
from .schemas import Reference, ReportContent, ReportCreate, ReportResponse


def create_report(
    db: Session, *, caller_id: UUID, run_id: UUID, request: ReportCreate,
    expected_assessment_id: UUID | None = None, expected_snapshot_id: UUID | None = None,
) -> tuple[ReportResponse, bool]:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        plan = get_approved_plan(db, run=run)
        scope = {"caller_id": caller_id, "run_id": run_id}
        try:
            latest_assessment = gap_check.require_current_assessment(
                db, run=run, plan=plan, assessment_id=expected_assessment_id,
            )
        except GapCheckConflict as error:
            raise ReportConflict(str(error)) from error
        assessment = latest_assessment.assessment

        limitations = [f"Gap Check: {assessment.reason}"]
        limitations.extend(f"Missing evidence: {item}" for item in assessment.missing_evidence)
        limitations.extend(f"Contradiction: {item}" for item in assessment.contradictions)
        if latest_assessment.workflow_context is not None:
            for item in latest_assessment.workflow_context["reading_results"]:
                if item["status"] == "missing":
                    limitations.append(f"Reading source unavailable for {item['candidate_id']}: {item['missing_code']}")
        findings = []
        snapshot_id = None
        evidence_ids = assessment.evidence_ids
        if request.status == "draft":
            if assessment.next_action != NextAction.CREATE_DRAFT:
                raise ReportConflict("The latest Gap Check must select create_draft.")
            limitations.append("Draft evidence has not been approved at A2 for this assessment.")
            if expected_snapshot_id is not None:
                raise ReportConflict("report_snapshot_mismatch")
            evidence = {
                item.id: item for item in reading.list_evidence(db, **scope)
                if item.plan_id == plan.id and item.plan_version == plan.version
            } if evidence_ids else {}
            for candidate_id in {evidence[item].candidate_id for item in evidence_ids if item in evidence}:
                decision = screening.get_latest_decision(db, **scope, candidate_id=candidate_id)
                if decision is None or decision.decision != Decision.INCLUDE:
                    raise ReportConflict("report_evidence_no_longer_included")
        else:
            try:
                selected = synthesis.get_current_findings(
                    db, **scope, finding_id=request.finding_id, expected_snapshot_id=expected_snapshot_id,
                )
                metadata = read_approved_snapshot_metadata(
                    db, run=run, expected_snapshot_id=selected.evidence_snapshot_id,
                )
            except (ApprovalConflict, SynthesisConflict) as error:
                raise ReportConflict("report_findings_not_current") from error
            if (metadata.assessment_id, metadata.plan_id) != (assessment.id, plan.id):
                raise ReportConflict("report_snapshot_mismatch")
            evidence = {item.id: item for item in metadata.references}
            snapshot_id = selected.evidence_snapshot_id
            findings = selected.findings
            evidence_ids = list(dict.fromkeys(
                evidence_id for finding in findings for evidence_id in finding.evidence_ids
            ))
            limitations.append("A2 approval covers the evidence snapshot. Final expert review is separate.")
            if any(finding.interpretation is not None for finding in findings):
                limitations.append("Interpretations are unverified.")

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
        if (
            expected_assessment_id is not None and latest is not None
            and (latest.plan_id, latest.finding_id, latest.status) == (plan.id, request.finding_id, request.status)
            and latest.content["gap_assessment_id"] == str(assessment.id)
            and latest.content["evidence_snapshot_id"] == data["content"]["evidence_snapshot_id"]
        ):
            raise ReportConflict("report_conflict")
        version = latest.version + 1 if latest else 1
        row = repository.insert_report(db, ResearchReport(run_id=run.id, version=version, **data))
        return ReportResponse.model_validate(row), True


def get_report(
    db: Session, *, caller_id: UUID, run_id: UUID, version: int | None,
) -> ReportResponse | None:
    runs.get_run(db, caller_id=caller_id, run_id=run_id)
    row = repository.find_report(db, run_id=run_id, version=version)
    return ReportResponse.model_validate(row) if row is not None else None
