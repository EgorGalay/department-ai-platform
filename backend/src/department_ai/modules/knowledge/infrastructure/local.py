"""Full-text retrieval in the isolated local SQLite database."""

import re
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from department_ai.core.config.settings import Settings
from department_ai.modules.knowledge.infrastructure.service import KnowledgeService

STOP_WORDS = {
    "что",
    "такое",
    "как",
    "это",
    "где",
    "или",
    "для",
    "про",
    "какие",
    "такой",
    "расскажи",
    "объясни",
    "определение",
    "чем",
    "так",
    "чего",
    "мне",
}


def knowledge_service(settings: Settings, session: Session) -> KnowledgeService:
    if settings.offline_mode:
        return LocalKnowledgeService(settings, session)
    return KnowledgeService(settings, session)


class LocalKnowledgeService(KnowledgeService):
    def __init__(self, settings: Settings, session: Session) -> None:
        super().__init__(settings)
        self.session = session
        session.execute(
            text("""
            CREATE VIRTUAL TABLE IF NOT EXISTS local_chunks USING fts5(
                organization_id UNINDEXED, document_id UNINDEXED, filename UNINDEXED,
                subject UNINDEXED, chunk_index UNINDEXED, text
            )
        """)
        )

    def index_document(
        self,
        document_id: UUID,
        organization_id: UUID,
        filename: str,
        subject: str,
        chunks: Sequence[str],
    ) -> None:
        self.session.execute(
            text("""
            INSERT INTO local_chunks
                (organization_id, document_id, filename, subject, chunk_index, text)
            VALUES (:org, :doc, :filename, :subject, :idx, :body)
        """),
            [
                {
                    "org": str(organization_id),
                    "doc": str(document_id),
                    "filename": filename,
                    "subject": subject,
                    "idx": index,
                    "body": chunk,
                }
                for index, chunk in enumerate(chunks, 1)
            ],
        )

    def delete_document(self, organization_id: UUID, document_id: UUID) -> None:
        self.session.execute(
            text("""
            DELETE FROM local_chunks WHERE organization_id = :org AND document_id = :doc
        """),
            {"org": str(organization_id), "doc": str(document_id)},
        )

    def search(
        self,
        organization_id: UUID,
        query: str,
        subject: str | None = None,
        *,
        document_id: UUID | None = None,
    ) -> list[dict[str, object]]:
        words = [
            word for word in re.findall(r"[^\W_]{2,}", query.casefold()) if word not in STOP_WORDS
        ]
        if not words:
            return []
        expression = " AND ".join(f'"{word}"*' for word in words[:16])
        rows = self.session.execute(
            text("""
            SELECT organization_id, document_id, filename, subject, chunk_index, text
            FROM local_chunks WHERE local_chunks MATCH :query AND organization_id = :org
            AND (:subject IS NULL OR subject = :subject)
            AND (:doc IS NULL OR document_id = :doc)
            ORDER BY rank, rowid LIMIT 5
        """),
            {
                "query": expression,
                "org": str(organization_id),
                "subject": subject,
                "doc": str(document_id) if document_id else None,
            },
        )
        return [{"payload": dict(row)} for row in rows.mappings()]

    def search_documents(
        self, organization_id: UUID, topic: str, document_ids: list[UUID]
    ) -> list[list[dict[str, object]]]:
        return [self.search(organization_id, topic, document_id=doc) for doc in document_ids]
