"""Generate a module/task tree for the human's first review gate."""

from __future__ import annotations

import asyncio

import logfire
import structlog

from config import get_settings
from generation.rag.wizard import StructureEstimate, StructureRequest

log = structlog.get_logger()

_PROMPT = (
    "Decompose the supplied software project brief into a practical delivery structure of "
    "modules and implementation tasks. Do not estimate hours. Keep every task concrete, "
    "non-duplicative, and supported by the brief. If information is missing, record an "
    "assumption rather than inventing scope. Return the module/task structure, confidence, "
    "reasoning, and assumptions."
)


async def structure_agent(state: dict) -> dict:
    with logfire.span("node: structure_agent"):
        from dependencies import get_llm_wrapper

        settings = get_settings()
        brief = state.get("reformulated_transcript") or state["transcript"]
        structure, _meta = await asyncio.to_thread(
            get_llm_wrapper().complete_structured,
            system_prompt=_PROMPT,
            user_message=brief,
            response_model=StructureEstimate,
            model_override=settings.GENERATION_MODEL,
            max_tokens=settings.GENERATION_MAX_TOKENS,
            reasoning_effort=settings.GENERATION_REASONING_EFFORT,
        )
        data = structure.model_dump(mode="json")
        # Reuse the existing wizard contract for uniqueness and non-empty task checks.
        StructureRequest.model_validate({"modules": data["modules"]})
        task_count = sum(len(module["tasks"]) for module in data["modules"])
        log.info("graph_structure_complete", modules=len(data["modules"]), tasks=task_count)
        return {"structure": data}
