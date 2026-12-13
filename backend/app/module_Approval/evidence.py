from uuid import UUID

from sqlalchemy.orm import Session

from app.module_Gap_Check.queries import read_latest_assessment
from app.module_Gap_Check.domain import GapCheckConflict, NextAction
from app.module_Reading import service as reading
from app.module_runs import service as runs
from app.module_runs.domain import Run, RunStatus
from app.module_screening import service as screening
from app.module_screening.domain import Decision

from . import repository
from .domain import ApprovalConflict, ApprovedEvidence, ApprovedEvidenceSnapshot, content_hash
from .schemas import ApprovalResponse


def _current_evidence(db: Session, run: Run):
    from app.module_Gap_Check.service import require_current_assessment
    from .service import get_approved_plan

    if run.status != RunStatus.SEARCHING:
        raise ApprovalConflict("A2 requires a run that has started Search.")
    plan = get_approved_plan(db, run=run)
    latest = read_latest_assessment(db, plan_id=plan.id)
    if latest is None or latest.assessment.next_action != NextAction.PROCEED or not latest.assessment.evidence_ids:
        raise ApprovalConflict("The latest Gap Check must proceed with evidence.")
    assessment = latest.assessment
    try:
        require_current_assessment(db, run=run, plan=plan, assessment_id=assessment.id)
    except GapCheckConflict as error:
        raise ApprovalConflict(str(error)) from error
    evidence = {
        item.id: item
        for item in reading.list_evidence(db, caller_id=run.owner_id, run_id=run.id)
        if item.plan_id == plan.id and item.plan_version == plan.version
    }
    if not evidence.keys() >= set(assessment.evidence_ids):
        raise ApprovalConflict("Gap Check evidence must belong to the current approved plan.")

    selected = [evidence[item_id] for item_id in assessment.evidence_ids]
    screening_ids = {}
    for candidate_id in dict.fromkeys(item.candidate_id for item in selected):
        decision = screening.get_latest_decision(
            db, caller_id=run.owner_id, run_id=run.id, candidate_id=candidate_id,
        )
        if decision is None or decision.decision != Decision.INCLUDE:
            raise ApprovalConflict("A2 evidence must come from included candidates.")
        screening_ids[str(candidate_id)] = str(decision.id)

    return plan, {
        "assessment": assessment.model_dump(mode="json"),
        "evidence": [item.model_dump(mode="json") for item in selected],
        "screening_decision_ids": screening_ids,
    }


def _matches(snapshot, run: Run, plan, digest: str) -> bool:
    return (
        snapshot.plan_id == plan.id and snapshot.plan_version == plan.version
        and snapshot.run_state_version == run.state_version
        and snapshot.content_hash == digest == content_hash(snapshot.payload)
    )


def matches_current_snapshot(db: Session, request, run: Run) -> bool:
    try:
        plan, payload = _current_evidence(db, run)
    except ApprovalConflict:
        return False
    return _matches(request.snapshot, run, plan, content_hash(payload))


def is_current(db: Session, request, run: Run) -> bool:
    return request.status == "pending" and matches_current_snapshot(db, request, run)


def create_request(db: Session, *, caller_id: UUID, run_id: UUID) -> tuple[ApprovalResponse, bool]:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        plan, payload = _current_evidence(db, run)
        digest = content_hash(payload)
        latest = repository.find_evidence_request(db, run_id=run.id, digest=digest, run_state_version=run.state_version)
        if latest is not None and _matches(latest.snapshot, run, plan, digest):
            return ApprovalResponse.model_validate(latest).model_copy(
                update={"is_current": latest.status == "pending"}
            ), False

        pending = repository.find_pending(db, run.id, gate="A2")
        if pending is not None:
            pending.status = "superseded"
            db.flush()
        request = repository.insert_request(
            db, run_id=run.id, plan_id=plan.id, plan_version=plan.version,
            run_state_version=run.state_version, payload=payload, digest=digest, gate="A2",
        )
        return ApprovalResponse.model_validate(request).model_copy(update={"is_current": True}), True


def get_approved_snapshot(
    db: Session, *, run: Run, snapshot_id: UUID | None = None,
) -> ApprovedEvidenceSnapshot:
    plan, payload = _current_evidence(db, run)
    digest = content_hash(payload)
    request = repository.find_evidence_request(db, run_id=run.id, digest=digest, run_state_version=run.state_version)
    if (
        request is None or request.status != "approved"
        or (snapshot_id is not None and request.snapshot_id != snapshot_id)
    ):
        raise ApprovalConflict("Synthesis requires the current snapshot approved at A2.")
    decision = repository.find_decision(db, request.id)
    if decision is None or decision.decision != "approve":
        raise ApprovalConflict("The A2 snapshot has no approval decision.")
    snapshot = request.snapshot
    if not _matches(snapshot, run, plan, digest):
        raise ApprovalConflict("The approved A2 snapshot is stale.")

    return ApprovedEvidenceSnapshot(
        id=snapshot.id,
        plan_id=snapshot.plan_id,
        evidence=tuple(
            ApprovedEvidence(id=UUID(item["id"]), excerpt=item["excerpt"])
            for item in snapshot.payload["evidence"]
        ),
    )
