"""Generate a client-facing proposal strictly from the reviewed estimate."""

from __future__ import annotations

import asyncio

import logfire
import structlog

from config import get_settings
from generation.graph.schemas import CommercialProposal

log = structlog.get_logger()

_PROMPT = (
    "Write a concise client-ready software delivery proposal based strictly on the "
    "validated estimate and reliability report. Include a title, 2-4 sentence executive "
    "summary, bullet scope, total engineer-days, and a complete Markdown body. Do not "
    "invent scope, prices, or numbers."
)


def _proposal_input(estimate: dict, report: dict) -> str:
    lines = [
        f"total_engineer_days: {estimate.get('total_engineer_days')}",
        f"confidence: {estimate.get('confidence')}",
        f"reliability_summary: {report.get('summary', '')}",
        "modules:",
    ]
    for module in estimate.get("modules") or []:
        hours = [
            task.get("estimated_hours")
            for task in module.get("tasks") or []
            if task.get("estimated_hours") is not None
        ]
        lines.append(
            f"- {module.get('name')}: {len(module.get('tasks') or [])} tasks; {sum(hours)} hours"
        )
    return "\n".join(lines)


async def build_proposal(estimate: dict, report: dict) -> CommercialProposal:
    settings = get_settings()
    from dependencies import get_llm_wrapper

    proposal, _meta = await asyncio.to_thread(
        get_llm_wrapper().complete_structured,
        system_prompt=_PROMPT,
        user_message=_proposal_input(estimate, report),
        response_model=CommercialProposal,
        model_override=settings.GRAPH_PROPOSAL_MODEL,
        max_tokens=settings.GENERATION_MAX_TOKENS,
    )
    return proposal


async def proposal_agent(state: dict) -> dict:
    with logfire.span("node: proposal_agent"):
        proposal = await build_proposal(
            state.get("estimate") or {},
            state.get("analysis_report") or {},
        )
        log.info("graph_proposal_complete", title=proposal.title, scope=len(proposal.scope))
        return {
            "proposal": proposal.body_markdown,
            "proposal_title": proposal.title,
            "proposal_details": proposal.model_dump(mode="json"),
        }
