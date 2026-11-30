import httpx
from streamlit.testing.v1 import AppTest

from agent_ui import _profile_options


def test_default_profile_is_labeled_and_mapped():
    options, values = _profile_options([{"id": 3, "name": "Careful", "is_default": True}])
    assert options == ["Service defaults", "Careful (default)"]
    assert values[options[1]]["id"] == 3


def test_agent_console_sends_selected_profile_and_renders_trace(monkeypatch):
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        if url.endswith("/profiles"):
            return httpx.Response(
                200,
                request=httpx.Request(method, url),
                json=[
                    {
                        "id": 7,
                        "name": "Careful",
                        "persona": "Prefer conservative assumptions.",
                        "model": "gpt-5-mini",
                        "reasoning_effort": "low",
                        "max_iterations": 4,
                        "search_top_k": 8,
                        "search_distance_threshold": 0.3,
                        "is_default": True,
                    }
                ],
            )
        if url.endswith("/profiles/models"):
            return httpx.Response(
                200, request=httpx.Request(method, url), json={"available_models": ["gpt-5-mini"]}
            )
        if url.endswith("/from-transcript"):
            return httpx.Response(
                200,
                request=httpx.Request(method, url),
                json={
                    "status": "completed",
                    "steps": [
                        {
                            "reasoning": "Search for authentication examples.",
                            "tool": "search_budgets",
                            "arguments": {"query": "authentication"},
                            "observation": {"items": [{"estimated_hours": 20}]},
                        }
                    ],
                    "estimate": {
                        "components": [{"name": "Auth", "estimated_hours": 23}],
                        "total_hours": 23,
                        "explanation": "Historical comparison.",
                        "assumptions": [],
                        "confidence": "medium",
                    },
                },
            )
        raise AssertionError(f"Unexpected request: {method} {url}")

    monkeypatch.setattr("agent_ui.httpx.request", request)
    app = AppTest.from_string(
        "from agent_ui import render_agent_console\n"
        "render_agent_console('http://test/v1/estimate/agent', 'key')"
    ).run()
    app.text_area[0].set_value("x" * 100)
    app.button[0].click().run()

    assert not app.exception
    run_call = next(call for call in calls if call[1].endswith("/from-transcript"))
    assert run_call[2]["json"] == {
        "transcript": "x" * 100,
        "persona": "Prefer conservative assumptions.",
        "model": "gpt-5-mini",
        "reasoning_effort": "low",
        "max_iterations": 4,
        "search_top_k": 8,
        "search_distance_threshold": 0.3,
    }
    assert any("23 hours" in item.value for item in app.metric)
    assert any("Search for authentication examples." in item.value for item in app.caption)
