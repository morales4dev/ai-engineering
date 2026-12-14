"""Pin the failure-mode reproductions and their fixes."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from langgraph.errors import InvalidUpdateError

_FAILURE_DIR = Path(__file__).resolve().parents[1] / "exercises" / "session-14" / "failure_modes"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        f"session14_failure_{name}", _FAILURE_DIR / f"{name}.py"
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load Session 14 reproduction {name!r}.")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_router_ping_pong_hits_limit_without_legality_guard():
    module = _load("routing_no_converge")
    history = module.run_router(["requirements_extractor", "budget_searcher"], guard=False)
    assert history[-1]["source"] == "limit"
    assert [row["next_agent"] for row in history].count("requirements_extractor") > 1


def test_router_legality_guard_converges():
    module = _load("routing_no_converge")
    history = module.run_router(["requirements_extractor", "budget_searcher"], guard=True)
    dispatched = [row["next_agent"] for row in history if row["next_agent"] != "finish"]
    assert history[-1]["source"] != "limit"
    assert len(dispatched) == len(set(dispatched))


def test_parallel_writes_require_a_reducer():
    module = _load("state_clobber")
    with pytest.raises(InvalidUpdateError):
        module.build_clobber_graph(module.PlainState).invoke({"contributions": []})
    result = module.build_clobber_graph(module.AccumulatingState).invoke({"contributions": []})
    assert {row["agent"] for row in result["contributions"]} == {"a", "b"}


@pytest.mark.asyncio
async def test_resume_requires_the_original_thread_id():
    module = _load("interrupt_no_resume")
    graph = module.build_gate_graph()
    broken = await module.start_and_resume(
        graph, "est-1", start_thread="thread-A", resume_thread="thread-B"
    )
    assert broken["start_paused"] is True
    assert broken["start_done"] is False

    graph = module.build_gate_graph()
    fixed = await module.start_and_resume(
        graph,
        "est-1",
        start_thread="s14:est-1",
        resume_thread="s14:est-1",
        decision="approve",
    )
    assert fixed["start_paused"] is False
    assert fixed["start_done"] is True
    assert fixed["start_decision"] == "approve"
