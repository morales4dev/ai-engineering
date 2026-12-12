"""Reproduce a router ping-pong and show the legality-guard fix."""

from __future__ import annotations

MAX_ROUTING_STEPS = 8
_ORDER = ["requirements_extractor", "budget_searcher"]


def _already_ran(agent: str, history: list[dict]) -> bool:
    return any(record["next_agent"] == agent for record in history)


def _legal(target: str, history: list[dict], *, guard: bool) -> bool:
    if target == "finish":
        return True
    if target not in _ORDER:
        return False
    inputs_ready = target == "requirements_extractor" or _already_ran(
        "requirements_extractor", history
    )
    return inputs_ready and (not guard or not _already_ran(target, history))


def _fallback(history: list[dict], *, guard: bool) -> str:
    return next(
        (agent for agent in _ORDER if _legal(agent, history, guard=guard)),
        "finish",
    )


def run_router(
    route_script: list[str], *, guard: bool = False, max_steps: int = MAX_ROUTING_STEPS
) -> list[dict]:
    history = []
    for step in range(max_steps + 1):
        if step >= max_steps:
            history.append(
                {"step": step, "next_agent": "finish", "source": "limit"}
            )
            break
        proposed = route_script[step % len(route_script)] if route_script else "finish"
        if _legal(proposed, history, guard=guard):
            target, source = proposed, "llm"
        else:
            target, source = _fallback(history, guard=guard), "fallback"
        history.append({"step": step, "next_agent": target, "source": source})
        if target == "finish":
            break
    return history
