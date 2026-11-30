"""Persist the guided structure, task-hours and human verification stages."""

from __future__ import annotations

import time
from datetime import UTC, datetime

from openai.types.shared import ReasoningEffort

from config import get_settings
from dependencies import get_llm_wrapper
from generation.agentic.recovery import (
    RecoveryResult,
    RecoveryTask,
    run_task_hours_recovery_agent,
)
from generation.agentic.tools import real_retrieval
from generation.rag.errors import GenerationError
from generation.rag.observability import log_stage
from generation.rag.query_reformulator import compose_search_text, reformulate_query
from generation.rag.schemas import ReformulationResult
from generation.rag.structure import generate_structure
from generation.rag.task_hours import estimate_tasks
from generation.rag.wizard import CostModule, StructureRequest, TaskNeighbor, WizardRun
from schemas.agent_profiles import AgentProfile
from services import agent_profiles
from services import estimation_runs as runs_store
from services.estimation_runs import RunNotFound
from services.llm_wrapper import MODEL_COSTS

_LOW_RELIABILITY_THRESHOLD = 0.35


class RunStepConflict(Exception):
    def __init__(self, run_id: int, need: str) -> None:
        super().__init__(f"estimation run {run_id} is missing {need}")
        self.run_id = run_id
        self.need = need


def _load(run_id: int) -> WizardRun:
    run = runs_store.get(run_id)
    if run is None:
        raise RunNotFound(run_id)
    if run.workflow_version != "s10":
        raise RunStepConflict(run_id, "a session 10 workflow (legacy run is read-only)")
    return run


def _elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def _agent_profile(profile_id: int | None) -> AgentProfile | None:
    return agent_profiles.get_profile(profile_id) if profile_id is not None else None


def _agent_options(
    profile: AgentProfile | None,
    *,
    require_llm: bool = True,
) -> tuple[str, ReasoningEffort, str | None, int]:
    settings = get_settings()
    model = (profile.model if profile else None) or settings.GENERATION_MODEL
    available = {name for name in MODEL_COSTS if name.startswith("gpt-5")}
    if require_llm and not settings.OPENAI_API_KEY:
        raise GenerationError("OPENAI_API_KEY is not configured for agent-assisted estimation.")
    if model.split("/", 1)[-1] not in available:
        raise GenerationError("Agent-assisted estimation requires an available GPT-5 model.")
    return (
        model,
        (profile.reasoning_effort if profile else None) or settings.GENERATION_REASONING_EFFORT,
        profile.persona if profile else None,
        (profile.max_iterations if profile else None) or 10,
    )


def _profile_summary(profile: AgentProfile | None) -> dict | None:
    if profile is None:
        return None
    return {"id": profile.id, "name": profile.name}


async def create_run(transcript: str, *, idempotency_key: str | None = None) -> WizardRun:
    inserted = runs_store.insert(transcript=transcript, idempotency_key=idempotency_key)
    return await reformulate(inserted.id)


async def reformulate(run_id: int) -> WizardRun:
    run = _load(run_id)
    started = time.perf_counter()
    with log_stage("reformulation", str(run_id)):
        query = await reformulate_query(run.transcript)
        search_text = compose_search_text(query)
    payload = ReformulationResult(query=query, search_text=search_text).model_dump(mode="json")
    return runs_store.update(
        run_id, reformulation=payload, status="reformulated",
        current_step="reformulation", duration_ms=_elapsed_ms(started),
        generation={}, structure={}, task_hours={}, adjusted_breakdown={},
    )


async def generate(run_id: int) -> WizardRun:
    run = _load(run_id)
    if not run.reformulation:
        raise RunStepConflict(run_id, "reformulation")
    query = ReformulationResult.model_validate(run.reformulation).query
    started = time.perf_counter()
    with log_stage("structure", str(run_id)):
        estimate = await generate_structure(query)
    payload = estimate.model_dump(mode="json")
    return runs_store.update(
        run_id,
        generation={"estimate": payload},
        structure={"modules": payload["modules"]},
        task_hours={},
        adjusted_breakdown={},
        status="generated",
        current_step="review",
        duration_ms=_elapsed_ms(started),
    )


