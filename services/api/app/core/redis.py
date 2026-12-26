import json
from typing import Any

import httpx


def user_cache_key(user_id: str, namespace: str, key: str) -> str:
    """Enforces strict per-user cache key isolation."""
    if not user_id or ":" in user_id:
        raise ValueError("Invalid user_id for cache key.")
    return f"u:{user_id}:{namespace}:{key}"


class UpstashRestRedisClient:
    """Async Upstash Redis REST client supporting ping, get, set, and delete."""

    def __init__(self, rest_url: str, rest_token: str, timeout_s: float = 5.0) -> None:
        self._base_url = rest_url.strip().rstrip("/")
        self._token = rest_token.strip()
        self._timeout_s = timeout_s

    @property
    def is_configured(self) -> bool:
        return bool(self._base_url and self._token)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    async def command(self, *parts: str | int) -> Any:
        if not self.is_configured:
            raise RuntimeError("Upstash Redis REST client is not configured.")
        async with httpx.AsyncClient(timeout=self._timeout_s) as client:
            resp = await client.post(
                self._base_url,
                headers=self._headers(),
                json=list(parts),
            )
            resp.raise_for_status()
            body = resp.json()
            if isinstance(body, dict) and body.get("error"):
                raise RuntimeError("Upstash Redis command failed.")
            return body.get("result")

    async def ping(self) -> bool:
        return (await self.command("PING")) == "PONG"

    async def get_json(self, key: str) -> Any | None:
        raw = await self.command("GET", key)
        if raw is None:
            return None
        return json.loads(raw)

    async def set_json(self, key: str, value: Any, ttl_seconds: int = 60) -> None:
        await self.command("SET", key, json.dumps(value), "EX", int(ttl_seconds))

    async def delete(self, key: str) -> None:
        await self.command("DEL", key)
