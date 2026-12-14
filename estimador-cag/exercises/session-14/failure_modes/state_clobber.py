"""Reproduce a parallel state-channel collision and the accumulator fix."""

from __future__ import annotations

import operator
from typing import Annotated

from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict


class PlainState(TypedDict, total=False):
    contributions: list[dict]


class AccumulatingState(TypedDict, total=False):
    contributions: Annotated[list[dict], operator.add]


def _node_a(_state: dict) -> dict:
    return {"contributions": [{"agent": "a"}]}


def _node_b(_state: dict) -> dict:
    return {"contributions": [{"agent": "b"}]}


def build_clobber_graph(state_type):
    builder = StateGraph(state_type)
    builder.add_node("a", _node_a)
    builder.add_node("b", _node_b)
    builder.add_edge(START, "a")
    builder.add_edge(START, "b")
    builder.add_edge("a", END)
    builder.add_edge("b", END)
    return builder.compile()
