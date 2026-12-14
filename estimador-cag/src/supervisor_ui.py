"""Streamlit client for starting and resuming Session 14 supervisor runs."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

import httpx
import streamlit as st

from service_auth import service_headers

_SAMPLE_PATH = (
    Path(__file__).resolve().parent.parent
    / "exercises"
    / "session-14"
    / "sample_transcript_edge_case.txt"
)


def _headers(api_key: str | None) -> dict[str, str]:
    return service_headers({"X-API-Key": api_key} if api_key else None)


def _show_request_error(exc: httpx.HTTPStatusError) -> None:
    st.error(f"Service returned {exc.response.status_code}: {exc.response.text}")


def _render_competition(result: dict, estimate: dict) -> None:
    estimate_range = estimate.get("range")
    if estimate_range:
        st.subheader("Competition range")
        st.metric(
            "Conservative ↔ aggressive",
            f"{estimate_range['low']}–{estimate_range['high']} engineer-days",
        )
        divergence = result.get("divergence") or {}
        if divergence:
            st.caption(
                f"Estimator spread: {divergence.get('spread', 0)} days "
                f"({divergence.get('level', 'unknown')} divergence)."
            )
        for heading, key in (
            ("Driving assumptions", "driving_assumptions"),
            ("Open questions", "open_questions"),
        ):
            items = estimate.get(key) or []
            if items:
                st.markdown(f"**{heading}**")
                for item in items:
                    st.write(f"- {item}")

    proposals = result.get("proposals") or []
    if proposals:
        with st.expander("Competing proposals", expanded=True):
            for proposal in proposals:
                st.markdown(
                    f"**{proposal.get('stance', 'estimator').title()}:** "
                    f"{proposal.get('total_engineer_days')} engineer-days"
                )
                if proposal.get("assumptions"):
                    st.write("Assumptions:", proposal["assumptions"])
                if proposal.get("risks"):
                    st.write("Risks:", proposal["risks"])
                if proposal.get("reasoning"):
                    st.caption(proposal["reasoning"])


def _render_agent_contributions(rows: list[dict]) -> None:
    for row in rows:
        outcome = row.get("outcome")
        label = {
            "denied": "DENIED",
            "deferred": "DEFERRED",
            "error": "ERROR",
        }.get(outcome, outcome or "recorded")
        irreversible = " · IRREVERSIBLE" if row.get("tool") == "save_estimate" else ""
        st.write(
            f"{row.get('agent', 'agent')} · {row.get('action', 'action')} "
            f"· {label}{irreversible} · {row.get('summary', '')}"
        )
    with st.expander("Raw action audit"):
        st.json(rows)


def _resume(
    endpoint: str,
    api_key: str | None,
    result: dict,
    decision: str,
    *,
    overrides: dict | None = None,
    note: str | None = None,
) -> None:
    payload: dict[str, object] = {"decision": decision}
    if overrides is not None:
        payload["estimate_overrides"] = overrides
    if note:
        payload["note"] = note
    try:
        response = httpx.post(
            f"{endpoint.rstrip('/')}/{quote(result['estimation_id'], safe='')}/resume",
            headers=_headers(api_key),
            json=payload,
            timeout=httpx.Timeout(600.0, connect=5.0),
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        _show_request_error(exc)
    except httpx.HTTPError as exc:
        st.error(f"Could not resume the supervisor run: {exc}")
    else:
        st.session_state.supervisor_result = response.json()
        st.rerun()


def render_supervisor_console(endpoint: str, api_key: str | None) -> None:
    st.subheader("Supervisor multi-agent estimation")
    st.caption(
        "The supervisor routes specialist agents. Runs that need review remain paused in "
        "the configured checkpointer until a human approves, adjusts, or rejects them."
    )

    if "supervisor_transcript" not in st.session_state:
        st.session_state.supervisor_transcript = _SAMPLE_PATH.read_text(encoding="utf-8")
    if st.button("Reload edge-case sample", key="supervisor_load_sample"):
        st.session_state.supervisor_transcript = _SAMPLE_PATH.read_text(encoding="utf-8")
        st.rerun()

    transcript = st.text_area(
        "Meeting transcript",
        key="supervisor_transcript",
        height=320,
        max_chars=50_000,
    )
    if st.button("Run supervisor estimation", type="primary", key="supervisor_run"):
        if len(transcript.strip()) < 100:
            st.error("The transcript must contain at least 100 characters.")
        else:
            try:
                response = httpx.post(
                    endpoint,
                    headers=_headers(api_key),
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
                st.error(f"Could not run the supervisor graph: {exc}")
            else:
                st.session_state.supervisor_result = response.json()

    with st.expander("Recover a run by estimation ID"):
        estimation_id = st.text_input("Estimation ID", key="supervisor_recover_id")
        if st.button("Load run state", key="supervisor_load_state"):
            if not estimation_id.strip():
                st.error("Enter an estimation ID.")
            else:
                try:
                    response = httpx.get(
                        f"{endpoint.rstrip('/')}/{quote(estimation_id.strip(), safe='')}/state",
                        headers=_headers(api_key),
                        timeout=httpx.Timeout(30.0, connect=5.0),
                    )
                    response.raise_for_status()
                except httpx.HTTPStatusError as exc:
                    _show_request_error(exc)
                except httpx.HTTPError as exc:
                    st.error(f"Could not load the supervisor state: {exc}")
                else:
                    st.session_state.supervisor_result = response.json()

    result = st.session_state.get("supervisor_result")
    if not result:
        return

    st.divider()
    st.caption(f"Execution `{result['estimation_id']}`")
    if result.get("checkpoint_backend") == "memory":
        st.warning("Checkpoint is in memory; this paused run will not survive a service restart.")
    elif result.get("checkpoint_backend") == "postgres":
        st.caption("Checkpoint persisted in PostgreSQL.")
    status = result.get("status")
    if status == "awaiting_human_review":
        st.warning("Human review is required before this estimate can finish.")
        pending = result.get("pending_review") or {}
        st.write(pending.get("reasons") or [])
        st.metric("Deterministic confidence", f"{(pending.get('confidence') or 0):.2f}")
        st.json(pending.get("estimate") or result.get("estimate") or {})

        note = st.text_input("Reviewer note", key="supervisor_review_note")
        approve_col, reject_col = st.columns(2)
        if approve_col.button("Approve", key="supervisor_approve"):
            _resume(endpoint, api_key, result, "approve", note=note)
        if reject_col.button("Reject", key="supervisor_reject"):
            _resume(endpoint, api_key, result, "reject", note=note)
        overrides_text = st.text_area(
            "Estimate overrides (JSON)",
            value="{}",
            key="supervisor_overrides",
            help="Provide a partial estimate object, for example updated components.",
        )
        if st.button("Adjust and resume", key="supervisor_adjust"):
            try:
                overrides = json.loads(overrides_text)
                if not isinstance(overrides, dict):
                    raise TypeError("Estimate overrides must be a JSON object.")
            except (json.JSONDecodeError, TypeError) as exc:
                st.error(f"Invalid estimate overrides: {exc}")
            else:
                _resume(endpoint, api_key, result, "adjust", overrides=overrides, note=note)
    elif status == "validated":
        st.success("Estimate validated.")
    elif status == "rejected":
        st.error("Estimate rejected by the reviewer.")
    else:
        st.warning(f"Estimate status: {status}")

    estimate = result.get("estimate") or {}
    if estimate:
        total_days = estimate.get("total_engineer_days")
        if total_days is not None:
            st.metric("Total effort", f"{total_days:,.0f} engineer-days")
        total_hours = estimate.get("total_engineer_hours", estimate.get("total_hours"))
        if total_hours is not None:
            st.caption(f"Equivalent total: {total_hours:,.1f} engineer-hours (8 h/day).")
        st.json(estimate)
        _render_competition(result, estimate)

    saved = result.get("saved")
    if saved:
        if saved.get("ok"):
            st.info(
                "The approved save action completed in the in-memory demo sink; "
                "this is not durable database persistence."
            )
        else:
            st.warning(
                f"Save action {saved.get('error', 'not completed')}: {saved.get('summary', '')}"
            )

    st.subheader("Supervisor routing")
    for row in result.get("routing_history") or []:
        st.markdown(
            f"**{row.get('step', 0) + 1}. `{row.get('next_agent')}`** "
            f"[{row.get('source')}] — {row.get('reason')}"
        )
    with st.expander("Agent contributions"):
        _render_agent_contributions(result.get("agent_contributions") or [])
