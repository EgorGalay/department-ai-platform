from fastapi import APIRouter

from department_ai.modules.education.application.cards import Card, build_cards
from department_ai.modules.knowledge.presentation.search import DocumentSearch, TopicRequest

router = APIRouter(prefix="/education", tags=["Education"])


@router.post("/{organization_id}/cards")
def study_cards(request: TopicRequest, search: DocumentSearch) -> list[Card]:
    excerpts = search(request.topic, [request.document_id])[0]
    return build_cards([(item.chunk_index, item.text) for item in excerpts])
