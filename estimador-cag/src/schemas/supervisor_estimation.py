"""HTTP contracts for the Session 14 supervisor estimation flow."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SupervisorEstimateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    transcript: str = Field(min_length=100, max_length=50_000)
    estimation_id: str | None = Field(default=None, min_length=1, max_length=128)


class SupervisorResumeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "adjust", "reject"]
    estimate_overrides: dict | None = None
    note: str | None = Field(default=None, max_length=2000)


class PendingHumanReview(BaseModel):
    gate: str
    estimation_id: str
    reasons: list[str] = Field(default_factory=list)
    confidence: float | None = None
    threshold: float | None = None
    estimate: dict | None = None
    validation: dict | None = None


class SupervisorRunState(BaseModel):
    estimation_id: str
    state: Literal["paused", "completed"]
    checkpoint_backend: Literal["postgres", "memory", "unknown"] = "unknown"
    status: Literal[
        "validated",
        "needs_review",
        "rejected",
        "awaiting_human_review",
    ]
    pending_review: PendingHumanReview | None = None
    estimate: dict | None = None
    confidence: float | None = None
    requirements: list[str] = Field(default_factory=list)
    components: list[dict] = Field(default_factory=list)
    budget_matches: list[dict] = Field(default_factory=list)
    validation: dict | None = None
    human_decision: dict | None = None
    routing_history: list[dict] = Field(default_factory=list)
    agent_contributions: list[dict] = Field(default_factory=list)
    proposals: list[dict] = Field(default_factory=list)
    divergence: dict | None = None
    synthesis: dict | None = None
    saved: dict | None = None
    errors: list[str] = Field(default_factory=list)
