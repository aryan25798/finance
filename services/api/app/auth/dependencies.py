from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from fastapi import Depends, Request

from app.auth.jwks import IdentityProvider, SupabaseIdentityProvider
from app.core.config import get_settings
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


def get_current_principal(
    request: Request,
    provider: IdentityProvider = Depends(get_identity_provider),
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
    aal = claims.get("aal", "aal1")
    return Principal(
        user_id=str(claims["sub"]),
        principal_type="USER",  # Elevated strictly from DB security.principal_roles, never JWT body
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