async def generate_with_agent(run_id: int, profile_id: int | None) -> WizardRun:
    run = _load(run_id)
    if not run.reformulation:
        raise RunStepConflict(run_id, "reformulation")
    profile = _agent_profile(profile_id)
    model, effort, persona, _max_iterations = _agent_options(profile)
    query = ReformulationResult.model_validate(run.reformulation).query
    started = time.perf_counter()
    with log_stage("agent_structure", str(run_id), profile_id=profile_id):
        estimate = await generate_structure(
            query,
            model_override=model,
            reasoning_effort=effort,
            persona=persona,
        )
    payload = estimate.model_dump(mode="json")
    task_count = sum(len(module.tasks) for module in estimate.modules)
    return runs_store.update(
        run_id,
        generation={
            "estimate": payload,
            "agent_profile": _profile_summary(profile),
            "agent_trace": {
                "steps": [{
                    "step": 1,
                    "tool": "generate_structure",
                    "tool_args": {"model": model, "reasoning_effort": effort},
                    "observation": (
                        f"Generated {len(estimate.modules)} modules and {task_count} tasks."
                    ),
                }],
                "iterations": 1,
                "stopped_reason": "completed",
            },
        },
        structure={"modules": payload["modules"]},
        task_hours={},
        adjusted_breakdown={},
        status="generated",
        current_step="review",
        duration_ms=_elapsed_ms(started),
    )


async def estimate_hours(run_id: int, request: StructureRequest) -> WizardRun:
    run = _load(run_id)
    if not run.generation:
        raise RunStepConflict(run_id, "generation")
    started = time.perf_counter()
    with log_stage("task_hours", str(run_id)):
        estimates = await estimate_tasks(request)
    modules = [module.model_dump(mode="json") for module in request.modules]
    matches = iter(estimates)
    for module in modules:
        for task in module["tasks"]:
            match = next(matches)
            task.update(
                estimated_hours=match.estimated_hours,
                rate_eur_per_hour=75,
                hours_reliability=match.reliability,
                has_match=match.has_match,
            )
    total_hours = sum(
        task["estimated_hours"] or 0 for module in modules for task in module["tasks"]
    )
    return runs_store.update(
        run_id,
        structure={"modules": [m.model_dump(mode="json") for m in request.modules]},
        task_hours={"tasks": [estimate.model_dump(mode="json") for estimate in estimates]},
        adjusted_breakdown={
            "modules": modules,
            "total_hours": total_hours,
            "total_cost_eur": total_hours * 75,
            "confirmed_at": None,
        },
        status="hours_estimated",
        current_step="hours",
        duration_ms=_elapsed_ms(started),
    )


