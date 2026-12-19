import io
import json
from uuid import uuid4, uuid5

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from department_ai.infrastructure.database.base import Base
from department_ai.modules.identity.infrastructure.models import Organization
from department_ai.modules.knowledge import audit
from department_ai.modules.knowledge.infrastructure.models import KnowledgeDocument, VectorCleanup


@pytest.fixture
def index(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(audit, "SessionLocal", sessions)
    monkeypatch.setattr(
        audit, "settings", audit.settings.model_copy(update={"offline_mode": False})
    )
    org = uuid4()
    doc = KnowledgeDocument(
        id=uuid4(), organization_id=org, subject="secret", filename="private.doc", chunk_count=2
    )
    with sessions.begin() as db:
        db.add(Organization(id=org, name="One", slug="one"))
        db.add(doc)
    yield doc
    engine.dispose()


def point(doc, number, **fields):
    return {
        "id": str(uuid5(doc.id, str(number - 1))),
        "payload": {
            "organization_id": str(doc.organization_id),
            "document_id": str(doc.id),
            "subject": doc.subject,
            "filename": doc.filename,
            "chunk_index": number,
            **fields,
        },
    }


def test_paginated_audit(index, monkeypatch, capsys):
    offsets = []

    def read(request, timeout):
        assert request.full_url.endswith("/points/scroll")
        body = json.loads(request.data)
        assert body["with_vector"] is False and "text" not in body["with_payload"]
        offsets.append(body.get("offset"))
        page = {
            "points": [point(index, len(offsets))],
            "next_page_offset": 0 if len(offsets) == 1 else None,
        }
        return io.BytesIO(json.dumps({"result": page}).encode())

    monkeypatch.setattr(audit, "urlopen", read)
    assert audit.main() == 0
    assert offsets == [None, 0]
    assert json.loads(capsys.readouterr().out)["actual_points"] == 2


def test_same_count_can_hide_missing_chunk(index, monkeypatch, capsys):
    rows = [point(index, 1), point(index, 1, subject="different")]
    monkeypatch.setattr(audit, "scroll", lambda url: rows)
    assert audit.main() == 1
    output = capsys.readouterr().out
    assert "secret" not in output and "private.doc" not in output
    assert json.loads(output)["issues"][str(index.id)] == {
        "missing": 1,
        "duplicate": 1,
        "stale_metadata": 1,
    }


def test_distinguish_queued_orphan_and_wrong_organization(index, monkeypatch, capsys):
    queued, orphan = uuid4(), uuid4()
    with audit.SessionLocal.begin() as db:
        db.add(VectorCleanup(document_id=queued, organization_id=index.organization_id))
    rows = [
        point(index, 1, organization_id=str(uuid4())),
        point(index, 2, document_id=str(queued)),
        point(index, 2, document_id=str(orphan)),
        point(index, 3),
        {"payload": None},
    ]
    monkeypatch.setattr(audit, "scroll", lambda url: rows)
    assert audit.main() == 1
    issues = json.loads(capsys.readouterr().out)["issues"]
    assert issues[str(queued)] == {"pending_cleanup": 1}
    assert issues[str(orphan)] == {"orphan": 1}
    assert issues[str(index.id)] == {"wrong_organization": 1, "missing": 2, "invalid_index": 1}
    assert issues["unknown"] == {"invalid_payload": 1}


@pytest.mark.parametrize("timeout", [True, False])
def test_incomplete_scan_never_reports_success(index, monkeypatch, capsys, timeout):
    def request(*args, **kwargs):
        if timeout:
            raise TimeoutError("secret")
        return io.BytesIO(b'{"result":{"points":[],"next_page_offset":0}}')

    monkeypatch.setattr(audit, "urlopen", request)
    assert audit.main() == 2
    output = capsys.readouterr()
    assert not output.out and "secret" not in output.err
