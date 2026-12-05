from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from generation.graph.agents._common import apply_estimate_overrides
from generation.graph.build import build_graph
from generation.graph.checkpointer import saver_conninfo
from generation.graph.state import merge_task_hours


def test_postgres_checkpointer_uses_existing_database_url():
    assert (
        saver_conninfo("postgresql+psycopg://user:pass@localhost/db")
        == "postgresql://user:pass@localhost/db"
    )


def test_task_hour_reducer_replaces_duplicate_task_results():
    original = [{"module": "API", "task": "Build", "estimated_hours": 20}]
    replay = [{"module": "API", "task": "Build", "estimated_hours": 24}]

    merged = merge_task_hours(original, replay)

    assert merged == [{"module": "API", "task": "Build", "estimated_hours": 24}]


def test_final_gate_overrides_recompute_totals_and_preserve_scope():
    estimate = {
        "modules": [
            {
                "name": "API",
                "tasks": [{"name": "Build", "estimated_hours": None, "has_match": False}],
            }
        ],
        "total_engineer_hours": 0.0,
    }

    updated = apply_estimate_overrides(
        estimate,
        {"modules": [{"name": "API", "tasks": [{"name": "Build", "estimated_hours": 16}]}]},
    )

    assert updated["total_engineer_hours"] == 16
    assert updated["total_engineer_days"] == 2
    assert updated["grounded_task_ratio"] == 1
    assert updated["modules"][0]["tasks"][0]["has_match"] is False
    with pytest.raises(ValueError, match="task names"):
        apply_estimate_overrides(
            estimate,
            {"modules": [{"name": "API", "tasks": [{"name": "Other", "estimated_hours": 16}]}]},
        )


@pytest.mark.asyncio
async def test_live_graph_pauses_at_both_gates_and_resumes_with_task_estimates(monkeypatch):
    import generation.graph.build as graph_build

    def classifier(_state):
        return Command(
            goto="structure_agent",
            update={"complexity": "medium", "reformulated_transcript": "An API project."},
        )

    async def structure(_state):
        return {
            "structure": {
                "modules": [
                    {
                        "name": "API",
                        "tasks": [
                            {"name": "Authentication", "description": "Secure endpoints."},
                            {"name": "Orders", "description": "Manage orders."},
                        ],
                    }
                ]
            }
        }

    async def estimate_task(state):
        hours = 24 if state["task"] == "Authentication" else 32
        return {
            "task_hours": [
                {
                    "module": state["module"],
                    "task": state["task"],
                    "estimated_hours": hours,
                    "reliability": 0.8,
                    "dispersion": 0.1,
                    "has_match": True,
                    "hours_range": None,
                    "neighbors": [],
                }
            ]
        }

    async def recover(state):
        from generation.graph.agents._common import build_estimate

        estimate = build_estimate(state["approved_modules"], state.get("task_hours") or [])
        return Command(goto="analysis_agent", update={"estimate": estimate})

    async def analysis(_state):
        return {
            "analysis_report": {
                "overall_confidence": "high",
                "grounded_task_ratio": 1.0,
                "weak_points": [],
                "summary": "All task estimates have analogs.",
            }
        }

    monkeypatch.setattr(graph_build, "classifier_agent", classifier)
    monkeypatch.setattr(graph_build, "structure_agent", structure)
    monkeypatch.setattr(graph_build, "estimate_task_hours", estimate_task)
    monkeypatch.setattr(graph_build, "recover_and_handover", recover)
    monkeypatch.setattr(graph_build, "analysis_agent", analysis)
    monkeypatch.setattr(
        graph_build, "get_settings", lambda: SimpleNamespace(GRAPH_PROPOSAL_ENABLED=True)
    )
    graph = build_graph(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "two-gates-test"}}

    await graph.ainvoke(
        {"transcript": "Client asks for an API." * 10, "estimation_id": "two-gates-test"},
        config,
    )
    first_gate = await graph.aget_state(config)
    assert first_gate.interrupts[0].value["gate"] == "structure_review"

    await graph.ainvoke(
        Command(
            resume={
                "approved": True,
                "modules": first_gate.values["structure"]["modules"],
            }
        ),
        config,
    )
    second_gate = await graph.aget_state(config)
    assert second_gate.interrupts[0].value["gate"] == "final_review"
    assert len(second_gate.values["task_hours"]) == 2
    assert second_gate.values["estimate"]["total_engineer_hours"] == 56

    await graph.ainvoke(
        Command(
            resume={
                "validated": True,
                "want_proposal": False,
                "estimate_overrides": {
                    "modules": [
                        {
                            "name": "API",
                            "tasks": [
                                {"name": "Authentication", "estimated_hours": 28},
                                {"name": "Orders", "estimated_hours": 32},
                            ],
                        }
                    ]
                },
            }
        ),
        config,
    )
    completed = await graph.aget_state(config)
    assert not completed.next
    assert completed.values["status"] == "validated"
    assert completed.values["estimate"]["total_engineer_hours"] == 60
