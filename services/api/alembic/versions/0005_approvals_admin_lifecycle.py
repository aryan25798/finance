"""Phase 6 Approvals, Super Admin & Data Lifecycle migration mirror.

Revision ID: 0005_approvals_admin_lifecycle
Revises: 0004_mcp_integrations
Create Date: 2026-12-26
"""

revision = "0005_approvals_admin_lifecycle"
down_revision = "0004_mcp_integrations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Applied directly on Supabase project wycwovcfinqcrysubvuj via apply_migration.
    pass


def downgrade() -> None:
    raise RuntimeError(
        "Phase 6 security/audit/lifecycle downgrade is blocked to preserve audit integrity."
    )
