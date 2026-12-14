from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.module_Gap_Check.domain import GapCheckConflict, NextAction
from app.module_Gap_Check.service import require_current_assessment
from app.module_Reading import service as reading
from app.module_Reading.schemas import EvidenceResponse
from app.module_planning.schemas import PlanResponse
from app.module_runs import service as runs
from app.module_runs.domain import Run, RunStatus
from app.module_screening import service as screening
from app.module_screening.domain import Decision

from . import repository
from .a1_queries import get_approved_plan
from .domain import (
    ApprovalConflict, ApprovedEvidence, ApprovedEvidenceSnapshot, GateOutcome, GateView, content_hash,
)
from .domain import Decision as ApprovalDecision
from .models import ApprovalRequest, ApprovalSnapshot
from .schemas import ApprovalResponse


def _current_evidence(
    db: Session, run: Run, *, expected_assessment_id: UUID | None = None,
    expected_plan_id: UUID | None = None, expected_plan_version: int | None = None,
) -> tuple[PlanResponse, dict[str, Any]]:
    if run.status != RunStatus.SEARCHING:
        raise ApprovalConflict("A2 requires a run that has started Search.")
    plan = get_approved_plan(db, run=run)
    if expected_plan_id is not None and (plan.id, plan.version) != (expected_plan_id, expected_plan_version):
        raise ApprovalConflict("gap_plan_changed")
    try:
        latest = require_current_assessment(db, run=run, plan=plan, assessment_id=expected_assessment_id)
    except GapCheckConflict as error:
        raise ApprovalConflict(str(error)) from error
    assessment = latest.assessment
    if assessment.next_action != NextAction.PROCEED or not assessment.evidence_ids:
        raise ApprovalConflict("The latest Gap Check must proceed with evidence.")

    evidence = {
        item.id: item
        for item in reading.list_evidence(db, caller_id=run.owner_id, run_id=run.id)
        if item.plan_id == plan.id and item.plan_version == plan.version
    }
    if not evidence.keys() >= set(assessment.evidence_ids):
        raise ApprovalConflict("Gap Check evidence must belong to the current approved plan.")

    selected = [evidence[item_id] for item_id in assessment.evidence_ids]
    screening_ids: dict[str, str] = {}
    for candidate_id in dict.fromkeys(item.candidate_id for item in selected):
        decision = screening.get_latest_decision(
            db, caller_id=run.owner_id, run_id=run.id, candidate_id=candidate_id,
        )
        if decision is None or decision.decision != Decision.INCLUDE:
            raise ApprovalConflict("A2 evidence must come from included candidates.")
        screening_ids[str(candidate_id)] = str(decision.id)

    payload = {
        "assessment": assessment.model_dump(mode="json"),
        "evidence": [item.model_dump(mode="json") for item in selected],
        "screening_decision_ids": screening_ids,
    }
    if latest.workflow_context is not None:
        if screening_ids != {
            candidate: latest.workflow_context["screening_decision_ids"].get(candidate)
            for candidate in screening_ids
        }:
            raise ApprovalConflict("gap_assessment_stale")
        payload["workflow_context"] = {
            **latest.workflow_context,
            "payload_version": 1,
            "gap_input_fingerprint": latest.input_fingerprint,
        }
    return plan, payload


def _matches(snapshot: ApprovalSnapshot, run: Run, plan: PlanResponse, digest: str) -> bool:
    return (
        snapshot.plan_id == plan.id and snapshot.plan_version == plan.version
        and snapshot.run_state_version == run.state_version
        and snapshot.content_hash == digest == content_hash(snapshot.payload)
    )


def _payload_digests(payload: dict[str, Any]) -> tuple[str, ...]:
    digest = content_hash(payload)
    if "workflow_context" not in payload:
        return (digest,)
    # Workflow assessments could already have A2 snapshots before payload version 1.
    legacy_payload = {key: value for key, value in payload.items() if key != "workflow_context"}
    return digest, content_hash(legacy_payload)


def _find_request(
    db: Session, *, run: Run, plan: PlanResponse, payload: dict[str, Any],
) -> ApprovalRequest | None:
    for digest in _payload_digests(payload):
        request = repository.find_evidence_request(
            db, run_id=run.id, digest=digest, run_state_version=run.state_version,
        )
        if request is not None:
            if not _matches(request.snapshot, run, plan, digest):
                raise ApprovalConflict("a2_stale")
            return request
    return None


