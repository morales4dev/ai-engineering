from pathlib import Path
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import MemorySaver

from generation.graph.build import build_graph
from generation.graph.checkpointer import saver_conninfo
from generation.graph.nodes import (
    ClassifiedComponent,
    ComponentClassification,
    RequirementsExtraction,
)

SAMPLE_TRANSCRIPT = (
    Path(__file__).resolve().parents[1]
    / "exercises"
    / "session-13"
    / "sample_transcript_complex.txt"
)


def test_postgres_checkpointer_uses_existing_database_url():
    assert (
        saver_conninfo("postgresql+psycopg://user:pass@localhost/db")
        == "postgresql://user:pass@localhost/db"
    )


class FakeWrapper:
    def complete_structured(self, *, response_model, **_kwargs):
        if response_model is RequirementsExtraction:
            return RequirementsExtraction(
                requirements=[
                    "Build a logistics order management API.",
                    "Integrate SAP billing and customer data.",
                ]
            ), {}
        if response_model is ComponentClassification:
            return ComponentClassification(
                components=[
                    ClassifiedComponent(name="Order Management API", category="backend"),
                    ClassifiedComponent(name="SAP Integration", category="integration"),
                ]
            ), {}
        raise AssertionError(f"Unexpected structured response model: {response_model}")


@pytest.fixture
def configured_graph(monkeypatch):
    from generation.graph import nodes

    monkeypatch.setattr("dependencies.get_llm_wrapper", lambda: FakeWrapper())
    monkeypatch.setattr(
        nodes,
        "get_settings",
        lambda: SimpleNamespace(
            REFORMULATION_MODEL="test-model",
            GENERATION_MAX_TOKENS=4000,
            RETRIEVAL_TOP_K=5,
            RETRIEVAL_DISTANCE_THRESHOLD=0.6,
        ),
    )
    searches = []

    async def retrieve(args, *, top_k, distance_threshold):
        searches.append(args.query)
        amount = 100 if "Order" in args.query else 80
        return [
            {
                "budget_id": f"budget-{len(searches)}",
                "estimated_hours": amount,
                "distance": 0.2,
            }
        ]

    monkeypatch.setattr(nodes, "real_retrieval", retrieve)
    graph = build_graph(checkpointer=MemorySaver())
    return graph, searches


@pytest.mark.asyncio
async def test_graph_runs_all_five_nodes_sequentially_on_complex_sample(configured_graph):
    graph, searches = configured_graph
    result = await graph.ainvoke(
        {
            "transcript": SAMPLE_TRANSCRIPT.read_text(encoding="utf-8"),
            "estimation_id": "sample-complex-test",
            "budget_matches": [],
            "errors": [],
            "trace": [],
        },
        {"configurable": {"thread_id": "sample-complex-test"}},
    )

    assert [step["node"] for step in result["trace"]] == [
        "extract_requirements",
        "classify_components",
        "search_budgets",
        "generate_estimate",
        "validate_and_consolidate",
    ]
    assert len(searches) == 2
    assert result["status"] == "validated"
    assert result["estimate"]["total_hours"] == 207
    assert len(result["budget_matches"]) == 2
    assert result["errors"] == []


@pytest.mark.asyncio
async def test_graph_marks_estimates_without_historical_matches_for_review(
    configured_graph, monkeypatch
):
    from generation.graph import nodes

    async def no_matches(_args, *, top_k, distance_threshold):
        return []

    monkeypatch.setattr(nodes, "real_retrieval", no_matches)
    graph, _searches = configured_graph
    result = await graph.ainvoke(
        {
            "transcript": SAMPLE_TRANSCRIPT.read_text(encoding="utf-8"),
            "estimation_id": "unbudgeted-test",
            "budget_matches": [],
            "errors": [],
            "trace": [],
        },
        {"configurable": {"thread_id": "unbudgeted-test"}},
    )

    assert result["status"] == "needs_review"
    assert result["errors"]
