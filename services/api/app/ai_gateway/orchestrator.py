"""Controlled multi-agent state-machine orchestrator with durable checkpoints & MCP tools."""

import hashlib
import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_gateway.envelope import AgentTaskEnvelope
from app.ai_gateway.provider import CircuitBreaker, LLMProvider, SafeFallbackProvider
from app.core.pagination import CursorCodec
from app.mcp.internal_finance import invoke_internal_tool

_INTENT_KEYWORDS: list[tuple[tuple[str, ...], str, str]] = [
    (("budget", "limit", "overspend"), "budget_planner", "ANALYZE_BUDGET"),
    (("subscription", "renewal", "bill", "recurring"), "subscription_manager", "CHECK_SUBS"),
    (("goal", "save", "saving", "emergency fund"), "savings_goals_agent", "TRACK_GOALS"),
    (("report", "export", "financial year", "fy"), "report_generator", "GENERATE_REPORT"),
    (("add ", "record ", "reverse", "expense ", "search "), "transaction_assistant", "TXN_ASSIST"),
]

_DEFAULT_AGENT_TOOL: dict[str, str] = {
    "finance_analyst": "finance.get_summary",
    "budget_planner": "finance.get_budget_status",
    "subscription_manager": "subscriptions.get_upcoming",
    "savings_goals_agent": "goals.get_progress",
    "transaction_assistant": "transactions.search",
    "report_generator": "reports.generate_monthly",
}


def route_intent(prompt: str) -> tuple[str, str]:
    lowered = prompt.lower()
    for keywords, target_agent, task_type in _INTENT_KEYWORDS:
        if any(k in lowered for k in keywords):
            return target_agent, task_type
    return "finance_analyst", "ANALYZE_FINANCES"


