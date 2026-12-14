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
import generation.graph.supervisor.competition as competition_node
import generation.graph.supervisor.gate as gate_node
import generation.graph.supervisor.supervisor as router_node
from config import get_settings
from generation.graph.nodes import (
    ClassifiedComponent,
    ComponentClassification,
    RequirementsExtraction,
)
from generation.graph.supervisor.build import build_supervisor_graph
from generation.graph.supervisor.schemas import (
    EstimateProposal,
    SupervisorDecision,
    SynthesizedEstimate,
)


class StubWrapper:
    def complete_structured(self, *, response_model, user_message="", system_prompt="", **_kwargs):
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
        if response_model is EstimateProposal:
            stance = "conservative" if "risk-first" in system_prompt else "aggressive"
            total = 120 if stance == "conservative" else 40
            return EstimateProposal(
                stance=stance,
                total_engineer_days=total,
                assumptions=[f"Offline {stance} scenario."],
                risks=["Historical coverage is incomplete."],
                reasoning="Deterministic demonstration proposal.",
            ), {}
        if response_model is SynthesizedEstimate:
            return SynthesizedEstimate(
                low=40,
                high=120,
                driving_assumptions=["The historical analogs are incomplete."],
                open_questions=["Which integrations have documented interfaces?"],
                confidence="low",
                reasoning="The range brackets the two independent estimates.",
            ), {}
        raise AssertionError(f"Unexpected response model: {response_model}")


async def no_historical_matches(_args, **_kwargs) -> list[dict]:
    return []


async def run(
    transcript: str,
    *,
    competitive: bool = False,
    sandboxed: bool = False,
    decision: str = "approve",
) -> str:
    stub = StubWrapper()
    settings = get_settings().model_copy(
        update={
            "SUPERVISOR_COMPETITION_ENABLED": competitive,
            "SUPERVISOR_PERSISTENCE_ENABLED": sandboxed,
        }
    )
    specialist_agents.get_llm_wrapper = lambda: stub
    specialist_agents.get_settings = lambda: settings
    router_node.get_llm_wrapper = lambda: stub
    router_node.get_settings = lambda: settings
    competition_node.get_llm_wrapper = lambda: stub
    competition_node.get_settings = lambda: settings
    gate_node.get_settings = lambda: settings
    agent_tools.real_retrieval = no_historical_matches

    graph = build_supervisor_graph(
        MemorySaver(),
        competitive=competitive,
        sandboxed=sandboxed,
    )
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
        Command(resume={"decision": decision, "note": "Offline demonstration."}),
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
            "",
            "SAVE ACTION",
            "-" * 76,
            json.dumps(completed.get("saved"), ensure_ascii=False, indent=2),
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
    parser.add_argument(
        "--compete",
        action="store_true",
        help="Run conservative/aggressive estimators and synthesize an engineer-day range.",
    )
    parser.add_argument(
        "--persist",
        action="store_true",
        help="Queue the sandboxed in-memory save action after human approval.",
    )
    parser.add_argument(
        "--decision",
        choices=("approve", "adjust", "reject"),
        default="approve",
        help="Offline human-review decision.",
    )
    parser.add_argument("--out", type=Path, help="Write the trace to a new file.")
    args = parser.parse_args()
    if args.out and (args.out.exists() or not args.out.parent.is_dir()):
        parser.error("--out must be a new file in an existing directory")
    try:
        transcript = args.transcript.read_text(encoding="utf-8")
        rendered = asyncio.run(
            run(
                transcript,
                competitive=args.compete,
                sandboxed=args.persist,
                decision=args.decision,
            )
        )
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