async def estimate_hours_with_agent(
    run_id: int,
    request: StructureRequest,
    profile_id: int | None,
) -> WizardRun:
    run = _load(run_id)
    if not run.generation:
        raise RunStepConflict(run_id, "generation")
    profile = _agent_profile(profile_id)
    model, effort, persona, max_iterations = _agent_options(profile, require_llm=False)
    top_k = (
        request.top_k
        if request.top_k is not None
        else (profile.search_top_k if profile else None)
    )
    distance_threshold = (
        request.distance_threshold
        if request.distance_threshold is not None
        else (profile.search_distance_threshold if profile else None)
    )
    effective_request = request.model_copy(update={
        "top_k": top_k,
        "distance_threshold": distance_threshold,
    })
    started = time.perf_counter()
    with log_stage("agent_task_hours", str(run_id), profile_id=profile_id):
        estimates = await estimate_tasks(effective_request)
        task_details = {
            (module.name, task.name): task
            for module in request.modules
            for task in module.tasks
        }
        flagged = []
        for result in estimates:
            if (
                not result.has_match
                or result.hours_range is not None
                or result.reliability is None
                or result.reliability < _LOW_RELIABILITY_THRESHOLD
            ):
                task = task_details[(result.module, result.task)]
                reason = (
                    "no historical match" if not result.has_match
                    else "contradictory historical estimates" if result.hours_range
                    else "low retrieval reliability"
                )
                flagged.append(RecoveryTask(
                    module=result.module,
                    task=result.task,
                    description=task.description,
                    reason=reason,
                ))

        recovery = RecoveryResult()
        if flagged:
            if not get_settings().OPENAI_API_KEY:
                raise GenerationError(
                    "OPENAI_API_KEY is not configured for agent task-hour recovery."
                )
            async def retrieval_backend(args):
                return await real_retrieval(
                    args,
                    top_k=top_k,
                    distance_threshold=distance_threshold,
                )

            try:
                recovery = await run_task_hours_recovery_agent(
                    flagged,
                    wrapper=get_llm_wrapper(),
                    model=model,
                    reasoning_effort=effort,
                    max_iterations=max_iterations,
                    retrieval_backend=retrieval_backend,
                    persona=persona,
                )
            except RuntimeError as exc:
                raise GenerationError("Agent task-hour recovery failed.") from exc

    recovered = recovery.derivations if recovery.validated else {}
    estimates_by_task = {(item.module, item.task): item for item in estimates}
    for key, derivation in recovered.items():
        estimates_by_task[key] = estimates_by_task[key].model_copy(update={
            "estimated_hours": derivation["estimated_hours"],
            "reliability": derivation["reliability"],
            "dispersion": derivation["dispersion"],
            "has_match": True,
            "neighbors": [
                TaskNeighbor.model_validate(neighbor)
                for neighbor in derivation["neighbors"]
            ],
            "hours_range": None,
        })
    final_estimates = list(estimates_by_task.values())
    modules = [module.model_dump(mode="json") for module in request.modules]
    matches = iter(final_estimates)
    for module in modules:
        for task in module["tasks"]:
            match = next(matches)
            task.update(
                estimated_hours=match.estimated_hours,
                rate_eur_per_hour=75,
                hours_reliability=match.reliability,
                has_match=match.has_match,
            )
    total_hours = sum(
        task["estimated_hours"] or 0 for module in modules for task in module["tasks"]
    )
    task_hours = {"tasks": [estimate.model_dump(mode="json") for estimate in final_estimates]}
    task_hours.update({
        "agent_profile": _profile_summary(profile),
        "agent_recovery": {
            **recovery.trace(),
            "flagged_tasks": [
                {"module": item.module, "task": item.task, "reason": item.reason}
                for item in flagged
            ],
            "recovered_tasks": [
                {"module": module, "task": task}
                for module, task in recovered
            ],
        },
    })
    return runs_store.update(
        run_id,
        structure={"modules": [module.model_dump(mode="json") for module in request.modules]},
        task_hours=task_hours,
        adjusted_breakdown={
            "modules": modules,
            "total_hours": total_hours,
            "total_cost_eur": total_hours * 75,
            "confirmed_at": None,
        },
        status="hours_estimated",
        current_step="hours",
        duration_ms=_elapsed_ms(started),
    )


async def verify(run_id: int, modules: list[CostModule]) -> WizardRun:
    run = _load(run_id)
    if not run.task_hours:
        raise RunStepConflict(run_id, "task hours")
    cleaned = [module.model_dump(mode="json") for module in modules]
    total_hours = sum(t["estimated_hours"] for m in cleaned for t in m["tasks"])
    total_cost = sum(
        t["estimated_hours"] * t["rate_eur_per_hour"] for m in cleaned for t in m["tasks"]
    )
    return runs_store.update(
        run_id,
        adjusted_breakdown={
            "modules": cleaned,
            "total_hours": total_hours,
            "total_cost_eur": total_cost,
            "confirmed_at": datetime.now(UTC).isoformat(),
        },
        status="confirmed",
        current_step="verification",
    )


def get(run_id: int) -> WizardRun:
    return _load(run_id)


def list_runs(limit: int = 20) -> list[WizardRun]:
    return runs_store.list_runs(limit=limit)
