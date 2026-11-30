"""HTTP API for the Session 12 agent console and saved profiles."""

from __future__ import annotations

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from config import Settings, get_settings
from dependencies import get_llm_wrapper
from generation.agentic.agent import run_agent
from generation.agentic.tools import real_retrieval
from routers.rate_limiting import limiter
from routers.security import require_estimate_key
from schemas.agent_profiles import (
    AgentProfile,
    AgentProfileInput,
    AgentRunRequest,
    AgentRunResult,
    AgentStepResult,
)
from services import agent_profiles as profiles
from services.agent_profiles import (
    AgentProfileNameConflict,
    AgentProfileNotFound,
    AgentProfilesUnavailable,
)
from services.llm_wrapper import MODEL_COSTS

log = structlog.get_logger()

router = APIRouter(prefix="/v1/estimate/agent", tags=["estimate-agent"])
_AUTH = [Depends(require_estimate_key)]


def _available_agent_models(settings: Settings) -> list[str]:
    if not settings.OPENAI_API_KEY:
        return []
    return [model for model in MODEL_COSTS if model.startswith("gpt-5")]


def _map_profile_error(exc: Exception) -> HTTPException:
    if isinstance(exc, AgentProfileNotFound):
        return HTTPException(status_code=404, detail="Agent profile not found")
    if isinstance(exc, AgentProfileNameConflict):
        return HTTPException(
            status_code=409, detail="An agent profile with that name already exists"
        )
    if isinstance(exc, AgentProfilesUnavailable):
        log.error("agent_profiles_unavailable", error=str(exc)[:200])
        return HTTPException(status_code=503, detail="Agent profile storage is unavailable")
    raise exc


@router.get("/profiles/models", dependencies=_AUTH)
def list_agent_models() -> dict[str, list[str]]:
    settings = get_settings()
    return {"available_models": _available_agent_models(settings)}


@router.get("/profiles", response_model=list[AgentProfile], dependencies=_AUTH)
def list_profiles() -> list[AgentProfile]:
    try:
        return profiles.list_profiles()
    except AgentProfilesUnavailable as exc:
        raise _map_profile_error(exc) from exc


@router.post(
    "/profiles",
    response_model=AgentProfile,
    status_code=status.HTTP_201_CREATED,
    dependencies=_AUTH,
)
def create_profile(payload: AgentProfileInput) -> AgentProfile:
    try:
        return profiles.create_profile(payload)
    except (AgentProfileNameConflict, AgentProfilesUnavailable) as exc:
        raise _map_profile_error(exc) from exc


@router.put("/profiles/{profile_id}", response_model=AgentProfile, dependencies=_AUTH)
def update_profile(profile_id: int, payload: AgentProfileInput) -> AgentProfile:
    try:
        return profiles.update_profile(profile_id, payload)
    except (AgentProfileNotFound, AgentProfileNameConflict, AgentProfilesUnavailable) as exc:
        raise _map_profile_error(exc) from exc


@router.delete(
    "/profiles/{profile_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=_AUTH,
)
def delete_profile(profile_id: int) -> Response:
    try:
        profiles.delete_profile(profile_id)
    except (AgentProfileNotFound, AgentProfilesUnavailable) as exc:
        raise _map_profile_error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/from-transcript", response_model=AgentRunResult, dependencies=_AUTH)
@limiter.limit("10/minute")
async def estimate_from_transcript(request: Request, payload: AgentRunRequest) -> AgentRunResult:
    settings = get_settings()
    model = payload.model or settings.GENERATION_MODEL
    if not settings.OPENAI_API_KEY:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY is not configured.")
    if model.split("/", 1)[-1] not in _available_agent_models(settings):
        raise HTTPException(
            status_code=422,
            detail="The agent requires an available OpenAI reasoning model (gpt-5 family).",
        )

    async def retrieval_backend(args):
        return await real_retrieval(
            args,
            top_k=payload.search_top_k,
            distance_threshold=payload.search_distance_threshold,
        )

    try:
        result = await run_agent(
            payload.transcript,
            wrapper=get_llm_wrapper(),
            model=model,
            reasoning_effort=payload.reasoning_effort or settings.GENERATION_REASONING_EFFORT,
            max_iterations=payload.max_iterations or 10,
            retrieval_backend=retrieval_backend,
            persona=payload.persona,
        )
    except Exception as exc:
        log.error(
            "agent_run_failed",
            error_type=type(exc).__name__,
            error=str(exc)[:300],
        )
        raise HTTPException(status_code=502, detail="Agent estimation failed.") from exc

    if result.error:
        log.warning("agent_run_incomplete", status=result.status, error=result.error[:300])
    return AgentRunResult(
        status=result.status,
        steps=[
            AgentStepResult(
                reasoning=step.reasoning,
                tool=step.tool,
                arguments=step.arguments,
                observation=step.observation,
            )
            for step in result.steps
        ],
        estimate=result.estimate,
        error=result.error,
    )
