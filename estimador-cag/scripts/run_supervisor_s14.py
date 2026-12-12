#!/usr/bin/env python3
"""Run a deterministic, offline Session 14 pause-and-resume demonstration."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import generation.agentic.tools as agent_tools
import generation.graph.supervisor.agents as specialist_agents
import generation.graph.supervisor.supervisor as router_node
from generation.graph.nodes import (
    ClassifiedComponent,
    ComponentClassification,
    RequirementsExtraction,
)
from generation.graph.supervisor.build import build_supervisor_graph
from generation.graph.supervisor.schemas import SupervisorDecision


class StubWrapper:
    def complete_structured(self, *, response_model, user_message="", **_kwargs):
        if response_model is RequirementsExtraction:
            return RequirementsExtraction(
                requirements=[
                    "Distribute satellite telemetry using quantum key distribution.",
                    "Exchange fixed-width traffic files with an undocumented COBOL mainframe.",
                    "Support high-volume events, SOC2, and six languages.",
                    "Build a custom iris reader driver backed by a certified HSM.",
                ]
            ), {}
        if response_model is ComponentClassification:
            return ComponentClassification(
                components=[
                    ClassifiedComponent(name="QKD telemetry distribution", category="integration"),
                    ClassifiedComponent(
                        name="Custom COBOL customs integration", category="integration"
                    ),
                    ClassifiedComponent(name="High-volume monitoring portal", category="backend"),
                    ClassifiedComponent(name="Iris and HSM authentication", category="security"),
                ]
            ), {}
        if response_model is SupervisorDecision:
            dispatched = user_message.split("agents already dispatched: ", 1)[-1]
            completed = set() if dispatched == "none" else set(dispatched.split(", "))
            next_agent = next(
                (
                    candidate
                    for candidate in (
                        "requirements_extractor",
                        "budget_searcher",
                        "estimate_generator",
                        "coherence_validator",
                    )
                    if candidate not in completed
                ),
                "finish",
            )
            return SupervisorDecision(
                next_agent=next_agent,
                reason="Offline demonstration follows the next legal dependency.",
            ), {}
        raise AssertionError(f"Unexpected response model: {response_model}")


async def no_historical_matches(_args, **_kwargs) -> list[dict]:
    return []


async def run(transcript: str) -> str:
    stub = StubWrapper()
    specialist_agents.get_llm_wrapper = lambda: stub
    router_node.get_llm_wrapper = lambda: stub
    agent_tools.real_retrieval = no_historical_matches

    graph = build_supervisor_graph(MemorySaver())
    estimation_id = "session-14-offline-edge-case"
    config = {"configurable": {"thread_id": f"s14:{estimation_id}"}}
    await graph.ainvoke(
        {
            "transcript": transcript,
            "estimation_id": estimation_id,
            "budget_matches": [],
            "errors": [],
            "trace": [],
            "routing_history": [],
            "agent_contributions": [],
        },
        config,
    )
    paused = await graph.aget_state(config)
    if not paused.interrupts:
        raise RuntimeError("The edge-case demonstration did not pause for human review.")

    pending = paused.interrupts[0].value
    lines = [
        "SESSION 14 — OFFLINE SUPERVISOR RUN (DETERMINISTIC STUBS)",
        "=" * 76,
        "ROUTING",
        "-" * 76,
    ]
    for row in paused.values.get("routing_history") or []:
        lines.append(
            f"{row['step'] + 1}. supervisor -> {row['next_agent']} "
            f"[{row['source']}] {row['reason']}"
        )
    lines.extend(["", "HUMAN REVIEW", "-" * 76, "status: awaiting_human_review"])
    lines.extend(f"- {reason}" for reason in pending.get("reasons") or [])
    lines.extend(["", "DECISION", "-" * 76, "approve — offline demonstration"])

    completed = await graph.ainvoke(
        Command(resume={"decision": "approve", "note": "Offline demonstration."}),
        config,
    )
    lines.extend(
        [
            "",
            "FINAL STATE",
            "-" * 76,
            f"status: {completed.get('status')}",
            f"confidence: {completed.get('confidence')}",
            "estimate:",
            json.dumps(completed.get("estimate"), ensure_ascii=False, indent=2),
            "",
            "AGENT CONTRIBUTIONS",
            "-" * 76,
            json.dumps(completed.get("agent_contributions"), ensure_ascii=False, indent=2),
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--transcript",
        type=Path,
        default=ROOT / "exercises/session-14/sample_transcript_edge_case.txt",
        help="UTF-8 meeting transcript.",
    )
    parser.add_argument("--out", type=Path, help="Write the trace to a new file.")
    args = parser.parse_args()
    if args.out and (args.out.exists() or not args.out.parent.is_dir()):
        parser.error("--out must be a new file in an existing directory")
    try:
        transcript = args.transcript.read_text(encoding="utf-8")
        rendered = asyncio.run(run(transcript))
        print(rendered)
        if args.out:
            with args.out.open("x", encoding="utf-8") as output:
                output.write(rendered + "\n")
            print(f"\nTrace saved to {args.out}")
    except (OSError, UnicodeError, RuntimeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
