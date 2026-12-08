"""index requests.created_at for audit retention

Revision ID: 0002_index_requests_created_at
Revises: 0001_create_audit_tables
Create Date: 2026-10-31
"""

from collections.abc import Sequence

from alembic import op


revision: str = "0002_index_requests_created_at"
down_revision: str | None = "0001_create_audit_tables"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_requests_created_at",
        "requests",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_requests_created_at",
        table_name="requests",
    )
