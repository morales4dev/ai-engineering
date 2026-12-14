"""Reproduce a paused graph that resumes on the wrong checkpoint thread."""

from __future__ import annotations

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from typing_extensions import TypedDict


class GateState(TypedDict, total=False):
    estimation_id: str
    decision: str
    done: bool


def _gate(state: GateState) -> dict:
    answer = interrupt({"gate": "review", "estimation_id": state.get("estimation_id")})
    return {"decision": (answer or {}).get("decision", "approve"), "done": True}


def build_gate_graph():
    builder = StateGraph(GateState)
    builder.add_node("gate", _gate)
    builder.add_edge(START, "gate")
    builder.add_edge("gate", END)
    return builder.compile(checkpointer=MemorySaver())


def _thread(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


async def start_and_resume(
    graph,
    estimation_id: str,
    *,
    start_thread: str,
    resume_thread: str,
    decision: str = "approve",
) -> dict:
    start_config = _thread(start_thread)
    await graph.ainvoke({"estimation_id": estimation_id}, start_config)
    await graph.ainvoke(Command(resume={"decision": decision}), _thread(resume_thread))
    start_state = await graph.aget_state(start_config)
    return {
        "start_paused": bool(start_state.next),
        "start_done": bool(start_state.values.get("done")),
        "start_decision": start_state.values.get("decision"),
    }
