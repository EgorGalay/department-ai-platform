import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from department_ai.bootstrap import create_app
from department_ai.infrastructure.database.session import get_db_session
from department_ai.modules.education.application.cards import build_cards
from department_ai.modules.identity.presentation.dependencies import get_current_user
from department_ai.modules.knowledge.infrastructure.service import KnowledgeService

ORG, FIRST, SECOND = uuid4(), uuid4(), uuid4()
TEXT = "Вектор — это направленный отрезок на плоскости."
CARDS = f"/api/v1/education/{ORG}/cards"
COMPARE = f"/api/v1/research/{ORG}/compare"
BODY = {"topic": "вектор", "document_id": str(FIRST)}
PAIR = {**BODY, "second_document_id": str(SECOND)}


@pytest.fixture
def workshop(monkeypatch):
    app = create_app()
    db = Mock()
    db.get.return_value = SimpleNamespace(organization_id=ORG)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=uuid4())
    app.dependency_overrides[get_db_session] = lambda: db
    embed = Mock(return_value=[[0.1]])
    monkeypatch.setattr(KnowledgeService, "embed", embed)
    monkeypatch.setattr(KnowledgeService, "ensure_collection", Mock())

    def query(url, data, method):
        conditions = json.loads(data)["filter"]["must"]
        filters = {entry["key"]: entry["match"]["value"] for entry in conditions}
        assert filters["organization_id"] == str(ORG)
        assert filters["document_id"] in {str(FIRST), str(SECOND)}
        payload = {**filters, "text": TEXT, "chunk_index": 7}
        points = [
            {"score": 0.99, "payload": {**payload, "organization_id": str(uuid4())}},
            {"score": 0.98, "payload": {**payload, "document_id": str(uuid4())}},
            {"score": 0.9 if filters["document_id"] == str(FIRST) else 0.1, "payload": payload},
        ]
        return {"result": {"points": points}}

    monkeypatch.setattr(KnowledgeService, "_request", staticmethod(query))
    return TestClient(app), db, embed


def test_cards_are_verbatim_and_deduplicated(workshop):
    client, _, _ = workshop
    response = client.post(CARDS, json=BODY)
    assert response.status_code == 200
    (card,) = response.json()
    assert card["chunk_index"] == 7
    assert card["answer"] == TEXT
    assert "Вектор" not in card["question"]
    assert len(build_cards([(1, TEXT), (2, TEXT)])) == 1
    assert not build_cards([(1, TEXT[:-1])])


def test_comparison_keeps_empty_column_and_embeds_once(workshop):
    client, _, embed = workshop
    assert client.post(COMPARE, json=PAIR).json() == [[{"text": TEXT, "chunk_index": 7}], []]
    embed.assert_called_once_with(["вектор"])


def test_reject_invalid_requests_before_embedding(workshop):
    client, db, embed = workshop
    assert client.post(CARDS, json={**BODY, "topic": " "}).status_code == 422
    assert client.post(COMPARE, json={**PAIR, "second_document_id": str(FIRST)}).status_code == 422
    db.get.side_effect = [
        True,
        SimpleNamespace(organization_id=ORG),
        SimpleNamespace(organization_id=uuid4()),
        None,
    ]
    assert client.post(COMPARE, json=PAIR).status_code == 404
    assert client.post(CARDS, json=BODY).status_code == 403
    embed.assert_not_called()


def test_unavailable_search(workshop):
    client, _, embed = workshop
    embed.side_effect = TimeoutError()
    assert client.post(CARDS, json=BODY).status_code == 503


def test_cards_avoid_dependent_sentences():
    definition = "Вымышленный термин «люменовый маяк» обозначает условный алгоритм поиска."
    details = "Его контрольный цвет — бирюзовый, а контрольное число — 47."
    cards = build_cards([(1, definition + " " + details)])
    assert [card.answer for card in cards] == [definition]
    assert not build_cards([(2, "В этой версии контрольный цвет — янтарный, а число — 83.")])
