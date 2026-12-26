"""Phase 4 AI Foundation migration mirror.

Revision ID: 0003_ai_foundation
Revises: 0002_core_finance
Create Date: 2026-12-26
"""

revision = "0003_ai_foundation"
down_revision = "0002_core_finance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Applied directly on Supabase project wycwovcfinqcrysubvuj via apply_migration.
    pass


def downgrade() -> None:
    raise RuntimeError(
        "Phase 4 AI schema downgrade is blocked to preserve conversation and execution history."
    )
