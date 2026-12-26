import base64
import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Any

from app.core.errors import AppError

DEFAULT_PAGE_LIMIT = 30
MAX_PAGE_LIMIT = 100


def clamp_limit(
    limit: int | None,
    *,
    default: int = DEFAULT_PAGE_LIMIT,
    max_limit: int = MAX_PAGE_LIMIT,
) -> int:
    if limit is None:
        return default
    if limit < 1:
        raise AppError(status_code=400, code="INVALID_LIMIT", message="Limit must be at least 1.")
    return min(limit, max_limit)


def compute_query_hash(params: dict[str, Any]) -> str:
    canonical = json.dumps(params, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class DecodedCursor:
    user_id: str
    query_hash: str
    sort: str
    key: list[Any]


class CursorCodec:
    """Opaque HMAC-SHA256 signed keyset cursor bound to user and query context."""

    def __init__(self, secret: str) -> None:
        self._secret = secret.encode("utf-8")

    def _sign(self, payload_b64: bytes) -> str:
        sig = hmac.new(self._secret, payload_b64, hashlib.sha256).digest()
        return base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")

    def encode(self, *, user_id: str, query_hash: str, sort: str, key: list[Any]) -> str:
        payload = {"v": 1, "uid": user_id, "qhash": query_hash, "sort": sort, "k": key}
        raw = json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")
        payload_b64 = base64.urlsafe_b64encode(raw).rstrip(b"=")
        sig = self._sign(payload_b64)
        return f"{payload_b64.decode('ascii')}.{sig}"

    def decode(
        self,
        cursor: str,
        *,
        expected_user_id: str,
        expected_query_hash: str,
        expected_sort: str,
    ) -> DecodedCursor:
        parts = cursor.split(".")
        if len(parts) != 2:
            raise AppError(
                status_code=400,
                code="INVALID_CURSOR",
                message="Malformed pagination cursor.",
            )
        payload_str, sig = parts
        expected_sig = self._sign(payload_str.encode("ascii"))
        if not hmac.compare_digest(sig, expected_sig):
            raise AppError(
                status_code=400,
                code="INVALID_CURSOR",
                message="Invalid pagination cursor signature.",
            )

        padded = payload_str + "=" * (-len(payload_str) % 4)
        try:
            data = json.loads(base64.urlsafe_b64decode(padded))
        except Exception as exc:
            raise AppError(
                status_code=400, code="INVALID_CURSOR", message="Corrupted pagination cursor."
            ) from exc

        if data.get("uid") != expected_user_id:
            raise AppError(
                status_code=403,
                code="CURSOR_OWNERSHIP_MISMATCH",
                message="Cursor does not belong to the authenticated user.",
            )
        if data.get("qhash") != expected_query_hash or data.get("sort") != expected_sort:
            raise AppError(
                status_code=400,
                code="CURSOR_QUERY_MISMATCH",
                message="Cursor does not match the current filters or sort order.",
            )

        return DecodedCursor(
            user_id=data["uid"],
            query_hash=data["qhash"],
            sort=data["sort"],
            key=data["k"],
        )
