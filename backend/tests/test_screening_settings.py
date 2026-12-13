import pytest
from pydantic import ValidationError

from app.core.config import Settings


def settings():
    return Settings(_env_file=None, database_url="postgresql://localhost/test")


def test_screening_defaults(monkeypatch):
    for key in ("SCREENING_AGENT", "SCREENING_MAX_CANDIDATES", "SCREENING_MAX_ATTEMPTS", "MAX_ABSTRACT_CHARS"):
        monkeypatch.delenv(key, raising=False)
    result = settings()
    assert (result.screening_agent, result.screening_max_candidates,
            result.screening_max_attempts, result.max_abstract_chars) == ("fixed", 100, 2, 3000)


@pytest.mark.parametrize(("key", "upper"), [
    ("SCREENING_MAX_CANDIDATES", 10000), ("SCREENING_MAX_ATTEMPTS", 5), ("MAX_ABSTRACT_CHARS", 20000),
])
@pytest.mark.parametrize("value", ["0", "-1", "overflow", "not-a-number"])
def test_invalid_screening_numbers(monkeypatch, key, upper, value):
    monkeypatch.setenv(key, str(upper + 1) if value == "overflow" else value)
    with pytest.raises(ValidationError, match=key.lower()):
        settings()


def test_invalid_screening_agent(monkeypatch):
    monkeypatch.setenv("SCREENING_AGENT", "invalid")
    with pytest.raises(ValidationError, match="screening_agent"):
        settings()


@pytest.mark.parametrize(("abstract", "expected"), [
    ("x" * 400, "x" * 200), ("short", "short"), (None, None),
])
def test_context_uses_supplied_abstract_limit(abstract, expected):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from unittest.mock import Mock, patch
    from uuid import uuid4

    from app.module_runs.domain import RunStatus
    from app.module_screening.service import build_agent_context

    plan_id, run_id, actor_id, candidate_id = (uuid4() for _ in range(4))
    db = Mock()
    db.begin.return_value = nullcontext()
    with (
        patch("app.module_screening.service.runs.get_run", return_value=SimpleNamespace(
            status=RunStatus.SEARCHING, state_version=1)),
        patch("app.module_screening.service.search.get_candidate_text", return_value=SimpleNamespace(
            plan_id=plan_id, title="Title", abstract=abstract)),
        patch("app.module_screening.service.get_criteria", return_value=SimpleNamespace(
            plan_id=plan_id, plan_version=1, criteria={"criterion": "Text"})),
        patch("app.module_screening.service.repository.get_latest_decision", return_value=None),
    ):
        context, _ = build_agent_context(
            db, run_id=run_id, caller_id=actor_id, candidate_id=candidate_id, max_abstract_chars=200,
        )
    assert context.abstract == expected
