from typing import Literal
from uuid import UUID

from sqlalchemy.orm import Session

from app.module_planning.repository import find_current_plan
from app.module_planning.schemas import PlanResponse
from app.module_runs import service as runs
from app.module_runs.domain import Run, RunStatus

from . import repository
from .domain import ApprovalConflict, Decision, GateOutcome, GateView, content_hash
from .models import ApprovalRequest
from .schemas import ApprovalDecisionResponse, ApprovalResponse, SubmitDecisionRequest


def _current_plan(db: Session, run: Run) -> PlanResponse | None:
    plan = find_current_plan(db, run_id=run.id)
    return PlanResponse.model_validate(plan) if plan is not None else None


def _matches_plan(request: ApprovalRequest, plan: PlanResponse | None) -> bool:
    snapshot = request.snapshot
    return (
        plan is not None
        and snapshot.plan_id == plan.id
        and snapshot.plan_version == plan.version
        and snapshot.content_hash == content_hash(plan.model_dump(mode="json"))
        and snapshot.content_hash == content_hash(snapshot.payload)
    )


def _is_current(request: ApprovalRequest, run: Run, plan: PlanResponse | None) -> bool:
    return (
        request.status == "pending"
        and run.status == RunStatus.PENDING_A1
        and request.snapshot.run_state_version == run.state_version
        and _matches_plan(request, plan)
    )


def _gate_view(request: ApprovalRequest, outcome: GateOutcome) -> GateView:
    return GateView(outcome, request.id, request.snapshot_id, request.snapshot.plan_id)


def _resolve_request(
    db: Session, request: ApprovalRequest, run: Run, plan: PlanResponse | None,
) -> GateView:
    from . import evidence

    if request.gate == "A2":
        matches = evidence.matches_current_snapshot(db, request, run)
    elif request.status == "pending":
        matches = _is_current(request, run, plan)
    else:
        # A1's decision advances the run version. Its plan snapshot remains valid.
        matches = _matches_plan(request, plan)

    if matches and request.status == "pending":
        return _gate_view(request, GateOutcome.PENDING)
    if matches and request.status != "superseded":
        decision = repository.find_decision(db, request.id)
        if decision is not None and Decision(decision.decision).status == request.status:
            return _gate_view(request, GateOutcome(request.status))
    return _gate_view(request, GateOutcome.STALE)


def resolve_gate(
    db: Session, run_id: UUID, gate: Literal["A1", "A2"], *, actor_id: UUID,
) -> GateView:
    """??c tr?ng th?i gate t? d? li?u ?? l?u ?? workflow c? th? resume."""
    with db.begin():
        run = runs.get_run(db, caller_id=actor_id, run_id=run_id, for_update=True)
        plan = _current_plan(db, run)
        request = repository.find_pending(db, run.id, gate=gate)
        if request is None:
            request = repository.find_latest_request(db, run.id, gate=gate)
        if request is None:
            return GateView(GateOutcome.NONE, None, None, plan.id if plan is not None else None)
        return _resolve_request(db, request, run, plan)


def _response(request: ApprovalRequest, is_current: bool) -> ApprovalResponse:
    return ApprovalResponse.model_validate(request).model_copy(update={"is_current": is_current})


def get_approved_plan(db: Session, *, run: Run) -> PlanResponse:
    plan = _current_plan(db, run)
    if plan is not None:
        snapshot = repository.find_approved_snapshot(db, run_id=run.id, plan_id=plan.id)
        if (
            snapshot is not None
            and snapshot.plan_version == plan.version
            and snapshot.content_hash == content_hash(snapshot.payload)
            and snapshot.content_hash == content_hash(plan.model_dump(mode="json"))
        ):
            return PlanResponse.model_validate(snapshot.payload)
    raise ApprovalConflict("The current plan must be approved at A1.")


def _ensure_pending_a1(
    db: Session, run: Run, plan: PlanResponse,
) -> tuple[ApprovalRequest, bool]:
    pending = repository.find_pending(db, run.id)
    if pending is not None:
        if _is_current(pending, run, plan):
            return pending, False
        pending.status = "superseded"
        db.flush()

    payload = plan.model_dump(mode="json")
    request = repository.insert_request(
        db, run_id=run.id, plan_id=plan.id, plan_version=plan.version,
        run_state_version=run.state_version, payload=payload, digest=content_hash(payload),
    )
    return request, True


