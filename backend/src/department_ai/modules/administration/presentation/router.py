from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from department_ai.core.config.settings import Settings, get_settings
from department_ai.modules.administration.infrastructure.diagnostics import Check, diagnostics
from department_ai.modules.identity.presentation.dependencies import require_organization_admin

router = APIRouter(prefix="/administration", tags=["Administration"])


@router.get("/{organization_id}/diagnostics", dependencies=[Depends(require_organization_admin)])
def check_services(
    response: Response, settings: Annotated[Settings, Depends(get_settings)]
) -> list[Check]:
    response.headers["Cache-Control"] = "no-store"
    return diagnostics(settings)


@router.get("/{organization_id}/chat-stats", dependencies=[Depends(require_organization_admin)])
def chat_stats(organization_id: UUID, request: Request, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return request.app.state.chats.report(organization_id)
