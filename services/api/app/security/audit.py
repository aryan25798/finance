import hashlib
import json
from typing import Any

GENESIS_HASH = "0" * 64


def compute_audit_hash(prev_hash: str, payload: dict[str, Any]) -> str:
    """Computes a deterministic SHA-256 hash chain link for append-only audit rows."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    material = f"{prev_hash}:{canonical}".encode()
    return hashlib.sha256(material).hexdigest()


def verify_audit_chain(entries: list[tuple[str, str, dict[str, Any]]]) -> bool:
    """
    Verifies a sequence of (prev_hash, row_hash, payload) records.
    Returns False immediately if any link or payload was tampered with.
    """
    expected_prev = GENESIS_HASH
    for prev_hash, row_hash, payload in entries:
        if prev_hash != expected_prev:
            return False
        if compute_audit_hash(prev_hash, payload) != row_hash:
            return False
        expected_prev = row_hash
    return True
