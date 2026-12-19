import json
import logging
from time import monotonic
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from department_ai.core.chat_stats import RecentChats

logger = logging.getLogger("uvicorn.error.requests")


class RequestLog:
    def __init__(self, app: ASGIApp, chats: RecentChats | None = None):
        self.chats = chats
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid4().hex
        start = monotonic()
        status = None
        failure = None

        async def send_response(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_response)
        except Exception as exc:
            failure = type(exc).__name__
            if status is not None:
                # A started stream cannot be replaced with a second response.
                raise
            response = JSONResponse({"detail": "Internal server error"}, status_code=500)
            await response(scope, receive, send_response)
        finally:
            record = {
                "request_id": request_id,
                "method": scope["method"],
                "route": getattr(scope.get("route"), "path", None),
                "status": status,
                "duration_ms": round((monotonic() - start) * 1000),
                "failure": failure,
            }
            state = scope.get("state", {})
            if "chat_mode" in state:
                first = state.get("first_text_at")
                record.update(
                    chat_mode=state["chat_mode"],
                    outcome="error"
                    if failure or status != 200
                    else state.get("chat_outcome", "interrupted"),
                    first_text_ms=round((first - start) * 1000) if first else None,
                )
                if self.chats and "chat_org" in state:
                    self.chats.add(state["chat_org"], record)
            logger.log(logging.ERROR if failure else logging.INFO, json.dumps(record))
