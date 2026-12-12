from uuid import UUID

from sqlalchemy.orm import Session

from app.module_planning.repository import find_current_plan
from app.module_planning.schemas import PlanResponse
from app.module_runs import service as runs
from app.module_runs.domain import Run, RunStatus

from . import repository
from .domain import ApprovalConflict, content_hash
from .models import ApprovalRequest
from .schemas import ApprovalDecisionResponse, ApprovalResponse, SubmitDecisionRequest


def _current_plan(db: Session, run: Run) -> PlanResponse | None:
    plan = find_current_plan(db, run_id=run.id)
    return PlanResponse.model_validate(plan) if plan is not None else None


def _is_current(request: ApprovalRequest, run: Run, plan: PlanResponse | None) -> bool:
    snapshot = request.snapshot
    return (
        request.status == "pending"
        and run.status == RunStatus.PENDING_A1
        and snapshot.run_state_version == run.state_version
        and plan is not None
        and snapshot.plan_id == plan.id
        and snapshot.plan_version == plan.version
        and snapshot.content_hash == content_hash(plan.model_dump(mode="json"))
        and snapshot.content_hash == content_hash(snapshot.payload)
    )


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


def create_request(db: Session, *, caller_id: UUID, run_id: UUID) -> tuple[ApprovalResponse, bool]:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        plan = _current_plan(db, run)
        if run.status != RunStatus.PENDING_A1 or plan is None:
            raise ApprovalConflict("Run must have a current plan and be pending A1.")
        pending = repository.find_pending(db, run.id)
        if pending is not None:
            if _is_current(pending, run, plan):
                return _response(pending, True), False
            pending.status = "superseded"
            db.flush()

        payload = plan.model_dump(mode="json")
        request = repository.insert_request(
            db, run_id=run.id, plan_id=plan.id, plan_version=plan.version,
            run_state_version=run.state_version, payload=payload, digest=content_hash(payload),
        )
        return _response(request, True), True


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
