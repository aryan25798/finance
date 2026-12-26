from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from fastapi import Depends, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwks import IdentityProvider, SupabaseIdentityProvider
from app.core.config import get_settings
from app.core.db import get_db_session
from app.core.errors import AppError

PrincipalType = Literal["USER", "SUPER_ADMIN"]


@dataclass(frozen=True)
class Principal:
    user_id: str
    principal_type: PrincipalType = "USER"
    email: str | None = None
    scopes: frozenset[str] = field(default_factory=frozenset)
    mfa_verified: bool = False


def get_identity_provider() -> IdentityProvider:
    settings = get_settings()
    return SupabaseIdentityProvider(
        jwks_url=settings.supabase_jwks_url,
        audience=settings.supabase_jwt_audience,
    )


async def _resolve_principal_type(session: AsyncSession, auth_subject: str) -> PrincipalType:
    """Resolves SUPER_ADMIN strictly from security.principal_roles, never JWT body or client."""
    row = (
        await session.execute(
            text(
                """
                SELECT r.principal_type
                FROM security.principal_roles r
                JOIN finance.user_profiles p ON p.id = r.user_id
                WHERE p.auth_subject = CAST(:sub AS uuid)
                  AND r.principal_type = 'SUPER_ADMIN'
                  AND r.is_active = true
                LIMIT 1
                """
            ),
            {"sub": auth_subject},
        )
    ).first()
    return "SUPER_ADMIN" if row is not None else "USER"


async def get_current_principal(
    request: Request,
    provider: IdentityProvider = Depends(get_identity_provider),
    session: AsyncSession = Depends(get_db_session),
) -> Principal:
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise AppError(
            status_code=401,
            code="AUTHENTICATION_REQUIRED",
            message="Missing or invalid Authorization header.",
        )
    token = auth_header.removeprefix("Bearer ").strip()
    if not token:
        raise AppError(
            status_code=401,
            code="AUTHENTICATION_REQUIRED",
            message="Bearer token is empty.",
        )

    claims = provider.verify_access_token(token)
    sub = str(claims["sub"])
    aal = claims.get("aal", "aal1")

    principal_type: PrincipalType = "USER"
    if get_settings().database_url:
        principal_type = await _resolve_principal_type(session, sub)

    return Principal(
        user_id=sub,
        principal_type=principal_type,
        email=claims.get("email"),
        scopes=frozenset(),
        mfa_verified=(aal == "aal2"),
    )


def require_super_admin(
    principal: Principal = Depends(get_current_principal),
) -> Principal:
    if principal.principal_type != "SUPER_ADMIN":
        raise AppError(
            status_code=403,
            code="ADMIN_ACCESS_DENIED",
            message="Super Administrator privileges are required.",
        )
    if not principal.mfa_verified:
        raise AppError(
            status_code=403,
            code="MFA_REQUIRED",
            message="Multi-factor authentication is required for administrative access.",
        )
    return principal


def require_scope(required_scope: str) -> Callable[[Principal], Principal]:
    def _checker(principal: Principal = Depends(get_current_principal)) -> Principal:
        if required_scope not in principal.scopes:
            raise AppError(
                status_code=403,
                code="INSUFFICIENT_SCOPE",
                message=f"Missing required scope: {required_scope}",
            )
        return principal

    return _checker
