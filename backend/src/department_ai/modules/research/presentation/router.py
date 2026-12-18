from uuid import UUID

from fastapi import APIRouter, HTTPException

from department_ai.modules.knowledge.presentation.search import (
    DocumentSearch,
    Excerpt,
    TopicRequest,
)

router = APIRouter(prefix="/research", tags=["Research"])


class ComparisonRequest(TopicRequest):
    second_document_id: UUID


@router.post("/{organization_id}/compare")
def compare(request: ComparisonRequest, search: DocumentSearch) -> list[list[Excerpt]]:
    if request.document_id == request.second_document_id:
        raise HTTPException(422, "Выберите два разных документа")
    return search(request.topic, [request.document_id, request.second_document_id])
