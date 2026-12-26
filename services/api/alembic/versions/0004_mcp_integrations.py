"""Phase 5 MCP Infrastructure migration mirror.

Revision ID: 0004_mcp_integrations
Revises: 0003_ai_foundation
Create Date: 2026-12-26
"""

revision = "0004_mcp_integrations"
down_revision = "0003_ai_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Applied directly on Supabase project wycwovcfinqcrysubvuj via apply_migration.
    pass


def downgrade() -> None:
    raise RuntimeError(
        "Phase 5 MCP schema downgrade is blocked to preserve connection audit history."
    )
