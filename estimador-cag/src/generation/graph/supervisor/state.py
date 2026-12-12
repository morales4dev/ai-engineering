"""Session 14 state extends the typed Session 13 estimation state."""

from __future__ import annotations

import operator
from typing import Annotated, Literal, NotRequired

from typing_extensions import TypedDict

from generation.graph.state import EstimationState


class RoutingRecord(TypedDict):
    step: int
    next_agent: str
    reason: str
    source: Literal["llm", "fallback", "limit"]


class AgentContribution(TypedDict):
    step: int
    agent: str
    action: str
    tool: str | None
    summary: str
    outcome: NotRequired[str]
    args_digest: NotRequired[str | None]
    duration_ms: NotRequired[int | None]
    risk: NotRequired[str | None]


class SupervisorState(EstimationState, total=False):
    supervisor_steps: int
    routing_history: Annotated[list[RoutingRecord], operator.add]
    agent_contributions: Annotated[list[AgentContribution], operator.add]
    validation: dict | None
    confidence: float | None
    out_of_range: bool
    grounded_components: int
    review_reasons: list[str]
    human_decision: dict | None
    proposals: list[dict]
    divergence: dict | None
    synthesis: dict | None
    persist_requested: bool
    saved: dict | None
