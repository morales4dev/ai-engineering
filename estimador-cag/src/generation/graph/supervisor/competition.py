"""Parallel conservative/aggressive estimates and a range synthesizer."""

from __future__ import annotations

import asyncio
import operator
from typing import Annotated

import logfire
import structlog
from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict

from config import get_settings
from dependencies import get_llm_wrapper
from generation.graph.supervisor.schemas import EstimateProposal, SynthesizedEstimate

log = structlog.get_logger()


class CompetitionState(TypedDict, total=False):
    brief: str
    proposals: Annotated[list[dict], operator.add]
    divergence: dict
    synthesis: dict


_CONSERVATIVE_PROMPT = """\
You are a risk-first software estimator. Estimate the project in engineer-days.
Weight integration friction, undocumented or legacy interfaces, compliance overhead,
open scope, and technical unknowns. Return a point estimate, its load-bearing
assumptions, the risks that justify the estimate, and concise reasoning. Set stance
to conservative.
"""

_AGGRESSIVE_PROMPT = """\
You are a reuse-first software estimator. Estimate the project in engineer-days.
Weight strong historical analogs, standard patterns, reusable components, and closed
scope. Avoid padding for hypothetical risks, while stating risks you consciously
accept. Return a point estimate, assumptions, and concise reasoning. Set stance to
aggressive.
"""

_SYNTHESIZER_PROMPT = """\
You reconcile an independent risk-first estimate and reuse-first estimate.
Do not average them. Return an honest engineer-day range that brackets uncertainty,
the assumptions that drive its width, and open questions a human could answer to
narrow it. Reflect the spread in confidence and explain the bracket, not an average.
"""


def compute_divergence(proposals: list[dict]) -> dict:
    totals = [
        int(item["total_engineer_days"])
        for item in proposals
        if item.get("total_engineer_days") is not None
    ]
    if len(totals) < 2:
        only = totals[0] if totals else 0
        return {"low": only, "high": only, "spread": 0, "ratio": 0.0, "level": "low"}

    low, high = min(totals), max(totals)
    spread = high - low
    midpoint = (low + high) / 2
    ratio = spread / midpoint if midpoint else 0.0
    level = "high" if ratio >= 0.5 else "medium" if ratio >= 0.2 else "low"
    return {
        "low": low,
        "high": high,
        "spread": spread,
        "ratio": round(ratio, 3),
        "level": level,
    }


async def _estimate(stance: str, prompt: str, brief: str) -> dict:
    settings = get_settings()
    proposal, _meta = await asyncio.to_thread(
        get_llm_wrapper().complete_structured,
        system_prompt=prompt,
        user_message=brief,
        response_model=EstimateProposal,
        model_override=settings.GENERATION_MODEL,
    )
    result = proposal.model_dump()
    result["stance"] = stance
    return result


async def conservative_estimator(state: CompetitionState) -> dict:
    with logfire.span("competition: conservative"):
        proposal = await _estimate("conservative", _CONSERVATIVE_PROMPT, state["brief"])
        return {"proposals": [proposal]}


async def aggressive_estimator(state: CompetitionState) -> dict:
    with logfire.span("competition: aggressive"):
        proposal = await _estimate("aggressive", _AGGRESSIVE_PROMPT, state["brief"])
        return {"proposals": [proposal]}


def _proposal_lines(proposals: list[dict]) -> str:
    return "\n".join(
        f"- {item.get('stance')}: {item.get('total_engineer_days')} engineer-days; "
        f"assumptions: {'; '.join(item.get('assumptions') or [])}; "
        f"risks: {'; '.join(item.get('risks') or [])}"
        for item in proposals
    )


async def synthesizer(state: CompetitionState) -> dict:
    with logfire.span("competition: synthesizer"):
        proposals = state.get("proposals") or []
        divergence = compute_divergence(proposals)
        message = (
            f"{_proposal_lines(proposals)}\n\n"
            f"Arithmetic divergence: spread {divergence['spread']} engineer-days; "
            f"ratio {divergence['ratio']} ({divergence['level']})."
        )
        synthesis, _meta = await asyncio.to_thread(
            get_llm_wrapper().complete_structured,
            system_prompt=_SYNTHESIZER_PROMPT,
            user_message=message,
            response_model=SynthesizedEstimate,
            model_override=get_settings().GENERATION_MODEL,
        )
        data = synthesis.model_dump()
        if data["low"] > data["high"]:
            raise ValueError("Synthesized estimate range must have low <= high.")
        log.info(
            "supervisor_competition_synthesized",
            low=data["low"],
            high=data["high"],
            divergence=divergence["ratio"],
        )
        return {"divergence": divergence, "synthesis": data}


def build_competition_graph():
    builder = StateGraph(CompetitionState)
    builder.add_node("conservative_estimator", conservative_estimator)
    builder.add_node("aggressive_estimator", aggressive_estimator)
    builder.add_node("synthesizer", synthesizer)
    builder.add_edge(START, "conservative_estimator")
    builder.add_edge(START, "aggressive_estimator")
    builder.add_edge("conservative_estimator", "synthesizer")
    builder.add_edge("aggressive_estimator", "synthesizer")
    builder.add_edge("synthesizer", END)
    return builder.compile()


COMPETITION_GRAPH = build_competition_graph()
