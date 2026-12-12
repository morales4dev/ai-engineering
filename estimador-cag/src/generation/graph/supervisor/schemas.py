"""Structured contracts used by the supervisor router."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SupervisorDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    next_agent: Literal[
        "requirements_extractor",
        "budget_searcher",
        "estimate_generator",
        "coherence_validator",
        "finish",
    ]
    reason: str = Field(min_length=1, max_length=500)


class EstimateProposal(BaseModel):
    stance: Literal["conservative", "aggressive"]
    total_engineer_days: int = Field(ge=0)
    assumptions: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    reasoning: str


class SynthesizedEstimate(BaseModel):
    low: int = Field(ge=0)
    high: int = Field(ge=0)
    driving_assumptions: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    confidence: Literal["low", "medium", "high"] = "medium"
    reasoning: str
