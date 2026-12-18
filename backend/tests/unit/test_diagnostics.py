import io
import json
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from department_ai.bootstrap import create_app
from department_ai.core.config.settings import Settings, get_settings
from department_ai.infrastructure.database.session import get_db_session
from department_ai.modules.administration.infrastructure import diagnostics
from department_ai.modules.identity.presentation.dependencies import get_current_user

PATH = f"/api/v1/administration/{uuid4()}/diagnostics"


@pytest.fixture
def admin_client(monkeypatch):
    app = create_app()
    db = Mock()
    db.get.return_value = SimpleNamespace(role="admin")
    settings = Settings(
        _env_file=None, ollama_model="qwen3:8b", embedding_model="bge-m3", embedding_dimensions=1024
    )
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid4())
    app.dependency_overrides[get_settings] = lambda: settings
    request = Mock()
    monkeypatch.setattr(diagnostics, "urlopen", request)
    return TestClient(app), db, request


def response(data):
    return io.BytesIO(json.dumps(data).encode())


def collection(size=1024, state="green"):
    return response(
        {"result": {"status": state, "config": {"params": {"vectors": {"size": size}}}}}
    )


@pytest.mark.parametrize("role", ["student", "teacher", None])
def test_admin_only(admin_client, role):
    client, db, request = admin_client
    db.get.return_value = SimpleNamespace(role=role) if role else None
    assert client.get(PATH).status_code == 403
    request.assert_not_called()


def test_inventory_is_read_only(admin_client):
    client, _, request = admin_client
    request.side_effect = [
        response({"models": [{"name": "qwen3:8b"}, {"name": "bge-m3:latest"}]}),
        collection(),
    ]
    result = client.get(PATH)
    assert result.headers["cache-control"] == "no-store"
    assert [item["status"] for item in result.json()] == ["ok", "ok", "ok"]
    calls = request.call_args_list
    assert calls[0].args[0].endswith("/api/tags")
    assert calls[1].args[0].endswith("/collections/department_knowledge")
    assert all(call.kwargs["timeout"] == 3 for call in calls)


def test_model_missing_and_dimension_mismatch(admin_client):
    client, _, request = admin_client
    request.side_effect = [response({"models": [{"name": "qwen3:8b"}]}), collection(768)]
    result = client.get(PATH).json()
    assert [item["status"] for item in result] == ["ok", "error", "error"]
    assert "bge-m3" in result[1]["detail"]
    assert "768" in result[2]["detail"] and "1024" in result[2]["detail"]


def test_independent_failures_do_not_leak_addresses(admin_client):
    client, _, request = admin_client
    request.side_effect = [TimeoutError("private-host"), collection(state="yellow")]
    result = client.get(PATH)
    assert [item["status"] for item in result.json()] == ["error", "warning"]
    assert "private-host" not in result.text
    request.side_effect = [response({}), HTTPError("private-host", 404, "missing", {}, None)]
    assert "не создана" in client.get(PATH).json()[-1]["detail"]
    assert client.get("/api/v1/health").json() == {"status": "ok"}
