"""Specialist graph nodes, each with a single responsibility and tool capability."""

from __future__ import annotations

import asyncio

import logfire
import structlog

from config import get_settings
from dependencies import get_llm_wrapper
from generation.graph.agents._common import engineer_effort_totals
from generation.graph.nodes import (
    _CLASSIFY_PROMPT,
    _EXTRACT_PROMPT,
    ComponentClassification,
    RequirementsExtraction,
)
from generation.graph.state import BudgetMatch, Component, GraphNodeName, GraphStep
from generation.graph.supervisor.competition import COMPETITION_GRAPH, compute_divergence
from generation.graph.supervisor.sandbox import ActionRequest, execute_guarded
from generation.graph.supervisor.state import AgentContribution, SupervisorState

log = structlog.get_logger()


def _contribution(
    state: SupervisorState, agent: str, action: str, tool: str | None, summary: str
) -> AgentContribution:
    return {
        "step": int(state.get("supervisor_steps") or 0),
        "agent": agent,
        "action": action,
        "tool": tool,
        "summary": summary[:200],
    }


def _trace(node: GraphNodeName, summary: str) -> list[GraphStep]:
    return [{"node": node, "summary": summary}]


def _competition_brief(state: SupervisorState, estimate: dict) -> str:
    lines = ["Components and historical reference budgets (engineer-hours):"]
    for component in state.get("components") or []:
        references = _references_for(component["name"], state.get("budget_matches") or [])
        reference_text = ", ".join(f"{hours:.0f}h" for hours in references)
        lines.append(
            f"- {component['name']} [{component['category']}]: "
            f"{reference_text or 'no historical references'}"
        )
    lines.append(
        f"\nGrounded base estimate: {estimate.get('total_engineer_days')} engineer-days "
        f"({estimate.get('total_engineer_hours')} engineer-hours)."
    )
    return "\n".join(lines)


async def competitive_estimate_generator(state: SupervisorState) -> dict:
    """Keep the grounded estimate and add a parallel range competition."""
    base = await estimate_generator(state)
    competition = await COMPETITION_GRAPH.ainvoke(
        {"brief": _competition_brief(state, base["estimate"])}
    )
    proposals = competition.get("proposals") or []
    divergence = competition.get("divergence") or compute_divergence(proposals)
    synthesis = competition.get("synthesis") or {}

    estimate = dict(base["estimate"])
    if synthesis:
        estimate["range"] = {
            "low": synthesis["low"],
            "high": synthesis["high"],
            "unit": "engineer-days",
        }
        estimate["open_questions"] = synthesis.get("open_questions") or []
        estimate["driving_assumptions"] = synthesis.get("driving_assumptions") or []
        estimate["competition_confidence"] = synthesis.get("confidence")

    contributions = list(base.get("agent_contributions") or [])
    for proposal in proposals:
        contributions.append(
            _contribution(
                state,
                "estimate_generator",
                f"competition_{proposal.get('stance')}",
                None,
                f"{proposal.get('stance')} proposal: "
                f"{proposal.get('total_engineer_days')} engineer-days.",
            )
        )
    if synthesis:
        contributions.append(
            _contribution(
                state,
                "estimate_generator",
                "competition_synthesis",
                None,
                f"Range {synthesis.get('low')}..{synthesis.get('high')} engineer-days; "
                f"divergence {divergence.get('ratio')} ({divergence.get('level')}).",
            )
        )
    return {
        **base,
        "estimate": estimate,
        "proposals": proposals,
        "divergence": divergence,
        "synthesis": synthesis,
        "agent_contributions": contributions,
    }


