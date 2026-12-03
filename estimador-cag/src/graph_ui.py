"""Streamlit console for running and inspecting the sequential LangGraph."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import httpx
import streamlit as st

_SAMPLE_PATH = (
    Path(__file__).resolve().parent.parent
    / "exercises"
    / "session-13"
    / "sample_transcript_complex.txt"
)


def _show_request_error(exc: httpx.HTTPStatusError) -> None:
    st.error(f"Service returned {exc.response.status_code}: {exc.response.text}")


def render_graph_console(endpoint: str, api_key: str | None) -> None:
    st.subheader("Sequential estimation graph")
    st.caption(
        "Run the five LangGraph stages in order. Each execution gets a unique estimation ID "
        "used as its Postgres checkpointer thread."
    )

    if "graph_transcript" not in st.session_state:
        st.session_state.graph_transcript = _SAMPLE_PATH.read_text(encoding="utf-8")
    if st.button("Reload complex sample transcript", key="graph_load_sample"):
        st.session_state.graph_transcript = _SAMPLE_PATH.read_text(encoding="utf-8")
        st.rerun()

    transcript = st.text_area(
        "Meeting transcript",
        key="graph_transcript",
        height=320,
        max_chars=50_000,
        help="Paste a transcript or load the complex Session 13 example.",
    )
    if st.button("Run estimation graph", type="primary", key="graph_run"):
        if len(transcript.strip()) < 100:
            st.error("The transcript must contain at least 100 characters.")
        else:
            try:
                response = httpx.post(
                    endpoint,
                    headers={"X-API-Key": api_key} if api_key else {},
                    json={
                        "transcript": transcript.strip(),
                        "estimation_id": str(uuid4()),
                    },
                    timeout=httpx.Timeout(600.0, connect=5.0),
                )
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                _show_request_error(exc)
            except httpx.HTTPError as exc:
                st.error(f"Could not run the estimation graph: {exc}")
            else:
                st.session_state.graph_result = response.json()

    result = st.session_state.get("graph_result")
    if not result:
        return

    st.divider()
    st.caption(f"Execution `{result['estimation_id']}`")
    if result.get("checkpoint_backend") == "memory":
        st.warning("Checkpoint is in memory; this run is not persisted to PostgreSQL.")
    elif result.get("checkpoint_backend") == "postgres":
        st.caption("Checkpoint persisted in PostgreSQL.")
    if result["status"] == "validated":
        st.success("Estimate validated.")
    else:
        st.warning("Estimate needs review.")

    estimate = result["estimate"]
    st.metric("Total effort", f"{estimate.get('total_hours', 0):,.1f} hours")
    st.subheader("Execution trace")
    for index, step in enumerate(result.get("trace") or [], start=1):
        st.markdown(f"**{index}. `{step['node']}`** — {step['summary']}")

    with st.expander("Requirements and classified components"):
        st.markdown("**Requirements**")
        st.write(result.get("requirements") or [])
        st.markdown("**Components**")
        st.json(result.get("components") or [])
    with st.expander("Historical budget matches"):
        st.json(result.get("budget_matches") or [])
    with st.expander("Structured estimate"):
        st.json(estimate)
    if result.get("errors"):
        st.warning("Validation issues")
        st.write(result["errors"])
