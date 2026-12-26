"""External MCP Integration Gateway: SSRF guard, schema pinning, untrusted output wrapper."""

import hashlib
import ipaddress
import json
from typing import Any
from urllib.parse import urlparse

from app.core.errors import AppError

MAX_EXTERNAL_PAYLOAD_BYTES = 32_768
_BLOCKED_HOSTNAMES = frozenset({"localhost", "metadata.google.internal"})


def validate_external_mcp_url(raw_url: str) -> str:
    """Strict SSRF guard: HTTPS only, blocks loopback, RFC1918, link-local, and metadata hosts."""
    parsed = urlparse(raw_url.strip())
    if parsed.scheme.lower() != "https":
        raise AppError(
            status_code=400,
            code="SSRF_BLOCKED",
            message="External MCP servers must use HTTPS.",
        )
    host = (parsed.hostname or "").lower().strip(".")
    if not host or host in _BLOCKED_HOSTNAMES or host.endswith(".local"):
        raise AppError(
            status_code=400,
            code="SSRF_BLOCKED",
            message="External MCP hostname is blocked by egress policy.",
        )
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return raw_url.strip()

    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        raise AppError(
            status_code=400,
            code="SSRF_BLOCKED",
            message="External MCP IP address is blocked by egress policy.",
        )
    return raw_url.strip()


def compute_tool_pin_hash(
    *, tool_name: str, description: str, input_schema: dict[str, Any]
) -> str:
    canonical = json.dumps(
        {"tool_name": tool_name, "description": description, "input_schema": input_schema},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def verify_tool_pin(
    *,
    pinned_sha256: str,
    tool_name: str,
    description: str,
    input_schema: dict[str, Any],
) -> tuple[bool, str]:
    """Detects MCP tool poisoning / schema drift; returns (matches, actual_hash)."""
    actual = compute_tool_pin_hash(
        tool_name=tool_name, description=description, input_schema=input_schema
    )
    return actual == pinned_sha256, actual


def wrap_untrusted_mcp_output(server_key: str, tool_name: str, payload: Any) -> dict[str, Any]:
    """Tags external MCP output as untrusted data and caps payload size."""
    raw = json.dumps(payload, default=str)
    truncated = len(raw.encode()) > MAX_EXTERNAL_PAYLOAD_BYTES
    data = raw[:MAX_EXTERNAL_PAYLOAD_BYTES] if truncated else payload
    return {
        "source": f"external_mcp:{server_key}:{tool_name}",
        "trusted": False,
        "truncated": truncated,
        "content": data,
    }
