"""Least-privilege RBAC/ABAC server-side policy engine."""

from app.auth.dependencies import Principal
from app.core.errors import AppError

ADMIN_SCOPES: frozenset[str] = frozenset(
    {
        "admin:users:read",
        "admin:users:manage",
        "admin:users:suspend",
        "admin:finance:read",
        "admin:finance:manage",
        "admin:transactions:correct",
        "admin:ai:manage",
        "admin:agents:manage",
        "admin:mcp:manage",
        "admin:permissions:manage",
        "admin:audit:read",
        "admin:system:manage",
        "admin:backups:manage",
        "admin:data:export",
        "admin:data:delete",
        "admin:integrity:manage",
    }
)


def authorize_scope(principal: Principal, required_scope: str) -> None:
    """Authoritative server-side scope gate; never trusts prompts or client headers."""
    if required_scope.startswith("admin:"):
        if principal.principal_type != "SUPER_ADMIN":
            raise AppError(
                status_code=403,
                code="ADMIN_SCOPE_DENIED",
                message="Administrative scope requires SUPER_ADMIN principal.",
            )
        if not principal.mfa_verified:
            raise AppError(
                status_code=403,
                code="MFA_REQUIRED",
                message="MFA verification is required for administrative scopes.",
            )
        if required_scope not in ADMIN_SCOPES:
            raise AppError(
                status_code=403,
                code="UNKNOWN_ADMIN_SCOPE",
                message=f"Unknown administrative scope: {required_scope}",
            )
        return

    if required_scope not in principal.scopes:
        raise AppError(
            status_code=403,
            code="INSUFFICIENT_SCOPE",
            message=f"Missing required scope: {required_scope}",
        )
