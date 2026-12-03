"""Structured model outputs used by the live graph agents."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ComplexityClassification(BaseModel):
    complexity: Literal["low", "medium", "high"]
    reformulated_transcript: str = Field(min_length=1)
    reasoning: str


class ReliabilityReport(BaseModel):
    overall_confidence: Literal["low", "medium", "high"]
    grounded_task_ratio: float = Field(ge=0, le=1)
    weak_points: list[dict] = Field(default_factory=list)
    summary: str


class CommercialProposal(BaseModel):
    title: str
    executive_summary: str
    scope: list[str] = Field(default_factory=list)
    total_engineer_days: int | None = Field(default=None, ge=0)
    body_markdown: str
