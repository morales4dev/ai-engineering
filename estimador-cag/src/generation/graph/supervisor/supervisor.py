"""Runtime routing for the Session 14 supervisor graph."""

from __future__ import annotations

import asyncio
from typing import Literal

import logfire
import structlog
from langgraph.types import Command

from config import get_settings
from dependencies import get_llm_wrapper
from generation.graph.supervisor.schemas import SupervisorDecision
from generation.graph.supervisor.state import RoutingRecord, SupervisorState

log = structlog.get_logger()

_AGENTS = (
    "requirements_extractor",
    "budget_searcher",
    "estimate_generator",
    "coherence_validator",
)

_SYSTEM_PROMPT = """\
You route a software-estimation graph. Select the next specialist that can make progress
from the state summary, or choose finish only after estimate validation is complete.
Do not perform estimation work. Return one next_agent and a short factual reason.
"""


def _already_ran(agent: str, state: SupervisorState) -> bool:
    return any(entry.get("next_agent") == agent for entry in state.get("routing_history") or [])


def _legal(target: str, state: SupervisorState) -> bool:
    if target == "requirements_extractor":
        return bool(state.get("transcript")) and not _already_ran(target, state)
    if target == "budget_searcher":
        return (
            bool(state.get("components"))
            and _already_ran("requirements_extractor", state)
            and not _already_ran(target, state)
        )
    if target == "estimate_generator":
        return (
            bool(state.get("components"))
            and _already_ran("budget_searcher", state)
            and not _already_ran(target, state)
        )
    if target == "coherence_validator":
        return state.get("estimate") is not None and not _already_ran(target, state)
    if target == "finish":
        return bool(state.get("validation")) and _already_ran("coherence_validator", state)
    return False


def _fallback_next(state: SupervisorState) -> str:
    return next((agent for agent in _AGENTS if _legal(agent, state)), "finish")


def _state_summary(state: SupervisorState) -> str:
    components = state.get("components") or []
    matches = state.get("budget_matches") or []
    covered = {item["component"] for item in matches}
    return "\n".join(
        [
            f"requirements: {len(state.get('requirements') or [])}",
            f"components: {len(components)}",
            (
                f"budget references: {len(matches)}; components covered: "
                f"{len(covered)}/{len(components)}"
            ),
            f"estimate: {'present' if state.get('estimate') is not None else 'absent'}",
            f"validation: {'complete' if state.get('validation') else 'pending'}",
            "agents already dispatched: "
            + (
                ", ".join(
                    entry.get("next_agent", "") for entry in state.get("routing_history") or []
                )
                or "none"
            ),
        ]
    )


async def supervisor(state: SupervisorState) -> Command:
    """Choose one legal worker, recording every routing decision in state and trace."""
    settings = get_settings()
    step = int(state.get("supervisor_steps") or 0)
    if step >= settings.SUPERVISOR_MAX_STEPS:
        raise RuntimeError(f"Supervisor exceeded its {settings.SUPERVISOR_MAX_STEPS}-step budget.")

    source: Literal["llm", "fallback"] = "llm"
    try:
        with logfire.span("supervisor: route"):
            decision, _meta = await asyncio.to_thread(
                get_llm_wrapper().complete_structured,
                system_prompt=_SYSTEM_PROMPT,
                user_message=_state_summary(state),
                response_model=SupervisorDecision,
                model_override=settings.SUPERVISOR_ROUTER_MODEL,
            )
        target = decision.next_agent
        reason = decision.reason
        if not _legal(target, state):
            source = "fallback"
            proposed = target
            target = _fallback_next(state)
            reason = f"Rejected illegal route {proposed!r}; using {target!r}."
    except Exception as exc:  # noqa: BLE001 — routing must survive an LLM failure.
        source = "fallback"
        target = _fallback_next(state)
        reason = f"Router unavailable ({type(exc).__name__}); using {target!r}."
        log.error("supervisor_route_failed", error_type=type(exc).__name__, error=str(exc))

    if target == "finish" and not _legal(target, state):
        raise RuntimeError("Supervisor has no legal next step; refusing to finish incomplete work.")

    record: RoutingRecord = {
        "step": step,
        "next_agent": target,
        "reason": reason,
        "source": source,
    }
    log.info(
        "supervisor_route",
        step=step,
        next_agent=target,
        source=source,
        reason=reason,
    )
    return Command(
        goto="human_review_gate" if target == "finish" else target,
        update={
            "supervisor_steps": step + 1,
            "routing_history": [record],
            "trace": [{"node": "supervisor", "summary": f"{target}: {reason}"}],
        },
    )
