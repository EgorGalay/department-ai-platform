import json
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from department_ai.core.config.settings import Settings
from department_ai.modules.identity.infrastructure.models import Organization
from department_ai.modules.knowledge.infrastructure.local import knowledge_service
from department_ai.modules.knowledge.infrastructure.models import KnowledgeDocument


@pytest.fixture
def archive(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / "scripts"))
    import backup

    return backup


def test_backup_and_recovery_preserve_index(archive, tmp_path, monkeypatch):
    monkeypatch.chdir(Path(__file__).resolve().parents[2])
    source = tmp_path / "source.sqlite3"
    url = f"sqlite:///{source.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(Config("alembic.ini"), "head")
    settings = Settings(
        _env_file=None, offline_mode=True, database_url=url, environment="development"
    )
    engine = create_engine(url)
    org, doc = uuid4(), uuid4()
    folder = tmp_path / "backup"
    with Session(engine) as session:
        session.add(Organization(id=org, name="Demo", slug="demo"))
        session.flush()
        session.add(
            KnowledgeDocument(
                id=doc, organization_id=org, filename="a.docx", subject="АГ", chunk_count=1
            )
        )
        index = knowledge_service(settings, session)
        index.index_document(doc, org, "a.docx", "АГ", ["Вектор и матрица"])
        session.commit()
        archive.backup(source, folder)
        index.delete_document(org, doc)
        session.commit()
        with pytest.raises(ValueError, match="Индекс"):
            archive.backup(source, tmp_path / "broken")
    engine.dispose()
    assert archive.verify(folder) == "offline"
    with pytest.raises(FileExistsError):
        archive.backup(source, folder)
    with pytest.raises(FileExistsError):
        archive.restore(folder, source)
    restored = tmp_path / "restored.sqlite3"
    archive.restore(folder, restored)
    with closing(sqlite3.connect(restored)) as db:
        assert db.execute(
            "SELECT text FROM local_chunks WHERE local_chunks MATCH 'вектор'"
        ).fetchone() == ("Вектор и матрица",)
    with (folder / archive.LOCAL).open("ab") as output:
        output.write(b"modified")
    with pytest.raises((ValueError, sqlite3.Error)):
        archive.restore(folder, tmp_path / "invalid.sqlite3")
    assert not (tmp_path / "invalid.sqlite3").exists()


def test_server_inventory_corruption_and_missing_files(archive, tmp_path):
    for name in ["postgres.dump", "postgres-manifest.txt", "qdrant-0.snapshot"]:
        (tmp_path / name).write_bytes(b"sample")
    record = [{"collection": "department_knowledge", "file": "qdrant-0.snapshot"}]
    (tmp_path / "qdrant-manifest.json").write_text(json.dumps(record))
    archive.seal(tmp_path, "server")
    assert archive.verify(tmp_path) == "server"
    snapshot = tmp_path / "qdrant-0.snapshot"
    snapshot.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="суммы"):
        archive.verify(tmp_path)
    snapshot.rename(tmp_path / "missing.snapshot")
    with pytest.raises(ValueError, match="отсутствует"):
        archive.verify(tmp_path)
