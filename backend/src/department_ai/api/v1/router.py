from fastapi import APIRouter

from department_ai.api.v1.endpoints.health import router as health_router
from department_ai.modules.administration.presentation.router import router as admin_router
from department_ai.modules.ai_assistant.presentation.router import router as ai_router
from department_ai.modules.document_ai.presentation.router import router as document_ai_router
from department_ai.modules.education.presentation.router import router as education_router
from department_ai.modules.identity.presentation.members import router as members_router
from department_ai.modules.identity.presentation.router import router as identity_router
from department_ai.modules.knowledge.presentation.router import router as knowledge_router
from department_ai.modules.research.presentation.router import router as research_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(identity_router)
api_router.include_router(ai_router)
api_router.include_router(knowledge_router)
api_router.include_router(document_ai_router)
api_router.include_router(education_router)
api_router.include_router(research_router)
api_router.include_router(admin_router)
api_router.include_router(members_router)
