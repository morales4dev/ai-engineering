import httpx
from streamlit.testing.v1 import AppTest


def test_supervisor_ui_starts_and_resumes_a_paused_run(monkeypatch):
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        if url.endswith("/resume"):
            return httpx.Response(
                200,
                request=httpx.Request("POST", url),
                json={
                    "estimation_id": "estimate-123",
                    "state": "completed",
                    "status": "validated",
                    "estimate": {
                        "total_hours": 120,
                        "total_engineer_hours": 120,
                        "total_engineer_days": 15,
                    },
                    "routing_history": [],
                    "agent_contributions": [],
                },
            )
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "estimation_id": "estimate-123",
                "state": "paused",
                "status": "awaiting_human_review",
                "pending_review": {
                    "reasons": ["Low confidence."],
                    "confidence": 0.3,
                    "estimate": {
                        "total_hours": 120,
                        "total_engineer_hours": 120,
                        "total_engineer_days": 15,
                    },
                },
                "estimate": {
                    "total_hours": 120,
                    "total_engineer_hours": 120,
                    "total_engineer_days": 15,
                },
                "routing_history": [],
                "agent_contributions": [],
            },
        )

    monkeypatch.setattr("supervisor_ui.httpx.post", post)
    app = AppTest.from_string(
        "from supervisor_ui import render_supervisor_console\n"
        "render_supervisor_console('http://test/v1/estimate/supervisor', 'test-key')"
    ).run()
    run_button = next(button for button in app.button if button.key == "supervisor_run")
    run_button.click().run()

    assert not app.exception
    assert calls[0][0] == "http://test/v1/estimate/supervisor"
    assert calls[0][1]["headers"] == {"X-API-Key": "test-key"}
    assert any("human review" in item.value.lower() for item in app.warning)

    approve_button = next(button for button in app.button if button.key == "supervisor_approve")
    approve_button.click().run()

    assert not app.exception
    assert calls[1][0].endswith("/estimate-123/resume")
    assert calls[1][1]["json"]["decision"] == "approve"
    assert any("Estimate validated." == item.value for item in app.success)
    assert any("15 engineer-days" in item.value for item in app.metric)
