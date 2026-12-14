import asyncio
import json
from datetime import datetime
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import engine, get_db
from app.main import app
from app.module_runs.models import ResearchRun, RunEvent
from app.module_runs.router import get_caller_id
from app.module_search.domain import SearchHit, SearchProviderError
from app.shared.llm import LLMResult


class DefaultPlanningLLM:
    async def generate(self, request, output_type):
        context = json.loads(request.data)
        question = context["question"]
        proposal = output_type.model_validate({
            "subquestions": [question],
            "criteria": {
                "objective": f"Find evidence for: {question}",
                "scope": "Studies relevant to the research question",
                "inclusion": ["Reports relevant methods and results"],
            },
            "queries": [question],
            "sources": context["supported_sources"],
        })
        return LLMResult(proposal, "test", 0)



class RunsApiTest(TestCase):
    def setUp(self):
        self.caller_id = uuid4()
        self.enterContext(patch.dict(app.dependency_overrides))

        connection = self.enterContext(engine.connect())
        self.connection = connection
        transaction = connection.begin()
        self.addCleanup(transaction.rollback)

        def test_db():
            # Mỗi request có session riêng. Rollback bên ngoài dọn dữ liệu test.
            with Session(connection, join_transaction_mode="create_savepoint") as db:
                yield db

        app.dependency_overrides[get_db] = test_db
        app.dependency_overrides[get_caller_id] = lambda: self.caller_id
        settings = get_settings().model_copy(update={
            "groq_api_key": SecretStr("test"), "groq_api_key1": None,
            "groq_api_key2": None, "groq_api_key3": None, "screening_agent": "fixed",
        })
        self.enterContext(patch("app.main.get_settings", return_value=settings))
        self.enterContext(patch("app.main.create_groq_llm", return_value=DefaultPlanningLLM()))
        self.client = self.enterContext(TestClient(app))

    def _create_pending_approval(self):
        run = self.client.post("/api/v1/runs", json={"question": "Review this plan?"}).json()
        plan_url = f"/api/v1/runs/{run['id']}/plans"
        self.assertEqual(self.client.post(plan_url).status_code, 201)
        url = f"/api/v1/runs/{run['id']}/approvals"
        response = self.client.post(url)
        self.assertEqual(response.status_code, 201, response.text)
        return run, url, response.json()

    def test_search_uses_approved_query_and_keeps_attempts_and_provenance(self):
        from app.module_search.domain import SearchPair, SearchStatus
        from app.module_search.service import get_search_progress

        run, _, approval = self._create_pending_approval()
        url = f"/api/v1/runs/{run['id']}/search"
        source = self.enterContext(patch("app.module_search.router.EuropePmcSource")).return_value
        source.search.side_effect = [
            [SearchHit("111", "Example article", [], doi="https://doi.org/10.1234/EXAMPLE"),
             SearchHit(None, "Example preprint", [], source_record_id="PPR123", source_collection="PPR")],
            [SearchHit("222", "Example article", [], doi="10.1234/example")],
            [SearchHit("222", "Example article", []),
             SearchHit(None, "Example preprint", [], source_record_id="PPR123", source_collection="PPR")],
            [],
            SearchProviderError("timeout"),
        ]
        self.assertEqual(self.client.post(url).status_code, 409)
        source.search.assert_not_called()
        response = self.client.post(
            f"/api/v1/approvals/{approval['id']}/decision",
            json={"snapshot_id": approval["snapshot_id"], "decision": "approve"},
        )
        self.assertEqual(response.status_code, 200, response.text)

        expected_pairs = {
            SearchPair("europe_pmc", "Review this plan?"),
            SearchPair("arxiv", "Review this plan?"),
        }
        with Session(self.connection, join_transaction_mode="create_savepoint") as db:
            progress = get_search_progress(db, caller_id=self.caller_id, run_id=UUID(run["id"]))
            self.assertEqual(progress.status, SearchStatus.INCOMPLETE)
            self.assertEqual(progress.pending, expected_pairs)

        arxiv = self.enterContext(patch("app.module_search.router.ArxivSource")).return_value
        arxiv.search.side_effect = lambda query: [
            SearchHit(None, "arXiv example", [], source_record_id="2401.01234v2", arxiv_id="2401.01234"),
        ]
        attempts = []
        for attempt_no in range(1, 6):
            response = self.client.post(url)
            self.assertEqual(response.status_code, 201, response.text)
            attempt, arxiv_attempt = response.json()
            self.assertEqual(arxiv_attempt["source"], "arxiv")
            self.assertEqual(arxiv_attempt["status"], "succeeded")
            self.assertEqual(attempt["attempt_no"], attempt_no)
            self.assertEqual(attempt["plan_id"], approval["snapshot"]["plan_id"])
            attempts.append(attempt)
        self.assertEqual(source.search.call_args_list[0].args, ("Review this plan?",))
        self.assertEqual(attempts[3]["status"], "succeeded")
        self.assertEqual(attempts[3]["result_count"], 0)
        self.assertEqual(attempts[4]["status"], "failed")
        self.assertEqual(attempts[4]["error_code"], "timeout")
        with Session(self.connection, join_transaction_mode="create_savepoint") as db:
            progress = get_search_progress(db, caller_id=self.caller_id, run_id=UUID(run["id"]))
            self.assertEqual(progress.status, SearchStatus.COMPLETED)
            self.assertEqual(progress.succeeded, expected_pairs)
            self.assertFalse(progress.pending)
        self.assertEqual(
            [row for row in self.client.get(f"{url}/attempts").json() if row["source"] == "europe_pmc"],
            attempts,
        )
        candidates = self.client.get(f"{url}/candidates").json()
        self.assertEqual(len(candidates), 3)
        arxiv_candidate = next(row for row in candidates if row["paper"]["arxiv_ids"])
        self.assertEqual(arxiv_candidate["paper"]["arxiv_ids"], ["2401.01234"])
        self.assertEqual(len(arxiv_candidate["provenance"]), 5)
        arxiv.search.assert_called_with("Review this plan?")
        candidate = next(row for row in candidates if row["paper"]["pmids"])
        preprint = next(row for row in candidates if row["paper"]["europe_pmc_ids"])
        self.assertEqual(preprint["paper"]["europe_pmc_ids"], ["PPR:PPR123"])
        self.assertEqual(len(preprint["provenance"]), 2)
        self.assertIsNone(preprint["provenance"][0]["pmid"])
        self.assertEqual(preprint["provenance"][0]["source_collection"], "PPR")
        self.assertEqual(preprint["provenance"][0]["source_record_id"], "PPR123")
        self.assertEqual(candidate["paper"]["normalized_doi"], "10.1234/example")
        self.assertEqual(candidate["paper"]["pmids"], ["111", "222"])
        self.assertEqual(
            [discovery["attempt_id"] for discovery in candidate["provenance"]],
            [attempt["id"] for attempt in attempts[:3]],
        )
        app.dependency_overrides[get_caller_id] = uuid4
        self.assertEqual(self.client.get(f"{url}/candidates").status_code, 404)

    def test_workflow_gap_check_proceeds_with_full_coverage(self):
        self._assert_workflow_gap_check(cover_all=True)

    def test_workflow_gap_check_creates_draft_with_partial_coverage(self):
        self._assert_workflow_gap_check(cover_all=False)

    def _assert_workflow_gap_check(self, *, cover_all):
        from unittest.mock import Mock

        from app.module_Gap_Check.domain import GapCheckConflict
        from app.module_Gap_Check.models import GapAssessment
        from app.module_Gap_Check.service import assess_reading_results
        from app.module_Reading import service as reading_service
        from app.module_Reading.agent import ReadingAgent
        from app.module_Reading.domain import FullText, FullTextError
        from app.module_Reading.models import EvidenceRecord, ReadingResult
        from app.module_planning.agent import PlanningAgent
        from app.module_screening.agent import ScreeningAgent
        from app.module_screening.models import ScreeningDecision
        from app.workflow.graph import run_workflow
        from app.workflow.steps import ServiceSteps

        run = self.client.post("/api/v1/runs", json={"question": "Workflow handoff"}).json()
        run_id = UUID(run["id"])
        arxiv, pmc = Mock(), Mock()
        arxiv.search.return_value = []
        pmc.search.return_value = [
            SearchHit(None, "Workflow rule result", (), doi=f"10.1234/{uuid4()}"),
            SearchHit(None, "Workflow agent result", (), doi=f"10.1234/{uuid4()}", abstract="Eligible abstract."),
            SearchHit(None, "Workflow missing source", (), doi=f"10.1234/{uuid4()}", abstract="Eligible abstract."),
        ]
        calls = []
        reading_calls = []
        provider = Mock()
        full_text = FullText(
            "https://example.test/fullTextXML", None,
            b"<article><body><sec><title>Results</title><p>Eight samples were analyzed.</p></sec></body></article>",
        )

        def fetch(paper):
            if paper.title == "Workflow missing source":
                raise FullTextError("full_text_unavailable", 404)
            return full_text

        provider.fetch.side_effect = fetch

        class TwoQuestionPlanningLLM(DefaultPlanningLLM):
            async def generate(self, request, output_type):
                result = await super().generate(request, output_type)
                result.output.subquestions.append("What was the sample size?")
                return result

        class FakeReadingLLM:
            async def generate(self, request, output_type):
                context = json.loads(request.data)
                reading_calls.append(context)
                questions = [item["id"] for item in context["subquestions"]]
                links = questions if cover_all else questions[:1]
                return LLMResult(output_type.model_validate({
                    "evidences": [{
                        "span_ids": ["p1:s1"], "subquestion_ids": [*links, links[0]],
                    }],
                }), "reading-fixture", 0)

        class FakeScreeningLLM:
            async def generate(self, request, output_type):
                payload = json.loads(request.data)
                calls.append(payload)
                return LLMResult(output_type.model_validate({
                    "decision": "include", "criterion_ids": [payload["criteria"][0]["id"]],
                    "reason": "Fixture matches the approved criterion.",
                }), "b6-fixture", 3)

        settings = get_settings().model_copy(update={"screening_agent": "llm"})

        def steps():
            return ServiceSteps(
                lambda: Session(self.connection, join_transaction_mode="create_savepoint"),
                agent=PlanningAgent(TwoQuestionPlanningLLM()),
                search_sources={"europe_pmc": pmc, "arxiv": arxiv},
                settings=settings, screening_agent=ScreeningAgent(FakeScreeningLLM()),
                reading_provider=provider, reading_agent=ReadingAgent(FakeReadingLLM()),
            )

        def invoke():
            # Rebuild the graph and adapter so resume depends on PostgreSQL.
            return asyncio.run(run_workflow(run_id, actor_id=self.caller_id, steps=steps()))

        waiting = invoke()
        self.assertEqual(waiting["approval_outcome"], "pending")
        self.assertNotIn("search_status", waiting)
        provider.fetch.assert_not_called()
        pmc.search.assert_not_called()
        arxiv.search.assert_not_called()
        response = self.client.post(
            f"/api/v1/approvals/{waiting['approval_id']}/decision",
            json={"snapshot_id": str(waiting["snapshot_id"]), "decision": "approve"},
        )
        self.assertEqual(response.status_code, 200, response.text)

        resumed = invoke()
        self.assertEqual(resumed["search_status"], "completed")
        self.assertEqual(resumed["screening_status"], "completed")
        self.assertEqual(resumed["plan_id"], waiting["plan_id"])
        candidates_url = f"/api/v1/runs/{run_id}/search/candidates"
        attempts_url = f"/api/v1/runs/{run_id}/search/attempts"
        candidates = self.client.get(candidates_url).json()
        attempts = self.client.get(attempts_url).json()
        self.assertEqual(len(candidates), 3)
        self.assertEqual(len(attempts), 2)
        self.assertTrue(all(row["plan_id"] == str(waiting["plan_id"]) for row in candidates + attempts))
        attempt_ids = {attempt["id"] for attempt in attempts}

        def history():
            result = {}
            for candidate in candidates:
                self.assertTrue(candidate["provenance"])
                self.assertTrue(all(item["attempt_id"] in attempt_ids for item in candidate["provenance"]))
                url = f"/api/v1/runs/{run_id}/screening/candidates/{candidate['id']}/decisions"
                decision, = self.client.get(url).json()
                with Session(self.connection, join_transaction_mode="create_savepoint") as db:
                    row = db.get_one(ScreeningDecision, UUID(decision["id"]))
                    result[candidate["paper"]["title"]] = (
                        decision["id"], row.decision, row.reason, row.source, row.prompt_version, row.model,
                    )
            return result

        decisions = history()
        self.assertEqual(decisions["Workflow rule result"][1:], ("uncertain", "abstract_missing", "rule", None, None))
        self.assertEqual(decisions["Workflow agent result"][1:], (
            "include", "Fixture matches the approved criterion.", "agent", "screening.v2", "b6-fixture",
        ))
        self.assertCountEqual([payload["title"] for payload in calls], ["Workflow agent result", "Workflow missing source"])
        self.assertEqual(asyncio.run(steps().load_state(run_id, actor_id=self.caller_id))["entry"], "reading")

        self.assertEqual(resumed["reading_status"], "completed")
        by_title = {candidate["paper"]["title"]: candidate for candidate in candidates}
        candidate = by_title["Workflow agent result"]
        missing = by_title["Workflow missing source"]
        evidence_url = f"/api/v1/runs/{run_id}/evidence"
        evidence, = self.client.get(evidence_url).json()
        self.assertEqual(resumed["evidence_ids"], [UUID(evidence["id"])])
        self.assertEqual(evidence["candidate_id"], candidate["id"])
        self.assertEqual(evidence["plan_id"], str(waiting["plan_id"]))
        self.assertIs(type(evidence["plan_version"]), int)
        self.assertEqual(evidence["source_hash"], full_text.source_hash)
        self.assertEqual(evidence["locator"], {"kind": "jats_paragraph", "paragraph": 1, "section": ["Results"]})
        self.assertEqual(evidence["excerpt"], "Eight samples were analyzed.")
        self.assertEqual(evidence["verification_status"], "source_verified")
        self.assertEqual(resumed["reading_missing_candidate_ids"], [UUID(missing["id"])])
        with Session(self.connection, join_transaction_mode="create_savepoint") as db:
            rows = [db.get_one(ReadingResult, identifier) for identifier in resumed["reading_result_ids"]]
            results = {row.candidate_id: row for row in rows}
            completed = results[UUID(candidate["id"])]
            unavailable = results[UUID(missing["id"])]
            self.assertEqual(completed.screening_decision_id, UUID(decisions["Workflow agent result"][0]))
            self.assertEqual(unavailable.screening_decision_id, UUID(decisions["Workflow missing source"][0]))
            self.assertTrue(all(row.run_id == run_id and row.plan_id == waiting["plan_id"] for row in rows))
            self.assertEqual(completed.status, "completed")
            self.assertEqual(unavailable.missing_code, "full_text_unavailable")
            stored = db.get_one(EvidenceRecord, UUID(evidence["id"]))
            completed_id = completed.id
            self.assertEqual(stored.reading_result_id, completed_id)
            self.assertEqual(stored.subquestion_ids, [
                item["id"] for item in reading_calls[0]["subquestions"][:2 if cover_all else 1]
            ])
            gap = db.get_one(GapAssessment, resumed["gap_assessment_id"])
            self.assertEqual(gap.search_iteration, 1)
            self.assertEqual(gap.workflow_context["missing_subquestion_ids"], [] if cover_all else ["sq2"])
            self.assertEqual(gap.workflow_context["screening_decision_ids"][candidate["id"]],
                             decisions["Workflow agent result"][0])

        gap_url = f"/api/v1/runs/{run_id}/gap-check/assessments"
        assessment, = self.client.get(gap_url).json()
        self.assertEqual(assessment["id"], str(resumed["gap_assessment_id"]))
        self.assertEqual(assessment["coverage"], 1.0 if cover_all else 0.5)
        self.assertEqual(assessment["budget_used"], 1)
        self.assertEqual(assessment["next_action"], "proceed" if cover_all else "create_draft")
        self.assertEqual(assessment["evidence_ids"], [evidence["id"]])
        self.assertEqual(assessment["contradictions"], [])
        self.assertIn("contradiction_review=not_evaluated", assessment["reason"])

        repeated = invoke()
        self.assertEqual(repeated["gap_assessment_id"], resumed["gap_assessment_id"])
        self.assertEqual(self.client.get(gap_url).json(), [assessment])
        self.assertEqual(repeated["reading_result_ids"], resumed["reading_result_ids"])
        self.assertEqual(repeated["evidence_ids"], resumed["evidence_ids"])
        self.assertEqual(provider.fetch.call_count, 2)
        self.assertEqual(len(reading_calls), 1)
        self.assertEqual(self.client.get(attempts_url).json(), attempts)
        self.assertEqual(self.client.get(candidates_url).json(), candidates)
        self.assertEqual(history(), decisions)
        self.assertEqual(len(calls), 2)
        pmc.search.assert_called_once_with("Workflow handoff")
        arxiv.search.assert_called_once_with("Workflow handoff")

        url = f"/api/v1/runs/{run_id}/screening/candidates/{candidate['id']}/decisions"
        revision = {"criterion_ids": [calls[0]["criteria"][0]["id"]], "reason": "Reviewer reassessed scope."}
        a2_url = f"/api/v1/runs/{run_id}/approvals/a2"
        report_url = f"/api/v1/runs/{run_id}/report"
        findings_url = f"/api/v1/runs/{run_id}/synthesis/findings"
        approvals_url = f"/api/v1/runs/{run_id}/approvals?gate=A2"
        if cover_all:
            self.assertEqual(resumed["workflow_outcome"], "waiting_a2")
            self.assertEqual(resumed["a2_approval_id"], repeated["a2_approval_id"])
            self.assertEqual(resumed["evidence_snapshot_id"], repeated["evidence_snapshot_id"])
            self.assertNotIn("report_id", resumed)
            a2, = self.client.get(approvals_url).json()
            self.assertEqual(a2["id"], str(resumed["a2_approval_id"]))
            self.assertEqual(a2["snapshot_id"], str(resumed["evidence_snapshot_id"]))
            payload = a2["snapshot"]["payload"]
            self.assertEqual(payload["assessment"]["id"], assessment["id"])
            self.assertEqual(payload["workflow_context"]["gap_input_fingerprint"], gap.input_fingerprint)
            self.assertEqual(payload["screening_decision_ids"], {
                candidate["id"]: decisions["Workflow agent result"][0],
            })
            self.assertEqual(payload["evidence"], [evidence])
            self.assertEqual(self.client.post(a2_url).status_code, 200)
            request = {"evidence_snapshot_id": a2["snapshot_id"]}
            self.assertEqual(self.client.post(findings_url, json=request).status_code, 409)
            response = self.client.post(
                f"/api/v1/approvals/{a2['id']}/decision",
                json={"snapshot_id": a2["snapshot_id"], "decision": "approve"},
            )
            self.assertEqual(response.status_code, 200, response.text)
            # A Report failure after Synthesis must preserve its committed ID for retry.
            from app.module_report.domain import ReportConflict
            with patch("app.workflow.steps.report_service.create_report", side_effect=ReportConflict("report_conflict")):
                blocked = invoke()
            self.assertEqual(blocked["stop_reason"], "report_conflict")
            self.assertNotIn("report_id", blocked)
            completed = invoke()
            self.assertEqual(completed["finding_id"], blocked["finding_id"])
            finding, = self.client.get(findings_url).json()
            self.assertEqual(finding["id"], str(completed["finding_id"]))
            self.assertEqual(finding["evidence_snapshot_id"], a2["snapshot_id"])
            self.assertEqual(finding["findings"][0]["extracted_result"], evidence["excerpt"])
        else:
            self.assertEqual(self.client.get(approvals_url).json(), [])
            self.assertEqual(self.client.get(findings_url).json(), [])
            completed = repeated
            self.assertEqual(resumed["report_id"], completed["report_id"])

        self.assertEqual(completed["workflow_outcome"], "completed")
        self.assertEqual(completed["report_status"], "reviewed" if cover_all else "draft")
        historical_url = f"{report_url}?version={completed['report_version']}"
        report_response = self.client.get(historical_url)
        self.assertEqual(report_response.status_code, 200, report_response.text)
        report = report_response.json()
        self.assertEqual(report["id"], str(completed["report_id"]))
        self.assertIs(type(report["version"]), int)
        self.assertEqual(report["content"]["gap_assessment_id"], assessment["id"])
        self.assertEqual(report["content"]["evidence_snapshot_id"], a2["snapshot_id"] if cover_all else None)
        self.assertEqual(report["references"], [{
            "evidence_id": evidence["id"],
            **{key: evidence[key] for key in ("paper_id", "source_url", "source_version", "source_hash", "locator")},
        }])
        self.assertTrue(any("full_text_unavailable" in item for item in report["limitations"]))
        replayed = invoke()
        self.assertEqual(replayed["report_id"], completed["report_id"])
        self.assertEqual(replayed["report_version"], completed["report_version"])
        self.assertEqual(provider.fetch.call_count, 2)
        self.assertEqual(len(reading_calls), 1)

        manual_request = {"status": report["status"], "limitations": ["Reviewer added a source limitation."]}
        if cover_all:
            manual_request["finding_id"] = report["finding_id"]
        edited = self.client.post(report_url, json=manual_request)
        self.assertEqual(edited.status_code, 201, edited.text)
        self.assertEqual(invoke()["stop_reason"], "report_conflict")
        self.assertEqual(self.client.get(report_url).json(), edited.json())

        # An include-to-include revision invalidates the exact decision in the assessment.
        replacement = self.client.post(url, json={**revision, "decision": "include"})
        self.assertEqual(replacement.status_code, 201, replacement.text)
        if cover_all:
            stale = self.client.post(a2_url)
        else:
            stale = self.client.post(report_url, json={"status": "draft"})
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(stale.json()["detail"], "gap_reading_incomplete")

        excluded = self.client.post(url, json={**revision, "decision": "exclude"})
        self.assertEqual(excluded.status_code, 201, excluded.text)
        kwargs = dict(
            caller_id=self.caller_id, run_id=run_id, expected_plan_id=waiting["plan_id"],
            expected_plan_version=waiting["plan_version"], search_iteration=1,
        )
        with Session(self.connection, join_transaction_mode="create_savepoint") as db:
            with self.assertRaisesRegex(GapCheckConflict, "^gap_reading_inputs_changed$"):
                assess_reading_results(db, **kwargs, expected_reading_result_ids=tuple(resumed["reading_result_ids"]))
        after_exclude = invoke()
        self.assertEqual(after_exclude["gap_next_action"], "create_draft")
        self.assertEqual(after_exclude["gap_assessment_iteration"], 2)
        self.assertEqual(after_exclude["iteration"], 1)
        self.assertEqual(after_exclude["reading_status"], "completed")
        self.assertEqual(after_exclude["evidence_ids"], [])
        self.assertEqual(after_exclude["workflow_outcome"], "completed")
        empty_draft = self.client.get(report_url).json()
        self.assertEqual(empty_draft["references"], [])
        self.assertEqual(empty_draft["status"], "draft")
        self.assertEqual(self.client.get(historical_url).json(), report)
        if cover_all:
            self.assertEqual(self.client.get(findings_url).json()[0]["status"], "stale")
        self.assertEqual(len(after_exclude["reading_result_ids"]), 1)
        self.assertEqual(provider.fetch.call_count, 2)
        self.assertEqual(self.client.get(evidence_url).json(), [evidence])
        with Session(self.connection, join_transaction_mode="create_savepoint") as db:
            historical = reading_service.get_reading_result(
                db, caller_id=self.caller_id, run_id=run_id, result_id=completed_id,
            )
            self.assertEqual(historical.evidence_ids, (UUID(evidence["id"]),))

        included = self.client.post(url, json={**revision, "decision": "include"})
        self.assertEqual(included.status_code, 201, included.text)
        provider.fetch.side_effect = FullTextError("full_text_timeout", 504)
        failed = invoke()
        self.assertEqual(failed["stop_reason"], "reading_failed")
        self.assertNotIn("gap_assessment_id", failed)
        self.assertEqual(failed["reading_error_code"], "full_text_timeout")
        self.assertEqual(failed["reading_error_candidate_id"], UUID(candidate["id"]))
        self.assertEqual(self.client.get(evidence_url).json(), [evidence])

        provider.fetch.side_effect = fetch
        retried = invoke()
        self.assertEqual(retried["reading_status"], "completed")
        self.assertEqual(len(retried["reading_result_ids"]), 2)
        self.assertNotEqual(retried["evidence_ids"], resumed["evidence_ids"])
        self.assertEqual(provider.fetch.call_count, 4)
        self.assertEqual(len(reading_calls), 2)

        self.assertEqual(retried["gap_assessment_iteration"], 3)
        manual = self.client.post(gap_url, json={
            "plan_id": assessment["plan_id"], "coverage": 0, "budget_used": 0,
            "next_action": "create_draft", "reason": "Manual reassessment.",
        })
        self.assertEqual(manual.status_code, 201, manual.text)
        self.assertEqual(invoke()["stop_reason"], "gap_assessment_superseded")
        self.assertEqual([row["iteration"] for row in self.client.get(gap_url).json()], [1, 2, 3, 4])


    def test_reading_and_gap_check_migrations_and_concurrent_commits(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from unittest.mock import Mock

        from alembic import command
        from alembic.config import Config
        from sqlalchemy import create_engine, text
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.schema import CreateSchema, DropSchema

        from app.module_Gap_Check.models import GapAssessment
        from app.module_Gap_Check.service import assess_reading_results
        from app.module_Reading.agent import ReadingAgent, ReadingProposal
        from app.module_Reading.domain import FullText
        from app.module_Reading.models import EvidenceRecord, ReadingResult
        from app.module_Reading.service import read_candidate_for_workflow

        schema = f"reading_test_{uuid4().hex}"
        with engine.begin() as db:
            db.execute(CreateSchema(schema))
        isolated = create_engine(engine.url, connect_args={"options": f"-c search_path={schema}"})

        def cleanup():
            isolated.dispose()
            with engine.begin() as db:
                db.execute(DropSchema(schema, cascade=True))

        self.addCleanup(cleanup)

        def database():
            with Session(isolated) as db:
                yield db

        app.dependency_overrides[get_db] = database
        cfg = Config("alembic.ini")
        cfg.set_main_option("path_separator", "os")
        with patch("app.db.session.engine", isolated):
            command.upgrade(cfg, "c19b7904ce72")
        run, _, approval = self._create_pending_approval()
        run_id = UUID(run["id"])
        base = f"/api/v1/runs/{run_id}"
        approved = self.client.post(
            f"/api/v1/approvals/{approval['id']}/decision",
            json={"snapshot_id": approval["snapshot_id"], "decision": "approve"},
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        pmc = self.enterContext(patch("app.module_search.router.EuropePmcSource")).return_value
        pmc.search.return_value = [SearchHit("123", "Concurrent Reading", [])]
        arxiv = self.enterContext(patch("app.module_search.router.ArxivSource")).return_value
        arxiv.search.return_value = []
        self.assertEqual(self.client.post(f"{base}/search").status_code, 201)
        candidate, = self.client.get(f"{base}/search/candidates").json()
        candidate_id = UUID(candidate["id"])
        screened = self.client.post(
            f"{base}/screening/candidates/{candidate_id}/decisions",
            json={"decision": "include", "criterion_ids": ["c1"], "reason": "Matches scope"},
        )
        self.assertEqual(screened.status_code, 201, screened.text)
        provider = Mock()
        provider.fetch.return_value = FullText(
            "https://example.test/fullTextXML", None, b"<article><body><p>Eight samples.</p></body></article>",
        )
        legacy_id = uuid4()
        with isolated.begin() as db:
            db.execute(text("""
                INSERT INTO evidence_records (
                    id, run_id, candidate_id, plan_id, plan_version, paper_id, source_url,
                    source_hash, locator, excerpt, verification_status
                ) VALUES (
                    :id, :run_id, :candidate_id, :plan_id, 1, :paper_id, :source_url,
                    :source_hash, CAST(:locator AS jsonb), :excerpt, 'source_verified'
                )
            """), {
                "id": legacy_id, "run_id": run_id, "candidate_id": candidate_id,
                "plan_id": UUID(candidate["plan_id"]), "paper_id": UUID(candidate["paper"]["id"]),
                "source_url": provider.fetch.return_value.source_url,
                "source_hash": provider.fetch.return_value.source_hash,
                "locator": json.dumps({"kind": "jats_paragraph", "paragraph": 1, "section": []}),
                "excerpt": "Eight samples.",
            })
        with patch("app.db.session.engine", isolated):
            command.upgrade(cfg, "d6757c409e12")
        legacy_assessment_id = uuid4()
        with isolated.begin() as db:
            db.execute(text("""
                INSERT INTO gap_assessments
                    (id, plan_id, iteration, coverage, missing_evidence, contradictions, evidence_ids,
                     budget_used, next_action, reason, actor_id)
                VALUES (:id, :plan_id, 1, 0, '[]', '[]', '[]', 0, 'create_draft', 'Legacy draft', :actor_id)
            """), {"id": legacy_assessment_id, "plan_id": UUID(candidate["plan_id"]), "actor_id": self.caller_id})
        with patch("app.db.session.engine", isolated):
            command.upgrade(cfg, "head")
        prior, = self.client.get(f"{base}/gap-check/assessments").json()
        self.assertEqual(prior["id"], str(legacy_assessment_id))
        legacy, = self.client.get(f"{base}/evidence").json()
        self.assertEqual(legacy["id"], str(legacy_id))
        with Session(isolated) as db:
            row = db.get_one(EvidenceRecord, legacy_id)
            self.assertIsNone(row.reading_result_id)
            self.assertIsNone(row.subquestion_ids)

        connections = []
        barrier = asyncio.Barrier(2)

        class ConcurrentAgent(ReadingAgent):
            async def propose(self, context):
                # Hold both readers after their initial transactions have closed and before either saves.
                await barrier.wait()
                return LLMResult(ReadingProposal.model_validate({"evidences": [{
                    "passage_id": "p1", "excerpt": "Eight samples.",
                    "subquestion_ids": [context.subquestions[0].id],
                }]}), "fixture", 0)

        async def race(first, second):
            return await asyncio.wait_for(asyncio.gather(*(
                read_candidate_for_workflow(
                    lambda connection=connection: Session(connection),
                    caller_id=self.caller_id, run_id=run_id, candidate_id=candidate_id,
                    expected_plan_id=UUID(candidate["plan_id"]), expected_plan_version=1,
                    expected_screening_decision_id=UUID(screened.json()["id"]),
                    provider=provider, agent=ConcurrentAgent(None),
                )
                for connection in (first, second)
            )), timeout=15)

        with isolated.connect() as first, isolated.connect() as second:
            for connection in (first, second):
                connections.append(connection.scalar(text("SELECT pg_backend_pid()")))
                connection.rollback()
            results = asyncio.run(race(first, second))

        self.assertNotEqual(*connections)
        self.assertEqual(results[0], results[1])
        with Session(isolated) as db:
            completed, = db.scalars(select(ReadingResult))
            evidence, = db.scalars(select(EvidenceRecord).where(EvidenceRecord.reading_result_id == completed.id))
            self.assertEqual(results[0].evidence_ids, (evidence.id,))
            result_values = {
                "run_id": completed.run_id, "candidate_id": completed.candidate_id,
                "plan_id": completed.plan_id, "plan_version": completed.plan_version,
                "screening_decision_id": completed.screening_decision_id, "status": "completed",
                "source_hash": completed.source_hash,
            }

        invalid_cases = (
            ({}, "uq_reading_result_decision"),
            ({"status": "missing", "missing_reason": "Missing code"}, "ck_reading_result_outcome"),
            ({"source_hash": None}, "ck_reading_result_outcome"),
            ({"plan_version": 0}, "ck_reading_result_plan_version"),
            ({"screening_decision_id": uuid4()}, "reading_results_screening_decision_id_fkey"),
        )
        for changes, constraint in invalid_cases:
            with self.subTest(constraint=constraint), Session(isolated) as db:
                with self.assertRaises(IntegrityError) as error, db.begin():
                    db.add(ReadingResult(**{**result_values, **changes}))
                self.assertEqual(error.exception.orig.diag.constraint_name, constraint)

        ready = Barrier(2)

        def assess():
            with isolated.connect() as connection, Session(connection) as db:
                pid = connection.scalar(text("SELECT pg_backend_pid()"))
                connection.rollback()
                ready.wait(timeout=10)
                result = assess_reading_results(
                    db, caller_id=self.caller_id, run_id=run_id,
                    expected_plan_id=UUID(candidate["plan_id"]), expected_plan_version=1,
                    search_iteration=1, expected_reading_result_ids=(results[0].id,),
                )
                return pid, result

        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = [pool.submit(assess) for _ in range(2)]
            (first_pid, first_gap), (second_pid, second_gap) = [task.result(timeout=15) for task in pending]
        self.assertNotEqual(first_pid, second_pid)
        self.assertEqual(first_gap, second_gap)
        self.assertEqual(first_gap.assessment_iteration, 2)
        self.assertEqual(first_gap.evidence_ids, results[0].evidence_ids)

        with Session(isolated) as db:
            legacy_assessment, workflow = db.scalars(select(GapAssessment).order_by(GapAssessment.iteration))
            self.assertIsNone(legacy_assessment.input_fingerprint)
            self.assertIsNone(legacy_assessment.workflow_context)
            self.assertEqual(workflow.id, first_gap.assessment_id)
            values = {column.name: getattr(workflow, column.name) for column in GapAssessment.__table__.columns
                      if column.name not in {"id", "created_at"}}
        for changes, constraint in (
            ({"search_iteration": 0}, "ck_gap_workflow_context"),
            ({"workflow_context": None}, "ck_gap_workflow_context"),
            ({"input_fingerprint": "invalid"}, "ck_gap_workflow_context"),
            ({}, "uq_gap_workflow_fingerprint"),
        ):
            with self.subTest(constraint=constraint), Session(isolated) as db:
                with self.assertRaises(IntegrityError) as error, db.begin():
                    db.add(GapAssessment(**{**values, "iteration": 3, **changes}))
                self.assertEqual(error.exception.orig.diag.constraint_name, constraint)
        with Session(isolated) as db:
            self.assertEqual(len(list(db.scalars(select(GapAssessment)))), 2)

        from app.module_Approval import evidence as approval_evidence
        from app.module_Approval.repository import find_pending
        from app.module_Approval.service import get_or_create_a2
        from app.module_report.schemas import ReportCreate
        from app.module_report.service import create_report
        from app.module_synthesis.schemas import FindingsCreate
        from app.module_synthesis.service import create_findings

        def race_writes(operation):
            synchronized = Barrier(2)

            def write():
                with isolated.connect() as connection, Session(connection) as db:
                    pid = connection.scalar(text("SELECT pg_backend_pid()"))
                    connection.rollback()
                    synchronized.wait(timeout=10)
                    return pid, operation(db)

            with ThreadPoolExecutor(max_workers=2) as pool:
                tasks = [pool.submit(write) for _ in range(2)]
                first, second = (task.result(timeout=15) for task in tasks)
            self.assertNotEqual(first[0], second[0])
            return first[1], second[1]

        from app.module_Approval.domain import ApprovalConflict, content_hash
        from app.module_Approval.models import ApprovalSnapshot
        from app.module_runs.service import RunNotFound

        plan_id = UUID(candidate["plan_id"])
        expected = {
            "expected_assessment_id": first_gap.assessment_id,
            "expected_plan_id": plan_id,
            "expected_plan_version": 1,
        }
        for changed, code in (
            ({"expected_assessment_id": uuid4()}, "gap_assessment_superseded"),
            ({"expected_plan_id": uuid4()}, "gap_plan_changed"),
            ({"expected_plan_version": 2}, "gap_plan_changed"),
        ):
            with self.subTest(changed=changed), Session(isolated) as db:
                with self.assertRaisesRegex(ApprovalConflict, code):
                    get_or_create_a2(db, run_id, actor_id=self.caller_id, **{**expected, **changed})
        with Session(isolated) as db, self.assertRaises(RunNotFound):
            get_or_create_a2(db, run_id, actor_id=uuid4(), **expected)

        a2, duplicate = race_writes(lambda db: get_or_create_a2(
            db, run_id, actor_id=self.caller_id, expected_assessment_id=first_gap.assessment_id,
            expected_plan_id=plan_id, expected_plan_version=1,
        ))
        self.assertEqual(a2, duplicate)
        self.assertEqual(a2.outcome, "pending")
        approvals, = self.client.get(f"{base}/approvals?gate=A2").json()
        self.assertEqual(approvals["id"], str(a2.approval_id))

        # Recreate the pre-versioned payload for a workflow assessment from this checkout.
        with Session(isolated) as db, db.begin():
            snapshot = db.get_one(ApprovalSnapshot, a2.snapshot_id)
            snapshot.payload = {key: value for key, value in snapshot.payload.items() if key != "workflow_context"}
            snapshot.content_hash = content_hash(snapshot.payload)
        with Session(isolated) as db:
            self.assertEqual(get_or_create_a2(db, run_id, actor_id=self.caller_id, **expected), a2)

        decision_url = f"/api/v1/approvals/{a2.approval_id}/decision"
        decision_body = {"snapshot_id": str(a2.snapshot_id), "decision": "approve"}
        decision = self.client.post(decision_url, json=decision_body)
        self.assertEqual(decision.status_code, 200, decision.text)
        self.assertEqual(self.client.post(decision_url, json=decision_body).json(), decision.json())
        self.assertEqual(self.client.post(decision_url, json={
            **decision_body, "decision": "reject", "reason": "Changed decision.",
        }).status_code, 409)

        scope = {"caller_id": self.caller_id, "run_id": run_id}
        with Session(isolated) as db:
            finding, created = create_findings(db, **scope, request=FindingsCreate(evidence_snapshot_id=a2.snapshot_id))
            self.assertTrue(created)

        first, second = race_writes(lambda db: create_report(
            db, **scope, request=ReportCreate(status="reviewed", finding_id=finding.id),
            expected_assessment_id=first_gap.assessment_id, expected_snapshot_id=a2.snapshot_id,
        ))
        self.assertEqual(first[0], second[0])
        self.assertCountEqual([first[1], second[1]], [True, False])
        self.assertEqual(first[0].version, 1)

        with Session(isolated) as db, db.begin():
            stored = db.get_one(EvidenceRecord, first_gap.evidence_ids[0])
            stored.subquestion_ids = ["outside-plan"]
        with Session(isolated) as db:
            from app.module_Gap_Check.domain import GapCheckConflict

            with self.assertRaisesRegex(GapCheckConflict, f"gap_invalid_evidence_links: {first_gap.evidence_ids[0]}"):
                assess_reading_results(
                    db, caller_id=self.caller_id, run_id=run_id, expected_plan_id=UUID(candidate["plan_id"]),
                    expected_plan_version=1, search_iteration=1,
                )


        # A failed replacement rolls back the supersede written earlier in its transaction.
        gap_url = f"{base}/gap-check/assessments"
        manual = {
            "plan_id": str(plan_id), "coverage": 1, "evidence_ids": [str(legacy_id)],
            "budget_used": 1, "next_action": "proceed",
        }
        self.assertEqual(self.client.post(gap_url, json={**manual, "reason": "First manual scope."}).status_code, 201)
        a2_url = f"{base}/approvals/a2"
        pending = self.client.post(a2_url)
        self.assertEqual(pending.status_code, 201, pending.text)
        self.assertEqual(self.client.post(gap_url, json={**manual, "reason": "Second manual scope."}).status_code, 201)
        with Session(isolated) as db, patch.object(
            approval_evidence.repository, "insert_request", side_effect=RuntimeError("A2 test rollback"),
        ):
            with self.assertRaisesRegex(RuntimeError, "A2 test rollback"):
                approval_evidence.create_request(db, **scope)
        with Session(isolated) as db:
            row = find_pending(db, run_id, gate="A2")
            self.assertEqual(str(row.id), pending.json()["id"])
        replacement = self.client.post(a2_url)
        self.assertEqual(replacement.status_code, 201, replacement.text)
        self.assertNotEqual(replacement.json()["id"], pending.json()["id"])
        body = replacement.json()
        response = self.client.post(f"/api/v1/approvals/{body['id']}/decision", json={
            "snapshot_id": body["snapshot_id"], "decision": "request_revision", "reason": "Check coverage.",
        })
        self.assertEqual(response.status_code, 200, response.text)
        with Session(isolated) as db:
            resolved = get_or_create_a2(db, run_id, actor_id=self.caller_id)
            self.assertEqual((resolved.outcome, resolved.decision_reason), ("revision_requested", "Check coverage."))

    def test_screen_all_postgres_budget_provider_and_manual_matrix(self):
        from unittest.mock import patch

        from app.module_screening import service
        from app.module_screening.agent import ScreeningAgent
        from app.module_screening.models import ScreeningDecision
        from app.module_search.domain import SearchHit
        from app.shared.llm import LLMProviderError, LLMTimeoutError
        from app.workflow.nodes import PlanRef
        from app.workflow.steps import ServiceSteps

        def session():
            return Session(self.connection, join_transaction_mode="create_savepoint")

        for scenario in ("budget", "rejected", "timeout", "provider", "manual", "cancelled", "rule"):
            with self.subTest(scenario=scenario):
                run, _, approval = self._create_pending_approval()
                run_id = UUID(run["id"])
                plan_id = UUID(approval["snapshot"]["plan_id"])
                base = f"/api/v1/runs/{run_id}"
                hits = [
                    SearchHit(None, f"Fixture {i}", (), doi=f"10.1234/{uuid4()}",
                              abstract=None if scenario == "rule" else f"Text {i}")
                    for i in range(1 if scenario == "rule" else 3)
                ]
                with patch("app.module_search.router.EuropePmcSource") as pmc, patch(
                    "app.module_search.router.ArxivSource",
                ) as arxiv:
                    pmc.return_value.search.return_value = hits
                    arxiv.return_value.search.return_value = []
                    response = self.client.post(
                        f"/api/v1/approvals/{approval['id']}/decision",
                        json={"snapshot_id": approval["snapshot_id"], "decision": "approve"},
                    )
                    self.assertEqual(response.status_code, 200, response.text)
                    response = self.client.post(f"{base}/search")
                    self.assertEqual(response.status_code, 201, response.text)

                with session() as db:
                    ordered = service.list_undecided(db, run_id=run_id, caller_id=self.caller_id, plan_id=plan_id)
                rows = {UUID(row["id"]): row for row in self.client.get(f"{base}/search/candidates").json()}
                criteria = self.client.get(f"{base}/screening/criteria").json()["criteria"]
                criterion = next(iter(criteria))
                calls = []
                target = rows[ordered[0 if scenario == "manual" else len(ordered) // 2]]["paper"]["title"]

                def manual(candidate_id):
                    response = self.client.post(
                        f"{base}/screening/candidates/{candidate_id}/decisions",
                        json={"decision": "exclude", "criterion_ids": [criterion], "reason": "Human review"},
                    )
                    self.assertEqual(response.status_code, 201, response.text)

                class FakeLLM:
                    async def generate(fake, request, output_type):
                        title = json.loads(request.data)["title"]
                        calls.append(title)
                        if title == target:
                            if scenario == "timeout":
                                raise LLMTimeoutError("timeout")
                            if scenario == "provider":
                                raise LLMProviderError("provider unavailable")
                            if scenario == "manual":
                                manual(ordered[0])
                            if scenario == "cancelled":
                                with session() as db, db.begin():
                                    db.get_one(ResearchRun, run_id).status = "cancelled"
                        return LLMResult(output_type.model_validate({
                            "decision": "include", "reason": "Fixture",
                            "criterion_ids": ["invalid"] if scenario == "rejected" and title == target else [criterion],
                        }), "test-model", 1)

                def screen(cap=100, mode="llm"):
                    settings = get_settings().model_copy(update={
                        "screening_agent": mode, "screening_max_candidates": cap,
                        "screening_max_attempts": 2,
                    })
                    steps = ServiceSteps(session, settings=settings, screening_agent=ScreeningAgent(FakeLLM()))
                    return asyncio.run(steps.screen_all(run_id, PlanRef(plan_id, 1), actor_id=self.caller_id))

                def decisions():
                    with session() as db:
                        return {
                            row.candidate_id: (row.source, row.prompt_version, row.model, row.decision, row.version)
                            for row in db.scalars(select(ScreeningDecision).where(
                                ScreeningDecision.candidate_id.in_(ordered),
                            ))
                        }

                if scenario == "budget":
                    self.assertEqual(screen(cap=2), "over_budget")
                    self.assertEqual((calls, decisions()), ([], {}))
                    manual(ordered[0])
                    manual(ordered[1])
                    before = decisions()
                    self.assertEqual(screen(cap=2), "over_budget")
                    self.assertEqual((calls, decisions()), ([], before))
                    self.assertEqual(screen(cap=3, mode="fixed"), "completed")
                    after = decisions()
                    self.assertEqual(after[ordered[2]][:3], ("agent", "fixed.v1", "fixed"))
                    self.assertEqual({key: after[key] for key in before}, before)
                    self.assertEqual(screen(cap=1), "completed")
                    self.assertEqual((calls, decisions()), ([], after))
                elif scenario in ("rejected", "timeout"):
                    self.assertEqual(screen(), "failed")
                    self.assertEqual(calls.count(target), 2)
                    self.assertEqual(set(decisions()), {ordered[0], ordered[2]})
                elif scenario == "provider":
                    self.assertEqual(screen(), "failed")
                    self.assertEqual(len(calls), 2)
                    self.assertEqual(set(decisions()), {ordered[0]})
                elif scenario == "manual":
                    self.assertEqual(screen(), "completed")
                    after = decisions()
                    self.assertEqual(after[ordered[0]], ("manual", None, None, "exclude", 1))
                    self.assertEqual(len(after), 3)
                    call_count = len(calls)
                    self.assertEqual(screen(), "completed")
                    self.assertEqual((len(calls), decisions()), (call_count, after))
                elif scenario == "cancelled":
                    self.assertEqual(screen(), "blocked")
                    self.assertEqual(set(decisions()), {ordered[0]})
                else:
                    self.assertEqual(screen(), "completed")
                    self.assertEqual(calls, [])
                    self.assertEqual(decisions()[ordered[0]], ("rule", None, None, "uncertain", 1))

    def test_workflow_search_resumes_and_classifies_provider_failures(self):
        from datetime import timedelta
        from unittest.mock import Mock

        from sqlalchemy import func, update

        from app.module_search import repository, service
        from app.module_search.domain import MAX_ATTEMPTS_PER_PAIR, SearchPair
        from app.module_search.models import SearchAttempt
        from app.workflow.nodes import PlanRef
        from app.workflow.steps import ServiceSteps

        def session():
            return Session(self.connection, join_transaction_mode="create_savepoint")

        for all_fail in (False, True):
            with self.subTest(all_fail=all_fail):
                run, _, approval = self._create_pending_approval()
                run_id = UUID(run["id"])
                ref = PlanRef(UUID(approval["snapshot"]["plan_id"]), approval["snapshot"]["plan_version"])
                pmc, arxiv = Mock(), Mock()
                pmc.search.return_value = []
                arxiv.search.side_effect = SearchProviderError("timeout")
                if all_fail:
                    pmc.search.side_effect = SearchProviderError("timeout")
                steps = ServiceSteps(
                    session, search_sources={"europe_pmc": pmc, "arxiv": arxiv},
                    settings=get_settings().model_copy(update={"screening_agent": "fixed"}),
                )

                def run_search():
                    return asyncio.run(steps.search(run_id, ref, 1, actor_id=self.caller_id))

                def facts():
                    with session() as db:
                        return repository.attempt_facts(db, plan_id=ref.id, iteration=1)

                self.assertEqual(run_search(), "blocked")
                self.assertEqual(facts(), [])
                response = self.client.post(
                    f"/api/v1/approvals/{approval['id']}/decision",
                    json={"snapshot_id": approval["snapshot_id"], "decision": "approve"},
                )
                self.assertEqual(response.status_code, 200, response.text)

                if not all_fail:
                    with session() as db:
                        service.execute_search(
                            db, caller_id=self.caller_id, run_id=run_id,
                            sources={"europe_pmc": pmc, "arxiv": arxiv},
                            only=frozenset({SearchPair("europe_pmc", "Review this plan?")}),
                        )
                    with session() as db, db.begin():
                        repository.insert_attempt(
                            db, plan_id=ref.id, source="arxiv", query="Review this plan?",
                        )
                    self.assertEqual(run_search(), "busy")
                    self.assertEqual(len(facts()), 2)
                    pmc.search.assert_called_once_with("Review this plan?")
                    arxiv.search.assert_not_called()
                    with session() as db, db.begin():
                        db.execute(update(SearchAttempt).where(SearchAttempt.plan_id == ref.id).values(
                            started_at=func.clock_timestamp() - timedelta(hours=1),
                        ))

                outcome = "failed" if all_fail else "partial"
                self.assertEqual(run_search(), outcome)
                self.assertEqual(run_search(), outcome)
                state = asyncio.run(steps.load_state(run_id, actor_id=self.caller_id))
                self.assertEqual(state["entry"], "search" if all_fail else "reading")
                self.assertEqual(state["search_status"], outcome)
                gap = asyncio.run(steps.assess_gaps(
                    run_id, ref, 1, actor_id=self.caller_id, reading_result_ids=(),
                ))
                if all_fail:
                    self.assertEqual(gap.error_code, "gap_search_failed")
                else:
                    self.assertEqual(gap.status, "completed")
                    self.assertEqual(gap.assessment.next_action, "create_draft")
                    from app.module_Gap_Check.models import GapAssessment

                    with session() as db:
                        assessment = db.get_one(GapAssessment, gap.assessment.assessment_id)
                        self.assertEqual(assessment.coverage, 0.0)
                        self.assertEqual(assessment.budget_used, 1)
                        self.assertTrue(assessment.workflow_context["no_included_candidates"])
                        self.assertEqual(assessment.workflow_context["search_pairs_failed"], [
                            {"source": "arxiv", "query": "Review this plan?", "error_code": "timeout"},
                        ])
                        self.assertIn("timeout", assessment.reason)
                self.assertEqual(pmc.search.call_count, MAX_ATTEMPTS_PER_PAIR if all_fail else 1)
                self.assertEqual(arxiv.search.call_count, MAX_ATTEMPTS_PER_PAIR if all_fail else 2)
                self.assertEqual(len(facts()), MAX_ATTEMPTS_PER_PAIR * (2 if all_fail else 1) + (not all_fail))

    def test_search_claims_one_running_attempt_and_retries_expired_attempt(self):
        from datetime import timedelta
        from unittest.mock import Mock

        from sqlalchemy import func, update

        from app.module_search import repository, service
        from app.module_search.domain import SearchPair
        from app.module_search.models import SearchAttempt

        run, _, approval = self._create_pending_approval()
        run_id = UUID(run["id"])
        plan_id = UUID(approval["snapshot"]["plan_id"])
        response = self.client.post(
            f"/api/v1/approvals/{approval['id']}/decision",
            json={"snapshot_id": approval["snapshot_id"], "decision": "approve"},
        )
        self.assertEqual(response.status_code, 200, response.text)

        arxiv, pmc = Mock(), Mock()
        sources = {"arxiv": arxiv, "europe_pmc": pmc}
        pair = SearchPair("europe_pmc", "Review this plan?")
        kwargs = dict(caller_id=self.caller_id, run_id=run_id, iteration=2)
        def session():
            return Session(self.connection, join_transaction_mode="create_savepoint")

        def overlap(query):
            with session() as db:
                self.assertEqual(service.reap_interrupted(db, plan_id=plan_id, **kwargs), 0)
            with session() as db:
                self.assertEqual(service.get_search_progress(db, plan_id=plan_id, **kwargs).in_flight, {pair})
            with session() as db:
                with self.assertRaises(service.SearchBusyConflict):
                    service.execute_search(db, sources=sources, only=None, **kwargs)
            return []

        # Make the competing unfiltered request reach the same pair first.
        pmc.search.side_effect = overlap
        with session() as db:
            attempts = service.execute_search(db, sources=sources, only=frozenset({pair}), **kwargs)
        self.assertEqual([(item.attempt_no, item.status, item.result_count) for item in attempts], [(1, "succeeded", 0)])
        pmc.search.assert_called_once_with(pair.query)
        arxiv.search.assert_not_called()

        retry = SearchPair("arxiv", pair.query)
        with session() as db, db.begin():
            expired = repository.insert_attempt(db, plan_id=plan_id, iteration=2, source=retry.source, query=retry.query)
            db.execute(update(SearchAttempt).where(SearchAttempt.id == expired.id).values(
                started_at=func.clock_timestamp() - timedelta(hours=1),
            ))
        with session() as db:
            self.assertEqual(service.reap_interrupted(db, plan_id=plan_id, **kwargs), 1)

        arxiv.search.side_effect = SearchProviderError("bad_request")
        with session() as db:
            result = service.execute_search(db, sources=sources, only=frozenset({pair, retry}), **kwargs)
        self.assertEqual([(item.attempt_no, item.error_code) for item in result], [(2, "bad_request")])
        with session() as db:
            progress = service.get_search_progress(db, plan_id=plan_id, **kwargs)
        self.assertEqual(progress.exhausted, {retry})
        self.assertEqual(progress.succeeded, {pair})
        self.assertFalse(progress.pending)
        with session() as db:
            facts = repository.attempt_facts(db, plan_id=plan_id, iteration=2)
        self.assertEqual([fact.error_code for fact in facts if fact.source == retry.source], ["interrupted", "bad_request"])

    def test_search_fills_only_missing_abstract_and_screening_accepts_rule_provenance(self):
        from dataclasses import replace

        from sqlalchemy.exc import IntegrityError

        from app.module_screening import repository as screening_repo
        from app.module_screening.schemas import AgentDecisionResponse
        from app.module_search import repository as search_repo
        from app.module_search.models import Paper, RunCandidate

        run, _, approval = self._create_pending_approval()
        run_id = UUID(run["id"])
        plan_id = UUID(approval["snapshot"]["plan_id"])
        abstract = "The first available abstract."
        hit = SearchHit(None, "Abstract fixture", (), doi=f"10.1234/{uuid4()}")

        with Session(self.connection, join_transaction_mode="create_savepoint") as db, db.begin():
            attempt = search_repo.insert_attempt(db, plan_id=plan_id, source="europe_pmc", query="abstract")
            search_repo.store_hits(db, attempt=attempt, hits=[hit])
            candidate = db.scalar(select(RunCandidate).where(RunCandidate.plan_id == plan_id))
            paper_id, candidate_id = candidate.paper_id, candidate.id
            self.assertIsNone(db.get_one(Paper, paper_id).abstract)

            search_repo.store_hits(db, attempt=attempt, hits=[replace(hit, abstract=abstract)])
            search_repo.store_hits(db, attempt=attempt, hits=[
                replace(hit, abstract="An alternative abstract."),
                hit,
            ])
            db.flush()
            db.expire_all()
            self.assertEqual(db.get_one(Paper, paper_id).abstract, abstract)

            decision = dict(
                candidate_id=candidate_id, decision="uncertain", criterion_ids=[],
                reason="abstract_missing", actor_id=self.caller_id,
            )
            manual = screening_repo.insert_decision(db, **decision)
            rule = screening_repo.insert_decision(db, source="rule", **decision)
            agent = screening_repo.insert_decision(
                db, source="agent", prompt_version="fixed.v1", model="fixed", **decision,
            )
            self.assertEqual([manual.source, rule.source, agent.source], ["manual", "rule", "agent"])
            dto = AgentDecisionResponse.model_validate(rule)
            self.assertIsNone(dto.prompt_version)
            self.assertIsNone(dto.model)
            self.assertEqual(dto.source, "rule")
            for source, metadata in (
                ("rule", {"prompt_version": "fixed.v1", "model": "fixed"}),
                ("manual", {"model": "fixed"}),
                ("agent", {}),
                ("unexpected", {}),
            ):
                with self.subTest(source=source), self.assertRaises(IntegrityError), db.begin_nested():
                    screening_repo.insert_decision(db, source=source, **metadata, **decision)

        response = self.client.get(f"/api/v1/runs/{run_id}/screening/candidates/{candidate_id}/decisions")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()), 3)
        self.assertTrue(all("source" not in item for item in response.json()))

    def test_search_resolves_preprint_doi_and_rejects_split_identity(self):
        from app.module_search.domain import IdentityConflict
        from app.module_search.repository import _resolve_paper

        with Session(self.connection, join_transaction_mode="create_savepoint") as db:
            arxiv_id = f"2612.{uuid4().int % 100000:05d}"
            doi = f"10.48550/arxiv.{arxiv_id}"
            arxiv = SearchHit(
                None, f"Preprint fixture {arxiv_id}", ("Ana Smith",),
                doi=f"https://doi.org/{doi.upper()}", arxiv_id=f"{arxiv_id}v2",
            )
            paper = _resolve_paper(db, arxiv)
            pmc = SearchHit(None, "PMC preprint fixture", (), doi=doi,
                            source_record_id=uuid4().hex, source_collection="PPR")
            self.assertEqual(_resolve_paper(db, pmc).id, paper.id)

            pmid = str(100000000 + uuid4().int % 900000000)
            other = _resolve_paper(db, SearchHit(pmid, "Different paper", ()))
            self.assertNotEqual(other.id, paper.id)
            with self.assertRaisesRegex(IdentityConflict, "different stored papers"):
                _resolve_paper(db, SearchHit(pmid, "Conflicting result", (), doi=doi))
            self.assertEqual(paper.pmids, [])
            self.assertIsNone(other.normalized_doi)

            metadata = SearchHit(None, arxiv.title, arxiv.authors)
            self.assertEqual(_resolve_paper(db, metadata).id, paper.id)

    def test_screening_context_and_decisions_use_current_plan_and_marker(self):
        from app.module_planning.models import ResearchPlan
        from app.module_screening import repository, service
        from app.module_screening.agent import FixedScreeningAgent, ScreeningProposal
        from app.module_screening.domain import StaleRunOrPlan, StaleScreeningContext
        from app.module_screening.models import ScreeningDecision
        from app.module_search.service import get_candidate_text

        run, _, approval = self._create_pending_approval()
        run_id = UUID(run["id"])
        plan_id = UUID(approval["snapshot"]["plan_id"])
        pmc = self.enterContext(patch("app.module_search.router.EuropePmcSource")).return_value
        pmc.search.return_value = [
            SearchHit("52345", "With abstract", (), abstract="x" * 3100),
            SearchHit("52346", "Without abstract", ()),
            SearchHit("52347", "Manual decision", (), abstract="Third summary."),
            SearchHit("52348", "Cancelled run", (), abstract="Fourth summary."),
        ]
        arxiv = self.enterContext(patch("app.module_search.router.ArxivSource")).return_value
        arxiv.search.return_value = []
        response = self.client.post(
            f"/api/v1/approvals/{approval['id']}/decision",
            json={"snapshot_id": approval["snapshot_id"], "decision": "approve"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        base = f"/api/v1/runs/{run_id}"
        self.assertEqual(self.client.post(f"{base}/search").status_code, 201)
        rows = self.client.get(f"{base}/search/candidates").json()
        ids = {row["paper"]["title"]: UUID(row["id"]) for row in rows}
        kwargs = dict(caller_id=self.caller_id, run_id=run_id)

        def session():
            return Session(self.connection, join_transaction_mode="create_savepoint")

        def context_for(candidate_id):
            with session() as db:
                return service.build_agent_context(db, candidate_id=candidate_id, **kwargs)

        def store(candidate_id, marker, proposal, **provenance):
            with session() as db:
                return service.record_agent_decision(
                    db, candidate_id=candidate_id, marker=marker, proposal=proposal, **kwargs, **provenance,
                )

        with session() as db:
            self.assertEqual(service.count_undecided(db, plan_id=plan_id, **kwargs), 4)
        with session() as db:
            self.assertEqual(set(service.list_undecided(db, plan_id=plan_id, **kwargs)), set(ids.values()))
        with session() as db:
            with self.assertRaises(service.runs.RunNotFound):
                get_candidate_text(db, caller_id=uuid4(), run_id=run_id, candidate_id=ids["With abstract"])
        with session() as db:
            with self.assertRaises(StaleRunOrPlan):
                service.list_undecided(db, plan_id=uuid4(), **kwargs)

        fixed = FixedScreeningAgent()
        candidate = ids["With abstract"]
        ctx, marker = context_for(candidate)
        self.assertEqual(ctx.abstract, "x" * 3000)
        self.assertEqual((marker.plan_id, marker.latest_version), (plan_id, 0))
        with session() as db:
            self.assertEqual(get_candidate_text(db, candidate_id=candidate, **kwargs),
                             ("With abstract", "x" * 3100, plan_id))
            self.assertEqual(repository.latest_decision_version(db, candidate), 0)
        criteria = self.client.get(f"{base}/screening/criteria").json()["criteria"]
        self.assertEqual({criterion.id: criterion.text for criterion in ctx.criteria}, criteria)
        result = asyncio.run(fixed.propose(ctx))
        provenance = dict(prompt_version=fixed.prompt_version, model=result.model, latency_ms=result.latency_ms)
        agent = store(candidate, marker, result.output, **provenance)
        self.assertEqual((agent.version, agent.source, agent.actor_id), (1, "agent", self.caller_id))
        with self.assertRaises(StaleScreeningContext):
            store(candidate, marker, result.output, **provenance)

        _, agent_marker = context_for(candidate)

        def insert_duplicate(db, **values):
            values["version"] = agent.version
            db.add(ScreeningDecision(**values))
            db.flush()

        with patch.object(service.repository, "insert_decision", side_effect=insert_duplicate):
            with self.assertRaises(StaleScreeningContext):
                store(candidate, agent_marker, result.output, **provenance)

        missing = ids["Without abstract"]
        missing_ctx, missing_marker = context_for(missing)
        self.assertIsNone(missing_ctx.abstract)
        rule = store(
            missing, missing_marker, ScreeningProposal(decision="uncertain", reason="abstract_missing"),
            source="rule",
        )
        self.assertEqual((rule.source, rule.reason, rule.criterion_ids), ("rule", "abstract_missing", []))
        with session() as db:
            stored = db.get_one(ScreeningDecision, rule.id)
            self.assertIsNone(stored.prompt_version)
            self.assertIsNone(stored.model)

        manual = ids["Manual decision"]
        manual_ctx, manual_marker = context_for(manual)
        response = self.client.post(
            f"{base}/screening/candidates/{manual}/decisions",
            json={"decision": "exclude", "criterion_ids": [manual_ctx.criteria[0].id], "reason": "Human review"},
        )
        self.assertEqual(response.status_code, 201, response.text)
        with self.assertRaises(StaleScreeningContext):
            store(manual, manual_marker, result.output, **provenance)
        _, fresh_manual_marker = context_for(manual)
        with self.assertRaises(StaleScreeningContext):
            store(manual, fresh_manual_marker, result.output, **provenance)
        self.assertEqual(len(self.client.get(f"{base}/screening/candidates/{manual}/decisions").json()), 1)

        with session() as db:
            self.assertEqual(service.count_plan_candidates(db, plan_id=plan_id, **kwargs), 4)
        with session() as db:
            self.assertEqual(service.count_plan_candidates(db, plan_id=uuid4(), **kwargs), 0)
        with session() as db:
            self.assertEqual(repository.latest_decision_version(db, candidate), 1)

        cancelled = ids["Cancelled run"]
        _, cancelled_marker = context_for(cancelled)
        with session() as db:
            self.assertEqual(service.count_undecided(db, plan_id=plan_id, **kwargs), 1)
        with session() as db, db.begin():
            row = db.get_one(ResearchRun, run_id)
            row.status = "cancelled"
            row.state_version += 1
        with self.assertRaises(StaleRunOrPlan):
            store(cancelled, cancelled_marker, result.output, **provenance)
        self.assertEqual(self.client.get(f"{base}/screening/candidates/{cancelled}/decisions").json(), [])

        with session() as db, db.begin():
            current = db.get_one(ResearchPlan, plan_id)
            db.add(ResearchPlan(
                run_id=run_id, version=2, subquestions=current.subquestions, criteria=current.criteria,
                queries=current.queries, sources=current.sources,
            ))
            db.get_one(ResearchRun, run_id).status = "pending_a1"
        next_approval = self.client.post(f"{base}/approvals")
        self.assertEqual(next_approval.status_code, 201, next_approval.text)
        next_gate = next_approval.json()
        response = self.client.post(
            f"/api/v1/approvals/{next_gate['id']}/decision",
            json={"snapshot_id": next_gate["snapshot_id"], "decision": "approve"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.post(f"{base}/search").status_code, 201)
        with self.assertRaises(StaleRunOrPlan):
            store(cancelled, cancelled_marker, result.output, **provenance)

    def test_screening_agent_validates_membership_and_rejects_a_stale_proposal(self):
        from app.module_screening import service
        from app.module_screening.agent import PROMPT_VERSION, ScreeningAgent
        from app.module_screening.domain import StaleContext
        from app.module_screening.models import ScreeningDecision
        from app.shared.llm import LLMResult, ProposalRejected

        run, _, approval = self._create_pending_approval()
        response = self.client.post(
            f"/api/v1/approvals/{approval['id']}/decision",
            json={"snapshot_id": approval["snapshot_id"], "decision": "approve"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        base = f"/api/v1/runs/{run['id']}"
        source = self.enterContext(patch("app.module_search.router.EuropePmcSource")).return_value
        source.search.return_value = [SearchHit("111", "Example article", [])]
        arxiv = self.enterContext(patch("app.module_search.router.ArxivSource")).return_value
        arxiv.search.return_value = []
        self.assertEqual(self.client.post(f"{base}/search").status_code, 201)
        candidate, = self.client.get(f"{base}/search/candidates").json()
        url = f"{base}/screening/candidates/{candidate['id']}/decisions"
        manual = {"decision": "exclude", "criterion_ids": ["c1"], "reason": "Human review"}

        active_sessions = []
        test = self

        class TrackedSession(Session):
            def __enter__(self):
                active_sessions.append(self)
                return super().__enter__()

            def __exit__(self, *args):
                try:
                    return super().__exit__(*args)
                finally:
                    active_sessions.remove(self)

        class FakeLLM:
            async def generate(self, request, output_type):
                test.assertEqual(active_sessions, [])
                test.assertEqual(request.prompt_version, PROMPT_VERSION)
                context = json.loads(request.data)
                test.assertNotIn("candidate_id", context)
                test.assertIn("c1", {item["id"] for item in context["criteria"]})
                return LLMResult(output_type.model_validate({
                    "decision": "uncertain", "criterion_ids": [self.criterion_id],
                    "reason": "Title alone is insufficient.",
                }), "fake", 0)

        fake = FakeLLM()
        fake.criterion_id = "c99"

        def run_screening(llm):
            return asyncio.run(service.screen_candidate(
                lambda: TrackedSession(self.connection, join_transaction_mode="create_savepoint"),
                agent=ScreeningAgent(llm), caller_id=self.caller_id,
                run_id=UUID(run["id"]), candidate_id=UUID(candidate["id"]),
            ))

        with self.assertRaises(ProposalRejected):
            run_screening(fake)
        self.assertEqual(self.client.get(url).json(), [])

        fake.criterion_id = "c1"
        accepted = run_screening(fake)
        self.assertEqual((accepted.source, accepted.prompt_version, accepted.model),
                         ("agent", PROMPT_VERSION, "fake"))
        with Session(self.connection) as db:
            row = db.get_one(ScreeningDecision, accepted.id)
            self.assertEqual((row.source, row.prompt_version, row.model), ("agent", PROMPT_VERSION, "fake"))

        class ManualEditDuringGeneration(FakeLLM):
            criterion_id = "c1"

            async def generate(self, request, output_type):
                result = await super().generate(request, output_type)
                response = test.client.post(url, json=manual)
                test.assertEqual(response.status_code, 201, response.text)
                return result

        with self.assertRaises(StaleContext):
            run_screening(ManualEditDuringGeneration())
        history = self.client.get(url).json()
        self.assertEqual([row["decision"] for row in history], ["uncertain", "exclude"])
        with Session(self.connection) as db:
            row = db.get_one(ScreeningDecision, UUID(history[-1]["id"]))
            self.assertEqual((row.source, row.prompt_version, row.model), ("manual", None, None))

    def test_screening_uses_approved_criteria_and_persists_decision_history(self):
        from app.module_screening.models import ScreeningDecision

        run, _, approval = self._create_pending_approval()
        base = f"/api/v1/runs/{run['id']}"
        self.assertEqual(self.client.get(f"{base}/screening/criteria").status_code, 409)
        response = self.client.post(
            f"/api/v1/approvals/{approval['id']}/decision",
            json={"snapshot_id": approval["snapshot_id"], "decision": "approve"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.get(f"{base}/screening/criteria")
        self.assertEqual(response.status_code, 200, response.text)
        criteria = response.json()
        self.assertEqual(criteria["plan_id"], approval["snapshot"]["plan_id"])
        self.assertEqual(criteria["plan_version"], 1)
        self.assertIsInstance(criteria["criteria"]["c1"], str)

        source = self.enterContext(patch("app.module_search.router.EuropePmcSource")).return_value
        source.search.return_value = [SearchHit("111", "Example article", [])]
        arxiv = self.enterContext(patch("app.module_search.router.ArxivSource")).return_value
        arxiv.search.return_value = []
        self.assertEqual(self.client.post(f"{base}/search").status_code, 201)
        candidate, = self.client.get(f"{base}/search/candidates").json()
        url = f"{base}/screening/candidates/{candidate['id']}/decisions"

        request = {"decision": "uncertain", "criterion_ids": ["c1"], "reason": "Need more detail"}
        self.assertEqual(self.client.post(url, json={**request, "reason": " "}).status_code, 422)
        self.assertEqual(self.client.post(url, json={**request, "criterion_ids": ["c99"]}).status_code, 409)
        self.assertEqual(self.client.get(url).json(), [])

        history = []
        for version, decision in enumerate(("uncertain", "include", "exclude"), start=1):
            response = self.client.post(url, json={**request, "decision": decision})
            self.assertEqual(response.status_code, 201, response.text)
            body = response.json()
            self.assertEqual(set(body), {
                "id", "candidate_id", "version", "decision", "criterion_ids", "reason", "actor_id", "created_at",
            })
            self.assertEqual(body["candidate_id"], candidate["id"])
            self.assertEqual(body["actor_id"], str(self.caller_id))
            self.assertIs(type(body["version"]), int)
            self.assertEqual(body["version"], version)
            self.assertEqual(body["decision"], decision)
            self.assertEqual(body["criterion_ids"], request["criterion_ids"])
            self.assertEqual(body["reason"], request["reason"])
            self.assertIsNotNone(datetime.fromisoformat(body["created_at"]).utcoffset())
            history.append(body)

        self.assertEqual(self.client.get(url).json(), history)
        with Session(self.connection) as db:
            row = db.get_one(ScreeningDecision, UUID(history[0]["id"]))
            self.assertEqual(row.reason, request["reason"])
            self.assertEqual(row.criterion_ids, request["criterion_ids"])

        other_run = self.client.post("/api/v1/runs", json={"question": "Another run"}).json()
        foreign_url = url.replace(run["id"], other_run["id"])
        self.assertEqual(self.client.get(foreign_url).status_code, 404)
        self.assertEqual(self.client.post(foreign_url, json=request).status_code, 404)
        app.dependency_overrides[get_caller_id] = uuid4
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, json=request).status_code, 404)


    def test_reading_verifies_source_and_persists_evidence_for_included_candidate(self):
        from hashlib import sha256
        from unittest.mock import Mock

        from app.module_Reading.domain import FullText, FullTextError
        from app.module_Reading.models import EvidenceRecord
        from app.module_Reading.router import get_full_text_provider

        run, _, approval = self._create_pending_approval()
        base = f"/api/v1/runs/{run['id']}"
        response = self.client.post(
            f"/api/v1/approvals/{approval['id']}/decision",
            json={"snapshot_id": approval["snapshot_id"], "decision": "approve"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        source = self.enterContext(patch("app.module_search.router.EuropePmcSource")).return_value
        source.search.return_value = [SearchHit("111", "Example article", [])]
        arxiv = self.enterContext(patch("app.module_search.router.ArxivSource")).return_value
        arxiv.search.return_value = []
        self.assertEqual(self.client.post(f"{base}/search").status_code, 201)
        candidate, = self.client.get(f"{base}/search/candidates").json()

        xml = (b"<article><front><article-meta><article-version>2</article-version>"
               b"</article-meta></front><body><sec><title>Results</title>"
               b"<p>Eight samples were analyzed.</p></sec></body></article>")
        provider = Mock()
        full_text = FullText("https://example.test/PMC111/fullTextXML", None, xml)
        provider.fetch.return_value = full_text
        app.dependency_overrides[get_full_text_provider] = lambda: provider
        screening = f"{base}/screening/candidates/{candidate['id']}/decisions"
        reading = f"{base}/reading/candidates/{candidate['id']}"
        self.assertEqual(self.client.get(f"{reading}/full-text").status_code, 409)
        provider.fetch.assert_not_called()

        decision = {"decision": "include", "criterion_ids": ["c1"], "reason": "Matches scope"}
        self.assertEqual(self.client.post(screening, json=decision).status_code, 201)
        provider.fetch.side_effect = FullTextError("full_text_unavailable", 404)
        self.assertEqual(self.client.get(f"{reading}/full-text").json(), {"detail": "full_text_unavailable"})
        provider.fetch.side_effect = None
        source_response = self.client.get(f"{reading}/full-text")
        self.assertEqual(source_response.status_code, 200, source_response.text)
        source_body = source_response.json()
        locator = {"kind": "jats_paragraph", "paragraph": 1, "section": ["Results"]}
        self.assertEqual(source_body["passages"], [{"locator": locator, "text": "Eight samples were analyzed."}])
        self.assertEqual(source_body["source_hash"], sha256(xml).hexdigest())
        self.assertEqual(source_body["source_version"], "2")

        request = {"source_hash": source_body["source_hash"], "paragraph": 1, "excerpt": "Eight samples"}
        url = f"{reading}/evidence"
        self.assertEqual(self.client.post(url, json={**request, "paragraph": "1"}).status_code, 422)
        self.assertEqual(self.client.post(url, json={**request, "source_hash": "0" * 64}).status_code, 409)
        self.assertEqual(self.client.post(url, json={**request, "excerpt": "Nine samples"}).status_code, 409)
        self.assertEqual(self.client.get(f"{base}/evidence").json(), [])

        from app.module_Reading.agent import EvidenceProposal, ReadingProposal

        valid = EvidenceProposal(passage_id="p1", excerpt="Eight samples", subquestion_ids=["sq1"])
        agent_url = f"{url}/agent"
        from app.shared.llm import LLMTimeoutError

        with patch.object(app.state, "reading_llm", None):
            unavailable = self.client.post(agent_url)
        self.assertEqual(unavailable.status_code, 503, unavailable.text)
        self.assertEqual(unavailable.json(), {"detail": "reading_llm_unavailable"})
        with patch("app.module_Reading.agent.ReadingAgent.propose", side_effect=LLMTimeoutError()):
            timed_out = self.client.post(agent_url)
        self.assertEqual(timed_out.status_code, 504, timed_out.text)
        self.assertEqual(timed_out.json(), {"detail": LLMTimeoutError().code})

        async def bypass_agent_validation(context):
            context.passages[0].text = "Nine samples"
            forged = valid.model_copy(update={"excerpt": "Nine samples"})
            return LLMResult(ReadingProposal(evidences=[valid, forged]), "test", 0)

        with patch("app.module_Reading.agent.ReadingAgent.propose", side_effect=bypass_agent_validation):
            rejected = self.client.post(agent_url)
        self.assertEqual(rejected.status_code, 502, rejected.text)
        self.assertEqual(rejected.json(), {"detail": "reading_proposal_rejected"})
        self.assertEqual(self.client.get(f"{base}/evidence").json(), [])

        missing = ReadingProposal(missing_reason="No matching evidence.")
        with patch("app.module_Reading.agent.ReadingAgent.propose", return_value=LLMResult(missing, "test", 0)):
            no_evidence = self.client.post(agent_url)
        self.assertEqual(no_evidence.status_code, 200, no_evidence.text)
        self.assertEqual(no_evidence.json(), {"evidences": [], "missing_reason": "No matching evidence."})

        def exclude_during_fetch(_paper):
            response = self.client.post(screening, json={**decision, "decision": "exclude"})
            self.assertEqual(response.status_code, 201, response.text)
            return full_text

        provider.fetch.side_effect = exclude_during_fetch
        self.assertEqual(self.client.post(url, json=request).status_code, 409)
        self.assertEqual(self.client.get(f"{base}/evidence").json(), [])
        provider.fetch.side_effect = None
        self.assertEqual(self.client.post(screening, json=decision).status_code, 201)
        response = self.client.post(url, json=request)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.headers["content-type"].split(";")[0], "application/json")
        body = response.json()
        self.assertEqual(body["locator"], locator)
        self.assertEqual(body["source_hash"], request["source_hash"])
        self.assertEqual(body["source_version"], "2")
        self.assertEqual(body["excerpt"], request["excerpt"])
        self.assertEqual(body["paper_id"], candidate["paper"]["id"])
        self.assertEqual(body["candidate_id"], candidate["id"])
        self.assertEqual(body["plan_id"], candidate["plan_id"])
        self.assertIs(type(body["plan_version"]), int)
        self.assertEqual(body["plan_version"], 1)
        self.assertEqual(body["verification_status"], "source_verified")
        self.assertIsNotNone(datetime.fromisoformat(body["created_at"]).utcoffset())
        response = self.client.get(f"{base}/evidence")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [body])
        with Session(self.connection) as db:
            row = db.get_one(EvidenceRecord, UUID(body["id"]))
            self.assertEqual(row.excerpt, request["excerpt"])
            self.assertEqual(row.locator, locator)
        gap_url = f"{base}/gap-check/assessments"
        assessment = self.client.post(gap_url, json={
            "plan_id": body["plan_id"],
            "coverage": 1,
            "evidence_ids": [body["id"], body["id"]],
            "budget_used": 1,
            "next_action": "proceed",
            "reason": "The saved excerpt covers the question.",
        })
        self.assertEqual(assessment.status_code, 201, assessment.text)
        self.assertEqual(assessment.json()["evidence_ids"], [body["id"]])
        a2_url = f"{base}/approvals/a2"
        findings_url = f"{base}/synthesis/findings"
        self.assertEqual(self.client.post(
            findings_url, json={"evidence_snapshot_id": approval["snapshot_id"]},
        ).status_code, 409)
        response = self.client.post(a2_url)
        self.assertEqual(response.status_code, 201, response.text)
        stale_a2 = response.json()
        self.assertEqual(stale_a2["snapshot"]["payload"]["evidence"], [body])
        self.assertEqual(self.client.post(a2_url).status_code, 200)
        self.assertEqual(self.client.post(gap_url, json=assessment.json()).status_code, 201)
        self.assertEqual(self.client.post(
            f"/api/v1/approvals/{stale_a2['id']}/decision",
            json={"snapshot_id": stale_a2["snapshot_id"], "decision": "approve"},
        ).status_code, 409)

        response = self.client.post(a2_url)
        self.assertEqual(response.status_code, 201, response.text)
        a2 = response.json()
        handoff = {"evidence_snapshot_id": a2["snapshot_id"]}
        self.assertEqual(self.client.post(findings_url, json=handoff).status_code, 409)
        response = self.client.post(
            f"/api/v1/approvals/{a2['id']}/decision",
            json={"snapshot_id": a2["snapshot_id"], "decision": "approve"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        from app.module_Approval.domain import ApprovedEvidence, ApprovedEvidenceSnapshot
        from app.module_Approval.evidence import get_approved_snapshot
        from app.module_runs.service import get_run

        with Session(self.connection, join_transaction_mode="create_savepoint") as db:
            research_run = get_run(db, caller_id=self.caller_id, run_id=UUID(run["id"]))
            approved = get_approved_snapshot(db, run=research_run, snapshot_id=UUID(a2["snapshot_id"]))
        self.assertEqual(approved, ApprovedEvidenceSnapshot(
            id=UUID(a2["snapshot_id"]),
            plan_id=UUID(body["plan_id"]),
            evidence=(ApprovedEvidence(id=UUID(body["id"]), excerpt=body["excerpt"]),),
        ))

        for result, evidence_id in [("Nine samples", body["id"]), (body["excerpt"], str(uuid4()))]:
            response = self.client.post(findings_url, json={
                **handoff, "findings": [{"extracted_result": result, "evidence_ids": [evidence_id]}],
            })
            self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.client.get(findings_url).json(), [])

        response = self.client.post(findings_url, json=handoff)
        self.assertEqual(response.status_code, 201, response.text)
        finding_set = response.json()
        self.assertEqual(finding_set["status"], "current")
        self.assertEqual(finding_set["findings"], [{
            "extracted_result": body["excerpt"], "evidence_ids": [body["id"]],
            "interpretation": None, "interpretation_status": None,
        }])
        replay = self.client.post(findings_url, json=handoff)
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json(), finding_set)
        self.assertEqual(self.client.get(findings_url).json(), [finding_set])
        self.assertEqual(self.client.post(screening, json={**decision, "decision": "exclude"}).status_code, 201)
        self.assertEqual(self.client.post(findings_url, json=handoff).status_code, 409)
        response = self.client.get(findings_url)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), [{**finding_set, "status": "stale"}])

        self.assertEqual(self.client.post(screening, json=decision).status_code, 201)
        response = self.client.post(a2_url)
        self.assertEqual(response.status_code, 201, response.text)
        new_a2 = response.json()
        response = self.client.post(
            f"/api/v1/approvals/{new_a2['id']}/decision",
            json={"snapshot_id": new_a2["snapshot_id"], "decision": "approve"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        finding = {
            "extracted_result": body["excerpt"], "evidence_ids": [body["id"]],
            "interpretation": "The method improved accuracy by 30%.",
        }
        new_handoff = {"evidence_snapshot_id": new_a2["snapshot_id"]}
        self.assertEqual(self.client.post(findings_url, json={
            **new_handoff, "findings": [{**finding, "interpretation_status": "verified"}],
        }).status_code, 422)
        response = self.client.post(findings_url, json={**new_handoff, "findings": [finding]})
        self.assertEqual(response.status_code, 201, response.text)
        current = response.json()
        self.assertEqual(current["status"], "current")
        self.assertEqual(current["findings"], [{**finding, "interpretation_status": "unverified"}])
        by_id = {item["id"]: item for item in self.client.get(findings_url).json()}
        self.assertEqual(by_id, {
            finding_set["id"]: {**finding_set, "status": "stale"},
            current["id"]: current,
        })
        report_url = f"{base}/report"
        self.assertEqual(self.client.get(report_url).status_code, 404)
        self.assertEqual(self.client.post(report_url, json={"status": "reviewed"}).status_code, 422)
        self.assertEqual(self.client.post(report_url, json={"status": "draft"}).status_code, 409)
        self.assertEqual(self.client.post(report_url, json={
            "status": "reviewed", "finding_id": finding_set["id"],
        }).status_code, 409)

        report_request = {"status": "reviewed", "finding_id": current["id"]}
        response = self.client.post(report_url, json=report_request)
        self.assertEqual(response.status_code, 201, response.text)
        reviewed = response.json()
        self.assertEqual(response.headers["content-type"].split(";")[0], "application/json")
        self.assertEqual(UUID(reviewed["id"]).version, 4)
        self.assertIs(type(reviewed["version"]), int)
        self.assertEqual(reviewed["version"], 1)
        self.assertEqual(reviewed["status"], "reviewed")
        self.assertEqual(reviewed["finding_id"], current["id"])
        self.assertEqual(reviewed["content"]["evidence_snapshot_id"], new_a2["snapshot_id"])
        self.assertEqual(reviewed["content"]["findings"], current["findings"])
        self.assertIn("Interpretations are unverified.", reviewed["limitations"])
        self.assertEqual(reviewed["references"], [{
            "evidence_id": body["id"],
            **{key: body[key] for key in ("paper_id", "source_url", "source_version", "source_hash", "locator")},
        }])
        replay = self.client.post(report_url, json=report_request)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json(), reviewed)
        self.assertEqual(self.client.get(report_url).json(), reviewed)

        response = self.client.post(gap_url, json={
            "plan_id": body["plan_id"],
            "coverage": 0,
            "missing_evidence": ["Independent replication"],
            "contradictions": ["Studies disagree"],
            "budget_used": 2,
            "next_action": "create_draft",
            "reason": "Search budget exhausted.",
        })
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(self.client.post(report_url, json=report_request).status_code, 409)
        response = self.client.post(report_url, json={
            "status": "draft", "limitations": ["Only one source searched."],
        })
        self.assertEqual(response.status_code, 201, response.text)
        draft = response.json()
        self.assertEqual(draft["version"], 2)
        self.assertEqual(draft["status"], "draft")
        self.assertIsNone(draft["finding_id"])
        self.assertEqual(draft["references"], [])
        self.assertEqual(draft["content"]["findings"], [])
        self.assertIn("Gap Check: Search budget exhausted.", draft["limitations"])
        self.assertIn("Missing evidence: Independent replication", draft["limitations"])
        self.assertIn("Contradiction: Studies disagree", draft["limitations"])
        self.assertIn("Only one source searched.", draft["limitations"])
        self.assertEqual(self.client.get(report_url).json(), draft)
        self.assertEqual(self.client.get(report_url, params={"version": 1}).json(), reviewed)
        self.assertEqual(self.client.get(report_url, params={"version": 3}).status_code, 404)

        async def suggest_paragraph(context):
            self.assertEqual(context.model_dump()["passages"], [
                {"id": "p1", "text": "Eight samples were analyzed."},
            ])
            self.assertEqual([item.id for item in context.subquestions], ["sq1"])
            return LLMResult(ReadingProposal(evidences=[valid]), "test", 0)

        with patch("app.module_Reading.agent.ReadingAgent.propose", side_effect=suggest_paragraph):
            agent_response = self.client.post(agent_url)
        self.assertEqual(agent_response.status_code, 201, agent_response.text)
        agent_record, = agent_response.json()["evidences"]
        self.assertEqual(agent_record["locator"], locator)
        self.assertEqual(agent_record["source_hash"], full_text.source_hash)
        self.assertEqual(agent_record["verification_status"], "source_verified")
        with Session(self.connection) as db:
            row = db.get_one(EvidenceRecord, UUID(agent_record["id"]))
            self.assertEqual(row.locator, locator)
            self.assertEqual(row.excerpt, "Eight samples")

        app.dependency_overrides[get_caller_id] = uuid4
        self.assertEqual(self.client.get(f"{base}/evidence").status_code, 404)
        self.assertEqual(self.client.get(report_url).status_code, 404)
        self.assertEqual(self.client.post(report_url, json={"status": "draft"}).status_code, 404)
        self.assertEqual(self.client.post(url, json=request).status_code, 404)
        self.assertEqual(self.client.post(agent_url).status_code, 404)


    def test_gap_check_records_assessment_history_for_the_approved_plan(self):
        from app.module_Gap_Check.models import GapAssessment

        run, _, approval = self._create_pending_approval()
        base = f"/api/v1/runs/{run['id']}"
        url = f"{base}/gap-check/assessments"
        body = {
            "plan_id": approval["snapshot"]["plan_id"],
            "coverage": 0.25,
            "missing_evidence": ["Long-term outcome"],
            "contradictions": ["Different outcome definitions"],
            "budget_used": 2,
            "next_action": "return_to_search",
            "reason": "  Find evidence on the long-term outcome.  ",
        }
        self.assertEqual(self.client.get(url).json(), [])
        self.assertEqual(self.client.post(url, json=body).status_code, 409)
        response = self.client.post(
            f"/api/v1/approvals/{approval['id']}/decision",
            json={"snapshot_id": approval["snapshot_id"], "decision": "approve"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        source = self.enterContext(patch("app.module_search.router.EuropePmcSource")).return_value
        source.search.return_value = []
        arxiv = self.enterContext(patch("app.module_search.router.ArxivSource")).return_value
        arxiv.search.return_value = []

        response = self.client.post(f"{base}/search")
        self.assertEqual(response.status_code, 201, response.text)
        for invalid in ({"reason": " "}, {"coverage": 1.1}, {"budget_used": -1}, {"next_action": "other"}):
            self.assertEqual(self.client.post(url, json={**body, **invalid}).status_code, 422)
        for conflict in ({"plan_id": str(uuid4())}, {"evidence_ids": [str(uuid4())]}):
            self.assertEqual(self.client.post(url, json={**body, **conflict}).status_code, 409)

        for invalid_reason in ({key: value for key, value in body.items() if key != "reason"},
                               {**body, "reason": " "}):
            response = self.client.post(url, json=invalid_reason)
            self.assertEqual(response.status_code, 422)
            self.assertIn(["body", "reason"], [error["loc"] for error in response.json()["detail"]])
        self.assertEqual(self.client.get(url).json(), [])

        history = []
        for iteration, action in enumerate(("return_to_search", "return_to_a1", "create_draft", "proceed"), 1):
            payload = {**body, "next_action": action}
            if iteration == 2:
                del payload["missing_evidence"], payload["contradictions"]
            response = self.client.post(url, json=payload)
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(response.headers["content-type"].split(";")[0], "application/json")
            row = response.json()
            self.assertEqual(set(row), set(body) | {"id", "iteration", "actor_id", "created_at", "evidence_ids"})
            for key in ("id", "plan_id", "actor_id"):
                self.assertIsInstance(row[key], str)
                UUID(row[key])
            self.assertEqual(row["evidence_ids"], [])
            self.assertEqual(row["missing_evidence"], payload.get("missing_evidence", []))
            self.assertEqual(row["contradictions"], payload.get("contradictions", []))
            self.assertIs(type(row["iteration"]), int)
            self.assertIs(type(row["coverage"]), float)
            self.assertIs(type(row["budget_used"]), int)
            self.assertEqual(row["iteration"], iteration)
            self.assertEqual(row["next_action"], action)
            self.assertEqual(row["reason"], body["reason"].strip())
            self.assertEqual(row["plan_id"], body["plan_id"])
            self.assertEqual(row["actor_id"], str(self.caller_id))
            self.assertIsNotNone(datetime.fromisoformat(row["created_at"]).utcoffset())
            history.append(row)

        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["content-type"].split(";")[0], "application/json")
        self.assertEqual(response.json(), history)
        with Session(self.connection) as db:
            saved = db.get_one(GapAssessment, UUID(history[0]["id"]))
            self.assertEqual(saved.reason, history[0]["reason"])
            self.assertEqual(saved.missing_evidence, body["missing_evidence"])
            self.assertEqual(saved.contradictions, body["contradictions"])

        app.dependency_overrides[get_caller_id] = uuid4
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, json=body).status_code, 404)

    def test_gap_check_lists_history_by_plan_version_and_iteration(self):
        from app.module_Gap_Check.models import GapAssessment
        from app.module_planning.models import ResearchPlan

        run, _, approval = self._create_pending_approval()
        _, _, other_approval = self._create_pending_approval()
        first_plan_id = UUID(approval["snapshot"]["plan_id"])
        other_plan_id = UUID(other_approval["snapshot"]["plan_id"])
        second_plan_id = uuid4()
        with Session(self.connection, join_transaction_mode="create_savepoint") as db, db.begin():
            db.add(ResearchPlan(
                id=second_plan_id, run_id=UUID(run["id"]), version=2, subquestions=[],
                criteria={}, queries=[], sources=[],
            ))
            db.flush()
            for plan_id, iteration in (
                (second_plan_id, 1), (first_plan_id, 2), (other_plan_id, 1), (first_plan_id, 1),
            ):
                db.add(GapAssessment(
                    plan_id=plan_id, iteration=iteration, coverage=0.5, missing_evidence=[],
                    contradictions=[], evidence_ids=[], budget_used=1, next_action="return_to_search",
                    reason="Find more evidence.", actor_id=self.caller_id,
                ))

        response = self.client.get(f"/api/v1/runs/{run['id']}/gap-check/assessments")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            [(row["plan_id"], row["iteration"]) for row in response.json()],
            [(str(first_plan_id), 1), (str(first_plan_id), 2), (str(second_plan_id), 1)],
        )

    def test_reading_arxiv_cites_pdf_page_and_hash(self):
        from hashlib import sha256
        from io import BytesIO

        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

        run, _, approval = self._create_pending_approval()
        base = f"/api/v1/runs/{run['id']}"
        response = self.client.post(
            f"/api/v1/approvals/{approval['id']}/decision",
            json={"snapshot_id": approval["snapshot_id"], "decision": "approve"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        europe_pmc = self.enterContext(patch("app.module_search.router.EuropePmcSource")).return_value
        europe_pmc.search.return_value = []
        arxiv = self.enterContext(patch("app.module_search.router.ArxivSource")).return_value
        arxiv.search.return_value = [
            SearchHit(None, "PDF fixture", [], source_record_id="2401.01234v2", arxiv_id="2401.01234"),
        ]
        self.assertEqual(self.client.post(f"{base}/search").status_code, 201)
        candidate, = self.client.get(f"{base}/search/candidates").json()
        screening = f"{base}/screening/candidates/{candidate['id']}/decisions"
        decision = {"decision": "include", "criterion_ids": ["c1"], "reason": "Matches scope"}
        self.assertEqual(self.client.post(screening, json=decision).status_code, 201)

        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        page = writer.add_blank_page(width=200, height=200)
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 10 50 Td (A testable result.) Tj ET")
        page[NameObject("/Contents")] = stream
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({
                NameObject("/F1"): DictionaryObject({
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                }),
            }),
        })
        buffer = BytesIO()
        writer.write(buffer)
        pdf = buffer.getvalue()
        source_url = "https://arxiv.org/pdf/2401.01234v2"
        download = self.enterContext(patch(
            "app.module_Reading.adapters.arxiv.download", return_value=(pdf, source_url),
        ))
        reading = f"{base}/reading/candidates/{candidate['id']}"
        response = self.client.get(f"{reading}/full-text")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["passages"], [
            {"locator": {"kind": "pdf_page", "page": 2}, "text": "A testable result."},
        ])
        self.assertEqual(response.json()["source_hash"], sha256(pdf).hexdigest())
        self.assertEqual(response.json()["source_version"], "v2")
        self.assertEqual(download.call_args.args[0], "https://arxiv.org/pdf/2401.01234")

        request = {"page": 2, "source_hash": sha256(pdf).hexdigest(), "excerpt": "testable result"}
        self.assertEqual(self.client.post(f"{reading}/evidence", json={**request, "paragraph": 1}).status_code, 422)
        self.assertEqual(self.client.post(f"{reading}/evidence", json={**request, "page": 1}).status_code, 409)
        response = self.client.post(f"{reading}/evidence", json=request)
        self.assertEqual(response.status_code, 201, response.text)
        saved = response.json()
        self.assertEqual(saved["locator"], {"kind": "pdf_page", "page": 2})
        self.assertEqual(saved["verification_status"], "source_verified")
        self.assertEqual(saved["source_url"], source_url)
        self.assertEqual(self.client.get(f"{base}/evidence").json(), [saved])

        from app.module_Reading.agent import EvidenceProposal, ReadingProposal

        async def suggest_pdf_page(context):
            self.assertEqual(context.model_dump()["passages"], [{"id": "p1", "text": "A testable result."}])
            proposal = ReadingProposal(evidences=[
                EvidenceProposal(passage_id="p1", excerpt="testable result", subquestion_ids=["sq1"]),
            ])
            return LLMResult(proposal, "test", 0)

        with patch("app.module_Reading.agent.ReadingAgent.propose", side_effect=suggest_pdf_page):
            response = self.client.post(f"{reading}/evidence/agent")
        self.assertEqual(response.status_code, 201, response.text)
        agent_record, = response.json()["evidences"]
        self.assertEqual(agent_record["locator"], {"kind": "pdf_page", "page": 2})
        self.assertEqual(agent_record["source_hash"], sha256(pdf).hexdigest())
        self.assertEqual(agent_record["verification_status"], "source_verified")


    def test_search_reads_history_across_plan_versions(self):
        from app.module_planning.models import ResearchPlan
        from app.module_search import repository as search

        run, _, approval = self._create_pending_approval()
        run_id = UUID(run["id"])
        first_plan_id = UUID(approval["snapshot"]["plan_id"])
        url = f"/api/v1/runs/{run_id}/search"
        for endpoint in ("attempts", "candidates"):
            empty = self.client.get(f"{url}/{endpoint}")
            self.assertEqual(empty.status_code, 200)
            self.assertEqual(empty.json(), [])

        with Session(self.connection, join_transaction_mode="create_savepoint") as db, db.begin():
            second_plan = ResearchPlan(
                run_id=run_id, version=2, subquestions=[], criteria={},
                queries=["Second query"], sources=["arxiv"],
            )
            db.add(second_plan)
            db.flush()
            expected = {first_plan_id, second_plan.id}
            for plan_id in (first_plan_id, second_plan.id):
                attempt = search.insert_attempt(db, plan_id=plan_id, source="arxiv", query="graph")
                search.store_hits(
                    db, attempt=attempt,
                    hits=[SearchHit(None, "Example", [], arxiv_id="2401.01234")],
                )

        for endpoint in ("attempts", "candidates"):
            response = self.client.get(f"{url}/{endpoint}")
            self.assertEqual(response.status_code, 200)
            self.assertEqual({UUID(row["plan_id"]) for row in response.json()}, expected)

        app.dependency_overrides[get_caller_id] = uuid4
        for endpoint in ("attempts", "candidates"):
            self.assertEqual(self.client.get(f"{url}/{endpoint}").status_code, 404)

    def test_search_discards_results_when_approved_plan_changes_during_io(self):
        from app.module_planning.models import ResearchPlan

        run, _, approval = self._create_pending_approval()
        response = self.client.post(
            f"/api/v1/approvals/{approval['id']}/decision",
            json={"snapshot_id": approval["snapshot_id"], "decision": "approve"},
        )
        self.assertEqual(response.status_code, 200, response.text)

        def change_plan(query):
            with Session(self.connection, join_transaction_mode="create_savepoint") as db, db.begin():
                db.add(ResearchPlan(
                    run_id=UUID(run["id"]), version=2, subquestions=[], criteria={},
                    queries=["Changed plan"], sources=["europe_pmc"],
                ))
            return [SearchHit("333", "Stale result", [])]

        source = self.enterContext(patch("app.module_search.router.EuropePmcSource")).return_value
        source.search.side_effect = change_plan
        url = f"/api/v1/runs/{run['id']}/search"
        response = self.client.post(url)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()[0]["status"], "superseded")
        self.assertEqual(self.client.get(f"{url}/candidates").json(), [])
        self.assertEqual(self.client.post(url).status_code, 409)

    def test_a1_decision_is_audited_and_replayable(self):
        run, url, approval = self._create_pending_approval()
        self.assertTrue(approval["is_current"])
        replay = self.client.post(url)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json()["id"], approval["id"])
        decision_url = f"/api/v1/approvals/{approval['id']}/decision"
        body = {"snapshot_id": approval["snapshot_id"], "decision": "approve"}
        self.assertEqual(
            self.client.post(decision_url, json={**body, "snapshot_id": str(uuid4())}).status_code,
            409,
        )
        app.dependency_overrides[get_caller_id] = uuid4
        self.assertEqual(self.client.post(decision_url, json=body).status_code, 404)
        app.dependency_overrides[get_caller_id] = lambda: self.caller_id
        decision = self.client.post(decision_url, json=body)
        self.assertEqual(decision.status_code, 200, decision.text)
        self.assertEqual(decision.json()["status"], "approved")
        self.assertEqual(decision.json()["actor_id"], str(self.caller_id))
        self.assertEqual(self.client.post(decision_url, json=body).json(), decision.json())
        self.assertFalse(self.client.get(url).json()[0]["is_current"])
        self.assertEqual(
            self.client.get(f"/api/v1/runs/{run['id']}").json()["status"], "ready_for_search"
        )
        with Session(self.connection) as db:
            event = db.scalar(select(RunEvent).where(
                RunEvent.run_id == UUID(run["id"]), RunEvent.event_type == "a1_approved",
            ))
            self.assertEqual(event.payload["snapshot_id"], approval["snapshot_id"])

    def test_changed_plan_supersedes_stale_snapshot(self):
        from app.module_planning.models import ResearchPlan

        run, url, approval = self._create_pending_approval()
        with Session(self.connection, join_transaction_mode="create_savepoint") as db, db.begin():
            db.add(ResearchPlan(
                run_id=UUID(run["id"]), version=2, subquestions=["Updated scope?"],
                criteria={}, queries=["Updated scope"], sources=[],
            ))
        decision_url = f"/api/v1/approvals/{approval['id']}/decision"
        self.assertEqual(self.client.post(decision_url, json={
            "snapshot_id": approval["snapshot_id"], "decision": "approve",
        }).status_code, 409)
        self.assertFalse(self.client.get(url).json()[0]["is_current"])
        replacement = self.client.post(url)
        self.assertEqual(replacement.status_code, 201)
        self.assertEqual(replacement.json()["snapshot"]["plan_version"], 2)
        history = {request["id"]: request for request in self.client.get(url).json()}
        self.assertEqual(history[approval["id"]]["status"], "superseded")

    def test_a1_revision_and_rejection_require_a_reason(self):
        for decision, expected in [
            ("request_revision", "plan_revision_requested"), ("reject", "cancelled"),
        ]:
            with self.subTest(decision=decision):
                run, _, approval = self._create_pending_approval()
                url = f"/api/v1/approvals/{approval['id']}/decision"
                body = {"snapshot_id": approval["snapshot_id"], "decision": decision}
                self.assertEqual(self.client.post(url, json=body).status_code, 422)
                response = self.client.post(url, json={**body, "reason": "Scope needs review."})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(
                    self.client.get(f"/api/v1/runs/{run['id']}").json()["status"], expected
                )

    def test_create_and_read_run(self):
        question = "Câu hỏi nghiên cứu mẫu?"
        response = self.client.post("/api/v1/runs", json={"question": f"  {question}  "})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.headers["content-type"], "application/json")

        data = response.json()
        self.assertEqual(
            set(data),
            {"id", "question", "status", "stage", "state_version", "created_at", "updated_at"},
        )
        self.assertIsInstance(data["id"], str)
        UUID(data["id"])
        self.assertEqual(data["question"], question)
        self.assertEqual(data["status"], "created")
        self.assertIsNone(data["stage"])
        self.assertIs(type(data["state_version"]), int)
        self.assertEqual(data["state_version"], 1)
        for field in ("created_at", "updated_at"):
            self.assertIsInstance(data[field], str)
            self.assertIsNotNone(datetime.fromisoformat(data[field]).utcoffset())

        response = self.client.get(f"/api/v1/runs/{data['id']}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), data)

    def test_invalid_question_returns_422(self):
        for body in ({}, {"question": 123}, {"question": "   "}):
            with self.subTest(body=body):
                response = self.client.post("/api/v1/runs", json=body)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["detail"][0]["loc"], ["body", "question"])

    def test_other_owner_gets_404(self):
        response = self.client.post("/api/v1/runs", json={"question": "Câu hỏi mẫu?"})
        self.assertEqual(response.status_code, 201, response.text)
        run_id = response.json()["id"]
        self.caller_id = uuid4()

        response = self.client.get(f"/api/v1/runs/{run_id}")
        self.assertEqual(response.status_code, 404, response.text)
        self.assertEqual(response.json(), {"detail": "Không tìm thấy lượt nghiên cứu."})

    def test_create_and_read_run_with_local_owner(self):
        del app.dependency_overrides[get_caller_id]
        settings = get_settings().model_copy(update={"local_owner_id": self.caller_id})
        app.dependency_overrides[get_settings] = lambda: settings

        response = self.client.post("/api/v1/runs", json={"question": "Câu hỏi local?"})
        self.assertEqual(response.status_code, 201, response.text)
        run = response.json()
        response = self.client.get(f"/api/v1/runs/{run['id']}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), run)

    def test_unauthenticated_request_returns_401(self):
        del app.dependency_overrides[get_caller_id]
        settings = get_settings().model_copy(update={"local_owner_id": None})
        app.dependency_overrides[get_settings] = lambda: settings
        response = self.client.post("/api/v1/runs", json={"question": "Câu hỏi mẫu?"})
        self.assertEqual(response.status_code, 401, response.text)
        self.assertEqual(response.json(), {"detail": "Yêu cầu xác thực."})

    def test_create_and_list_plan_for_run(self):
        question = "Caching ảnh hưởng thế nào đến độ trễ của API?"
        response = self.client.post("/api/v1/runs", json={"question": question})
        self.assertEqual(response.status_code, 201, response.text)
        run_id = UUID(response.json()["id"])
        url = f"/api/v1/runs/{run_id}/plans"

        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), [])

        response = self.client.post(url)
        self.assertEqual(response.status_code, 201, response.text)
        plan = response.json()
        self.assertEqual(
            set(plan),
            {"id", "run_id", "version", "subquestions", "criteria", "queries", "sources", "created_at"},
        )
        UUID(plan["id"])
        self.assertEqual(plan["run_id"], str(run_id))
        self.assertIs(type(plan["version"]), int)
        self.assertEqual(plan["version"], 1)
        self.assertEqual(plan["subquestions"], [{"id": "sq1", "text": question}])
        self.assertEqual(plan["queries"], [
            {"id": "q1", "source": "europe_pmc", "text": question},
            {"id": "q2", "source": "arxiv", "text": question},
        ])
        self.assertEqual(plan["sources"], ["europe_pmc", "arxiv"])
        self.assertEqual(plan["criteria"], [
            {"id": "c1", "kind": "inclusion", "text": "Reports relevant methods and results"},
        ])
        self.assertIsNotNone(datetime.fromisoformat(plan["created_at"]).utcoffset())

        response = self.client.post(url)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), plan)
        self.assertEqual(self.client.get(url).json(), [plan])

        run = self.client.get(f"/api/v1/runs/{run_id}").json()
        self.assertEqual(run["status"], "pending_a1")
        self.assertEqual(run["stage"], "planning")
        self.assertEqual(run["state_version"], 2)

        with Session(self.connection, join_transaction_mode="create_savepoint") as db:
            events = db.scalars(
                select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.sequence)
            ).all()
            self.assertEqual(
                [(event.sequence, event.event_type) for event in events],
                [(1, "run_created"), (2, "plan_created")],
            )
            self.assertEqual(events[-1].actor_id, self.caller_id)
            self.assertEqual(events[-1].payload, {"plan_version": 1})

    def test_plan_agent_persists_proposal_for_a1_and_reuses_saved_plan(self):
        calls = []
        proposal = {
            "subquestions": ["How does caching affect API latency?"],
            "criteria": {
                "objective": "Compare latency with and without caching",
                "scope": "API performance studies",
                "inclusion": ["Reports API latency"],
                "exclusion": ["Does not report measurements"],
            },
            "queries": [" API caching latency "],
            "sources": ["arxiv"],
        }

        class FakeLLM:
            async def generate(self, request, output_type):
                calls.append(json.loads(request.data))
                return LLMResult(output_type.model_validate(proposal), "test", 0)

        question = "How does caching affect latency?"
        run = self.client.post("/api/v1/runs", json={"question": question}).json()
        run_url = f"/api/v1/runs/{run['id']}"
        with patch.object(app.state, "llm", FakeLLM()):
            created = self.client.post(f"{run_url}/plans")
            repeated = self.client.post(f"{run_url}/plans")

        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        plan = created.json()
        self.assertEqual(repeated.json(), plan)
        self.assertEqual(self.client.get(f"{run_url}/plans").json(), [plan])
        self.assertEqual(plan["queries"], [{"id": "q1", "source": "arxiv", "text": "API caching latency"}])
        self.assertEqual(plan["sources"], ["arxiv"])
        self.assertEqual(plan["criteria"], [
            {"id": "c1", "kind": "inclusion", "text": proposal["criteria"]["inclusion"][0]},
            {"id": "c2", "kind": "exclusion", "text": proposal["criteria"]["exclusion"][0]},
        ])
        self.assertEqual(plan["subquestions"], [{"id": "sq1", "text": proposal["subquestions"][0]}])
        from app.module_planning.models import ResearchPlan
        with Session(self.connection, join_transaction_mode="create_savepoint") as db:
            stored = db.get_one(ResearchPlan, UUID(plan["id"]))
            for key in ("subquestions", "criteria", "queries"):
                self.assertEqual(getattr(stored, key), plan[key])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["question"], question)
        self.assertIn("arxiv", calls[0]["supported_sources"])
        self.assertEqual(self.client.get(run_url).json()["status"], "pending_a1")
        approval = self.client.post(f"{run_url}/approvals")
        self.assertEqual(approval.status_code, 201, approval.text)

    def test_legacy_plan_keeps_snapshot_and_screening_criterion_ids(self):
        from app.module_planning.models import ResearchPlan

        run = self.client.post("/api/v1/runs", json={"question": "Prior plan without item IDs"}).json()
        run_url = f"/api/v1/runs/{run['id']}"
        created = self.client.post(f"{run_url}/plans")
        self.assertEqual(created.status_code, 201, created.text)
        plan_id = UUID(created.json()["id"])
        with Session(self.connection, join_transaction_mode="create_savepoint") as db, db.begin():
            row = db.get_one(ResearchPlan, plan_id)
            row.subquestions = ["Legacy subquestion"]
            row.criteria = {"inclusion": ["Legacy inclusion"], "objective": "Legacy objective"}
            row.queries = ["Legacy query"]

        approval_response = self.client.post(f"{run_url}/approvals")
        self.assertEqual(approval_response.status_code, 201, approval_response.text)
        approval = approval_response.json()
        decision = self.client.post(
            f"/api/v1/approvals/{approval['id']}/decision",
            json={"snapshot_id": approval["snapshot_id"], "decision": "approve"},
        )
        self.assertEqual(decision.status_code, 200, decision.text)
        criteria = self.client.get(f"{run_url}/screening/criteria")
        self.assertEqual(criteria.status_code, 200, criteria.text)
        self.assertEqual(criteria.json()["criteria"], {"inclusion:1": "Legacy inclusion"})
        self.assertEqual(self.client.get(f"{run_url}/plans").json()[0]["queries"], ["Legacy query"])

    def test_plan_api_requires_llm_for_new_plan_but_returns_existing_plan(self):
        first_run = self.client.post("/api/v1/runs", json={"question": "How does caching affect latency?"})
        first_plan_url = f"/api/v1/runs/{first_run.json()['id']}/plans"
        saved = self.client.post(first_plan_url)
        self.assertEqual(saved.status_code, 201, saved.text)

        second_run = self.client.post("/api/v1/runs", json={"question": "How do indexes affect latency?"}).json()
        second_run_url = f"/api/v1/runs/{second_run['id']}"
        with patch.object(app.state, "llm", None):
            unavailable = self.client.post(f"{second_run_url}/plans")
            self.assertEqual(unavailable.status_code, 503, unavailable.text)
            self.assertEqual(unavailable.json(), {"detail": "planning_llm_unavailable"})
            self.assertEqual(self.client.get(f"{second_run_url}/plans").json(), [])
            self.assertEqual(self.client.get(second_run_url).json(), second_run)

            existing = self.client.post(first_plan_url)
            self.assertEqual(existing.status_code, 200, existing.text)
            self.assertEqual(existing.json(), saved.json())

    def test_plan_agent_rejects_unsupported_source_without_writing(self):
        class FakeLLM:
            async def generate(self, request, output_type):
                proposal = output_type.model_validate({
                    "subquestions": ["How does caching affect latency?"],
                    "criteria": {
                        "objective": "Measure latency",
                        "scope": "API studies",
                        "inclusion": ["Reports API latency"],
                    },
                    "queries": ["API caching latency"],
                    "sources": ["unsupported"],
                })
                return LLMResult(proposal, "test", 0)

        run = self.client.post("/api/v1/runs", json={"question": "How does caching affect latency?"}).json()
        run_url = f"/api/v1/runs/{run['id']}"
        with patch.object(app.state, "llm", FakeLLM()):
            response = self.client.post(f"{run_url}/plans")

        self.assertEqual(response.status_code, 502, response.text)
        self.assertEqual(response.json(), {"detail": "planning_proposal_rejected"})
        self.assertEqual(self.client.get(f"{run_url}/plans").json(), [])
        self.assertEqual(self.client.get(run_url).json(), run)

    def test_plan_api_hides_runs_from_other_owners(self):
        response = self.client.post("/api/v1/runs", json={"question": "Câu hỏi mẫu?"})
        self.assertEqual(response.status_code, 201, response.text)
        url = f"/api/v1/runs/{response.json()['id']}/plans"
        self.assertEqual(self.client.post(url).status_code, 201)
        self.caller_id = uuid4()
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url).status_code, 404)

    def test_plan_is_rolled_back_when_run_cannot_enter_planning(self):
        response = self.client.post("/api/v1/runs", json={"question": "Câu hỏi mẫu?"})
        self.assertEqual(response.status_code, 201, response.text)
        run_id = UUID(response.json()["id"])
        with Session(self.connection, join_transaction_mode="create_savepoint") as db, db.begin():
            db.get_one(ResearchRun, run_id).status = "searching"

        url = f"/api/v1/runs/{run_id}/plans"
        response = self.client.post(url)
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.client.get(url).json(), [])
        self.assertEqual(self.client.get(f"/api/v1/runs/{run_id}").json()["status"], "searching")

    def test_event_failure_rolls_back_plan_and_run_update(self):
        response = self.client.post("/api/v1/runs", json={"question": "Câu hỏi mẫu?"})
        self.assertEqual(response.status_code, 201, response.text)
        run = response.json()
        url = f"/api/v1/runs/{run['id']}/plans"

        def invalid_event(**fields):
            return RunEvent(**(fields | {"sequence": 0}))

        with patch("app.module_runs.repository.RunEvent") as event_model:
            event_model.sequence = RunEvent.sequence
            event_model.run_id = RunEvent.run_id
            event_model.side_effect = invalid_event
            with TestClient(app, raise_server_exceptions=False) as client:
                self.assertEqual(client.post(url).status_code, 500)

        self.assertEqual(self.client.get(url).json(), [])
        self.assertEqual(self.client.get(f"/api/v1/runs/{run['id']}").json(), run)
        self.assertEqual(self.client.post(url).status_code, 201)
