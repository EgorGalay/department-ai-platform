from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError
from uuid import uuid4
from zipfile import ZipFile

from fastapi.testclient import TestClient

from department_ai.bootstrap import create_app
from department_ai.core.config.settings import Settings
from department_ai.infrastructure.database.session import get_db_session
from department_ai.modules.identity.presentation.dependencies import get_current_user
from department_ai.modules.knowledge.infrastructure.service import KnowledgeService


def test_concurrent_uploads_preserve_health_and_limit_work(monkeypatch):
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid4())

    def session():
        db = Mock()
        db.get.return_value = SimpleNamespace(role="teacher")

        def save(doc):
            doc.id = uuid4()
            doc.created_at = datetime.now(UTC)

        db.add.side_effect = save
        return db

    app.dependency_overrides[get_db_session] = session
    started = [Event(), Event()]
    release = Event()

    def index(self, document_id, organization_id, filename, subject, chunks):
        started[int(subject)].set()
        assert release.wait(8)

    monkeypatch.setattr(KnowledgeService, "index_document", index)
    monkeypatch.setattr(KnowledgeService, "read_doc", lambda self, content: "Текст лекции")
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=2) as pool:

        def upload(number):
            return client.post(
                f"/api/v1/knowledge/{uuid4()}/documents",
                files={"file": ("lecture.doc", b"data")},
                data={"subject": str(number)},
            )

        uploads = [pool.submit(upload, number) for number in range(2)]
        try:
            assert all(event.wait(3) for event in started)
            assert client.get("/api/v1/health").status_code == 200
            blocked = upload(2)
            assert blocked.status_code == 429
            assert blocked.headers["Retry-After"] == "5"
        finally:
            release.set()
        assert [job.result().status_code for job in uploads] == [201, 201]
        assert upload(0).status_code == 201


def test_format_and_reupload_word():
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid4())
    with TestClient(app) as client:
        doc = client.post(
            "/api/v1/documents/format-text",
            data={"title": "Тема"},
            files={"file": ("start.txt", "ВВЕДЕНИЕ\nТекст учебной работы.".encode())},
        )
        assert doc.status_code == 200
        result = client.post("/api/v1/documents/format", files={"file": ("work.docx", doc.content)})
        assert result.status_code == 200
        with ZipFile(BytesIO(result.content)) as archive:
            assert "Текст учебной работы." in archive.read("word/document.xml").decode()


def test_first_collection_creation_race(monkeypatch):
    service = KnowledgeService(Settings(_env_file=None))
    request = Mock(
        side_effect=[HTTPError("url", 404, "", {}, None), HTTPError("url", 409, "", {}, None), {}]
    )
    monkeypatch.setattr(service, "_request", request)
    service.ensure_collection()
    assert request.call_count == 3
    assert request.call_args_list[0] == request.call_args_list[2]
