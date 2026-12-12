"""Agent-level guards for the Supervisor's irreversible save action.

This is an in-memory teaching sink, not durable persistence or an OS sandbox.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from time import perf_counter
from typing import Any

import structlog

from config import get_settings

log = structlog.get_logger()

SAVE_ESTIMATE_TOOL = "save_estimate"


class ToolRisk(str, Enum):
    READ = "read"
    WRITE = "write"
    IRREVERSIBLE = "irreversible"


TOOL_RISK: dict[str, ToolRisk] = {
    "search_budgets": ToolRisk.READ,
    "calculate_estimate": ToolRisk.READ,
    "validate_estimate": ToolRisk.READ,
    SAVE_ESTIMATE_TOOL: ToolRisk.IRREVERSIBLE,
}

AGENT_TOOL_GRANTS: dict[str, frozenset[str]] = {
    "requirements_extractor": frozenset(),
    "budget_searcher": frozenset({"search_budgets"}),
    "estimate_generator": frozenset({"calculate_estimate"}),
    "coherence_validator": frozenset({"validate_estimate"}),
    "persistence_agent": frozenset({SAVE_ESTIMATE_TOOL}),
}


class GrantVerificationError(RuntimeError):
    """Raised when an agent grant has no corresponding risk declaration."""


def verify_tool_grants(known_tools: set[str] | None = None) -> None:
    known = known_tools if known_tools is not None else set(TOOL_RISK)
    for agent, tools in AGENT_TOOL_GRANTS.items():
        for tool in tools:
            if tool not in TOOL_RISK:
                raise GrantVerificationError(
                    f"agent {agent!r} is granted {tool!r}, but its risk is not declared"
                )
            if tool not in known:
                raise GrantVerificationError(f"agent {agent!r} is granted unknown tool {tool!r}")


@dataclass(frozen=True)
class ActionRequest:
    agent: str
    tool: str
    args: Any
    estimation_id: str | None
    step: int


@dataclass(frozen=True)
class GuardDecision:
    allowed: bool
    requires_human_approval: bool = False
    reason: str = ""
    risk: ToolRisk | None = None
    redacted_args: dict[str, Any] = field(default_factory=dict)


_SENSITIVE_KEYS = {"transcript", "note", "content", "body", "reasoning"}


def _redact_value(value: Any, *, key: str | None = None) -> Any:
    if key is not None and key.casefold() in _SENSITIVE_KEYS:
        return "[redacted]"
    if isinstance(value, dict):
        return {
            child_key: _redact_value(child, key=child_key) for child_key, child in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(child) for child in value]
    if isinstance(value, str) and len(value) > 80:
        return value[:77] + "..."
    return value


def _redact(args: dict[str, Any]) -> dict[str, Any]:
    return _redact_value(args)


def _digest(args: dict[str, Any]) -> str:
    canonical = json.dumps(args, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def _human_approved(state: dict[str, Any]) -> bool:
    decision = state.get("human_decision") or {}
    return decision.get("decision", decision.get("action")) == "approve"


def guard_action(request: ActionRequest, state: dict[str, Any]) -> GuardDecision:
    args = request.args if isinstance(request.args, dict) else {}
    redacted = _redact(args)
    risk = TOOL_RISK.get(request.tool)
    grants = AGENT_TOOL_GRANTS.get(request.agent, frozenset())

    if request.tool not in grants:
        return GuardDecision(
            False,
            reason=f"agent {request.agent!r} is not granted tool {request.tool!r}",
            risk=risk,
            redacted_args=redacted,
        )
    if not isinstance(request.args, dict):
        return GuardDecision(
            False, reason="arguments must be an object", risk=risk, redacted_args=redacted
        )

    run_id = state.get("estimation_id")
    if request.estimation_id != run_id:
        return GuardDecision(
            False,
            reason="action estimation_id does not match the current run",
            risk=risk,
            redacted_args=redacted,
        )
    args_id = request.args.get("estimation_id")
    if args_id is not None and args_id != run_id:
        return GuardDecision(
            False,
            reason="argument estimation_id does not match the current run",
            risk=risk,
            redacted_args=redacted,
        )
    if request.tool == SAVE_ESTIMATE_TOOL and not request.args.get("estimate"):
        return GuardDecision(
            False,
            reason="save_estimate requires a non-empty estimate",
            risk=risk,
            redacted_args=redacted,
        )
    if risk == ToolRisk.IRREVERSIBLE and not _human_approved(state):
        return GuardDecision(
            True,
            requires_human_approval=True,
            reason="irreversible action requires human approval",
            risk=risk,
            redacted_args=redacted,
        )
    return GuardDecision(True, reason="ok", risk=risk, redacted_args=redacted)


SaveSink = Callable[[str, dict[str, Any]], dict[str, Any]]
PERSISTED: dict[str, dict[str, Any]] = {}


def _default_sink(estimation_id: str, estimate: dict[str, Any]) -> dict[str, Any]:
    record = {"estimation_id": estimation_id, "estimate": estimate}
    PERSISTED[estimation_id] = record
    log.info(
        "persistence_would_write",
        estimation_id=estimation_id,
        total_engineer_days=estimate.get("total_engineer_days"),
    )
    return {"ok": True, "stored": True, "storage": "in_memory_demo"}


async def execute_guarded(
    request: ActionRequest,
    state: dict[str, Any],
    *,
    sink: SaveSink | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    settings = get_settings()
    started = perf_counter()
    args = request.args if isinstance(request.args, dict) else {}
    digest = _digest(args)
    decision = guard_action(request, state)
    preview = str(decision.redacted_args)[: settings.SUPERVISOR_AUDIT_ARGS_PREVIEW_CHARS]

    def contribution(outcome: str, summary: str) -> dict[str, Any]:
        return {
            "step": request.step,
            "agent": request.agent,
            "action": f"tool:{request.tool}",
            "tool": request.tool,
            "outcome": outcome,
            "summary": summary[:200],
            "args_digest": digest,
            "duration_ms": int((perf_counter() - started) * 1000),
            "risk": decision.risk.value if decision.risk else None,
        }

    if not decision.allowed:
        log.error(
            "agent_privilege_denied",
            estimation_id=request.estimation_id,
            step=request.step,
            agent=request.agent,
            tool=request.tool,
            args_digest=digest,
            args_preview=preview,
            reason=decision.reason,
        )
        return (
            {"ok": False, "error": "denied", "summary": decision.reason},
            contribution("denied", decision.reason),
        )

    if decision.requires_human_approval:
        log.warning(
            "agent_action_deferred",
            estimation_id=request.estimation_id,
            step=request.step,
            agent=request.agent,
            tool=request.tool,
            args_digest=digest,
            args_preview=preview,
            reason=decision.reason,
        )
        return (
            {"ok": False, "error": "awaiting_human_approval", "summary": decision.reason},
            contribution("deferred", decision.reason),
        )

    run_sink = sink or _default_sink
    result = run_sink(request.estimation_id or "", request.args["estimate"])
    log.info(
        "agent_action",
        estimation_id=request.estimation_id,
        step=request.step,
        agent=request.agent,
        tool=request.tool,
        outcome="ok",
        risk=decision.risk.value if decision.risk else None,
        args_digest=digest,
        args_preview=preview,
        result_summary="estimate saved to in-memory demo sink",
    )
    return result, contribution("ok", "estimate saved to in-memory demo sink")
