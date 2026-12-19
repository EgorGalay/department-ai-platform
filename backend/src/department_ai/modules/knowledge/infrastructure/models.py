import uuid
from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from department_ai.infrastructure.database.base import Base


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    subject: Mapped[str] = mapped_column(String(120), nullable=False, default="Без предмета")
    chunk_count: Mapped[int] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)


class VectorCleanup(Base):
    __tablename__ = "vector_cleanup"

    document_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    retry_at: Mapped[int] = mapped_column(BigInteger, default=0)
