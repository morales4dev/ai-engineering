"""Build the supervisor/workers star graph."""

from langgraph.graph import END, START, StateGraph

from generation.graph.supervisor.agents import (
    budget_searcher,
    coherence_validator,
    competitive_estimate_generator,
    estimate_generator,
    persistence_agent,
    requirements_extractor,
)
from generation.graph.supervisor.gate import human_review_gate
from generation.graph.supervisor.sandbox import verify_tool_grants
from generation.graph.supervisor.state import SupervisorState
from generation.graph.supervisor.supervisor import supervisor

AGENT_NODES = {
    "requirements_extractor": requirements_extractor,
    "budget_searcher": budget_searcher,
    "estimate_generator": estimate_generator,
    "coherence_validator": coherence_validator,
}


def build_supervisor_graph(
    checkpointer=None, *, competitive: bool = False, sandboxed: bool = False
):
    verify_tool_grants()
    agent_nodes = dict(AGENT_NODES)
    if competitive:
        agent_nodes["estimate_generator"] = competitive_estimate_generator

    builder = StateGraph(SupervisorState)
    builder.add_node(
        "supervisor",
        supervisor,
        destinations=(*AGENT_NODES, "human_review_gate"),
    )
    for name, node in agent_nodes.items():
        builder.add_node(name, node)
    builder.add_node("human_review_gate", human_review_gate)

    builder.add_edge(START, "supervisor")
    for name in agent_nodes:
        builder.add_edge(name, "supervisor")
    if sandboxed:
        builder.add_node("persistence_agent", persistence_agent)
        builder.add_edge("human_review_gate", "persistence_agent")
        builder.add_edge("persistence_agent", END)
    else:
        builder.add_edge("human_review_gate", END)
    return builder.compile(checkpointer=checkpointer)
