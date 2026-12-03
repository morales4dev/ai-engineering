"""LangGraph nodes adapted to the student's S12 estimation tools."""

from __future__ import annotations

import asyncio

import logfire
import structlog
from pydantic import BaseModel, ConfigDict, Field

from config import get_settings
from generation.agentic.tools import (
    CalculateArgs,
    ComponentInput,
    SearchArgs,
    ValidateArgs,
    calculate_estimate,
    real_retrieval,
    validate_estimate,
)
from generation.agentic.tools import (
    search_budgets as retrieve_budget_matches,
)
from generation.graph.state import (
    BudgetMatch,
    Component,
    EstimationState,
    GraphNodeName,
    GraphStep,
)

log = structlog.get_logger()


class RequirementsExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirements: list[str] = Field(min_length=1, max_length=100)


class ClassifiedComponent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=300)
    category: str = Field(min_length=1, max_length=100)


class ComponentClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    components: list[ClassifiedComponent] = Field(min_length=1, max_length=50)


_EXTRACT_PROMPT = (
    "Extract the concrete software requirements from this client meeting transcript. "
    "Return one concise, atomic requirement per item in technical English, regardless of "
    "the transcript language. Ignore small talk and never invent requirements."
)
_CLASSIFY_PROMPT = (
    "Group the supplied requirements into distinct delivery components. Use a short "
    "component name and a concise category such as backend, integration, mobile, analytics, "
    "frontend, or infrastructure. Merge requirements that belong together; do not omit scope."
)


def _step(node: GraphNodeName, summary: str) -> list[GraphStep]:
    return [{"node": node, "summary": summary}]


async def extract_requirements(state: EstimationState) -> dict:
    """Extract a flat list of requirements from the raw transcript."""
    with logfire.span("node: extract_requirements"):
        from dependencies import get_llm_wrapper

        result, _meta = await asyncio.to_thread(
            get_llm_wrapper().complete_structured,
            system_prompt=_EXTRACT_PROMPT,
            user_message=state["transcript"],
            response_model=RequirementsExtraction,
            model_override=get_settings().REFORMULATION_MODEL,
            max_tokens=get_settings().GENERATION_MAX_TOKENS,
        )
        requirements = [item.strip() for item in result.requirements if item.strip()]
        if not requirements:
            raise ValueError("Requirement extraction returned no usable requirements.")
        log.info("graph_node_extract_requirements", requirements=len(requirements))
        return {
            "requirements": requirements,
            "trace": _step("extract_requirements", f"Extracted {len(requirements)} requirements."),
        }


async def classify_components(state: EstimationState) -> dict:
    """Group extracted requirements into functional components."""
    with logfire.span("node: classify_components"):
        from dependencies import get_llm_wrapper

        requirements = state.get("requirements") or []
        result, _meta = await asyncio.to_thread(
            get_llm_wrapper().complete_structured,
            system_prompt=_CLASSIFY_PROMPT,
            user_message="Requirements:\n" + "\n".join(f"- {item}" for item in requirements),
            response_model=ComponentClassification,
            model_override=get_settings().REFORMULATION_MODEL,
            max_tokens=get_settings().GENERATION_MAX_TOKENS,
        )
        components: list[Component] = [
            {"name": item.name.strip(), "category": item.category.strip()}
            for item in result.components
            if item.name.strip() and item.category.strip()
        ]
        if not components:
            raise ValueError("Component classification returned no usable components.")
        log.info("graph_node_classify_components", components=len(components))
        return {
            "components": components,
            "trace": _step("classify_components", f"Classified {len(components)} components."),
        }


async def search_budgets(state: EstimationState) -> dict:
    """Retrieve historical references for each component, one at a time."""
    with logfire.span("node: search_budgets"):
        settings = get_settings()

        async def retrieve(args: SearchArgs) -> list[dict]:
            return await real_retrieval(
                args,
                top_k=settings.RETRIEVAL_TOP_K,
                distance_threshold=settings.RETRIEVAL_DISTANCE_THRESHOLD,
            )

        matches: list[BudgetMatch] = []
        components = state.get("components") or []
        for component in components:
            query = f"{component['name']} ({component['category']})"
            result = await retrieve_budget_matches(SearchArgs(query=query), retrieve)
            for item in result["items"]:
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
        log.info(
            "graph_node_search_budgets",
            components=len(components),
            matches=len(matches),
        )
        return {
            "budget_matches": matches,
            "trace": _step(
                "search_budgets",
                f"Retrieved {len(matches)} historical references for {len(components)} components.",
            ),
        }


def _references_for(component_name: str, matches: list[BudgetMatch]) -> list[float]:
    normalized = component_name.strip().casefold()
    return [
        item["amount"]
        for item in matches
        if item["component"].strip().casefold() == normalized
    ]


async def generate_estimate(state: EstimationState) -> dict:
    """Consolidate retrieved reference hours with the existing S12 calculator."""
    with logfire.span("node: generate_estimate"):
        components = state.get("components") or []
        calculation = calculate_estimate(
            CalculateArgs(
                components=[
                    ComponentInput(
                        name=component["name"],
                        reference_amounts=_references_for(
                            component["name"], state.get("budget_matches") or []
                        ),
                    )
                    for component in components
                ]
            )
        )
        category_by_name = {
            component["name"].strip().casefold(): component["category"]
            for component in components
        }
        estimate = {
            **calculation,
            "components": [
                {
                    **item,
                    "category": category_by_name[item["name"].strip().casefold()],
                }
                for item in calculation["components"]
            ],
        }
        log.info(
            "graph_node_generate_estimate",
            components=len(estimate["components"]),
            total_hours=estimate["total_hours"],
        )
        return {
            "estimate": estimate,
            "trace": _step(
                "generate_estimate",
                f"Estimated {estimate['total_hours']} hours across "
                f"{len(estimate['components'])} components.",
            ),
        }


async def validate_and_consolidate(state: EstimationState) -> dict:
    """Validate the deterministic estimate and set its terminal status."""
    with logfire.span("node: validate_and_consolidate"):
        estimate = state.get("estimate")
        if estimate is None:
            raise ValueError("There is no generated estimate to validate.")
        components = estimate.get("components") or []
        validation = validate_estimate(
            ValidateArgs(
                components=[
                    {
                        "name": item["name"],
                        "reference_amounts": item["reference_amounts"],
                        "estimated_hours": item["estimated_hours"],
                    }
                    for item in components
                ],
                total_hours=estimate["total_hours"],
            )
        )
        status = "validated" if validation["ok"] else "needs_review"
        log.info(
            "graph_node_validate",
            status=status,
            issues=len(validation["issues"]),
        )
        return {
            "estimate": {**estimate, "validation": validation},
            "status": status,
            "errors": validation["issues"],
            "trace": _step(
                "validate_and_consolidate",
                f"Validation status: {status} ({len(validation['issues'])} issue(s)).",
            ),
        }
