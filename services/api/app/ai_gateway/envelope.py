"""Structured, versioned inter-agent task envelope (v1.0)."""

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.ai_gateway.registry import AGENT_REGISTRY


class AgentTaskEnvelope(BaseModel):
    envelope_version: Literal["1.0"] = "1.0"
    execution_id: UUID
    task_id: UUID
    source_agent: str
    target_agent: str
    task_type: str = Field(min_length=2, max_length=80)
    payload: dict[str, Any] = Field(default_factory=dict)
    output_schema_id: str = Field(default="AgentResponse.v1", max_length=80)
    expires_at: datetime

    @field_validator("source_agent", "target_agent")
    @classmethod
    def validate_agent_exists(cls, v: str) -> str:
        if v not in AGENT_REGISTRY:
            raise ValueError(f"Agent '{v}' is not registered.")
        return v

    def is_expired(self, now: datetime | None = None) -> bool:
        ref = now or datetime.now(UTC)
        return ref >= self.expires_at
