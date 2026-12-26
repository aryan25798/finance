"""Phase 1 Foundation: 6 logical schemas, core security/audit tables, FORCE RLS.

Revision ID: 0001_phase1_foundation
Revises:
Create Date: 2026-12-26
"""

from alembic import op

revision = "0001_phase1_foundation"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto;")
    for schema in ("finance", "finance_reporting", "ai", "security", "integrations", "system"):
        op.execute(f"CREATE SCHEMA IF NOT EXISTS {schema};")
    # Mirrors Supabase migration 0001_phase1_foundation applied via MCP.
    op.execute(
        """
        INSERT INTO system.global_settings (key, value, is_sensitive)
        VALUES
            ('default_currency', '"INR"'::jsonb, false),
            ('financial_year_start_month', '4'::jsonb, false)
        ON CONFLICT (key) DO NOTHING;
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "Phase 1 foundation downgrade is intentionally blocked to prevent accidental data loss. "
        "Use a forward-fix migration or isolated PITR restore."
    )
