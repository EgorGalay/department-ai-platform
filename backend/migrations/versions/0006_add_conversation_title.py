"""Add editable conversation titles."""

import sqlalchemy as sa
from alembic import op

revision = "0006_conversation_title"
down_revision = "0005_knowledge_subject"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ai_conversations",
        sa.Column("title", sa.String(120), server_default="Без названия", nullable=False),
    )
    with op.batch_alter_table("ai_conversations") as batch:
        batch.alter_column("title", server_default=None)


def downgrade() -> None:
    op.drop_column("ai_conversations", "title")
