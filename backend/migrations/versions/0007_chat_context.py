"""Persist conversation subjects and answer sources."""
import sqlalchemy as sa
from alembic import op

revision = "0007_chat_context"
down_revision = "0006_conversation_title"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ai_conversations", sa.Column("subject", sa.String(120), nullable=True))
    op.add_column("ai_conversation_messages", sa.Column(
        "sources", sa.JSON(), server_default="[]", nullable=False,
    ))
    with op.batch_alter_table("ai_conversation_messages") as batch:
        batch.alter_column("sources", server_default=None)


def downgrade() -> None:
    op.drop_column("ai_conversation_messages", "sources")
    op.drop_column("ai_conversations", "subject")
