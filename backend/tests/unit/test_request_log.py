import json
import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.responses import StreamingResponse

from department_ai.core.request_log import RequestLog


def test_request_log(caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error.requests")
    app = FastAPI()
    app.add_middleware(RequestLog)

    @app.post("/chat/{subject}")
    async def chat(subject: str):
        if subject == "fail":
            raise ValueError("secret")
        return StreamingResponse(iter(["secret", "answer"]))

    client = TestClient(app)
    response = client.post(
        "/chat/secret?q=secret",
        headers={"Authorization": "secret", "X-Request-ID": "secret"},
        content="secret",
    )
    assert response.text == "secretanswer"
    failed = client.post("/chat/fail")
    assert failed.status_code == 500
    assert "secret" not in failed.text
    assert failed.headers["x-request-id"] != response.headers["x-request-id"]
    records = [json.loads(r.message) for r in caplog.records if r.name == "uvicorn.error.requests"]
    assert "secret" not in str(records)
    assert [r["status"] for r in records] == [200, 500]
    assert records[1]["failure"] == "ValueError"
    for record, result in zip(records, (response, failed), strict=True):
        assert record["route"] == "/chat/{subject}"
        assert record["request_id"] == result.headers["x-request-id"]


def test_interrupted_stream(caplog):
    app = FastAPI()
    app.add_middleware(RequestLog)

    async def interrupted():
        yield "partial"
        raise RuntimeError("secret")

    @app.get("/stream")
    async def stream():
        return StreamingResponse(interrupted())

    response = TestClient(app, raise_server_exceptions=False).get("/stream")
    record = json.loads(caplog.records[-1].message)
    assert record["status"] == 200
    assert record["request_id"] == response.headers["x-request-id"]
    assert record["failure"]
    assert "secret" not in str(record)
