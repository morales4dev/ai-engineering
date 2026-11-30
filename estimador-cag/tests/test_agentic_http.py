"""HTTP contracts for the Session 12 agent console."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

import routers.agentic as agentic_router
from generation.agentic.agent import AgentResult, AgentStep
from generation.agentic.tools import SearchArgs
from main import app
from routers import security
from schemas.agent_profiles import AgentProfile
from services import agent_profiles


@pytest.fixture
def client(monkeypatch):
    settings = type(
        "Settings",
        (),
        {
            "OPENAI_API_KEY": "openai-key",
            "GENERATION_MODEL": "gpt-5",
            "GENERATION_REASONING_EFFORT": "medium",
            "RETRIEVAL_API_KEY": "retrieval",
            "ESTIMATE_API_KEY": "estimate",
        },
    )()
    monkeypatch.setattr(security, "get_settings", lambda: settings)
    monkeypatch.setattr(agentic_router, "get_settings", lambda: settings)
    return TestClient(app), settings


def test_profiles_are_key_protected_and_validate_avatar(client, monkeypatch):
    http, _ = client
    saved = []

    def create(payload):
        body = payload.model_dump()
        profile = AgentProfile(
            id=1, **body, created_at=datetime.now(UTC), updated_at=datetime.now(UTC)
        )
        saved.append(profile)
        return profile

    def update(profile_id, payload):
        if not saved or profile_id != saved[0].id:
            raise agent_profiles.AgentProfileNotFound(profile_id)
        updated = saved[0].model_copy(update=payload.model_dump())
        saved[0] = updated
        return updated

    def delete(profile_id):
        if not saved or profile_id != saved[0].id:
            raise agent_profiles.AgentProfileNotFound(profile_id)
        saved.clear()

    monkeypatch.setattr(agent_profiles, "create_profile", create)
    monkeypatch.setattr(agent_profiles, "list_profiles", lambda: saved)
    monkeypatch.setattr(agent_profiles, "update_profile", update)
    monkeypatch.setattr(agent_profiles, "delete_profile", delete)
    payload = {"name": "Careful", "persona": "Prefer conservative assumptions."}
    assert http.post("/v1/estimate/agent/profiles", json=payload).status_code == 401
    response = http.post(
        "/v1/estimate/agent/profiles",
        json=payload,
        headers={"X-API-Key": "estimate"},
    )
    assert response.status_code == 201
    assert response.json()["name"] == "Careful"
    assert (
        http.get("/v1/estimate/agent/profiles", headers={"X-API-Key": "estimate"}).json()[0]["name"]
        == "Careful"
    )
    updated = http.put(
        "/v1/estimate/agent/profiles/1",
        json={**payload, "name": "Very Careful"},
        headers={"X-API-Key": "estimate"},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Very Careful"
    deleted = http.delete("/v1/estimate/agent/profiles/1", headers={"X-API-Key": "estimate"})
    assert deleted.status_code == 204
    assert http.get("/v1/estimate/agent/profiles", headers={"X-API-Key": "estimate"}).json() == []
    assert (
        http.post(
            "/v1/estimate/agent/profiles",
            json={
                **payload,
                "avatar_base64": "not-base64!",
                "avatar_content_type": "image/png",
            },
            headers={"X-API-Key": "estimate"},
        ).status_code
        == 422
    )
    assert (
        http.post(
            "/v1/estimate/agent/profiles",
            json={
                **payload,
                "avatar_base64": "bm90IGFuIGltYWdl",
                "avatar_content_type": "image/png",
            },
            headers={"X-API-Key": "estimate"},
        ).status_code
        == 422
    )


def test_agent_run_applies_profile_and_search_overrides(client, monkeypatch):
    http, _ = client
    observed = {}

    async def retrieval(args, *, top_k=None, distance_threshold=None):
        observed["search"] = (args.query, top_k, distance_threshold)
        return [{"estimated_hours": 20}]

    async def fake_run_agent(transcript, **kwargs):
        observed["transcript"] = transcript
        observed["model"] = kwargs["model"]
        observed["effort"] = kwargs["reasoning_effort"]
        observed["iterations"] = kwargs["max_iterations"]
        observed["persona"] = kwargs["persona"]
        observed["retrieval_result"] = await kwargs["retrieval_backend"](
            SearchArgs(query="authentication")
        )
        return AgentResult(
            status="completed",
            steps=[AgentStep("searched", "search_budgets", {}, {"items": []})],
            estimate={
                "components": [{"name": "Auth", "estimated_hours": 23}],
                "total_hours": 23,
                "validation": {"ok": True},
                "explanation": "Based on historical data.",
                "assumptions": [],
                "confidence": "medium",
            },
        )

    monkeypatch.setattr(agentic_router, "real_retrieval", retrieval)
    monkeypatch.setattr(agentic_router, "get_llm_wrapper", lambda: object())
    monkeypatch.setattr(agentic_router, "run_agent", fake_run_agent)
    response = http.post(
        "/v1/estimate/agent/from-transcript",
        headers={"X-API-Key": "estimate"},
        json={
            "transcript": "x" * 100,
            "model": "gpt-5-mini",
            "reasoning_effort": "low",
            "max_iterations": 4,
            "search_top_k": 8,
            "search_distance_threshold": 0.3,
            "persona": "Be conservative.",
        },
    )
    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert response.json()["steps"][0]["tool"] == "search_budgets"
    assert observed == {
        "transcript": "x" * 100,
        "model": "gpt-5-mini",
        "effort": "low",
        "iterations": 4,
        "persona": "Be conservative.",
        "search": ("authentication", 8, 0.3),
        "retrieval_result": [{"estimated_hours": 20}],
    }


def test_agent_rejects_non_openai_models(client):
    http, _ = client
    response = http.post(
        "/v1/estimate/agent/from-transcript",
        headers={"X-API-Key": "estimate"},
        json={"transcript": "x" * 100, "model": "claude-sonnet-4-5"},
    )
    assert response.status_code == 422
    response = http.post(
        "/v1/estimate/agent/from-transcript",
        headers={"X-API-Key": "estimate"},
        json={"transcript": "x" * 100, "model": "gpt-4o"},
    )
    assert response.status_code == 422
