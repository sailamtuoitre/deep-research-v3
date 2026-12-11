from datetime import datetime
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import engine, get_db
from app.main import app
from app.module_runs.models import ResearchRun, RunEvent
from app.module_runs.router import get_caller_id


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
        self.client = self.enterContext(TestClient(app))

    def _create_pending_approval(self):
        run = self.client.post("/api/v1/runs", json={"question": "Review this plan?"}).json()
        plan_url = f"/api/v1/runs/{run['id']}/plans"
        self.assertEqual(self.client.post(plan_url).status_code, 201)
        url = f"/api/v1/runs/{run['id']}/approvals"
        response = self.client.post(url)
        self.assertEqual(response.status_code, 201, response.text)
        return run, url, response.json()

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
        self.assertEqual(plan["subquestions"], [question])
        self.assertEqual(plan["queries"], [question])
        self.assertEqual(plan["sources"], [])
        self.assertIn(question, plan["criteria"]["objective"])
        self.assertTrue(plan["criteria"]["scope"])
        self.assertTrue(plan["criteria"]["inclusion"])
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
