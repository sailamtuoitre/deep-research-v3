from dataclasses import asdict
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.module_Approval.domain import content_hash
from app.module_Approval.a1_queries import get_approved_plan
from app.module_planning.domain import normalize_subquestions
from app.module_planning import service as planning
from app.module_planning.schemas import PlanResponse
from app.module_Reading import service as reading
from app.module_runs import service as runs
from app.module_runs.domain import Run, RunStatus
from app.module_search import service as search
from app.module_search.domain import SearchStatus
from app.module_Reading.domain import ReadingConflict
from app.module_screening.domain import ScreeningConflict

from . import repository
from .domain import CoverageDecision, GapAssessmentRef, GapCheckConflict, GapPolicy, NextAction, assess_coverage
from .models import GapAssessment
from .queries import AssessmentView, read_latest_assessment
from .schemas import AssessmentCreate, AssessmentResponse


def record_assessment(
    db: Session, *, caller_id: UUID, run_id: UUID, request: AssessmentCreate,
) -> AssessmentResponse:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        if run.status != RunStatus.SEARCHING:
            raise GapCheckConflict("Gap Check requires a run that has started Search.")
        plan = get_approved_plan(db, run=run)
        if request.plan_id != plan.id:
            raise GapCheckConflict("Assessment must use the current approved plan.")

        if request.evidence_ids:
            allowed_ids = {
                item.id
                for item in reading.list_evidence(db, caller_id=caller_id, run_id=run_id)
                if item.plan_id == plan.id and item.plan_version == plan.version
            }
            if not allowed_ids.issuperset(request.evidence_ids):
                raise GapCheckConflict("Evidence IDs must belong to the current approved plan.")

        data = request.model_dump(mode="json", exclude={"plan_id"})
        data["evidence_ids"] = list(dict.fromkeys(data["evidence_ids"]))
        row = repository.insert_assessment(
            db, GapAssessment(plan_id=plan.id, actor_id=caller_id, **data),
        )
        return AssessmentResponse.model_validate(row)


def list_assessments(db: Session, *, caller_id: UUID, run_id: UUID) -> list[AssessmentResponse]:
    plans = planning.list_plans(db, caller_id=caller_id, run_id=run_id)
    versions = {plan.id: plan.version for plan in plans}
    rows = repository.list_assessments(db, plan_ids=list(versions))
    rows.sort(key=lambda row: (versions[row.plan_id], row.iteration))
    return [AssessmentResponse.model_validate(row) for row in rows]


def _read_snapshot(
    db: Session, *, run: Run, plan: PlanResponse, search_iteration: int, policy: GapPolicy,
) -> tuple[dict[str, Any], CoverageDecision, str]:
    if search_iteration < 1:
        raise GapCheckConflict("gap_invalid_search_iteration")
    scope = dict(caller_id=run.owner_id, run_id=run.id)
    progress = search.read_search_progress(db, **scope, plan_id=plan.id, iteration=search_iteration)
    if progress.in_flight:
        raise GapCheckConflict("gap_search_busy")
    if progress.status in (SearchStatus.INCOMPLETE, SearchStatus.FAILED):
        raise GapCheckConflict(f"gap_search_{progress.status.value}")
    try:
        inputs = reading.read_gap_inputs(
            db, **scope, expected_plan_id=plan.id, expected_plan_version=plan.version,
            search_iteration=search_iteration, search_progress=progress,
        )
    except (ReadingConflict, ScreeningConflict) as error:
        raise GapCheckConflict("gap_invalid_reading_inputs") from error
    if inputs.reading.undecided_count:
        raise GapCheckConflict("gap_screening_incomplete")
    if inputs.reading.pending:
        raise GapCheckConflict("gap_reading_incomplete")

    questions = normalize_subquestions(plan.subquestions)
    question_ids = tuple(question["id"] for question in questions)
    if any(not question["text"].strip() for question in questions):
        raise GapCheckConflict("gap_invalid_plan_subquestions")
    allowed_ids = set(question_ids)
    for item in inputs.evidence:
        if not set(item.subquestion_ids) <= allowed_ids:
            raise GapCheckConflict(f"gap_invalid_evidence_links: {item.evidence_id}")

    budget = search.count_attempted_rounds(db, **scope, plan_id=plan.id)
    decision = assess_coverage(
        question_ids, tuple(item.subquestion_ids for item in inputs.evidence),
        budget_used=budget, policy=policy,
    )
    results = sorted(inputs.reading.results, key=lambda item: item.id)
    context = {
        "plan_id": str(plan.id),
        "plan_version": plan.version,
        "run_state_version": run.state_version,
        "search_iteration": search_iteration,
        "policy_version": policy.version,
        "policy": asdict(policy),
        "search_status": progress.status.value,
        "search_pairs_succeeded": [list(pair) for pair in sorted(progress.succeeded)],
        "search_pairs_failed": [
            {"source": pair.source, "query": pair.query, "error_code": code}
            for pair, code in progress.exhausted_errors
        ],
        "budget_used": budget,
        "reading_result_ids": [str(item.id) for item in results],
        "screening_decision_ids": {str(item.candidate_id): str(item.screening_decision_id) for item in results},
        "reading_results": [
            {"id": str(item.id), "candidate_id": str(item.candidate_id), "status": item.status,
             "missing_code": item.missing_code, "missing_reason": item.missing_reason,
             "source_hash": item.source_hash}
            for item in results
        ],
        "evidence": [
            {"id": str(item.evidence_id), "reading_result_id": str(item.reading_result_id),
             "source_hash": item.source_hash, "subquestion_ids": list(item.subquestion_ids)}
            for item in inputs.evidence
        ],
        "subquestion_ids": list(question_ids),
        "covered_subquestion_ids": list(decision.covered),
        "missing_subquestion_ids": list(decision.missing),
        "reason_code": decision.reason_code,
        "no_included_candidates": not results,
        "contradiction_review": "not_evaluated",
    }
    reasons = [decision.reason_code, "contradiction_review=not_evaluated"]
    if not results:
        reasons.append("no_included_candidates")
    if progress.exhausted:
        errors = ", ".join(sorted({code or "unknown" for _, code in progress.exhausted_errors}))
        reasons.append(f"Search partial with {len(progress.exhausted)} failed source/query pairs ({errors})")
    return context, decision, ". ".join(reasons)


