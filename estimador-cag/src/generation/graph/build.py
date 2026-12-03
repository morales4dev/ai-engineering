"""Build the sequential transcript-to-estimate LangGraph."""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from generation.graph.nodes import (
    classify_components,
    extract_requirements,
    generate_estimate,
    search_budgets,
    validate_and_consolidate,
)
from generation.graph.state import EstimationState


def route_on_status(state: EstimationState) -> str:
    """Route the terminal status to an explicit end branch."""
    return "needs_review" if state.get("status") == "needs_review" else "validated"


def build_graph(checkpointer=None):
    builder = StateGraph(EstimationState)
    builder.add_node("extract_requirements", extract_requirements)
    builder.add_node("classify_components", classify_components)
    builder.add_node("search_budgets", search_budgets)
    builder.add_node("generate_estimate", generate_estimate)
    builder.add_node("validate_and_consolidate", validate_and_consolidate)

    builder.add_edge(START, "extract_requirements")
    builder.add_edge("extract_requirements", "classify_components")
    builder.add_edge("classify_components", "search_budgets")
    builder.add_edge("search_budgets", "generate_estimate")
    builder.add_edge("generate_estimate", "validate_and_consolidate")
    builder.add_conditional_edges(
        "validate_and_consolidate",
        route_on_status,
        {"validated": END, "needs_review": END},
    )
    return builder.compile(checkpointer=checkpointer)
