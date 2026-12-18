from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from department_ai.core.config.settings import Settings, get_settings
from department_ai.modules.identity.infrastructure.models import OrganizationMembership
from department_ai.modules.identity.presentation.dependencies import CurrentUser, DatabaseSession
from department_ai.modules.knowledge.infrastructure.models import KnowledgeDocument
from department_ai.modules.knowledge.infrastructure.service import KnowledgeService


class TopicRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    topic: str = Field(min_length=1, max_length=300)
    document_id: UUID


class Excerpt(BaseModel):
    text: str
    chunk_index: int


Search = Callable[[str, list[UUID]], list[list[Excerpt]]]


def document_search(
    organization_id: UUID,
    current_user: CurrentUser,
    session: DatabaseSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> Search:
    if session.get(OrganizationMembership, (current_user.id, organization_id)) is None:
        raise HTTPException(403, "Нет доступа к организации")

    def search(topic: str, document_ids: list[UUID]) -> list[list[Excerpt]]:
        for document_id in document_ids:
            document = session.get(KnowledgeDocument, document_id)
            if document is None or document.organization_id != organization_id:
                raise HTTPException(404, "Документ не найден")
        service = KnowledgeService(settings)
        try:
            vector = service.embed([topic])[0]
            results = []
            for document_id in document_ids:
                points = service.search_vector(organization_id, vector, document_id=document_id)
                excerpts = []
                for point in points:
                    data = point.get("payload")
                    if (
                        isinstance(data, dict)
                        and data.get("organization_id") == str(organization_id)
                        and data.get("document_id") == str(document_id)
                    ):
                        excerpts.append(Excerpt.model_validate(data))
                results.append(excerpts)
            return results
        except (OSError, RuntimeError, ValueError, IndexError, KeyError) as error:
            raise HTTPException(503, "Поиск по материалам временно недоступен") from error

    return search


DocumentSearch = Annotated[Search, Depends(document_search)]
