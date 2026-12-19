import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from department_ai.bootstrap import create_app
from department_ai.core.config.settings import Settings, get_settings
from department_ai.infrastructure.database.base import Base
from department_ai.infrastructure.database.session import get_db_session
from department_ai.modules.document_ai.infrastructure.raw_text_docx_builder import (
    RawTextDocxBuilder,
)
from department_ai.modules.identity.infrastructure.models import (
    Organization,
    OrganizationMembership,
    User,
)
from department_ai.modules.identity.infrastructure.security import hash_password
from department_ai.modules.knowledge.infrastructure.local import knowledge_service

ORG, OTHER = uuid4(), uuid4()
URL = f"/api/v1/knowledge/{ORG}/documents"
TEXT = "Вектор — это направленный отрезок на плоскости."


@pytest.fixture
def local(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("The offline backend attempted an external request")

    monkeypatch.setattr("urllib.request.OpenerDirector.open", fail)
    url = f"sqlite:///{(tmp_path / 'offline.db').as_posix()}"
    settings = Settings(
        _env_file=None, database_url=url, offline_mode=True, environment="development"
    )
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    password = "local-test-only"
    with Session(engine) as db:
        user = User(
            email="local@example.org", full_name="Admin", password_hash=hash_password(password)
        )
        db.add_all([user, Organization(id=ORG, slug="local", name="Local")])
        db.flush()
        db.add(OrganizationMembership(user_id=user.id, organization_id=ORG, role="admin"))
        db.commit()

    def session():
        with Session(engine, expire_on_commit=False) as db:
            yield db

    app = create_app(settings)
    app.dependency_overrides[get_db_session] = session
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as client:
        token = client.post(
            "/api/v1/auth/token", data={"username": "local@example.org", "password": password}
        )
        client.headers["Authorization"] = "Bearer " + token.json()["access_token"]
        yield client
    engine.dispose()


def upload(client, name, body, subject, replace=None):
    data = {"subject": subject}
    if replace:
        data["replace_id"] = replace
    content = RawTextDocxBuilder().build(text="ВВЕДЕНИЕ\n" + body, title="Материалы")
    result = client.post(URL, files={"file": (name, content)}, data=data)
    assert result.status_code == 201, result.text
    return result.json()["id"]


def ask(client, query="Что такое вектор?"):
    result = client.post(
        "/api/v1/ai/chat", json={"organization_id": str(ORG), "message": query, "subject": "АГ"}
    )
    assert result.status_code == 200
    events = [json.loads(line[5:]) for line in result.text.splitlines() if line.startswith("data:")]
    return events[-1]


def test_local_document_lifecycle(local):
    assert local.get("/api/v1/auth/me").json()["offline_mode"]
    first = upload(local, "АГ.docx", TEXT, "АГ")
    second = upload(local, "ИЭ.docx", "Вектор данных. Триггер имеет два состояния.", "ИЭ")
    result = ask(local)
    assert result["sources"] and all(s["filename"] == "АГ.docx" for s in result["sources"])
    history = local.get("/api/v1/ai/conversations/" + result["conversation_id"] + "/messages")
    assert history.json()[-1]["sources"] == result["sources"]
    body = {"topic": "вектор", "document_id": first}
    cards = local.post(f"/api/v1/education/{ORG}/cards", json=body)
    assert TEXT in cards.json()[0]["answer"]
    comparison = local.post(
        f"/api/v1/research/{ORG}/compare", json={**body, "second_document_id": second}
    )
    assert TEXT in comparison.json()[0][0]["text"]
    assert "Триггер" in comparison.json()[1][0]["text"]
    replacement = upload(local, "АГ2.docx", "Матрица состоит из чисел.", "АГ", first)
    assert ask(local)["sources"] == []
    assert ask(local, "матрица")["sources"][0]["filename"] == "АГ2.docx"
    assert local.delete(URL + "/" + replacement).status_code == 204
    assert ask(local, "матрица")["sources"] == []


def test_offline_boundaries(local):
    assert (
        local.post(
            "/api/v1/ai/chat",
            json={"organization_id": str(ORG), "message": "test", "allow_model_knowledge": True},
        ).status_code
        == 409
    )
    assert local.get(f"/api/v1/administration/{ORG}/diagnostics").json()[0]["name"] == "SQLite"
    assert local.get(f"/api/v1/knowledge/{OTHER}/documents").status_code == 403
    assert ask(local, '" OR *')["sources"] == []
    with pytest.raises(ValueError):
        Settings(_env_file=None, offline_mode=True, database_url="postgresql://localhost/test")


def test_local_search_scoping_and_rollback():
    url = "sqlite:///:memory:"
    settings = Settings(
        _env_file=None, database_url=url, offline_mode=True, environment="development"
    )
    with Session(create_engine(url)) as db:
        service = knowledge_service(settings, db)
        service.index_document(uuid4(), OTHER, "other.doc", "АГ", [TEXT])
        db.commit()
        assert service.search(ORG, "вектор") == []
        service.index_document(uuid4(), ORG, "mine.doc", "АГ", [TEXT])
        assert len(service.search(ORG, "ВЕКТОР")) == 1
        db.rollback()
        assert service.search(ORG, "вектор") == []


def test_chat_stats_are_recent_and_scoped(local, monkeypatch):
    from department_ai.core import chat_stats

    monkeypatch.setattr(chat_stats, "monotonic", lambda: 100)
    ask(local, "private")
    url = f"/api/v1/administration/{ORG}/chat-stats"
    assert local.get(f"/api/v1/administration/{OTHER}/chat-stats").status_code == 403
    local.app.state.chats.add(
        OTHER, {"chat_mode": "documents", "outcome": "ok", "duration_ms": 42}
    )
    response = local.get(url)
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["documents"]["outcomes"] == {"no_match": 1}
    assert "private" not in response.text
    monkeypatch.setattr(chat_stats, "monotonic", lambda: 3701)
    assert local.get(url).json()["documents"]["requests"] == 0


def test_partial_replacement_and_cleanup_failure(local, monkeypatch):
    from department_ai.modules.knowledge.infrastructure.service import KnowledgeService

    settings = local.app.dependency_overrides[get_settings]()
    online = settings.model_copy(update={"offline_mode": False})
    local.app.dependency_overrides[get_settings] = lambda: online
    written, removed, allowed = [], [], []

    def request(self, url, data=None, method=None):
        if method == "PUT":
            written.append(json.loads(data)["points"][0]["payload"]["document_id"])
            if len(written) == 4:
                raise TimeoutError()
        elif "/points/delete" in url:
            removed.append(json.loads(data)["filter"]["must"][1]["match"]["value"])
            raise TimeoutError()
        elif "/points/query" in url:
            allowed.append(json.loads(data)["filter"]["must"][1]["match"]["any"])
            return {"result": {"points": []}}
        return {}

    monkeypatch.setattr(KnowledgeService, "_request", request)
    monkeypatch.setattr(KnowledgeService, "embed", lambda self, texts: [[1.0]] * len(texts))
    monkeypatch.setattr(KnowledgeService, "split_text", lambda self, text: [TEXT] * 33)
    first = upload(local, "first.docx", TEXT, "AG")
    content = RawTextDocxBuilder().build(text=TEXT, title="test")
    failed = local.post(
        URL, files={"file": ("bad.docx", content)}, data={"subject": "AG", "replace_id": first}
    )
    assert failed.status_code == 503
    assert removed == [written[2]]
    assert [row["id"] for row in local.get(URL).json()] == [first]
    second = upload(local, "second.docx", TEXT, "AG", first)
    assert removed == [written[2], first]
    assert [row["id"] for row in local.get(URL).json()] == [second]
    for session in local.app.dependency_overrides[get_db_session]():
        service = knowledge_service(online, session)
        service.search(ORG, "query", "AG")
        service.search(OTHER, "query")
        service.search(ORG, "query", "different")
    assert allowed == [[second]]

    from uuid import UUID

    from department_ai.modules.knowledge.infrastructure import cleanup
    from department_ai.modules.knowledge.infrastructure.models import VectorCleanup

    # Simulate a stale task after restoring the database.
    for session in local.app.dependency_overrides[get_db_session]():
        session.add(VectorCleanup(organization_id=ORG, document_id=UUID(second)))
        session.commit()
        assert cleanup.process_one(session, service)
        assert not cleanup.process_one(session, service)
    assert removed == [written[2], first]

    # Restart with a fresh session and a recovered vector store.
    monkeypatch.setattr(cleanup, "time", lambda: 10**10)
    retried = []

    def recovered(self, organization_id, document_id):
        assert organization_id == ORG
        retried.append(str(document_id))

    monkeypatch.setattr(KnowledgeService, "delete_document", recovered)
    for session in local.app.dependency_overrides[get_db_session]():
        service = knowledge_service(online, session)
        assert cleanup.process_one(session, service)
        assert cleanup.process_one(session, service)
        assert not cleanup.process_one(session, service)
    assert sorted(retried) == sorted([written[2], first])


def test_commit_failure_preserves_previous_vectors(local, monkeypatch):
    from unittest.mock import Mock

    from department_ai.modules.knowledge.infrastructure.service import KnowledgeService

    first = upload(local, "first.docx", TEXT, "AG")
    settings = local.app.dependency_overrides[get_settings]()
    online = settings.model_copy(update={"offline_mode": False})
    local.app.dependency_overrides[get_settings] = lambda: online
    cleanup = Mock()
    index = Mock()
    monkeypatch.setattr(KnowledgeService, "index_document", index)
    monkeypatch.setattr(KnowledgeService, "delete_document", cleanup)
    monkeypatch.setattr(Session, "commit", Mock(side_effect=OSError()))
    content = RawTextDocxBuilder().build(text=TEXT, title="test")
    failed = local.post(
        URL, files={"file": ("new.docx", content)}, data={"subject": "AG", "replace_id": first}
    )
    assert failed.status_code == 503
    index.assert_called_once()
    cleanup.assert_not_called()
    assert [row["id"] for row in local.get(URL).json()] == [first]