def assess_reading_results(
    db: Session, *, caller_id: UUID, run_id: UUID, expected_plan_id: UUID,
    expected_plan_version: int, search_iteration: int, policy: GapPolicy = GapPolicy(),
    expected_reading_result_ids: tuple[UUID, ...] | None = None,
) -> GapAssessmentRef:
    with db.begin():
        run = runs.get_run(db, caller_id=caller_id, run_id=run_id, for_update=True)
        if run.status != RunStatus.SEARCHING:
            raise GapCheckConflict("gap_run_not_searching")
        plan = get_approved_plan(db, run=run)
        if (plan.id, plan.version) != (expected_plan_id, expected_plan_version):
            raise GapCheckConflict("gap_plan_changed")
        context, decision, reason = _read_snapshot(
            db, run=run, plan=plan, search_iteration=search_iteration, policy=policy,
        )
        if expected_reading_result_ids is not None and set(context["reading_result_ids"]) != {
            str(item) for item in expected_reading_result_ids
        }:
            raise GapCheckConflict("gap_reading_inputs_changed")

        fingerprint = content_hash(context)
        row = repository.find_by_fingerprint(
            db, plan_id=plan.id, search_iteration=search_iteration, fingerprint=fingerprint,
        )
        if row is not None:
            latest = repository.find_latest_assessment(db, plan_id=plan.id)
            if latest.id != row.id:
                raise GapCheckConflict("gap_assessment_superseded")
        else:
            row = repository.insert_assessment(db, GapAssessment(
                plan_id=plan.id, actor_id=caller_id, search_iteration=search_iteration,
                input_fingerprint=fingerprint, workflow_context=context, coverage=decision.coverage,
                evidence_ids=[item["id"] for item in context["evidence"]],
                missing_evidence=[f"{item} has no linked source-verified excerpt" for item in decision.missing],
                contradictions=[], budget_used=context["budget_used"],
                next_action=decision.next_action.value, reason=reason,
            ))
        ref = GapAssessmentRef(row.id, row.iteration, search_iteration, NextAction(row.next_action),
                               tuple(UUID(item) for item in row.evidence_ids), row.reason)
    return ref


def require_current_assessment(
    db: Session, *, run: Run, plan: PlanResponse, assessment_id: UUID | None = None,
) -> AssessmentView:
    """Validate the latest assessment under the caller's transaction and run lock."""
    latest = read_latest_assessment(db, plan_id=plan.id)
    if latest is None or (assessment_id is not None and latest.assessment.id != assessment_id):
        raise GapCheckConflict("gap_assessment_superseded")
    if run.status != RunStatus.SEARCHING:
        raise GapCheckConflict("gap_run_not_searching")
    if latest.workflow_context is None or latest.search_iteration is None or latest.input_fingerprint is None:
        if assessment_id is not None:
            raise GapCheckConflict("gap_workflow_context_required")
        return latest

    policy = GapPolicy(**latest.workflow_context["policy"])
    context, decision, _ = _read_snapshot(
        db, run=run, plan=plan, search_iteration=latest.search_iteration, policy=policy,
    )
    if (
        content_hash(context) != latest.input_fingerprint
        or latest.assessment.evidence_ids != [UUID(item["id"]) for item in context["evidence"]]
        or latest.assessment.next_action != decision.next_action
    ):
        raise GapCheckConflict("gap_assessment_stale")
    return latest
