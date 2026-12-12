"""Start, inspect, and resume the Session 14 supervisor graph."""

from __future__ import annotations

from uuid import uuid4

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request
from langgraph.types import Command

from routers.rate_limiting import limiter
from routers.security import require_estimate_key
from schemas.supervisor_estimation import (
    PendingHumanReview,
    SupervisorEstimateRequest,
    SupervisorResumeRequest,
    SupervisorRunState,
)

log = structlog.get_logger()

router = APIRouter(prefix="/v1/estimate", tags=["estimate-supervisor"])
_THREAD_PREFIX = "s14"


def _thread_config(estimation_id: str) -> dict:
    return {"configurable": {"thread_id": f"{_THREAD_PREFIX}:{estimation_id}"}}


def _require_graph(request: Request):
    graph = getattr(request.app.state, "supervisor_graph", None)
    if graph is None:
        raise HTTPException(status_code=503, detail="Supervisor graph is not available.")
    return graph


def _interrupt_value(item) -> dict:
    value = getattr(item, "value", item)
    return value if isinstance(value, dict) else {}


def _build_run_state(estimation_id: str, snapshot, checkpoint_backend: str) -> SupervisorRunState:
    values = snapshot.values or {}
    paused = bool(snapshot.next)
    interrupts = getattr(snapshot, "interrupts", None) or ()
    pending_review = None
    if paused and interrupts:
        payload = _interrupt_value(interrupts[0])
        pending_review = PendingHumanReview(
            gate=payload.get("gate", "human_review"),
            estimation_id=estimation_id,
            reasons=payload.get("reasons") or [],
            confidence=payload.get("confidence"),
            threshold=payload.get("threshold"),
            estimate=payload.get("estimate"),
            validation=payload.get("validation"),
        )

    status = (
        "awaiting_human_review"
        if pending_review is not None
        else values.get("status", "needs_review")
    )
    return SupervisorRunState(
        estimation_id=estimation_id,
        state="paused" if paused else "completed",
        checkpoint_backend=checkpoint_backend,
        status=status,
        pending_review=pending_review,
        estimate=values.get("estimate"),
        confidence=values.get("confidence"),
        requirements=values.get("requirements") or [],
        components=values.get("components") or [],
        budget_matches=values.get("budget_matches") or [],
        validation=values.get("validation"),
        human_decision=values.get("human_decision"),
        routing_history=values.get("routing_history") or [],
        agent_contributions=values.get("agent_contributions") or [],
        proposals=values.get("proposals") or [],
        divergence=values.get("divergence"),
        synthesis=values.get("synthesis"),
        saved=values.get("saved"),
        errors=values.get("errors") or [],
    )


@router.post(
    "/supervisor",
    response_model=SupervisorRunState,
    dependencies=[Depends(require_estimate_key)],
)
@limiter.limit("10/minute")
async def estimate_supervisor(
    request: Request, payload: SupervisorEstimateRequest
) -> SupervisorRunState:
    graph = _require_graph(request)
    estimation_id = payload.estimation_id or str(uuid4())
    config = _thread_config(estimation_id)
    try:
        await graph.ainvoke(
            {
                "transcript": payload.transcript,
                "estimation_id": estimation_id,
                "budget_matches": [],
                "errors": [],
                "trace": [],
                "routing_history": [],
                "agent_contributions": [],
                "proposals": [],
            },
            config,
        )
        snapshot = await graph.aget_state(config)
    except Exception as exc:
        log.error(
            "supervisor_estimate_failed",
            estimation_id=estimation_id,
            error_type=type(exc).__name__,
            error=str(exc)[:300],
        )
        raise HTTPException(status_code=502, detail="Failed to produce an estimate.") from exc
    return _build_run_state(
        estimation_id,
        snapshot,
        getattr(request.app.state, "graph_checkpoint_backend", "unknown"),
    )


@router.post(
    "/supervisor/{estimation_id}/resume",
    response_model=SupervisorRunState,
    dependencies=[Depends(require_estimate_key)],
)
@limiter.limit("10/minute")
async def resume_supervisor(
    request: Request,
    estimation_id: str,
    payload: SupervisorResumeRequest,
) -> SupervisorRunState:
    graph = _require_graph(request)
    config = _thread_config(estimation_id)
    snapshot = await graph.aget_state(config)
    if not snapshot.next or not getattr(snapshot, "interrupts", None):
        raise HTTPException(
            status_code=409,
            detail="No pending human review for this estimation_id.",
        )
    try:
        await graph.ainvoke(Command(resume=payload.model_dump()), config)
        snapshot = await graph.aget_state(config)
    except Exception as exc:
        log.error(
            "supervisor_estimate_resume_failed",
            estimation_id=estimation_id,
            error_type=type(exc).__name__,
            error=str(exc)[:300],
        )
        raise HTTPException(status_code=502, detail="Failed to resume the estimate.") from exc
    return _build_run_state(
        estimation_id,
        snapshot,
        getattr(request.app.state, "graph_checkpoint_backend", "unknown"),
    )


@router.get(
    "/supervisor/{estimation_id}/state",
    response_model=SupervisorRunState,
    dependencies=[Depends(require_estimate_key)],
)
@limiter.limit("60/minute")
async def supervisor_state(request: Request, estimation_id: str) -> SupervisorRunState:
    graph = _require_graph(request)
    config = _thread_config(estimation_id)
    snapshot = await graph.aget_state(config)
    if not getattr(snapshot, "created_at", None) and not snapshot.values and not snapshot.next:
        raise HTTPException(status_code=404, detail="Unknown estimation_id.")
    return _build_run_state(
        estimation_id,
        snapshot,
        getattr(request.app.state, "graph_checkpoint_backend", "unknown"),
    )
