"""Run from the backend virtual environment. Uses disposable local services."""

import argparse
import csv
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.request import urlopen


def container(stack, image, port, *options):
    cid = subprocess.check_output(
        ["docker", "run", "--rm", "-d", "-p", f"127.0.0.1::{port}", *options, image],
        text=True,
    ).strip()
    stack.callback(subprocess.run, ["docker", "stop", cid], stdout=subprocess.DEVNULL)
    address = subprocess.check_output(["docker", "port", cid, str(port)], text=True)
    return address.strip().split(":")[-1]


def wait(url):
    for _ in range(60):
        try:
            with urlopen(url, timeout=2) as response:
                return response.read()
        except OSError:
            time.sleep(1)
    raise RuntimeError(f"Service unavailable: {url}")


def start(stack):
    password = secrets.token_hex(24)
    pg = container(
        stack, "postgres:17-alpine", 5432, "-e", f"POSTGRES_PASSWORD={password}"
    )
    qdrant = container(stack, "qdrant/qdrant:latest", 6333)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        host = f"127.0.0.1:{sock.getsockname()[1]}"
    ollama = stack.enter_context(
        subprocess.Popen(
            ["ollama", "serve"],
            env={**os.environ, "OLLAMA_HOST": host, "OLLAMA_NO_CLOUD": "1"},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    )
    stack.callback(ollama.terminate)
    os.environ.update(
        DATABASE_URL=f"postgresql+psycopg://postgres:{password}@127.0.0.1:{pg}/postgres",
        QDRANT_URL=f"http://127.0.0.1:{qdrant}",
        OLLAMA_BASE_URL=f"http://{host}",
        JWT_SECRET_KEY=secrets.token_hex(32),
        ENVIRONMENT="production",
        OFFLINE_MODE="false",
        OLLAMA_MODEL="qwen3:8b",
        EMBEDDING_MODEL="bge-m3:latest",
        OLLAMA_NUM_PREDICT="96",
        OLLAMA_NUM_CTX="4096",
        OLLAMA_THINK="false",
        RAG_MIN_SCORE="0.45",
    )
    wait(os.environ["QDRANT_URL"] + "/readyz")
    models = json.loads(wait(f"http://{host}/api/tags"))["models"]
    if ollama.poll() is not None or not {"bge-m3:latest", "qwen3:8b"} <= {
        m["name"] for m in models
    }:
        raise RuntimeError("Local Ollama with bge-m3 and qwen3:8b required")
    import psycopg

    for _ in range(45):
        try:
            with psycopg.connect(
                host="127.0.0.1",
                port=int(pg),
                user="postgres",
                password=password,
                connect_timeout=2,
            ):
                break
        except psycopg.OperationalError:
            time.sleep(1)
    else:
        raise RuntimeError("PostgreSQL unavailable")
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)


def evaluate_lectures(root, report, org, upload):
    from pydantic import TypeAdapter

    from department_ai.modules.knowledge import audit, evaluate

    questions = Path("../docs/development/rag-evaluation.csv")
    with questions.open(encoding="utf-8-sig") as source:
        subjects = sorted({row["subject"] for row in csv.DictReader(source)})
    for subject in subjects:
        folder = (root / subject).resolve()
        if folder.parent != root or not folder.is_dir():
            raise ValueError(f"Missing subject folder: {subject}")
        files = sorted(
            path
            for path in folder.iterdir()
            if path.suffix.lower() in {".doc", ".docx", ".pdf"}
            and path.is_file()
            and not path.name.startswith("~$")
            and not path.is_symlink()
        )
        if not files:
            raise ValueError(f"No lectures: {subject}")
        for index, path in enumerate(files, 1):
            print(f"{subject}: {index}/{len(files)}", flush=True)
            upload(path.name, subject, path.read_bytes())
    assert audit.main() == 0
    with questions.open(encoding="utf-8-sig") as source:
        cases = evaluate.collect(org, source)
    with report.open("xb") as output:
        output.write(TypeAdapter(list[evaluate.Case]).dump_json(cases, indent=2))
    print(f"Saved {len(cases)} cases")


