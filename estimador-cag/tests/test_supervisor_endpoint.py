from types import SimpleNamespace

from fastapi.testclient import TestClient
from langgraph.types import Command

from main import app
from routers import security


class FakeSnapshot:
    def __init__(self, *, paused: bool):
        self.values = {
            "estimate": {"total_hours": 120},
            "confidence": 0.3,
            "requirements": ["Build an API."],
            "components": [{"name": "API", "category": "backend"}],
            "budget_matches": [],
            "validation": {"ok": False, "issues": ["No historical reference."]},
            "routing_history": [],
            "agent_contributions": [],
            "proposals": [
                {"stance": "conservative", "total_engineer_days": 20},
                {"stance": "aggressive", "total_engineer_days": 10},
            ],
            "divergence": {"spread": 10, "ratio": 0.5, "level": "high"},
            "synthesis": {"open_questions": ["Which systems need integration?"]},
            "saved": {"ok": True, "storage": "in_memory_demo"},
            "status": "needs_review",
        }
        self.next = ("human_review_gate",) if paused else ()
        self.interrupts = (
            (
                SimpleNamespace(
                    value={
                        "gate": "human_review",
                        "reasons": ["Low confidence."],
                        "confidence": 0.3,
                        "threshold": 0.6,
                        "estimate": self.values["estimate"],
                        "validation": self.values["validation"],
                    }
                ),
            )
            if paused
            else ()
        )
        self.created_at = "checkpoint"


class FakeGraph:
    def __init__(self):
        self.snapshot = FakeSnapshot(paused=True)
        self.calls = []

    async def ainvoke(self, input_value, config):
        self.calls.append((input_value, config))
        if isinstance(input_value, Command):
            self.snapshot = FakeSnapshot(paused=False)

    async def aget_state(self, config):
        self.calls.append(("get_state", config))
        return self.snapshot


def test_supervisor_start_resume_and_state_endpoints(monkeypatch):
    monkeypatch.setattr(
        security, "get_settings", lambda: SimpleNamespace(ESTIMATE_API_KEY="test-key")
    )
    graph = FakeGraph()
    monkeypatch.setattr(app.state, "supervisor_graph", graph, raising=False)
    client = TestClient(app)
    headers = {"X-API-Key": "test-key"}
    body = {"transcript": "x" * 100, "estimation_id": "estimate-123"}

    assert client.post("/v1/estimate/supervisor", json=body).status_code == 401
    started = client.post("/v1/estimate/supervisor", json=body, headers=headers)
    assert started.status_code == 200
    assert started.json()["status"] == "awaiting_human_review"
    assert started.json()["pending_review"]["reasons"] == ["Low confidence."]
    assert len(started.json()["proposals"]) == 2
    assert started.json()["divergence"]["level"] == "high"
    assert started.json()["synthesis"]["open_questions"]
    assert started.json()["saved"]["storage"] == "in_memory_demo"
    assert graph.calls[0][1] == {"configurable": {"thread_id": "s14:estimate-123"}}

    resumed = client.post(
        "/v1/estimate/supervisor/estimate-123/resume",
        json={"decision": "approve", "note": "Reviewed."},
        headers=headers,
    )
    assert resumed.status_code == 200
    assert resumed.json()["state"] == "completed"
    assert resumed.json()["status"] == "needs_review"
    assert isinstance(graph.calls[-2][0], Command)

    loaded = client.get("/v1/estimate/supervisor/estimate-123/state", headers=headers)
    assert loaded.status_code == 200
    assert loaded.json()["status"] == "needs_review"
