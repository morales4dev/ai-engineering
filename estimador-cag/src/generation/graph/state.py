"""Typed state shared by the sequential estimation graph."""

from __future__ import annotations

import operator
from typing import Annotated, Literal

from typing_extensions import TypedDict


class Component(TypedDict):
    name: str
    category: str


class BudgetMatch(TypedDict):
    component: str
    reference_budget_id: str | None
    amount: float
    distance: float | None


GraphNodeName = Literal[
    "extract_requirements",
    "classify_components",
    "search_budgets",
    "generate_estimate",
    "validate_and_consolidate",
]


class GraphStep(TypedDict):
    node: GraphNodeName
    summary: str


class EstimationState(TypedDict, total=False):
    transcript: str
    estimation_id: str
    requirements: list[str]
    components: list[Component]
    budget_matches: Annotated[list[BudgetMatch], operator.add]
    estimate: dict | None
    status: Literal["validated", "needs_review"] | None
    errors: Annotated[list[str], operator.add]
    trace: Annotated[list[GraphStep], operator.add]
