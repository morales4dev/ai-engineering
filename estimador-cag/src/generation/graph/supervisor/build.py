"""Build the supervisor/workers star graph."""

from langgraph.graph import END, START, StateGraph

from generation.graph.supervisor.agents import (
    budget_searcher,
    coherence_validator,
    estimate_generator,
    requirements_extractor,
)
from generation.graph.supervisor.gate import human_review_gate
from generation.graph.supervisor.state import SupervisorState
from generation.graph.supervisor.supervisor import supervisor

AGENT_NODES = {
    "requirements_extractor": requirements_extractor,
    "budget_searcher": budget_searcher,
    "estimate_generator": estimate_generator,
    "coherence_validator": coherence_validator,
}


def build_supervisor_graph(checkpointer=None):
    builder = StateGraph(SupervisorState)
    builder.add_node(
        "supervisor",
        supervisor,
        destinations=(*AGENT_NODES, "human_review_gate"),
    )
    for name, node in AGENT_NODES.items():
        builder.add_node(name, node)
    builder.add_node("human_review_gate", human_review_gate)

    builder.add_edge(START, "supervisor")
    for name in AGENT_NODES:
        builder.add_edge(name, "supervisor")
    builder.add_edge("human_review_gate", END)
    return builder.compile(checkpointer=checkpointer)
