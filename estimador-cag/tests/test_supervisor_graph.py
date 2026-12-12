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
from generation.graph.supervisor import agents, competition, gate, sandbox
from generation.graph.supervisor import supervisor as router
from generation.graph.supervisor.build import build_supervisor_graph
from generation.graph.supervisor.schemas import (
    EstimateProposal,
    SupervisorDecision,
    SynthesizedEstimate,
)


class FakeWrapper:
    def complete_structured(self, *, response_model, user_message="", system_prompt="", **_kwargs):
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
        if response_model is EstimateProposal:
            stance = "conservative" if "risk-first" in system_prompt else "aggressive"
            total = 100 if stance == "conservative" else 40
            return EstimateProposal(
                stance=stance,
                total_engineer_days=total,
                assumptions=[f"{stance} assumption"],
                risks=[f"{stance} risk"],
                reasoning=f"{stance} reasoning",
            ), {}
        if response_model is SynthesizedEstimate:
            return SynthesizedEstimate(
                low=40,
                high=100,
                driving_assumptions=["Historical reuse is uncertain."],
                open_questions=["Which integrations have documented interfaces?"],
                confidence="low",
                reasoning="The range brackets the independent proposals.",
            ), {}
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
        SUPERVISOR_DIVERGENCE_PENALTY=0.4,
        SUPERVISOR_PERSISTENCE_ENABLED=False,
        SUPERVISOR_AUDIT_ARGS_PREVIEW_CHARS=200,
        GENERATION_MODEL="test-model",
    )
    wrapper = FakeWrapper()
    monkeypatch.setattr(agents, "get_settings", lambda: settings)
    monkeypatch.setattr(gate, "get_settings", lambda: settings)
    monkeypatch.setattr(router, "get_settings", lambda: settings)
    monkeypatch.setattr(competition, "get_settings", lambda: settings)
    monkeypatch.setattr(sandbox, "get_settings", lambda: settings)
    monkeypatch.setattr(agents, "get_llm_wrapper", lambda: wrapper)
    monkeypatch.setattr(router, "get_llm_wrapper", lambda: wrapper)
    monkeypatch.setattr(competition, "get_llm_wrapper", lambda: wrapper)

    async def retrieve(_args, *, top_k, distance_threshold):
        if not has_matches:
            return []
        return [{"budget_id": "budget-1", "estimated_hours": 100, "distance": 0.2}]

    monkeypatch.setattr(tools, "real_retrieval", retrieve)
    return settings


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
            "persist_requested": False,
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


@pytest.mark.asyncio
async def test_competition_keeps_estimates_independent_and_returns_a_range(monkeypatch):
    _configure(monkeypatch, has_matches=True)

    result = await agents.competitive_estimate_generator(
        {
            "estimation_id": "competition-run",
            "supervisor_steps": 2,
            "components": [{"name": "Supplier API", "category": "backend"}],
            "budget_matches": [
                {
                    "component": "Supplier API",
                    "reference_budget_id": "budget-1",
                    "amount": 100.0,
                    "distance": 0.2,
                }
            ],
        }
    )

    assert {item["stance"] for item in result["proposals"]} == {"conservative", "aggressive"}
    assert result["divergence"]["spread"] == 60
    assert result["estimate"]["range"] == {
        "low": 40,
        "high": 100,
        "unit": "engineer-days",
    }
    assert result["estimate"]["open_questions"]
    assert result["estimate"]["total_engineer_days"] == 14


@pytest.mark.asyncio
async def test_competition_divergence_reduces_confidence(monkeypatch):
    settings = _configure(monkeypatch, has_matches=True)
    estimate = {
        "components": [{"name": "Supplier API", "estimated_hours": 115.0}],
        "total_hours": 115.0,
        "total_engineer_hours": 115.0,
        "total_engineer_days": 14,
    }

    result = await agents.coherence_validator(
        {
            "estimation_id": "competition-confidence",
            "supervisor_steps": 3,
            "components": [{"name": "Supplier API", "category": "backend"}],
            "budget_matches": [
                {
                    "component": "Supplier API",
                    "reference_budget_id": "budget-1",
                    "amount": 100.0,
                    "distance": 0.2,
                }
            ],
            "estimate": estimate,
            "divergence": {"ratio": 0.5},
        }
    )

    assert result["confidence"] == pytest.approx(0.4)
    assert settings.SUPERVISOR_DIVERGENCE_PENALTY == 0.4