def matches_current_snapshot(db: Session, request: ApprovalRequest, run: Run) -> bool:
    try:
        plan, payload = _current_evidence(db, run)
    except ApprovalConflict:
        return False
    return any(_matches(request.snapshot, run, plan, digest) for digest in _payload_digests(payload))


def is_current(db: Session, request: ApprovalRequest, run: Run) -> bool:
    return request.status == "pending" and matches_current_snapshot(db, request, run)


def create_request(db: Session, *, caller_id: UUID, run_id: UUID) -> tuple[ApprovalResponse, bool]:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        request, created = _ensure_request(db, run)
        return ApprovalResponse.model_validate(request).model_copy(
            update={"is_current": request.status == "pending"}
        ), created


def ensure_gate(
    db: Session, *, caller_id: UUID, run_id: UUID, expected_assessment_id: UUID | None = None,
    expected_plan_id: UUID | None = None, expected_plan_version: int | None = None,
) -> GateView:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        request, _ = _ensure_request(
            db, run, expected_assessment_id=expected_assessment_id,
            expected_plan_id=expected_plan_id, expected_plan_version=expected_plan_version,
        )
        if request.status == "pending":
            return GateView(GateOutcome.PENDING, request.id, request.snapshot_id, request.snapshot.plan_id)
        decision = repository.find_decision(db, request.id)
        valid = decision is not None and ApprovalDecision(decision.decision).status == request.status
        return GateView(
            GateOutcome(request.status) if valid else GateOutcome.STALE,
            request.id, request.snapshot_id, request.snapshot.plan_id,
            decision.reason if valid else None,
        )


def _ensure_request(
    db: Session, run: Run, *, expected_assessment_id: UUID | None = None,
    expected_plan_id: UUID | None = None, expected_plan_version: int | None = None,
) -> tuple[ApprovalRequest, bool]:
    plan, payload = _current_evidence(
        db, run, expected_assessment_id=expected_assessment_id, expected_plan_id=expected_plan_id,
        expected_plan_version=expected_plan_version,
    )
    latest = _find_request(db, run=run, plan=plan, payload=payload)
    if latest is not None:
        return latest, False

    pending = repository.find_pending(db, run.id, gate="A2")
    if pending is not None:
        pending.status = "superseded"
        db.flush()
    request = repository.insert_request(
        db, run_id=run.id, plan_id=plan.id, plan_version=plan.version,
        run_state_version=run.state_version, payload=payload, digest=content_hash(payload), gate="A2",
    )
    return request, True


def _approved_snapshot_row(
    db: Session, *, run: Run, snapshot_id: UUID | None = None,
) -> ApprovalSnapshot:
    plan, payload = _current_evidence(db, run)
    request = _find_request(db, run=run, plan=plan, payload=payload)
    if (
        request is None or request.status != "approved"
        or (snapshot_id is not None and request.snapshot_id != snapshot_id)
    ):
        raise ApprovalConflict("Synthesis requires the current snapshot approved at A2.")
    decision = repository.find_decision(db, request.id)
    if decision is None or decision.decision != "approve":
        raise ApprovalConflict("The A2 snapshot has no approval decision.")
    return request.snapshot


def get_approved_snapshot(
    db: Session, *, run: Run, snapshot_id: UUID | None = None,
) -> ApprovedEvidenceSnapshot:
    snapshot = _approved_snapshot_row(db, run=run, snapshot_id=snapshot_id)
    return ApprovedEvidenceSnapshot(
        id=snapshot.id,
        plan_id=snapshot.plan_id,
        evidence=tuple(
            ApprovedEvidence(id=UUID(item["id"]), excerpt=item["excerpt"])
            for item in snapshot.payload["evidence"]
        ),
    )


@dataclass(frozen=True)
class ApprovedSnapshotMetadata:
    assessment_id: UUID
    plan_id: UUID
    snapshot_id: UUID
    references: tuple[EvidenceResponse, ...]


def read_approved_snapshot_metadata(
    db: Session, *, run: Run, expected_snapshot_id: UUID,
) -> ApprovedSnapshotMetadata:
    """Read pinned provenance in the caller's transaction."""
    snapshot = _approved_snapshot_row(db, run=run, snapshot_id=expected_snapshot_id)
    return ApprovedSnapshotMetadata(
        assessment_id=UUID(snapshot.payload["assessment"]["id"]),
        plan_id=snapshot.plan_id,
        snapshot_id=snapshot.id,
        references=tuple(EvidenceResponse.model_validate(item) for item in snapshot.payload["evidence"]),
    )
