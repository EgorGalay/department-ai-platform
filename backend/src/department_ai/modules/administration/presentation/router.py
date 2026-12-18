from typing import Annotated

from fastapi import APIRouter, Depends, Response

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
