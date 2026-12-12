from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from generation.agentic import tools
from generation.graph.nodes import (
    ClassifiedComponent,
    ComponentClassification,
    RequirementsExtraction,
)
from generation.graph.supervisor import agents, gate
from generation.graph.supervisor import supervisor as router
from generation.graph.supervisor.build import build_supervisor_graph
from generation.graph.supervisor.schemas import SupervisorDecision


class FakeWrapper:
    def complete_structured(self, *, response_model, user_message="", **_kwargs):
        if response_model is RequirementsExtraction:
            return RequirementsExtraction(requirements=["Build a supplier portal."]), {}
        if response_model is ComponentClassification:
            return ComponentClassification(
                components=[
                    ClassifiedComponent(name="Supplier API", category="backend"),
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
            return SupervisorDecision(next_agent=next_agent, reason="Next legal dependency."), {}
        raise AssertionError(f"Unexpected response model: {response_model}")


def _configure(monkeypatch, *, has_matches: bool, confidence_threshold: float = 0.5):
    settings = SimpleNamespace(
        REFORMULATION_MODEL="test-model",
        GENERATION_MAX_TOKENS=1000,
        RETRIEVAL_TOP_K=5,
        RETRIEVAL_DISTANCE_THRESHOLD=0.6,
        SUPERVISOR_ROUTER_MODEL="test-model",
        SUPERVISOR_MAX_STEPS=8,
        SUPERVISOR_CONFIDENCE_THRESHOLD=confidence_threshold,
        SUPERVISOR_MIN_GROUNDED_RATIO=0.5,
    )
    wrapper = FakeWrapper()
    monkeypatch.setattr(agents, "get_settings", lambda: settings)
    monkeypatch.setattr(gate, "get_settings", lambda: settings)
    monkeypatch.setattr(router, "get_settings", lambda: settings)
    monkeypatch.setattr(agents, "get_llm_wrapper", lambda: wrapper)
    monkeypatch.setattr(router, "get_llm_wrapper", lambda: wrapper)

    async def retrieve(_args, *, top_k, distance_threshold):
        if not has_matches:
            return []
        return [{"budget_id": "budget-1", "estimated_hours": 100, "distance": 0.2}]

    monkeypatch.setattr(tools, "real_retrieval", retrieve)


@pytest.mark.asyncio
async def test_supervisor_runs_specialists_in_order_and_records_each_route(monkeypatch):
    _configure(monkeypatch, has_matches=True)
    graph = build_supervisor_graph(MemorySaver())
    config = {"configurable": {"thread_id": "supervisor-happy-path"}}

    result = await graph.ainvoke(
        {
            "transcript": "x" * 100,
            "estimation_id": "supervisor-happy-path",
            "budget_matches": [],
            "errors": [],
            "trace": [],
            "routing_history": [],
            "agent_contributions": [],
        },
        config,
    )

    assert result["status"] == "validated"
    assert result["estimate"]["total_hours"] == 115.0
    assert result["estimate"]["total_engineer_hours"] == 115.0
    assert result["estimate"]["total_engineer_days"] == 14
    assert [row["next_agent"] for row in result["routing_history"]] == [
        "requirements_extractor",
        "budget_searcher",
        "estimate_generator",
        "coherence_validator",
        "finish",
    ]
    assert len(result["agent_contributions"]) == 5
    assert any(step["node"] == "supervisor" for step in result["trace"])


@pytest.mark.asyncio
async def test_unprecedented_estimate_pauses_and_resumes_with_human_decision(monkeypatch):
    _configure(monkeypatch, has_matches=False)
    graph = build_supervisor_graph(MemorySaver())
    config = {"configurable": {"thread_id": "supervisor-review"}}

    paused = await graph.ainvoke(
        {
            "transcript": "x" * 100,
            "estimation_id": "supervisor-review",
            "budget_matches": [],
            "errors": [],
            "trace": [],
            "routing_history": [],
            "agent_contributions": [],
        },
        config,
    )
    snapshot = await graph.aget_state(config)

    assert paused["confidence"] == 0
    assert snapshot.next == ("human_review_gate",)
    assert snapshot.interrupts

    completed = await graph.ainvoke(
        Command(
            resume={"decision": "adjust", "estimate_overrides": {"summary": "Human adjusted."}}
        ),
        config,
    )

    assert completed["status"] == "validated"
    assert completed["human_decision"]["decision"] == "adjust"
    assert completed["estimate"]["summary"] == "Human adjusted."


def test_review_reasons_include_low_confidence_range_and_missing_precedent(monkeypatch):
    settings = SimpleNamespace(
        SUPERVISOR_CONFIDENCE_THRESHOLD=0.6,
        SUPERVISOR_MIN_GROUNDED_RATIO=0.5,
    )
    monkeypatch.setattr(gate, "get_settings", lambda: settings)

    reasons = gate.review_reasons(
        {
            "confidence": 0.3,
            "out_of_range": True,
            "grounded_components": 0,
            "components": [{"name": "QKD"}, {"name": "COBOL"}],
        }
    )

    assert len(reasons) == 3


@pytest.mark.asyncio
async def test_adjusted_estimate_recomputes_engineer_days(monkeypatch):
    monkeypatch.setattr(
        gate,
        "get_settings",
        lambda: SimpleNamespace(
            SUPERVISOR_CONFIDENCE_THRESHOLD=0.5,
            SUPERVISOR_MIN_GROUNDED_RATIO=0.5,
        ),
    )
    monkeypatch.setattr(
        gate,
        "interrupt",
        lambda _payload: {
            "decision": "adjust",
            "estimate_overrides": {"components": [{"name": "Supplier API", "estimated_hours": 40}]},
        },
    )

    result = await gate.human_review_gate(
        {
            "confidence": 0.0,
            "components": [{"name": "Supplier API"}],
            "grounded_components": 0,
            "estimate": {
                "components": [{"name": "Supplier API", "estimated_hours": 100}],
                "total_hours": 100.0,
                "total_engineer_hours": 100.0,
                "total_engineer_days": 13,
            },
        }
    )

    assert result["estimate"]["total_hours"] == 40.0
    assert result["estimate"]["total_engineer_hours"] == 40.0
    assert result["estimate"]["total_engineer_days"] == 5
