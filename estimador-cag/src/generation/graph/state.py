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


class TaskHoursRow(TypedDict, total=False):
    module: str
    task: str
    description: str | None
    estimated_hours: int | None
    reliability: float | None
    dispersion: float | None
    has_match: bool
    neighbors: list[dict]
    hours_range: dict | None


def merge_task_hours(
    left: list[TaskHoursRow] | None, right: list[TaskHoursRow] | None
) -> list[TaskHoursRow]:
    """Merge fan-out results by task identity, making checkpoint replay idempotent."""
    merged = {(item.get("module"), item.get("task")): item for item in (left or [])}
    for item in right or []:
        key = (item.get("module"), item.get("task"))
        merged[key] = {**merged.get(key, {}), **item}
    return list(merged.values())


GraphNodeName = Literal[
    "extract_requirements",
    "classify_components",
    "search_budgets",
    "generate_estimate",
    "validate_and_consolidate",
    "classifier_agent",
    "structure_agent",
    "human_gate_structure",
    "estimate_task_hours",
    "recover_and_handover",
    "analysis_agent",
    "human_gate_analysis",
    "proposal_agent",
    "supervisor",
    "requirements_extractor",
    "budget_searcher",
    "estimate_generator",
    "coherence_validator",
    "human_review_gate",
]


class GraphStep(TypedDict):
    node: GraphNodeName
    summary: str


class EstimationState(TypedDict, total=False):
    transcript: str
    estimation_id: str
    complexity: Literal["low", "medium", "high"]
    reformulated_transcript: str
    structure: dict
    approved_modules: list[dict]
    gate1_decision: dict
    gate2_decision: dict
    requirements: list[str]
    components: list[Component]
    budget_matches: Annotated[list[BudgetMatch], operator.add]
    task_hours: Annotated[list[TaskHoursRow], merge_task_hours]
    estimate: dict | None
    analysis_report: dict
    proposal: str
    proposal_title: str
    status: Literal["validated", "needs_review", "rejected"] | None
    errors: Annotated[list[str], operator.add]
    trace: Annotated[list[GraphStep], operator.add]