def create_request(db: Session, *, caller_id: UUID, run_id: UUID) -> tuple[ApprovalResponse, bool]:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        plan = _current_plan(db, run)
        if run.status != RunStatus.PENDING_A1 or plan is None:
            raise ApprovalConflict("Run must have a current plan and be pending A1.")
        request, created = _ensure_pending_a1(db, run, plan)
        return _response(request, True), created


def get_or_create_a1(db: Session, run_id: UUID, plan_id: UUID, *, actor_id: UUID) -> GateView:
    """L?y l?i A1 c?a plan hi?n h?nh ho?c t?o request trong giao d?ch kh?a run."""
    with db.begin():
        run = runs.get_run(db, caller_id=actor_id, run_id=run_id, for_update=True)
        plan = _current_plan(db, run)
        if plan is None or plan.id != plan_id:
            raise ApprovalConflict("A1 requires the current plan.")
        if run.status == RunStatus.PENDING_A1:
            request, _ = _ensure_pending_a1(db, run, plan)
            return _gate_view(request, GateOutcome.PENDING)

        request = repository.find_latest_request(db, run.id, gate="A1")
        if request is not None:
            view = _resolve_request(db, request, run, plan)
            if view.outcome != GateOutcome.STALE:
                return view
        raise ApprovalConflict("Run must be pending A1 to create an approval request.")


def get_or_create_a2(db: Session, run_id: UUID, *, actor_id: UUID) -> GateView:
    from . import evidence

    request, _ = evidence.create_request(db, caller_id=actor_id, run_id=run_id)
    return GateView(GateOutcome(request.status), request.id, request.snapshot_id, request.snapshot.plan_id)


def list_requests(
    db: Session, *, caller_id: UUID, run_id: UUID, gate: str = "A1",
) -> list[ApprovalResponse]:
    from . import evidence

    run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
    plan = _current_plan(db, run)
    return [
        _response(request, evidence.is_current(db, request, run) if gate == "A2"
                  else _is_current(request, run, plan))
        for request in repository.list_requests(db, run.id, gate=gate)
    ]


def submit_decision(
    db: Session, *, caller_id: UUID, approval_id: UUID, body: SubmitDecisionRequest,
) -> ApprovalDecisionResponse:
    with db.begin():
        request = repository.find_request(db, approval_id)
        if request is None:
            raise runs.RunNotFound("Approval request not found.")
        run = runs.get_run(db, caller_id=caller_id, run_id=request.run_id, for_update=True)

        # Đọc lại request sau khi khóa run để thấy quyết định vừa commit.
        request = repository.find_request(db, approval_id)
        if request is None:
            raise runs.RunNotFound("Approval request not found.")
        if request.snapshot_id != body.snapshot_id:
            raise ApprovalConflict("Snapshot does not match the approval request.")

        existing = repository.find_decision(db, approval_id)
        if existing is not None:
            if (existing.actor_id, existing.decision, existing.reason) != (
                caller_id, body.decision.value, body.reason,
            ):
                raise ApprovalConflict("Approval request already has a different decision.")
            return ApprovalDecisionResponse.model_validate(existing).model_copy(
                update={"status": request.status}
            )

        from . import evidence

        is_current = (
            evidence.is_current(db, request, run) if request.gate == "A2"
            else _is_current(request, run, _current_plan(db, run))
        )
        if not is_current:
            raise ApprovalConflict("Approval request or snapshot is no longer current.")

        request.status = body.decision.status
        decision = repository.insert_decision(
            db, approval_id=approval_id, actor_id=caller_id,
            decision=body.decision.value, reason=body.reason,
        )
        if request.gate == "A1":
            runs.record_a1_decision(
                db, run=run, decision=body.decision.value, plan_version=request.snapshot.plan_version,
                approval_id=approval_id, snapshot_id=request.snapshot_id, actor_id=caller_id,
            )
        return ApprovalDecisionResponse.model_validate(decision).model_copy(
            update={"status": request.status}
        )
