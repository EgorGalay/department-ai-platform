"""Add subject to knowledge documents."""

import sqlalchemy as sa
from alembic import op

revision = "0005_knowledge_subject"
down_revision = "0004_add_knowledge_documents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "knowledge_documents",
        sa.Column("subject", sa.String(length=120), server_default="Без предмета", nullable=False),
    )
    with op.batch_alter_table("knowledge_documents") as batch:
        batch.alter_column("subject", server_default=None)


def downgrade() -> None:
    op.drop_column("knowledge_documents", "subject")
