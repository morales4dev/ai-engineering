"""HTTP start/resume/progress API for the human-gated LangGraph estimate."""

from __future__ import annotations

from typing import Annotated
from uuid import uuid4

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from langgraph.types import Command
from pydantic import ValidationError

from dependencies import get_graph_activity
from generation.graph.activity import GraphActivityLog, describe_node
from generation.graph.agents._common import apply_estimate_overrides
from generation.graph.agents.proposal import build_proposal
from generation.rag.wizard import StructureRequest
from routers.rate_limiting import limiter
from routers.security import require_estimate_key
from schemas.graph_estimation import (
    ActivityEntry,
    GraphEstimateRequest,
    GraphEstimateResponse,
    GraphProgress,
    GraphProposalResponse,
    GraphResumeRequest,
    GraphRunState,
    PendingGate,
)

log = structlog.get_logger()
router = APIRouter(prefix="/v1/estimate", tags=["estimate-graph"])


def _require_graph(request: Request):
    graph = getattr(request.app.state, "estimation_graph", None)
    if graph is None:
        raise HTTPException(status_code=503, detail="Estimation graph is not available.")
    return graph


def _build_run_state(estimation_id: str, snapshot) -> GraphRunState:
    values = snapshot.values or {}
    interrupts = getattr(snapshot, "interrupts", None) or ()
    has_next = bool(getattr(snapshot, "next", None))
    pending_gate = None
    if interrupts:
        gate_value = interrupts[0].value or {}
        pending_gate = PendingGate(
            gate=gate_value.get("gate", "unknown"),
            estimation_id=estimation_id,
            payload={
                key: value
                for key, value in gate_value.items()
                if key not in {"gate", "estimation_id"}
            },
        )
    run_state = "paused" if interrupts else ("running" if has_next else "completed")
    return GraphRunState(
        estimation_id=estimation_id,
        state=run_state,
        pending_gate=pending_gate,
        complexity=values.get("complexity"),
        structure=values.get("structure"),
        task_hours=values.get("task_hours") or [],
        estimate=values.get("estimate"),
        analysis_report=values.get("analysis_report"),
        proposal=values.get("proposal"),
        proposal_title=values.get("proposal_title"),
        status=values.get("status"),
        errors=values.get("errors") or [],
    )


def _validate_decision(snapshot, decision: dict) -> None:
    interrupts = getattr(snapshot, "interrupts", None) or ()
    if not interrupts:
        return
    gate = (interrupts[0].value or {}).get("gate")
    try:
        if gate == "structure_review" and "modules" in decision:
            StructureRequest.model_validate({"modules": decision["modules"]})
        elif gate == "final_review" and decision.get("estimate_overrides"):
            estimate = (snapshot.values or {}).get("estimate") or {}
            apply_estimate_overrides(estimate, decision["estimate_overrides"])
    except (ValidationError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"Invalid gate decision: {exc}") from exc


async def _stream_graph(
    *,
    graph,
    activity: GraphActivityLog,
    payload,
    config: dict,
    estimation_id: str,
) -> None:
    try:
        async for chunk in graph.astream(payload, config, stream_mode="updates"):
            for node_name, update in chunk.items():
                for line in describe_node(node_name, update):
                    activity.append(
                        estimation_id,
                        node=line["node"],
                        label=line["label"],
                        message=line["message"],
                    )
        snapshot = await graph.aget_state(config)
        activity.set_state(estimation_id, "paused" if snapshot.interrupts else "completed")
    except Exception as exc:  # noqa: BLE001 — expose graph failures through the progress feed.
        log.error(
            "graph_stream_failed",
            estimation_id=estimation_id,
            error_type=type(exc).__name__,
            error=str(exc)[:300],
        )
        activity.append(estimation_id, "error", "Error", str(exc)[:200])
        activity.set_state(estimation_id, "failed")


@router.post(
    "/graph",
    response_model=GraphEstimateResponse,
    dependencies=[Depends(require_estimate_key)],
)
@limiter.limit("10/minute")
async def estimate_graph(request: Request, payload: GraphEstimateRequest) -> GraphEstimateResponse:
    """Run synchronously to gate 1; retained for non-streaming HTTP clients."""
    graph = _require_graph(request)
    estimation_id = payload.estimation_id or str(uuid4())
    config = {"configurable": {"thread_id": estimation_id}}
    try:
        await graph.ainvoke(
            {"transcript": payload.transcript, "estimation_id": estimation_id}, config
        )
        return _build_run_state(estimation_id, await graph.aget_state(config))
    except HTTPException:
        raise
    except Exception as exc:
        log.error(
            "graph_estimate_failed",
            estimation_id=estimation_id,
            error_type=type(exc).__name__,
            error=str(exc)[:300],
        )
        raise HTTPException(
            status_code=502, detail="Failed to start the estimation graph."
        ) from exc


