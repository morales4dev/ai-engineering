"""Assess estimate reliability without changing its calculated numbers."""

from __future__ import annotations

import asyncio

import logfire
import structlog

from config import get_settings
from generation.graph.schemas import ReliabilityReport

log = structlog.get_logger()

_PROMPT = (
    "You are an estimation reviewer. Assess only the supplied module/task estimate. "
    "Report overall confidence, specific weak points (ungrounded tasks, low reliability, "
    "or contradictory analogs), and a concise honest summary. Do not change or invent "
    "numbers. The grounded task ratio is computed by the application; repeat it exactly."
)


def _grounded_ratio(estimate: dict) -> float:
    tasks = [task for module in estimate.get("modules") or [] for task in module.get("tasks") or []]
    return (
        round(sum(task.get("estimated_hours") is not None for task in tasks) / len(tasks), 3)
        if tasks
        else 0.0
    )


def _estimate_digest(estimate: dict, ratio: float) -> str:
    lines = [
        f"total_engineer_days: {estimate.get('total_engineer_days')}",
        f"total_engineer_hours: {estimate.get('total_engineer_hours')}",
        f"grounded_task_ratio: {ratio}",
        "tasks:",
    ]
    for module in estimate.get("modules") or []:
        for task in module.get("tasks") or []:
            lines.append(
                f"- [{module.get('name')}] {task.get('name')}: "
                f"{task.get('estimated_hours')}h; reliability={task.get('reliability')}; "
                f"has_match={task.get('has_match')}; range={task.get('hours_range')}"
            )
    return "\n".join(lines)


async def analysis_agent(state: dict) -> dict:
    with logfire.span("node: analysis_agent"):
        from dependencies import get_llm_wrapper

        settings = get_settings()
        estimate = state.get("estimate") or {}
        ratio = _grounded_ratio(estimate)
        report, _meta = await asyncio.to_thread(
            get_llm_wrapper().complete_structured,
            system_prompt=_PROMPT,
            user_message=_estimate_digest(estimate, ratio),
            response_model=ReliabilityReport,
            model_override=settings.GRAPH_ANALYSIS_MODEL,
            max_tokens=settings.GENERATION_MAX_TOKENS,
        )
        report.grounded_task_ratio = ratio
        log.info(
            "graph_analysis_complete",
            confidence=report.overall_confidence,
            grounded_task_ratio=ratio,
            weak_points=len(report.weak_points),
        )
        return {"analysis_report": report.model_dump(mode="json")}
