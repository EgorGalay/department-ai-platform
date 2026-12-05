"""Persist the mode used for each answer."""
import sqlalchemy as sa
from alembic import op

revision = "0008_answer_mode"
down_revision = "0007_chat_context"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ai_conversation_messages", sa.Column("answer_mode", sa.String(30), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("ai_conversation_messages", "answer_mode")
