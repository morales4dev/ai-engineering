"""HTTP contract for the LangGraph estimate endpoint."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class GraphEstimateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    transcript: str = Field(min_length=100, max_length=50_000)
    estimation_id: str | None = Field(default=None, min_length=1, max_length=128)


class GraphResumeRequest(BaseModel):
    decision: dict = Field(default_factory=dict)


class PendingGate(BaseModel):
    gate: str
    estimation_id: str
    payload: dict = Field(default_factory=dict)


class GraphEstimateResponse(BaseModel):
    estimation_id: str
    state: Literal["paused", "running", "completed"]
    pending_gate: PendingGate | None = None
    complexity: str | None = None
    structure: dict | None = None
    task_hours: list[dict] = Field(default_factory=list)
    estimate: dict | None = None
    analysis_report: dict | None = None
    proposal: str | None = None
    proposal_title: str | None = None
    status: Literal["validated", "needs_review"] | None = None
    errors: list[str] = Field(default_factory=list)


class GraphRunState(GraphEstimateResponse):
    pass


class ActivityEntry(BaseModel):
    seq: int = 0
    node: str
    label: str
    message: str
    ts: str | None = None


class GraphProgress(GraphRunState):
    state: Literal["running", "paused", "completed", "failed"]
    activity: list[ActivityEntry] = Field(default_factory=list)


class GraphProposalResponse(BaseModel):
    estimation_id: str
    title: str
    executive_summary: str
    scope: list[str] = Field(default_factory=list)
    total_engineer_days: int | None = None
    body_markdown: str
