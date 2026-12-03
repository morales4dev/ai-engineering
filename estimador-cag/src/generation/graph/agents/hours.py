"""Parallel per-task retrieval, optional agentic recovery, and estimate assembly."""

from __future__ import annotations

import logfire
import structlog
from langgraph.types import Command

from config import get_settings
from generation.agentic.recovery import RecoveryTask, run_task_hours_recovery_agent
from generation.agentic.tools import real_retrieval
from generation.graph.agents._common import build_estimate, flag_reason
from generation.rag.task_hours import estimate_tasks
from generation.rag.wizard import StructureModule, StructureRequest, StructureTask

log = structlog.get_logger()


async def estimate_task_hours(state: dict) -> dict:
    """Run one retrieval branch from a LangGraph Send payload."""
    with logfire.span("node: estimate_task_hours"):
        module = StructureModule(
            name=state["module"],
            tasks=[StructureTask(name=state["task"], description=state.get("description"))],
        )
        task_request = StructureRequest(modules=[module])
        estimated = (await estimate_tasks(task_request))[0]
        row = {
            **estimated.model_dump(mode="json"),
            "description": state.get("description"),
        }
        log.info(
            "graph_task_hours_complete",
            module=state["module"],
            task=state["task"],
            has_match=estimated.has_match,
            hours=estimated.estimated_hours,
        )
        return {"task_hours": [row]}


async def recover_and_handover(state: dict) -> Command:
    """Recover doubtful task estimates in one bounded S12 loop, then hand over."""
    with logfire.span("node: recover_and_handover"):
        settings = get_settings()
        approved = state.get("approved_modules") or []
        task_hours = list(state.get("task_hours") or [])
        descriptions = {
            (module.get("name"), task.get("name")): task.get("description")
            for module in approved
            for task in module.get("tasks") or []
        }
        flagged = [
            RecoveryTask(
                module=row["module"],
                task=row["task"],
                description=descriptions.get((row.get("module"), row.get("task"))),
                reason=reason,
            )
            for row in task_hours
            if (reason := flag_reason(row)) is not None
        ]

        recovered_count = 0
        if flagged and settings.OPENAI_API_KEY:

            async def retrieval(args):
                return await real_retrieval(
                    args,
                    top_k=settings.TASK_HOURS_TOP_K,
                    distance_threshold=settings.TASK_HOURS_DISTANCE_THRESHOLD,
                )

            from dependencies import get_llm_wrapper

            recovery = await run_task_hours_recovery_agent(
                flagged,
                wrapper=get_llm_wrapper(),
                model=settings.GENERATION_MODEL,
                reasoning_effort=settings.GENERATION_REASONING_EFFORT,
                max_iterations=10,
                retrieval_backend=retrieval,
            )
            by_key = {(row.get("module"), row.get("task")): row for row in task_hours}
            for key, derivation in recovery.derivations.items():
                if derivation.get("estimated_hours") is None:
                    continue
                previous = by_key.get(key, {"module": key[0], "task": key[1]})
                by_key[key] = {
                    **previous,
                    "estimated_hours": derivation["estimated_hours"],
                    "reliability": derivation["reliability"],
                    "dispersion": derivation["dispersion"],
                    "neighbors": derivation["neighbors"],
                    "has_match": True,
                    "hours_range": None,
                }
                recovered_count += 1
            task_hours = list(by_key.values())

        estimate = build_estimate(approved, task_hours)
        log.info(
            "graph_recovery_complete",
            flagged=len(flagged),
            recovered=recovered_count,
            total_engineer_days=estimate["total_engineer_days"],
        )
        return Command(
            goto="analysis_agent",
            update={"estimate": estimate, "task_hours": task_hours},
        )
