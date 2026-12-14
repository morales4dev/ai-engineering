"""Signal-based human review gate."""

from __future__ import annotations

import logfire
import structlog
from langgraph.types import interrupt

from config import get_settings
from generation.graph.agents._common import engineer_effort_totals
from generation.graph.supervisor.state import SupervisorState

log = structlog.get_logger()


def review_reasons(state: SupervisorState) -> list[str]:
    settings = get_settings()
    reasons = []
    confidence = state.get("confidence")
    if confidence is None or confidence < settings.SUPERVISOR_CONFIDENCE_THRESHOLD:
        reasons.append(
            f"confidence {confidence if confidence is not None else 'unavailable'} is below "
            f"the {settings.SUPERVISOR_CONFIDENCE_THRESHOLD:.2f} threshold"
        )
    if state.get("out_of_range"):
        reasons.append("at least one component falls outside its historical reference range")

    total = len(state.get("components") or [])
    grounded = state.get("grounded_components") or 0
    ratio = grounded / total if total else 0.0
    if ratio < settings.SUPERVISOR_MIN_GROUNDED_RATIO:
        reasons.append(f"only {grounded}/{total} components have a historical precedent")
    if state.get("persist_requested"):
        reasons.append("an irreversible save_estimate is queued; human approval is required")
    return reasons


async def human_review_gate(state: SupervisorState) -> dict:
    reasons = review_reasons(state)
    if not reasons:
        return {"review_reasons": []}

    settings = get_settings()
    decision = interrupt(
        {
            "gate": "human_review",
            "estimation_id": state.get("estimation_id"),
            "reasons": reasons,
            "confidence": state.get("confidence"),
            "threshold": settings.SUPERVISOR_CONFIDENCE_THRESHOLD,
            "estimate": state.get("estimate"),
            "validation": state.get("validation"),
        }
    )

    decision = decision or {}
    action = decision.get("decision", "approve")
    estimate = dict(state.get("estimate") or {})
    if action == "adjust":
        overrides = decision.get("estimate_overrides") or {}
        estimate = {**estimate, **overrides}
        components = estimate.get("components") or []
        if components:
            total_hours = sum(
                float(component.get("estimated_hours") or 0) for component in components
            )
            estimate["total_hours"] = round(total_hours, 1)
            estimate.update(engineer_effort_totals(total_hours))

    status = "rejected" if action == "reject" else "validated"
    with logfire.span("gate: human_review"):
        log.info(
            "human_review_resumed",
            action=action,
            status=status,
            reasons=len(reasons),
        )
    return {
        "estimate": estimate,
        "status": status,
        "human_decision": decision,
        "review_reasons": reasons,
        "trace": [{"node": "human_review_gate", "summary": f"Human decision: {action}."}],
    }
