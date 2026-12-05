"""Human review pauses for the proposed structure and final task-hour estimate."""

from __future__ import annotations

import logfire
import structlog
from langgraph.types import interrupt

from generation.graph.agents._common import (
    apply_estimate_overrides,
    modules_from_structure,
)
from generation.rag.wizard import StructureRequest

log = structlog.get_logger()


async def human_gate_structure(state: dict) -> dict:
    decision = interrupt(
        {
            "gate": "structure_review",
            "estimation_id": state.get("estimation_id"),
            "complexity": state.get("complexity"),
            "structure": state.get("structure"),
        }
    )
    with logfire.span("node: human_gate_structure"):
        decision = decision or {}
        raw_modules = decision.get("modules") or modules_from_structure(state.get("structure"))
        validated = StructureRequest.model_validate({"modules": raw_modules})
        modules = [module.model_dump(mode="json") for module in validated.modules]
        log.info("graph_structure_approved", modules=len(modules))
        return {"approved_modules": modules, "gate1_decision": decision}


async def human_gate_analysis(state: dict) -> dict:
    decision = interrupt(
        {
            "gate": "final_review",
            "estimation_id": state.get("estimation_id"),
            "estimate": state.get("estimate"),
            "analysis_report": state.get("analysis_report"),
        }
    )
    with logfire.span("node: human_gate_analysis"):
        decision = decision or {}
        estimate = state.get("estimate") or {}
        overrides = decision.get("estimate_overrides") or {}
        if overrides:
            estimate = apply_estimate_overrides(estimate, overrides)
        status = "validated" if decision.get("validated") else "needs_review"
        log.info(
            "graph_final_review_complete",
            status=status,
            want_proposal=bool(decision.get("want_proposal")),
        )
        return {"estimate": estimate, "gate2_decision": decision, "status": status}
