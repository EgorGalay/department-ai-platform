import asyncio
import logging
from contextlib import asynccontextmanager
from time import time
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from department_ai.core.config.settings import get_settings
from department_ai.infrastructure.database.session import SessionLocal
from department_ai.modules.knowledge.infrastructure.models import KnowledgeDocument, VectorCleanup
from department_ai.modules.knowledge.infrastructure.service import KnowledgeService

logger = logging.getLogger("uvicorn.error.knowledge")


def process_one(db: Session, service: KnowledgeService, document_id: UUID | None = None) -> bool:
    query = select(VectorCleanup).where(VectorCleanup.retry_at <= int(time()))
    if document_id is not None:
        query = query.where(VectorCleanup.document_id == document_id)
    job = db.scalar(
        query.order_by(VectorCleanup.retry_at).limit(1).with_for_update(skip_locked=True)
    )
    if job is None:
        return False
    if db.get(KnowledgeDocument, job.document_id) is None:
        try:
            service.delete_document(job.organization_id, job.document_id)
        except Exception as error:
            logger.warning(
                "Vector cleanup failed for document %s (%s)", job.document_id, type(error).__name__
            )
            job.retry_at = int(time()) + 300
            db.commit()
            return True
    db.delete(job)
    db.commit()
    return True


def try_cleanup(db: Session, service: KnowledgeService, document_id: UUID) -> None:
    try:
        process_one(db, service, document_id)
    except Exception as error:
        db.rollback()
        logger.warning("Vector cleanup deferred (%s)", type(error).__name__)


def _process_next() -> bool:
    with SessionLocal() as db:
        return process_one(db, KnowledgeService(get_settings()))


async def _worker():
    while True:
        try:
            processed = await asyncio.to_thread(_process_next)
        except Exception as error:
            logger.warning("Vector cleanup queue unavailable (%s)", type(error).__name__)
            processed = False
        await asyncio.sleep(1 if processed else 30)


@asynccontextmanager
async def cleanup_lifespan(app):
    task = asyncio.create_task(_worker())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
