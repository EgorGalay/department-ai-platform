import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from department_ai.bootstrap import create_app
from department_ai.infrastructure.database.session import get_db_session
from department_ai.modules.ai_assistant.presentation import router
from department_ai.modules.identity.presentation.dependencies import get_current_user
from department_ai.modules.knowledge import evaluate
from department_ai.modules.knowledge.infrastructure.service import KnowledgeService


@pytest.fixture
def chat(monkeypatch):
    app = create_app()
    db = Mock()
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid4())
    monkeypatch.setattr(KnowledgeService, "search", Mock(side_effect=TimeoutError()))
    return TestClient(app), db


def test_documents_outage_does_not_save_empty_turn(chat):
    client, db = chat
    response = client.post(
        "/api/v1/ai/chat", json={"organization_id": str(uuid4()), "message": "Q"}
    )
    assert response.status_code == 503
    db.add.assert_not_called()


def test_combined_outage_saved_and_visible(chat, monkeypatch):
    client, db = chat
    stream = io.BytesIO(b'{"message":{"content":"answer"},"done":true}\n')
    monkeypatch.setattr(router, "urlopen", Mock(return_value=stream))
    response = client.post(
        "/api/v1/ai/chat",
        json={"organization_id": str(uuid4()), "message": "Q", "allow_model_knowledge": True},
    )
    assert response.status_code == 200
    saved = db.add.call_args.args[0]
    assert saved.content.startswith("Поиск по документам недоступен")
    assert saved.content.endswith("answer")
    assert saved.sources == []
    assert "Поиск по документам недоступен" in response.text


def test_no_matching_documents_is_not_an_outage(chat, monkeypatch):
    client, db = chat
    monkeypatch.setattr(KnowledgeService, "search", Mock(return_value=[]))
    response = client.post(
        "/api/v1/ai/chat", json={"organization_id": str(uuid4()), "message": "Q"}
    )
    assert response.status_code == 200
    assert "не найдены" in db.add.call_args.args[0].content


def test_replay_without_network(monkeypatch, tmp_path, capsys):
    org = uuid4()
    csv = Path(__file__).resolve().parents[3] / "docs/development/rag-evaluation.csv"
    monkeypatch.setattr(sys, "stdin", io.StringIO(csv.read_text(encoding="utf8")))
    monkeypatch.setattr(sys, "argv", ["evaluate", "--collect", str(org)])

    def search(self, organization, query, subject):
        return [
            {
                "payload": {
                    "subject": subject,
                    "organization_id": str(organization),
                    "filename": "АГ11.doc",
                    "text": "secret",
                    "chunk_index": 1,
                },
                "score": 0.5,
            }
        ]

    monkeypatch.setattr(KnowledgeService, "search", search)
    evaluate.main()
    data = capsys.readouterr().out
    assert "secret" not in data and str(org) not in data
    assert len(json.loads(data)) == 6
    output = tmp_path / "results.json"
    output.write_text(data, encoding="utf8")
    monkeypatch.setattr(KnowledgeService, "search", Mock(side_effect=AssertionError()))
    for threshold, hits, empty in [("0.5", "2/4", "0/2"), ("0.51", "0/4", "2/2")]:
        monkeypatch.setattr(
            sys, "argv", ["evaluate", "--replay", str(output), "--threshold", threshold]
        )
        evaluate.main()
        report = capsys.readouterr().out
        assert f"Hit@5: {hits}" in report and f"пустые выдачи: {empty}" in report


@pytest.mark.parametrize(("ending", "expected"), [
    (b'{"done":true,"done_reason":"length"}', "limited"),
    (b'{"done":true}', "ok"),
    (b"", "error"),
])
def test_chat_metrics(chat, monkeypatch, caplog, ending, expected):
    from department_ai.core.chat_stats import summarize

    caplog.set_level("INFO", logger="uvicorn.error.requests")
    client, _ = chat
    stream = io.BytesIO(b'{"message":{"content":"private"}}\n' + ending)
    monkeypatch.setattr(router, "urlopen", Mock(return_value=stream))
    response = client.post(
        "/api/v1/ai/chat",
        json={"organization_id": str(uuid4()), "message": "private", "allow_model_knowledge": True},
    )
    assert response.status_code == 200
    lines = [r.message for r in caplog.records if r.name == "uvicorn.error.requests"]
    assert "private" not in str(lines)
    stats = summarize(["noise", "INFO: " + lines[0]])["combined"]
    assert stats["outcomes"] == {expected: 1}
    if expected == "error":
        assert stats["duration_ms"] is None
    else:
        assert 0 <= stats["first_text_ms"]["p50"] <= stats["duration_ms"]["p95"]


def test_latency_excludes_missing_documents_and_errors():
    from department_ai.core.chat_stats import summarize

    rows = [
        json.dumps(dict(chat_mode="documents", duration_ms=i, outcome="ok"))
        for i in range(20, 0, -1)
    ]
    rows.append('{"chat_mode":"documents","duration_ms":999,"outcome":"no_match"}')
    rows.append('{"chat_mode":"documents","duration_ms":999,"outcome":"error"}')
    stats = summarize(rows)
    assert stats["documents"]["duration_ms"] == {"p50": 10, "p95": 19}
    assert stats["documents"]["requests"] == 22
    assert stats["combined"]["requests"] == 0


@pytest.mark.parametrize("combined", [False, True])
def test_local_help_does_not_query_model_or_documents(chat, monkeypatch, combined):
    client, db = chat
    search = Mock(side_effect=AssertionError())
    model = Mock(side_effect=AssertionError())
    monkeypatch.setattr(KnowledgeService, "search", search)
    monkeypatch.setattr(router, "urlopen", model)
    response = client.post("/api/v1/ai/chat", json={
        "organization_id": str(uuid4()), "message": "Что ты можешь?",
        "allow_model_knowledge": combined,
    })
    assert response.status_code == 200 and "учебный помощник" in response.text
    assert db.add.call_args.args[0].sources == []
    search.assert_not_called()
    model.assert_not_called()


def test_definition_ranking_and_word_boundaries():
    from department_ai.modules.knowledge.infrastructure.service import rank_definitions

    unrelated = {"payload": {"text": "Рекуррентная нейронная сеть (LSTM)."}}
    match = {"payload": {"text": "CNN обрабатывает изображения."}}
    query = "Что такое свёрточная нейронная сеть?"
    assert rank_definitions(query, [unrelated, match]) == [match]
    assert not rank_definitions(query, [unrelated])
    words = [f"слово{i}" for i in range(500)]
    chunks = KnowledgeService(router.get_settings()).split_text( " ".join(words))
    assert len(chunks) > 1 and all(len(c) <= 1200 for c in chunks)
    assert {word for c in chunks for word in c.split()} == set(words)
