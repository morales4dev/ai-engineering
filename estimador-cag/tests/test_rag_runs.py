"""Tests of the persisted structure-and-hours wizard."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from generation.agentic.recovery import RecoveryResult
from generation.rag.schemas import EstimationQuery
from generation.rag.wizard import (
    CostModule,
    HourRange,
    StructureEstimate,
    StructureRequest,
    TaskHours,
    WizardRun,
)
from services import rag_runs
from services.estimation_runs import RunNotFound


class InMemoryRuns:
    def __init__(self):
        self.rows = {}

    def insert(self, *, transcript, idempotency_key=None):
        now = datetime.now(UTC)
        run = WizardRun(
            id=len(self.rows) + 1, transcript=transcript, status="started",
            current_step="transcript", workflow_version="s10", created_at=now,
            updated_at=now, idempotency_key=idempotency_key,
        )
        self.rows[run.id] = run
        return run

    def get(self, run_id):
        return self.rows.get(run_id)

    def list_runs(self, limit=20):
        return list(reversed(list(self.rows.values())))[:limit]

    def update(self, run_id, **fields):
        run = self.get(run_id)
        if run is None:
            raise RunNotFound(run_id)
        self.rows[run_id] = run.model_copy(update=fields)
        return self.rows[run_id]

@pytest.fixture
def store(monkeypatch):
    fake = InMemoryRuns()
    monkeypatch.setattr(rag_runs, "runs_store", fake)

    async def reformulate(_transcript):
        return EstimationQuery(function="online store")

    async def structure(_query):
        return StructureEstimate(
            confidence="medium", reasoning="brief", modules=[
                {"name": "Checkout", "tasks": [{"name": "Cart"}, {"name": "Payment"}]}
            ]
        )

    async def hours(_request):
        return [
            TaskHours(module="Checkout", task="Cart", has_match=True,
                      estimated_hours=40, reliability=0.8),
            TaskHours(module="Checkout", task="Payment", has_match=False),
        ]

    monkeypatch.setattr(rag_runs, "reformulate_query", reformulate)
    monkeypatch.setattr(rag_runs, "generate_structure", structure)
    monkeypatch.setattr(rag_runs, "estimate_tasks", hours)
    return fake


async def test_structure_hours_and_human_confirmation(store):
    run = await rag_runs.create_run("x" * 200)
    run = await rag_runs.generate(run.id)
    assert run.current_step == "review"
    assert run.structure["modules"][0]["tasks"][0]["name"] == "Cart"
    request = StructureRequest(modules=run.structure["modules"])
    run = await rag_runs.estimate_hours(run.id, request)
    tasks = run.adjusted_breakdown["modules"][0]["tasks"]
    assert tasks[0]["estimated_hours"] == 40
    assert tasks[1]["estimated_hours"] is None
    assert run.task_hours["tasks"][1]["has_match"] is False
    modules = [CostModule(name="Checkout", tasks=[
        {"name": "Cart", "estimated_hours": 20, "rate_eur_per_hour": 80},
        {"name": "Payment", "estimated_hours": 3, "rate_eur_per_hour": 50},
    ])]
    run = await rag_runs.verify(run.id, modules)
    assert run.adjusted_breakdown["total_hours"] == 23
    assert run.adjusted_breakdown["total_cost_eur"] == 1750
    assert run.adjusted_breakdown["confirmed_at"]


async def test_regeneration_invalidates_previous_hours(store):
    run = await rag_runs.create_run("x" * 200)
    run = await rag_runs.generate(run.id)
    run = await rag_runs.estimate_hours(run.id, StructureRequest(modules=run.structure["modules"]))
    run = await rag_runs.generate(run.id)
    assert run.task_hours == {}
    assert run.adjusted_breakdown == {}


async def test_legacy_runs_cannot_be_modified(store):
    run = store.insert(transcript="x" * 200)
    store.update(run.id, workflow_version="legacy", generation={"old": "data"})
    with pytest.raises(rag_runs.RunStepConflict):
        await rag_runs.generate(run.id)
    assert store.get(run.id).generation == {"old": "data"}


async def test_confirmation_requires_hours_stage(store):
    run = await rag_runs.create_run("x" * 200)
    with pytest.raises(rag_runs.RunStepConflict):
        await rag_runs.verify(run.id, [])


async def test_agent_structure_uses_selected_profile_and_keeps_trace(store, monkeypatch):
    profile = SimpleNamespace(
        id=4, name="Careful", model="gpt-5-mini", reasoning_effort="low",
        persona="Be conservative.", max_iterations=4,
    )
    monkeypatch.setattr(rag_runs.agent_profiles, "get_profile", lambda _id: profile)
    monkeypatch.setattr(
        rag_runs, "get_settings",
        lambda: SimpleNamespace(
            OPENAI_API_KEY="key",
            GENERATION_MODEL="gpt-5",
            GENERATION_REASONING_EFFORT="high",
        ),
    )
    observed = {}

    async def structure(_query, **kwargs):
        observed.update(kwargs)
        return StructureEstimate(
            confidence="medium", reasoning="profiled",
            modules=[{"name": "Checkout", "tasks": [{"name": "Payment"}]}],
        )

    monkeypatch.setattr(rag_runs, "generate_structure", structure)
    run = await rag_runs.create_run("x" * 200)
    run = await rag_runs.generate_with_agent(run.id, profile.id)
    assert observed == {
        "model_override": "gpt-5-mini",
        "reasoning_effort": "low",
        "persona": "Be conservative.",
    }
    assert run.generation["agent_profile"] == {"id": 4, "name": "Careful"}
    assert run.generation["agent_trace"]["steps"][0]["tool"] == "generate_structure"


async def test_agent_hours_only_replaces_flagged_tasks_after_validation(store, monkeypatch):
    profile = SimpleNamespace(
        id=4, name="Careful", model="gpt-5-mini", reasoning_effort="low",
        persona="Be conservative.", max_iterations=4, search_top_k=8,
        search_distance_threshold=0.3,
    )
    monkeypatch.setattr(rag_runs.agent_profiles, "get_profile", lambda _id: profile)
    monkeypatch.setattr(
        rag_runs, "get_settings",
        lambda: SimpleNamespace(
            OPENAI_API_KEY="key",
            GENERATION_MODEL="gpt-5",
            GENERATION_REASONING_EFFORT="high",
        ),
    )
    monkeypatch.setattr(rag_runs, "get_llm_wrapper", lambda: object())
    base = [
        TaskHours(module="Checkout", task="Cart", has_match=False),
        TaskHours(
            module="Checkout", task="Payment", has_match=True,
            estimated_hours=40, reliability=0.8,
        ),
        TaskHours(
            module="Checkout", task="Shipping", has_match=True,
            estimated_hours=12, reliability=0.2,
        ),
        TaskHours(
            module="Checkout", task="Tax", has_match=True,
            estimated_hours=8, reliability=0.6,
            hours_range=HourRange(low=4, high=16, reason="Conflicting sources."),
        ),
    ]

    async def estimate(request):
        assert request.top_k == 8
        assert request.distance_threshold == 0.3
        return base

    seen = {}

    async def recover(tasks, **kwargs):
        seen["tasks"] = [(task.module, task.task, task.reason) for task in tasks]
        seen["config"] = (
            kwargs["model"], kwargs["reasoning_effort"], kwargs["max_iterations"],
            kwargs["persona"],
        )
        return RecoveryResult(
            derivations={
                ("Checkout", "Cart"): {
                    "estimated_hours": 32,
                    "reliability": 0.7,
                    "dispersion": 0.1,
                    "neighbors": [{
                        "source_id": 12, "budget_id": "B-12",
                        "estimated_hours": 32, "distance": 0.2,
                    }],
                },
            },
            validated=True,
            iterations=3,
        )

    monkeypatch.setattr(rag_runs, "estimate_tasks", estimate)
    monkeypatch.setattr(rag_runs, "run_task_hours_recovery_agent", recover)
    run = await rag_runs.create_run("x" * 200)
    run = await rag_runs.generate(run.id)
    request = StructureRequest(modules=[{
        "name": "Checkout",
        "tasks": [
            {"name": "Cart"}, {"name": "Payment"},
            {"name": "Shipping"}, {"name": "Tax"},
        ],
    }])
    run = await rag_runs.estimate_hours_with_agent(run.id, request, profile.id)
    results = run.task_hours["tasks"]
    assert results[0]["estimated_hours"] == 32
    assert results[0]["neighbors"][0]["source_id"] == 12
    assert results[1]["estimated_hours"] == 40
    assert seen["tasks"] == [
        ("Checkout", "Cart", "no historical match"),
        ("Checkout", "Shipping", "low retrieval reliability"),
        ("Checkout", "Tax", "contradictory historical estimates"),
    ]
    assert seen["config"] == ("gpt-5-mini", "low", 4, "Be conservative.")
    assert run.task_hours["agent_recovery"]["recovered_tasks"] == [
        {"module": "Checkout", "task": "Cart"}
    ]


async def test_agent_hours_does_not_apply_unvalidated_recovery(store, monkeypatch):
    monkeypatch.setattr(
        rag_runs, "get_settings",
        lambda: SimpleNamespace(
            OPENAI_API_KEY="key",
            GENERATION_MODEL="gpt-5",
            GENERATION_REASONING_EFFORT="high",
        ),
    )
    monkeypatch.setattr(rag_runs, "get_llm_wrapper", lambda: object())

    async def estimate(_request):
        return [TaskHours(module="Checkout", task="Cart", has_match=False)]

    async def recover(_tasks, **_kwargs):
        return RecoveryResult(
            derivations={
                ("Checkout", "Cart"): {
                    "estimated_hours": 32,
                    "reliability": 0.7,
                    "dispersion": 0.1,
                    "neighbors": [],
                },
            },
            validated=False,
        )

    monkeypatch.setattr(rag_runs, "estimate_tasks", estimate)
    monkeypatch.setattr(rag_runs, "run_task_hours_recovery_agent", recover)
    run = await rag_runs.create_run("x" * 200)
    run = await rag_runs.generate(run.id)
    request = StructureRequest(modules=[{
        "name": "Checkout", "tasks": [{"name": "Cart"}],
    }])
    run = await rag_runs.estimate_hours_with_agent(run.id, request, None)
    assert run.task_hours["tasks"][0]["has_match"] is False
    assert run.task_hours["tasks"][0]["estimated_hours"] is None
