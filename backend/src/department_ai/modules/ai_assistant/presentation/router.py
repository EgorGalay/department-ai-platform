import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from department_ai.core.config.settings import Settings, get_settings
from department_ai.modules.ai_assistant.infrastructure.models import (
    Conversation,
    ConversationMessage,
)
from department_ai.modules.ai_assistant.presentation.schemas import ChatRequest
from department_ai.modules.identity.infrastructure.models import OrganizationMembership
from department_ai.modules.identity.presentation.dependencies import CurrentUser, DatabaseSession

router = APIRouter(prefix="/ai", tags=["AI Assistant"])


@router.post("/chat")
def chat(
    payload: ChatRequest,
    current_user: CurrentUser,
    session: DatabaseSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> StreamingResponse:
    membership = session.get(
        OrganizationMembership,
        (current_user.id, payload.organization_id),
    )
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Organization access required"
        )

    conversation = None
    history: list[dict[str, str]] = []
    if payload.conversation_id is not None:
        conversation = session.scalar(
            select(Conversation).where(
                Conversation.id == payload.conversation_id,
                Conversation.user_id == current_user.id,
                Conversation.organization_id == payload.organization_id,
            )
        )
        if conversation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found"
            )
        stored_history = list(
            session.scalars(
                select(ConversationMessage)
                .where(ConversationMessage.conversation_id == conversation.id)
                .order_by(
                    ConversationMessage.created_at.desc(),
                    ConversationMessage.id.desc(),
                )
                .limit(20)
            )
        )
        history = [
            {"role": message.role, "content": message.content}
            for message in reversed(stored_history)
        ]

    if conversation is None:
        conversation = Conversation(
            organization_id=payload.organization_id,
            user_id=current_user.id,
        )
        session.add(conversation)
        session.flush()
    conversation_id = conversation.id
    session.add(
        ConversationMessage(
            conversation_id=conversation_id,
            role="user",
            content=payload.message,
            created_at=datetime.now(UTC),
        )
    )
    session.commit()
    body = json.dumps(
        {
            "model": settings.ollama_model,
            "messages": [*history, {"role": "user", "content": payload.message}],
            "stream": True,
            "think": settings.ollama_think,
            "keep_alive": settings.ollama_keep_alive,
            "options": {"num_predict": settings.ollama_num_predict},
        }
    ).encode("utf-8")
    request = Request(
        f"{settings.ollama_base_url.rstrip('/')}/api/chat",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    def stream_response() -> Iterator[str]:
        answer_parts: list[str] = []
        try:
            with urlopen(request, timeout=settings.ollama_timeout_seconds) as response:
                for line in response:
                    if not line.strip():
                        continue
                    result = json.loads(line)
                    message = result.get("message", {})
                    token = message.get("content", "")
                    if token:
                        answer_parts.append(token)
                        yield f"data: {json.dumps({'token': token}, ensure_ascii=False)}\n\n"
                    if result.get("done"):
                        break
        except HTTPError as error:
            yield f"data: {json.dumps({'error': f'Ollama returned HTTP {error.code}'})}\n\n"
            return
        except (URLError, TimeoutError, json.JSONDecodeError):
            yield f"data: {json.dumps({'error': 'Could not reach the Ollama server'})}\n\n"
            return

        answer = "".join(answer_parts).strip()
        if not answer:
            yield f"data: {json.dumps({'error': 'Ollama returned an empty response'})}\n\n"
            return

        session.add(
            ConversationMessage(
                conversation_id=conversation_id,
                role="assistant",
                content=answer,
                created_at=datetime.now(UTC),
            )
        )
        session.commit()
        yield f"data: {json.dumps({'conversation_id': str(conversation_id), 'done': True})}\n\n"

    return StreamingResponse(stream_response(), media_type="text/event-stream")
