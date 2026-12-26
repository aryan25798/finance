"""LLM provider abstraction with circuit breaker and graceful degradation."""

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class LLMResult:
    text: str
    tokens_used: int
    cost_usd: str
    degraded: bool = False


class CircuitBreaker:
    """Simple fail-fast breaker protecting API threads from stalled LLM providers."""

    def __init__(self, *, failure_threshold: int = 3, reset_timeout_s: float = 30.0) -> None:
        self._failure_threshold = failure_threshold
        self._reset_timeout_s = reset_timeout_s
        self._failures = 0
        self._opened_at: float | None = None

    @property
    def is_open(self) -> bool:
        if self._opened_at is None:
            return False
        if (time.monotonic() - self._opened_at) >= self._reset_timeout_s:
            self._opened_at = None
            self._failures = 0
            return False
        return True

    def record_success(self) -> None:
        self._failures = 0
        self._opened_at = None

    def record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self._failure_threshold:
            self._opened_at = time.monotonic()


class LLMProvider(ABC):
    @abstractmethod
    async def generate(self, *, agent_key: str, prompt: str) -> LLMResult:
        """Generate a bounded specialist response."""


class SafeFallbackProvider(LLMProvider):
    """Deterministic fallback used when external LLM API keys are absent or unavailable."""

    async def generate(self, *, agent_key: str, prompt: str) -> LLMResult:
        summary = prompt.strip()[:120]
        return LLMResult(
            text=(
                f"[{agent_key}] Request queued and analyzed in safe fallback mode "
                f"(no external LLM provider configured). Prompt preview: '{summary}'. "
                "No financial records were modified."
            ),
            tokens_used=0,
            cost_usd="0.000000",
            degraded=True,
        )
