"""add retry scheduling, revision tracking, and transcript text hash

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _has_column(inspector: sa.Inspector, table: str, column: str) -> bool:
    return any(col["name"] == column for col in inspector.get_columns(table))


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not _has_column(inspector, "filings", "next_retry_at"):
        op.add_column("filings", sa.Column("next_retry_at", sa.DateTime(), nullable=True))
    if not _has_column(inspector, "filings", "supersedes_filing_id"):
        op.add_column(
            "filings",
            sa.Column("supersedes_filing_id", sa.Integer(), nullable=True),
        )
    if not _has_column(inspector, "transcripts", "normalized_text_hash"):
        op.add_column(
            "transcripts",
            sa.Column("normalized_text_hash", sa.String(length=64), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if _has_column(inspector, "transcripts", "normalized_text_hash"):
        op.drop_column("transcripts", "normalized_text_hash")
    if _has_column(inspector, "filings", "supersedes_filing_id"):
        op.drop_column("filings", "supersedes_filing_id")
    if _has_column(inspector, "filings", "next_retry_at"):
        op.drop_column("filings", "next_retry_at")