def test_sandbox_grants_reject_write_access_for_budget_searcher():
    decision = sandbox.guard_action(
        sandbox.ActionRequest(
            agent="budget_searcher",
            tool="save_estimate",
            args={"estimation_id": "run-1", "estimate": {"total_engineer_days": 1}},
            estimation_id="run-1",
            step=1,
        ),
        {"estimation_id": "run-1"},
    )

    assert decision.allowed is False
    assert "not granted" in decision.reason


@pytest.mark.asyncio
async def test_sandbox_audit_redacts_sensitive_args_and_records_digest(monkeypatch):
    _configure(monkeypatch, has_matches=True)
    audit = []
    monkeypatch.setattr(sandbox.log, "warning", lambda event, **fields: audit.append(fields))
    request = sandbox.ActionRequest(
        agent="persistence_agent",
        tool="save_estimate",
        args={
            "estimation_id": "audit-run",
            "estimate": {"transcript": "private customer conversation"},
        },
        estimation_id="audit-run",
        step=4,
    )

    result, contribution = await sandbox.execute_guarded(request, {"estimation_id": "audit-run"})

    assert result["error"] == "awaiting_human_approval"
    assert contribution["outcome"] == "deferred"
    assert len(contribution["args_digest"]) == 12
    assert audit[0]["args_digest"] == contribution["args_digest"]
    assert "[redacted]" in audit[0]["args_preview"]
    assert "private customer conversation" not in audit[0]["args_preview"]


@pytest.mark.asyncio
async def test_sandbox_denies_cross_run_save_without_calling_sink(monkeypatch):
    _configure(monkeypatch, has_matches=True)
    sink_calls = []
    request = sandbox.ActionRequest(
        agent="persistence_agent",
        tool="save_estimate",
        args={"estimation_id": "other-run", "estimate": {"total_engineer_days": 1}},
        estimation_id="other-run",
        step=4,
    )

    result, contribution = await sandbox.execute_guarded(
        request,
        {
            "estimation_id": "current-run",
            "human_decision": {"decision": "approve"},
        },
        sink=lambda *args: sink_calls.append(args) or {"ok": True},
    )

    assert result["error"] == "denied"
    assert contribution["outcome"] == "denied"
    assert sink_calls == []


@pytest.mark.asyncio
async def test_sandboxed_save_waits_for_approval_and_never_saves_rejected_run(monkeypatch):
    settings = _configure(monkeypatch, has_matches=True)
    settings.SUPERVISOR_PERSISTENCE_ENABLED = True
    sandbox.PERSISTED.pop("sandbox-approved", None)
    graph = build_supervisor_graph(MemorySaver(), sandboxed=True)
    config = {"configurable": {"thread_id": "sandbox-approved"}}

    await graph.ainvoke(
        {
            "transcript": "x" * 100,
            "estimation_id": "sandbox-approved",
            "budget_matches": [],
            "errors": [],
            "trace": [],
            "routing_history": [],
            "agent_contributions": [],
        },
        config,
    )
    paused = await graph.aget_state(config)
    assert paused.next == ("human_review_gate",)
    assert any(
        "irreversible save_estimate" in item for item in paused.interrupts[0].value["reasons"]
    )

    await graph.ainvoke(Command(resume={"decision": "approve"}), config)
    completed = await graph.aget_state(config)
    assert completed.values["saved"]["ok"] is True
    assert completed.values["saved"]["storage"] == "in_memory_demo"
    assert "sandbox-approved" in sandbox.PERSISTED

    sandbox.PERSISTED.pop("sandbox-rejected", None)
    rejected_config = {"configurable": {"thread_id": "sandbox-rejected"}}
    await graph.ainvoke(
        {
            "transcript": "x" * 100,
            "estimation_id": "sandbox-rejected",
            "budget_matches": [],
            "errors": [],
            "trace": [],
            "routing_history": [],
            "agent_contributions": [],
        },
        rejected_config,
    )
    await graph.ainvoke(Command(resume={"decision": "reject"}), rejected_config)
    rejected = await graph.aget_state(rejected_config)
    assert rejected.values["saved"]["error"] == "awaiting_human_approval"
    assert "sandbox-rejected" not in sandbox.PERSISTED
