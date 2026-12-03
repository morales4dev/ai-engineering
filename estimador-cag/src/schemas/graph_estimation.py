"""HTTP contract for the LangGraph estimate endpoint."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from generation.graph.state import GraphStep


class GraphEstimateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    transcript: str = Field(min_length=100, max_length=50_000)
    estimation_id: str | None = Field(default=None, min_length=1, max_length=128)


class GraphEstimateResponse(BaseModel):
    estimation_id: str
    status: Literal["validated", "needs_review"]
    checkpoint_backend: Literal["postgres", "memory", "unknown"] = "unknown"
    estimate: dict
    requirements: list[str] = Field(default_factory=list)
    components: list[dict] = Field(default_factory=list)
    budget_matches: list[dict] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    trace: list[GraphStep] = Field(default_factory=list)