@router.post(
    "/graph/{estimation_id}/resume",
    response_model=GraphEstimateResponse,
    dependencies=[Depends(require_estimate_key)],
)
@limiter.limit("10/minute")
async def resume_graph(
    request: Request,
    estimation_id: str,
    payload: GraphResumeRequest,
) -> GraphEstimateResponse:
    graph = _require_graph(request)
    config = {"configurable": {"thread_id": estimation_id}}
    snapshot = await graph.aget_state(config)
    if not snapshot.next or not snapshot.interrupts:
        raise HTTPException(status_code=409, detail="No pending human gate for this estimation_id.")
    _validate_decision(snapshot, payload.decision)
    try:
        await graph.ainvoke(Command(resume=payload.decision), config)
        return _build_run_state(estimation_id, await graph.aget_state(config))
    except HTTPException:
        raise
    except Exception as exc:
        log.error(
            "graph_resume_failed",
            estimation_id=estimation_id,
            error_type=type(exc).__name__,
            error=str(exc)[:300],
        )
        raise HTTPException(
            status_code=502, detail="Failed to resume the estimation graph."
        ) from exc


@router.get(
    "/graph/{estimation_id}/state",
    response_model=GraphEstimateResponse,
    dependencies=[Depends(require_estimate_key)],
)
@limiter.limit("60/minute")
async def graph_state(request: Request, estimation_id: str) -> GraphEstimateResponse:
    graph = _require_graph(request)
    config = {"configurable": {"thread_id": estimation_id}}
    snapshot = await graph.aget_state(config)
    if not snapshot.created_at and not snapshot.values:
        raise HTTPException(status_code=404, detail="Unknown estimation_id.")
    return _build_run_state(estimation_id, snapshot)


@router.post(
    "/graph/stream",
    response_model=GraphProgress,
    status_code=202,
    dependencies=[Depends(require_estimate_key)],
)
@limiter.limit("10/minute")
async def estimate_graph_stream(
    request: Request,
    payload: GraphEstimateRequest,
    background: BackgroundTasks,
    activity: Annotated[GraphActivityLog, Depends(get_graph_activity)],
) -> GraphProgress:
    graph = _require_graph(request)
    estimation_id = payload.estimation_id or str(uuid4())
    config = {"configurable": {"thread_id": estimation_id}}
    activity.reset(estimation_id)
    background.add_task(
        _stream_graph,
        graph=graph,
        activity=activity,
        payload={"transcript": payload.transcript, "estimation_id": estimation_id},
        config=config,
        estimation_id=estimation_id,
    )
    return GraphProgress(estimation_id=estimation_id, state="running")


@router.post(
    "/graph/{estimation_id}/resume-stream",
    response_model=GraphProgress,
    status_code=202,
    dependencies=[Depends(require_estimate_key)],
)
@limiter.limit("10/minute")
async def resume_graph_stream(
    request: Request,
    estimation_id: str,
    payload: GraphResumeRequest,
    background: BackgroundTasks,
    activity: Annotated[GraphActivityLog, Depends(get_graph_activity)],
) -> GraphProgress:
    graph = _require_graph(request)
    config = {"configurable": {"thread_id": estimation_id}}
    if activity.get_state(estimation_id) == "running":
        raise HTTPException(status_code=409, detail="This estimation graph is already running.")
    snapshot = await graph.aget_state(config)
    if not snapshot.next or not snapshot.interrupts:
        raise HTTPException(status_code=409, detail="No pending human gate for this estimation_id.")
    _validate_decision(snapshot, payload.decision)
    activity.set_state(estimation_id, "running")
    background.add_task(
        _stream_graph,
        graph=graph,
        activity=activity,
        payload=Command(resume=payload.decision),
        config=config,
        estimation_id=estimation_id,
    )
    return GraphProgress(estimation_id=estimation_id, state="running")


@router.get(
    "/graph/{estimation_id}/progress",
    response_model=GraphProgress,
    dependencies=[Depends(require_estimate_key)],
)
@limiter.limit("120/minute")
async def graph_progress(
    request: Request,
    estimation_id: str,
    activity: Annotated[GraphActivityLog, Depends(get_graph_activity)],
) -> GraphProgress:
    graph = _require_graph(request)
    config = {"configurable": {"thread_id": estimation_id}}
    snapshot = await graph.aget_state(config)
    if (
        not snapshot.created_at
        and not snapshot.values
        and activity.get_state(estimation_id) is None
    ):
        raise HTTPException(status_code=404, detail="Unknown estimation_id.")
    state = _build_run_state(estimation_id, snapshot)
    run_state = activity.get_state(estimation_id) or state.state
    progress_data = state.model_dump()
    progress_data["state"] = run_state
    return GraphProgress(
        **progress_data,
        activity=[ActivityEntry(**entry) for entry in activity.read(estimation_id)],
    )


@router.post(
    "/graph/{estimation_id}/proposal",
    response_model=GraphProposalResponse,
    dependencies=[Depends(require_estimate_key)],
)
@limiter.limit("10/minute")
async def graph_proposal(request: Request, estimation_id: str) -> GraphProposalResponse:
    graph = _require_graph(request)
    config = {"configurable": {"thread_id": estimation_id}}
    snapshot = await graph.aget_state(config)
    values = snapshot.values or {}
    estimate = values.get("estimate")
    if not estimate or values.get("status") != "validated":
        raise HTTPException(status_code=409, detail="No validated estimate for this estimation_id.")
    try:
        proposal = await build_proposal(estimate, values.get("analysis_report") or {})
    except Exception as exc:
        log.error(
            "graph_proposal_failed",
            estimation_id=estimation_id,
            error_type=type(exc).__name__,
            error=str(exc)[:300],
        )
        raise HTTPException(status_code=502, detail="Failed to draft the proposal.") from exc
    return GraphProposalResponse(estimation_id=estimation_id, **proposal.model_dump())