async def requirements_extractor(state: SupervisorState) -> dict:
    """Extract requirements and classify components; this agent has no business tools."""
    with logfire.span("agent: requirements_extractor"):
        settings = get_settings()
        wrapper = get_llm_wrapper()
        extraction, _meta = await asyncio.to_thread(
            wrapper.complete_structured,
            system_prompt=_EXTRACT_PROMPT,
            user_message=state["transcript"],
            response_model=RequirementsExtraction,
            model_override=settings.REFORMULATION_MODEL,
            max_tokens=settings.GENERATION_MAX_TOKENS,
        )
        requirements = [item.strip() for item in extraction.requirements if item.strip()]
        if not requirements:
            raise ValueError("Requirement extraction returned no usable requirements.")

        classification, _meta = await asyncio.to_thread(
            wrapper.complete_structured,
            system_prompt=_CLASSIFY_PROMPT,
            user_message="Requirements:\n" + "\n".join(f"- {item}" for item in requirements),
            response_model=ComponentClassification,
            model_override=settings.REFORMULATION_MODEL,
            max_tokens=settings.GENERATION_MAX_TOKENS,
        )
        components: list[Component] = [
            {"name": item.name.strip(), "category": item.category.strip()}
            for item in classification.components
            if item.name.strip() and item.category.strip()
        ]
        if not components:
            raise ValueError("Component classification returned no usable components.")

        log.info(
            "supervisor_agent_requirements_extractor",
            requirements=len(requirements),
            components=len(components),
        )
        return {
            "requirements": requirements,
            "components": components,
            "agent_contributions": [
                _contribution(
                    state,
                    "requirements_extractor",
                    "extract_requirements",
                    None,
                    f"{len(requirements)} requirements extracted.",
                ),
                _contribution(
                    state,
                    "requirements_extractor",
                    "classify_components",
                    None,
                    f"{len(components)} components classified.",
                ),
            ],
            "trace": _trace(
                "requirements_extractor",
                f"Extracted {len(requirements)} requirements and classified "
                f"{len(components)} components.",
            ),
        }


async def budget_searcher(state: SupervisorState) -> dict:
    """Search historical budgets for each component using only search_budgets."""
    from generation.agentic.tools import SearchArgs, real_retrieval, search_budgets

    with logfire.span("agent: budget_searcher"):
        settings = get_settings()

        async def retrieve(args: SearchArgs) -> list[dict]:
            return await real_retrieval(
                args,
                top_k=settings.RETRIEVAL_TOP_K,
                distance_threshold=settings.RETRIEVAL_DISTANCE_THRESHOLD,
            )

        matches: list[BudgetMatch] = []
        contributions: list[AgentContribution] = []
        for component in state.get("components") or []:
            query = f"{component['name']} ({component['category']})"
            result = await search_budgets(SearchArgs(query=query), retrieve)
            items = result.get("items") or []
            contributions.append(
                _contribution(
                    state,
                    "budget_searcher",
                    "search_budgets",
                    "search_budgets",
                    f"{len(items)} historical item(s) for {component['name']}.",
                )
            )
            for item in items:
                hours = item.get("estimated_hours")
                if not isinstance(hours, (int, float)) or isinstance(hours, bool) or hours < 0:
                    continue
                distance = item.get("distance")
                matches.append(
                    {
                        "component": component["name"],
                        "reference_budget_id": (
                            str(item["budget_id"]) if item.get("budget_id") is not None else None
                        ),
                        "amount": float(hours),
                        "distance": float(distance) if distance is not None else None,
                    }
                )

        return {
            "budget_matches": matches,
            "agent_contributions": contributions,
            "trace": _trace(
                "budget_searcher",
                f"Retrieved {len(matches)} historical references for "
                f"{len(state.get('components') or [])} components.",
            ),
        }


def _references_for(component_name: str, matches: list[BudgetMatch]) -> list[float]:
    normalized = component_name.strip().casefold()
    return [
        item["amount"] for item in matches if item["component"].strip().casefold() == normalized
    ]


