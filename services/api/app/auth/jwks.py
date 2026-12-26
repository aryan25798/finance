from abc import ABC, abstractmethod
from typing import Any

import httpx
import jwt
from jwt import PyJWKClient

from app.core.errors import AppError


class IdentityProvider(ABC):
    @abstractmethod
    def verify_access_token(self, token: str) -> dict[str, Any]:
        """Verify a bearer access token and return validated claims."""

    @abstractmethod
    async def check_health(self) -> bool:
        """Check identity provider JWKS reachability."""


class SupabaseIdentityProvider(IdentityProvider):
    """Verifies Supabase OIDC JWTs (RS256/ES256) against the project JWKS endpoint."""

    def __init__(self, *, jwks_url: str, audience: str = "authenticated") -> None:
        self._jwks_url = jwks_url
        self._audience = audience
        self._jwk_client = PyJWKClient(jwks_url) if jwks_url else None

    def verify_access_token(self, token: str) -> dict[str, Any]:
        if not self._jwk_client:
            raise AppError(
                status_code=503,
                code="AUTH_NOT_CONFIGURED",
                message="Identity provider is not configured.",
            )
        try:
            signing_key = self._jwk_client.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256", "ES256"],
                audience=self._audience,
                options={"require": ["exp", "sub"]},
            )
            return claims
        except jwt.PyJWTError as exc:
            raise AppError(
                status_code=401,
                code="INVALID_ACCESS_TOKEN",
                message="Access token is invalid or expired.",
            ) from exc

    async def check_health(self) -> bool:
        if not self._jwks_url:
            return False
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(self._jwks_url)
            return resp.status_code == 200
