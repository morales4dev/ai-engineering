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
