import logging
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select

from department_ai.api.v1.file_processing import file_processing_slot
from department_ai.core.config.settings import Settings, get_settings
from department_ai.modules.identity.infrastructure.models import OrganizationMembership
from department_ai.modules.identity.presentation.dependencies import (
    CurrentUser,
    DatabaseSession,
)
from department_ai.modules.knowledge.infrastructure.local import knowledge_service
from department_ai.modules.knowledge.infrastructure.models import KnowledgeDocument
from department_ai.modules.knowledge.infrastructure.service import KnowledgeService

logger = logging.getLogger("uvicorn.error.knowledge")


def _cleanup_vectors(service: KnowledgeService, organization_id: UUID, document_id: UUID) -> None:
    try:
        service.delete_document(organization_id, document_id)
    except Exception as error:
        logger.warning(
            "Vector cleanup failed for document %s (%s)", document_id, type(error).__name__
        )


router = APIRouter(prefix="/knowledge", tags=["Knowledge Base"])


class DocumentResponse(BaseModel):
    id: UUID
    filename: str
    subject: str
    chunk_count: int
    created_at: datetime


@router.get("/{organization_id}/documents", response_model=list[DocumentResponse])
def list_documents(
    organization_id: UUID,
    current_user: CurrentUser,
    session: DatabaseSession,
) -> list[KnowledgeDocument]:
    _membership(current_user.id, organization_id, session)
    return list(
        session.scalars(
            select(KnowledgeDocument)
            .where(KnowledgeDocument.organization_id == organization_id)
            .order_by(KnowledgeDocument.created_at.desc())
        )
    )


@router.post(
    "/{organization_id}/documents",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
def upload_document(
    organization_id: UUID,
    current_user: CurrentUser,
    session: DatabaseSession,
    settings: Annotated[Settings, Depends(get_settings)],
    file: Annotated[UploadFile, File()],
    subject: Annotated[str, Form(min_length=1, max_length=120)],
    _slot: Annotated[None, Depends(file_processing_slot)],
    replace_id: Annotated[UUID | None, Form()] = None,
) -> KnowledgeDocument:
    membership = _membership(current_user.id, organization_id, session)
    if membership.role not in {"admin", "teacher"}:
        raise HTTPException(status_code=403, detail="Преподавательские права обязательны")
    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    if len(filename) > 255:
        raise HTTPException(status_code=422, detail="Имя файла длиннее 255 символов")
    if filename.startswith("~$"):
        raise HTTPException(status_code=400, detail="Временный файл Word загружать нельзя")
    if not filename.lower().endswith((".doc", ".docx", ".pdf")):
        raise HTTPException(status_code=400, detail="Поддерживаются файлы .doc, .docx и .pdf")
    subject = subject.strip()
    if not subject:
        raise HTTPException(status_code=422, detail="Укажите название предмета")
    content = file.file.read(25 * 1024 * 1024 + 1)
    if len(content) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Размер файла превышает 25 МБ")

    previous = (
        session.get(KnowledgeDocument, replace_id, with_for_update=True) if replace_id else None
    )
    if replace_id and (previous is None or previous.organization_id != organization_id):
        raise HTTPException(status_code=404, detail="Заменяемый документ не найден")
    service = knowledge_service(settings, session)
    try:
        text = service.read_lecture(filename, content)
        chunks = service.split_text(text)
        if not chunks:
            raise ValueError("В документе не найден текст")
        document = KnowledgeDocument(
            organization_id=organization_id,
            filename=filename,
            subject=subject,
            chunk_count=len(chunks),
        )
        session.add(document)
        session.flush()
        try:
            service.index_document(document.id, organization_id, filename, subject, chunks)
        except Exception:
            if not settings.offline_mode:
                _cleanup_vectors(service, organization_id, document.id)
            raise
        if previous is not None:
            if settings.offline_mode:
                service.delete_document(organization_id, previous.id)
            session.delete(previous)
        # Do not purge either version on an ambiguous commit failure.
        session.commit()
        if previous is not None and not settings.offline_mode:
            _cleanup_vectors(service, organization_id, previous.id)
        return document
    except (ValueError, RuntimeError) as error:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(error)) from error
    except Exception as error:
        session.rollback()
        raise HTTPException(
            status_code=503, detail="Не удалось проиндексировать документ"
        ) from error
    finally:
        file.file.close()


@router.delete("/{organization_id}/documents/{document_id}", status_code=204)
def delete_document(
    organization_id: UUID, document_id: UUID,
    current_user: CurrentUser, session: DatabaseSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    membership = _membership(current_user.id, organization_id, session)
    if membership.role not in {"admin", "teacher"}:
        raise HTTPException(status_code=403, detail="Преподавательские права обязательны")
    document = session.get(KnowledgeDocument, document_id, with_for_update=True)
    if document is None or document.organization_id != organization_id:
        raise HTTPException(status_code=404, detail="Документ не найден")
    try:
        knowledge_service(settings, session).delete_document(organization_id, document_id)
    except Exception as error:
        raise HTTPException(
            status_code=503, detail="Не удалось удалить фрагменты из поиска"
        ) from error
    session.delete(document)
    session.commit()
    return Response(status_code=204)


def _membership(
    user_id: UUID, organization_id: UUID, session: DatabaseSession
) -> OrganizationMembership:
    membership = session.get(OrganizationMembership, (user_id, organization_id))
    if membership is None:
        raise HTTPException(status_code=403, detail="Нет доступа к организации")
    return membership
