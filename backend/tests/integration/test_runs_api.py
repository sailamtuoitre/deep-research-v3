from datetime import datetime
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import engine, get_db
from app.main import app
from app.module_runs.router import get_caller_id


class RunsApiTest(TestCase):
    def setUp(self):
        self.caller_id = uuid4()
        self.enterContext(patch.dict(app.dependency_overrides))

        connection = self.enterContext(engine.connect())
        transaction = connection.begin()
        self.addCleanup(transaction.rollback)

        def test_db():
            # Mỗi request có session riêng. Rollback bên ngoài dọn dữ liệu test.
            with Session(connection, join_transaction_mode="create_savepoint") as db:
                yield db

        app.dependency_overrides[get_db] = test_db
        app.dependency_overrides[get_caller_id] = lambda: self.caller_id
        self.client = self.enterContext(TestClient(app))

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
