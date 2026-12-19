"""Persist pending vector deletions independently of document rows."""

import sqlalchemy as sa
from alembic import op

revision = "0010_vector_cleanup"
down_revision = "0009_invitations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "vector_cleanup",
        sa.Column("document_id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("retry_at", sa.BigInteger(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("vector_cleanup")