def check(lectures=None, report=None):
    from fastapi.testclient import TestClient

    from department_ai.bootstrap import create_app
    from department_ai.infrastructure.database.session import SessionLocal
    from department_ai.modules.document_ai.infrastructure.raw_text_docx_builder import (
        RawTextDocxBuilder,
    )
    from department_ai.modules.identity.infrastructure.models import (
        Organization,
        OrganizationMembership,
        User,
    )
    from department_ai.modules.identity.infrastructure.security import hash_password
    from department_ai.modules.knowledge import audit

    password = secrets.token_hex(18)
    with SessionLocal.begin() as db:
        org = Organization(name="Test", slug="test")
        user = User(
            full_name="Test",
            email="test@example.org",
            password_hash=hash_password(password),
        )
        db.add_all([org, user])
        db.flush()
        db.add(
            OrganizationMembership(
                user_id=user.id, organization_id=org.id, role="admin"
            )
        )
    with TestClient(create_app()) as client:
        login = client.post(
            "/api/v1/auth/token", data={"username": user.email, "password": password}
        )
        login.raise_for_status()
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        url = f"/api/v1/knowledge/{org.id}/documents"

        def upload(name, subject, body, previous=None):
            data = {"subject": subject}
            if previous:
                data["replace_id"] = previous
            doc = (
                body
                if isinstance(body, bytes)
                else RawTextDocxBuilder().build(text=body, title=subject)
            )
            result = client.post(url, files={"file": (name, doc)}, data=data)
            result.raise_for_status()
            return result.json()["id"]

        if lectures:
            evaluate_lectures(lectures, report, org.id, upload)
            return

        text = (
            "Вектор — это направленный отрезок, характеризуемый длиной и направлением."
        )
        first = upload("one.docx", "Геометрия", text)
        other = upload("two.docx", "Физика", text)
        upload("new.docx", "Геометрия", text, first)
        assert audit.main() == 0
        for combined in (False, True):
            response = client.post(
                "/api/v1/ai/chat",
                json={
                    "organization_id": str(org.id),
                    "message": "Что такое вектор? Ответь одним предложением.",
                    "subject": "Геометрия",
                    "allow_model_knowledge": combined,
                },
            )
            response.raise_for_status()
            events = [
                json.loads(line[5:])
                for line in response.text.splitlines()
                if line.startswith("data:")
            ]
            assert events[-1].get("done") and any(e.get("token") for e in events), (
                events[-1].keys()
            )
            assert {s["filename"] for s in events[-1]["sources"]} == {"new.docx"}
            mode = "combined" if combined else "documents"
            assert events[-1]["answer_mode"] == mode
            chat = events[-1]["conversation_id"]
            history = client.get(f"/api/v1/ai/conversations/{chat}/messages")
            history.raise_for_status()
            messages = history.json()
            assert [m["role"] for m in messages] == ["user", "assistant"]
            assert messages[-1]["content"].strip()
            assert messages[-1]["answer_mode"] == mode
            print("Passed:", mode, flush=True)
        client.delete(f"{url}/{other}").raise_for_status()
        assert audit.main() == 0
        report = client.get(f"/api/v1/administration/{org.id}/chat-stats").json()
        for mode in ("combined", "documents"):
            assert report[mode]["requests"] == 1
            assert report[mode]["duration_ms"] is not None
        print(json.dumps(report))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lectures", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if bool(args.lectures) != bool(args.report):
        parser.error("Use --lectures and --report together")
    if args.lectures:
        args.lectures = args.lectures.resolve(strict=True)
        args.report = args.report.resolve()
        if args.report.exists() or not args.report.parent.is_dir():
            parser.error("Choose a new report path in an existing directory")
    os.chdir(Path(__file__).resolve().parents[1] / "backend")
    with ExitStack() as resources:
        start(resources)
        check(args.lectures, args.report)