class MultiAgentOrchestrator:
    def __init__(
        self,
        provider: LLMProvider | None = None,
        breaker: CircuitBreaker | None = None,
    ) -> None:
        self._provider: LLMProvider = provider or SafeFallbackProvider()
        self._breaker: CircuitBreaker = breaker or CircuitBreaker()

    async def execute_run(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        conversation_id: UUID,
        prompt: str,
        cursor_codec: CursorCodec | None = None,
    ) -> dict[str, Any]:
        # 1. Persist user message
        await session.execute(
            text(
                """
                INSERT INTO ai.messages (user_id, conversation_id, role, content)
                VALUES (:uid, :cid, 'USER', :content)
                """
            ),
            {"uid": str(user_id), "cid": str(conversation_id), "content": prompt},
        )

        # 2. Supervisor routes intent (zero financial tools held by supervisor)
        target_agent, task_type = route_intent(prompt)
        checkpoint: dict[str, Any] = {
            "state": "RUNNING",
            "routed_by": "supervisor",
            "target_agent": target_agent,
            "task_type": task_type,
        }

        exec_row = (
            await session.execute(
                text(
                    """
                    INSERT INTO ai.agent_executions
                        (user_id, conversation_id, status, current_node, checkpoint_json)
                    VALUES
                        (:uid, :cid, 'RUNNING', :node, CAST(:ckpt AS jsonb))
                    RETURNING id
                    """
                ),
                {
                    "uid": str(user_id),
                    "cid": str(conversation_id),
                    "node": target_agent,
                    "ckpt": json.dumps(checkpoint),
                },
            )
        ).mappings().one()
        execution_id = UUID(str(exec_row["id"]))

        # 3. Validate & persist structured AgentTaskEnvelope v1.0
        task_id = uuid4()
        envelope = AgentTaskEnvelope(
            execution_id=execution_id,
            task_id=task_id,
            source_agent="supervisor",
            target_agent=target_agent,
            task_type=task_type,
            payload={"prompt_preview": prompt[:500]},
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        await session.execute(
            text(
                """
                INSERT INTO ai.agent_tasks
                    (id, user_id, execution_id, source_agent, target_agent,
                     task_type, envelope_version, payload_json, status, expires_at)
                VALUES
                    (:tid, :uid, :eid, :src, :dst, :ttype, :ver,
                     CAST(:payload AS jsonb), 'RUNNING', :exp)
                """
            ),
            {
                "tid": str(envelope.task_id),
                "uid": str(user_id),
                "eid": str(envelope.execution_id),
                "src": envelope.source_agent,
                "dst": envelope.target_agent,
                "ttype": envelope.task_type,
                "ver": envelope.envelope_version,
                "payload": json.dumps(envelope.payload),
                "exp": envelope.expires_at,
            },
        )

        # 4. Invoke approved Internal Finance MCP tool and record verified audit row
        verified_tools: list[dict[str, Any]] = []
        tool_calls_count = 0
        tool_name = _DEFAULT_AGENT_TOOL.get(target_agent)
        if tool_name and cursor_codec is not None:
            tool_params: dict[str, Any] = {"currency": "INR"}
            args_hash = hashlib.sha256(
                json.dumps(tool_params, sort_keys=True).encode()
            ).hexdigest()
            t0 = time.perf_counter()
            tool_result = await invoke_internal_tool(
                session,
                user_id=user_id,
                agent_key=target_agent,
                tool_name=tool_name,
                parameters=tool_params,
                cursor_codec=cursor_codec,
            )
            dur_ms = int((time.perf_counter() - t0) * 1000)
            tool_calls_count = 1
            await session.execute(
                text(
                    """
                    INSERT INTO ai.tool_invocations
                        (user_id, execution_id, task_id, agent_key, tool_name,
                         args_hash, result_status, duration_ms)
                    VALUES (:uid, :eid, :tid, :akey, :tname, :ahash, 'OK', :dur)
                    """
                ),
                {
                    "uid": str(user_id),
                    "eid": str(execution_id),
                    "tid": str(task_id),
                    "akey": target_agent,
                    "tname": tool_name,
                    "ahash": args_hash,
                    "dur": dur_ms,
                },
            )
            verified_tools.append(
                {"tool_name": tool_name, "status": "OK", "result": tool_result}
            )

        # 5. Call LLM provider behind circuit breaker (graceful fallback on failure)
        if self._breaker.is_open:
            result = await SafeFallbackProvider().generate(agent_key=target_agent, prompt=prompt)
        else:
            try:
                result = await self._provider.generate(agent_key=target_agent, prompt=prompt)
                self._breaker.record_success()
            except Exception:
                self._breaker.record_failure()
                result = await SafeFallbackProvider().generate(
                    agent_key=target_agent, prompt=prompt
                )

        # 6. Complete task & execution checkpoint
        final_ckpt = {
            **checkpoint,
            "state": "COMPLETED",
            "degraded": result.degraded,
            "tool_calls_count": tool_calls_count,
            "completed_at": datetime.now(UTC).isoformat(),
        }
        await session.execute(
            text(
                """
                UPDATE ai.agent_tasks
                SET status = 'COMPLETED', output_json = CAST(:out AS jsonb)
                WHERE id = :tid AND user_id = :uid
                """
            ),
            {
                "tid": str(task_id),
                "uid": str(user_id),
                "out": json.dumps(
                    {
                        "degraded": result.degraded,
                        "tokens_used": result.tokens_used,
                        "tool_calls_count": tool_calls_count,
                    }
                ),
            },
        )
        await session.execute(
            text(
                """
                UPDATE ai.agent_executions
                SET status = 'COMPLETED',
                    current_node = 'done',
                    checkpoint_json = CAST(:ckpt AS jsonb),
                    tool_calls_count = :tcount,
                    tokens_used = :tokens,
                    cost_usd = CAST(:cost AS numeric(10,6)),
                    completed_at = now()
                WHERE id = :eid AND user_id = :uid
                """
            ),
            {
                "eid": str(execution_id),
                "uid": str(user_id),
                "ckpt": json.dumps(final_ckpt),
                "tcount": tool_calls_count,
                "tokens": result.tokens_used,
                "cost": result.cost_usd,
            },
        )

        # 7. Persist assistant reply & update conversation counters
        msg_row = (
            await session.execute(
                text(
                    """
                    INSERT INTO ai.messages
                        (user_id, conversation_id, role, content, execution_id, token_count)
                    VALUES (:uid, :cid, 'ASSISTANT', :content, :eid, :tokens)
                    RETURNING id, created_at
                    """
                ),
                {
                    "uid": str(user_id),
                    "cid": str(conversation_id),
                    "content": result.text,
                    "eid": str(execution_id),
                    "tokens": result.tokens_used,
                },
            )
        ).mappings().one()

        await session.execute(
            text(
                """
                UPDATE ai.conversations
                SET last_message_at = now(), message_count = message_count + 2
                WHERE id = :cid AND user_id = :uid
                """
            ),
            {"cid": str(conversation_id), "uid": str(user_id)},
        )

        return {
            "execution_id": str(execution_id),
            "task_id": str(task_id),
            "target_agent": target_agent,
            "task_type": task_type,
            "status": "COMPLETED",
            "degraded": result.degraded,
            "tool_calls_count": tool_calls_count,
            "verified_tool_results": verified_tools,
            "assistant_message": {
                "id": str(msg_row["id"]),
                "role": "ASSISTANT",
                "content": result.text,
                "created_at": msg_row["created_at"].isoformat(),
            },
        }