async def estimate_generator(state: SupervisorState) -> dict:
    """Calculate component estimates from historical references."""
    from generation.agentic.tools import CalculateArgs, ComponentInput, calculate_estimate

    with logfire.span("agent: estimate_generator"):
        components = state.get("components") or []
        matches = state.get("budget_matches") or []
        calculation = calculate_estimate(
            CalculateArgs(
                components=[
                    ComponentInput(
                        name=component["name"],
                        reference_amounts=_references_for(component["name"], matches),
                    )
                    for component in components
                ]
            )
        )
        category_by_name = {
            component["name"].strip().casefold(): component["category"] for component in components
        }
        estimate = {
            **calculation,
            **engineer_effort_totals(calculation["total_hours"]),
            "components": [
                {
                    **item,
                    "category": category_by_name[item["name"].strip().casefold()],
                }
                for item in calculation["components"]
            ],
        }
        log.info(
            "supervisor_agent_estimate_generator",
            components=len(estimate["components"]),
            total_hours=estimate["total_hours"],
            total_engineer_days=estimate["total_engineer_days"],
        )
        return {
            "estimate": estimate,
            "agent_contributions": [
                _contribution(
                    state,
                    "estimate_generator",
                    "calculate_estimate",
                    "calculate_estimate",
                    estimate["summary"],
                )
            ],
            "trace": _trace(
                "estimate_generator",
                f"Estimated {estimate['total_hours']} hours across "
                f"{len(estimate['components'])} components "
                f"({estimate['total_engineer_days']} engineer-days).",
            ),
        }


async def coherence_validator(state: SupervisorState) -> dict:
    """Validate the estimate and calculate deterministic confidence signals."""
    from generation.agentic.tools import ValidateArgs, validate_estimate

    with logfire.span("agent: coherence_validator"):
        estimate = state.get("estimate")
        if estimate is None:
            raise ValueError("There is no generated estimate to validate.")
        components = estimate.get("components") or []
        matches = state.get("budget_matches") or []
        validation = validate_estimate(
            ValidateArgs(
                components=[
                    {
                        "name": item["name"],
                        "reference_amounts": _references_for(item["name"], matches),
                        "estimated_hours": item["estimated_hours"],
                    }
                    for item in components
                ],
                total_hours=estimate["total_hours"],
            )
        )
        grounded = sum(1 for component in components if _references_for(component["name"], matches))
        total = len(components)
        grounded_ratio = grounded / total if total else 0.0
        issues = validation["issues"]
        confidence = max(0.0, min(1.0, 0.6 * grounded_ratio - 0.1 * len(issues)))
        divergence = state.get("divergence") or {}
        divergence_ratio = float(divergence.get("ratio") or 0.0)
        if divergence_ratio > 0:
            penalty = get_settings().SUPERVISOR_DIVERGENCE_PENALTY * min(divergence_ratio, 1.0)
            confidence = max(0.0, confidence - penalty)
        out_of_range = any("outside the reference range" in issue for issue in issues)
        status = "validated" if validation["ok"] else "needs_review"
        validated_estimate = {**estimate, "validation": validation}

        log.info(
            "supervisor_agent_coherence_validator",
            status=status,
            confidence=round(confidence, 3),
            grounded=grounded,
            total=total,
            issues=len(issues),
        )
        update = {
            "estimate": validated_estimate,
            "validation": validation,
            "confidence": confidence,
            "out_of_range": out_of_range,
            "grounded_components": grounded,
            "status": status,
            "agent_contributions": [
                _contribution(
                    state,
                    "coherence_validator",
                    "validate_estimate",
                    "validate_estimate",
                    validation["summary"],
                )
            ],
            "trace": _trace(
                "coherence_validator",
                f"Validation {status}; confidence {confidence:.2f}; "
                f"{grounded}/{total} components grounded.",
            ),
        }
        if issues:
            update["errors"] = issues
        if get_settings().SUPERVISOR_PERSISTENCE_ENABLED:
            update["persist_requested"] = True
        return update


async def persistence_agent(state: SupervisorState) -> dict:
    """Run the one guarded save action after the human-review gate."""
    estimation_id = state.get("estimation_id")
    request = ActionRequest(
        agent="persistence_agent",
        tool="save_estimate",
        args={
            "estimation_id": estimation_id,
            "estimate": state.get("estimate") or {},
        },
        estimation_id=estimation_id,
        step=int(state.get("supervisor_steps") or 0),
    )
    saved, contribution = await execute_guarded(request, state)
    log.info(
        "supervisor_agent_persistence",
        estimation_id=estimation_id,
        outcome=contribution["outcome"],
    )
    return {"saved": saved, "agent_contributions": [contribution]}
