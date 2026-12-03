"""Build the live, human-gated multi-agent estimation graph."""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from config import get_settings
from generation.graph.agents import (
    analysis_agent,
    classifier_agent,
    estimate_task_hours,
    human_gate_analysis,
    human_gate_structure,
    proposal_agent,
    recover_and_handover,
    structure_agent,
)
from generation.graph.state import EstimationState


def fan_out_hours(state: EstimationState):
    """Dispatch one parallel retrieval branch for each task approved at gate 1."""
    sends = [
        Send(
            "estimate_task_hours",
            {
                "module": module["name"],
                "task": task["name"],
                "description": task.get("description"),
            },
        )
        for module in (state.get("approved_modules") or [])
        for task in (module.get("tasks") or [])
        if task.get("name")
    ]
    return sends or "recover_and_handover"


def route_after_gate2(state: EstimationState) -> str:
    settings = get_settings()
    decision = state.get("gate2_decision") or {}
    if settings.GRAPH_PROPOSAL_ENABLED and decision.get("want_proposal"):
        return "proposal_agent"
    return "end"


def build_graph(checkpointer=None):
    """Compile the graph; human gates require a persistent checkpointer to resume."""
    builder = StateGraph(EstimationState)
    builder.add_node("classifier_agent", classifier_agent)
    builder.add_node("structure_agent", structure_agent)
    builder.add_node("human_gate_structure", human_gate_structure)
    builder.add_node("estimate_task_hours", estimate_task_hours)
    builder.add_node("recover_and_handover", recover_and_handover)
    builder.add_node("analysis_agent", analysis_agent)
    builder.add_node("human_gate_analysis", human_gate_analysis)
    builder.add_node("proposal_agent", proposal_agent)

    builder.add_edge(START, "classifier_agent")
    builder.add_edge("structure_agent", "human_gate_structure")
    builder.add_conditional_edges(
        "human_gate_structure",
        fan_out_hours,
        ["estimate_task_hours", "recover_and_handover"],
    )
    builder.add_edge("estimate_task_hours", "recover_and_handover")
    builder.add_edge("analysis_agent", "human_gate_analysis")
    builder.add_conditional_edges(
        "human_gate_analysis",
        route_after_gate2,
        {"proposal_agent": "proposal_agent", "end": END},
    )
    builder.add_edge("proposal_agent", END)
    return builder.compile(checkpointer=checkpointer)
