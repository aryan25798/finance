"""Phase 2 Core Finance migration mirror.

Revision ID: 0002_core_finance
Revises: 0001_phase1_foundation
Create Date: 2026-12-26
"""

from alembic import op

revision = "0002_core_finance"
down_revision = "0001_phase1_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Applied directly on Supabase project wycwovcfinqcrysubvuj via apply_migration.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm;")


def downgrade() -> None:
    raise RuntimeError(
        "Phase 2 financial ledger downgrade is blocked to preserve financial data integrity."
    )
