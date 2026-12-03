"""Run transcript estimation through the sequential LangGraph."""

from __future__ import annotations

from uuid import uuid4

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request

from routers.rate_limiting import limiter
from routers.security import require_estimate_key
from schemas.graph_estimation import GraphEstimateRequest, GraphEstimateResponse

log = structlog.get_logger()

router = APIRouter(prefix="/v1/estimate", tags=["estimate-graph"])


@router.post(
    "/graph",
    response_model=GraphEstimateResponse,
    dependencies=[Depends(require_estimate_key)],
)
@limiter.limit("10/minute")
async def estimate_graph(request: Request, payload: GraphEstimateRequest) -> GraphEstimateResponse:
    graph = getattr(request.app.state, "estimation_graph", None)
    if graph is None:
        raise HTTPException(status_code=503, detail="Estimation graph is not available.")

    estimation_id = payload.estimation_id or str(uuid4())
    config = {"configurable": {"thread_id": estimation_id}}
    initial_state = {
        "transcript": payload.transcript,
        "estimation_id": estimation_id,
        "budget_matches": [],
        "errors": [],
        "trace": [],
    }
    try:
        result = await graph.ainvoke(initial_state, config)
    except Exception as exc:
        log.error(
            "graph_estimate_failed",
            estimation_id=estimation_id,
            error_type=type(exc).__name__,
            error=str(exc)[:300],
        )
        raise HTTPException(status_code=502, detail="Failed to produce an estimate.") from exc

    status = result.get("status")
    estimate = result.get("estimate")
    if status not in {"validated", "needs_review"} or estimate is None:
        log.error("graph_estimate_incomplete", estimation_id=estimation_id)
        raise HTTPException(status_code=502, detail="Estimation graph returned an incomplete result.")

    return GraphEstimateResponse(
        estimation_id=estimation_id,
        status=status,
        checkpoint_backend=getattr(request.app.state, "graph_checkpoint_backend", "unknown"),
        estimate=estimate,
        requirements=result.get("requirements") or [],
        components=result.get("components") or [],
        budget_matches=result.get("budget_matches") or [],
        errors=result.get("errors") or [],
        trace=result.get("trace") or [],
    )
