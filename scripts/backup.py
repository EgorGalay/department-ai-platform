"""Back up the offline database and verify local or server archives."""

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL = "offline.sqlite3"
CHECKSUMS = "checksums.json"


def digest(path: Path) -> str:
    if path.is_symlink() or not path.is_file() or not path.stat().st_size:
        raise ValueError(f"Файл отсутствует или пуст: {path.name}")
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def server_files(folder: Path) -> list[str]:
    manifest = "qdrant-manifest.json"
    rows = json.loads((folder / manifest).read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise TypeError("Неверный список коллекций Qdrant")
    files = ["postgres.dump", "postgres-manifest.txt", manifest]
    collections = set()
    for index, item in enumerate(rows):
        expected = f"qdrant-{index}.snapshot"
        if not isinstance(item, dict) or item.get("file") != expected:
            raise ValueError("Неверное имя файла Qdrant")
        name = item.get("collection")
        if not isinstance(name, str) or not name or name in collections:
            raise ValueError("Неверное имя коллекции Qdrant")
        collections.add(name)
        files.append(expected)
    return files


def check_sqlite(path: Path) -> None:
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Ошибка проверки целостности SQLite")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Нарушены связи данных SQLite")
        if not db.execute("SELECT version_num FROM alembic_version").fetchone():
            raise ValueError("Не определена версия схемы")
        db.execute("SELECT id FROM users LIMIT 1")
        expected = db.execute(
            "SELECT id, organization_id, subject, filename, chunk_count FROM knowledge_documents"
        ).fetchall()
        has_index = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='local_chunks'"
        ).fetchone()
        if expected or has_index:
            indexed = db.execute("""
                SELECT replace(document_id, '-', ''), replace(organization_id, '-', ''),
                       subject, filename, count(*)
                FROM local_chunks GROUP BY document_id, organization_id, subject, filename
            """).fetchall()
            if sorted(expected) != sorted(indexed):
                raise ValueError("Индекс не совпадает с данными о документах")


def checksums(folder: Path, kind: str) -> dict[str, str]:
    if kind == "offline":
        check_sqlite(folder / LOCAL)
        files = [LOCAL]
    elif kind == "server":
        files = server_files(folder)
    else:
        raise ValueError("Неизвестный тип копии")
    return {name: digest(folder / name) for name in files}


def seal(folder: Path, kind: str) -> None:
    record = {"kind": kind, "sha256": checksums(folder, kind)}
    with (folder / CHECKSUMS).open("x", encoding="utf-8") as stream:
        json.dump(record, stream, indent=2)


def verify(folder: Path) -> str:
    record = json.loads((folder / CHECKSUMS).read_text(encoding="utf-8"))
    if not isinstance(record, dict) or not isinstance(record.get("kind"), str):
        raise TypeError("Неверный формат контрольных сумм")
    kind = record["kind"]
    if checksums(folder, kind) != record.get("sha256"):
        raise ValueError("Контрольные суммы не совпадают")
    return kind


def backup(source: Path, folder: Path) -> None:
    if not source.is_file():
        raise ValueError("Сначала запустите автономный режим")
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    with (
        closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as db,
        closing(sqlite3.connect(folder / LOCAL)) as target,
    ):
        db.backup(target)
    seal(folder, "offline")


def restore(folder: Path, target: Path) -> None:
    if verify(folder) != "offline":
        raise ValueError("Для серверной копии используйте инструкцию PostgreSQL и Qdrant")
    target.parent.mkdir(parents=True, exist_ok=True)
    if any(Path(str(target) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("Рядом с целью есть журналы SQLite. Выберите новое имя.")
    with (folder / LOCAL).open("rb") as source, target.open("xb") as output:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            output.write(block)
    if digest(target) != digest(folder / LOCAL):
        raise ValueError("Ошибка записи восстановленной базы")
    check_sqlite(target)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    create = commands.add_parser("offline")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    create.add_argument(
        "folder", type=Path, nargs="?", default=ROOT / "backups" / f"offline-{stamp}"
    )
    commands.add_parser("verify").add_argument("folder", type=Path)
    commands.add_parser("seal-server").add_argument("folder", type=Path)
    recover = commands.add_parser("restore")
    recover.add_argument("folder", type=Path)
    recover.add_argument("target", type=Path)
    args = parser.parse_args()
    try:
        if args.operation == "offline":
            backup(ROOT / "data" / LOCAL, args.folder)
        elif args.operation == "restore":
            restore(args.folder, args.target)
        elif args.operation == "seal-server":
            seal(args.folder, "server")
        else:
            verify(args.folder)
    except (OSError, sqlite3.Error, ValueError, TypeError) as error:
        parser.error(str(error))
    print(f"OK · {args.operation} · {getattr(args, 'target', args.folder)}")


if __name__ == "__main__":
    main()
