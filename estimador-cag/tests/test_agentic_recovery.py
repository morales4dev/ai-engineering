import json
from types import SimpleNamespace

import pytest

from generation.agentic.recovery import (
    RecoveryTask,
    run_task_hours_recovery_agent,
)
from generation.agentic.tools import SearchArgs


class FakeWrapper:
    def __init__(self, outputs):
        self.outputs = iter(outputs)
        self.calls = []

    def prepare_agent_input(self, system_prompt, user_message):
        return system_prompt, user_message

    def agent_response(self, **kwargs):
        self.calls.append(kwargs)
        return next(self.outputs)


def _response(index, calls=()):
    return SimpleNamespace(
        id=f"response-{index}",
        output=[
            {
                "type": "function_call",
                "name": name,
                "arguments": json.dumps(arguments),
                "call_id": f"call-{index}-{position}",
            }
            for position, (name, arguments) in enumerate(calls)
        ],
    )


@pytest.mark.asyncio
async def test_recovery_uses_observed_neighbors_and_requires_validation():
    neighbor = {
        "source_id": 11,
        "budget_id": "B-11",
        "estimated_hours": 40,
        "distance": 0.1,
    }
    wrapper = FakeWrapper([
        _response(1, [("search_budgets", {
            "module": "Checkout",
            "task": "Payment",
            "description": "Payment integration",
            "reason": "no standard match",
            "query": "payment integration",
            "filters": None,
        })]),
        _response(2, [("derive_task_hours", {
            "module": "Checkout",
            "task": "Payment",
            "description": "Payment integration",
            "reason": "no standard match",
            "neighbors": [neighbor],
        })]),
        _response(3, [("validate_estimate", {
            "components": [{
                "module": "Checkout",
                "task": "Payment",
                "estimated_hours": 40,
                "reference_amounts": [40],
            }],
            "total_hours": 40,
        })]),
        _response(4),
    ])
    searches = []

    async def retrieval(args: SearchArgs):
        searches.append(args.query)
        return [{
            "id": 11,
            "budget_id": "B-11",
            "estimated_hours": 40,
            "distance": 0.1,
            "content": "Payment processing",
        }]

    result = await run_task_hours_recovery_agent(
        [RecoveryTask(
            module="Checkout", task="Payment",
            description="Payment integration", reason="no standard match",
        )],
        wrapper=wrapper,
        model="gpt-5-mini",
        reasoning_effort="low",
        max_iterations=5,
        retrieval_backend=retrieval,
    )

    assert searches == ["payment integration"]
    assert result.validated is True
    assert result.derivations[("Checkout", "Payment")]["estimated_hours"] == 40
    assert [step.tool for step in result.steps] == [
        "search_budgets", "derive_task_hours", "validate_estimate",
    ]


@pytest.mark.asyncio
async def test_recovery_rejects_neighbors_not_returned_by_search():
    wrapper = FakeWrapper([
        _response(1, [("search_budgets", {
            "module": "Checkout", "task": "Payment",
            "description": None, "reason": "no match",
            "query": "payment", "filters": None,
        })]),
        _response(2, [("derive_task_hours", {
            "module": "Checkout", "task": "Payment",
            "description": None, "reason": "no match",
            "neighbors": [{
                "source_id": 999, "budget_id": "invented",
                "estimated_hours": 100, "distance": 0.1,
            }],
        })]),
        _response(3),
    ])

    async def retrieval(_args):
        return [{
            "id": 11, "budget_id": "B-11",
            "estimated_hours": 40, "distance": 0.1,
        }]

    result = await run_task_hours_recovery_agent(
        [RecoveryTask(module="Checkout", task="Payment", reason="no match")],
        wrapper=wrapper,
        model="gpt-5-mini",
        reasoning_effort="low",
        max_iterations=4,
        retrieval_backend=retrieval,
    )

    assert result.derivations == {}
    assert result.validated is False
    assert "Neighbors must match results" in result.steps[-1].observation["error"]
