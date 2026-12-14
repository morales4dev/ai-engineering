"""Streamlit client for Session 12 agent profiles and estimates."""

from __future__ import annotations

import base64

import httpx
import streamlit as st

from service_auth import service_headers


def _request(method: str, url: str, api_key: str, **kwargs):
    try:
        response = httpx.request(
            method,
            url,
            headers=service_headers({"X-API-Key": api_key}),
            timeout=httpx.Timeout(600, connect=10),
            **kwargs,
        )
        response.raise_for_status()
        return response.json() if response.content else {}
    except httpx.HTTPStatusError as exc:
        st.error(f"Service returned {exc.response.status_code}: {exc.response.text}")
    except (httpx.HTTPError, ValueError) as exc:
        st.error(f"Could not use the agent service: {exc}")
    return None


def _load_profiles(endpoint: str, api_key: str) -> list[dict] | None:
    result = _request("GET", f"{endpoint}/profiles", api_key)
    if result is None:
        return None
    if not isinstance(result, list):
        st.error("The agent service returned an unexpected profile list.")
        return None
    return result


def _profile_options(profiles: list[dict]) -> tuple[list[str], dict[str, dict | None]]:
    options = ["Service defaults"]
    values: dict[str, dict | None] = {options[0]: None}
    for profile in profiles:
        label = profile["name"] + (" (default)" if profile["is_default"] else "")
        options.append(label)
        values[label] = profile
    return options, values


def _render_run(endpoint: str, api_key: str, profiles: list[dict]) -> None:
    st.caption(
        "Run the Session 12 tool loop over a transcript. Profiles control the model, "
        "reasoning effort, search limits and agent persona."
    )
    options, profile_by_label = _profile_options(profiles)
    default_profile = next((p for p in profiles if p["is_default"]), None)
    default_label = next(
        (
            label
            for label, profile in profile_by_label.items()
            if profile and default_profile and profile["id"] == default_profile["id"]
        ),
        options[0],
    )
    selected_label = st.selectbox(
        "Agent profile",
        options,
        index=options.index(default_label),
        key="agent_run_profile",
    )
    profile = profile_by_label[selected_label]
    if profile and profile.get("avatar_base64"):
        st.image(
            base64.b64decode(profile["avatar_base64"]),
            caption=profile["name"],
            width=88,
        )
    elif profile:
        st.caption(f"Selected profile: {profile['name']}")

    with st.form("agent_run_form"):
        transcript = st.text_area("Transcript", height=200)
        uploaded = st.file_uploader("Or upload a UTF-8 transcript", type=["txt"])
        submitted = st.form_submit_button("Run agent estimate", type="primary")
    if submitted:
        st.session_state.pop("agent_run_result", None)
        try:
            text = uploaded.getvalue().decode("utf-8").strip() if uploaded else transcript.strip()
        except UnicodeDecodeError:
            st.error("The transcript file must be UTF-8 encoded.")
            return
        if not 100 <= len(text) <= 50_000:
            st.error("The transcript must contain between 100 and 50,000 characters.")
            return
        payload = {"transcript": text}
        if profile:
            payload.update(
                {
                    key: profile[key]
                    for key in (
                        "persona",
                        "model",
                        "reasoning_effort",
                        "max_iterations",
                        "search_top_k",
                        "search_distance_threshold",
                    )
                    if profile.get(key) is not None
                }
            )
        with st.spinner("Running the agent and searching historical budgets..."):
            result = _request("POST", f"{endpoint}/from-transcript", api_key, json=payload)
        if result is not None:
            st.session_state["agent_run_result"] = result

    result = st.session_state.get("agent_run_result")
    if not result:
        return
    st.markdown("#### Result")
    st.write(f"Status: **{result['status']}**")
    if result.get("error"):
        st.error(result["error"])
    estimate = result.get("estimate")
    if estimate:
        st.metric("Total estimate", f"{estimate['total_hours']} hours")
        st.write(f"Confidence: {estimate['confidence']}")
        st.write(estimate["explanation"])
        if estimate.get("assumptions"):
            st.write("Assumptions:", estimate["assumptions"])
        for component in estimate.get("components", []):
            st.write(
                f"{component['name']}: {component['estimated_hours']} hours"
                + (" (unbudgeted)" if component.get("unbudgeted") else "")
            )
    with st.expander(f"Agent trace · {len(result.get('steps') or [])} steps", expanded=True):
        if not result.get("steps"):
            st.caption("No tool steps were recorded.")
        for index, step in enumerate(result.get("steps") or [], 1):
            st.markdown(f"**STEP {index} · {step['tool']}**")
            st.caption(step.get("reasoning") or "(no reasoning summary emitted)")
            st.code(step.get("arguments"), language="json")
            st.write("Observation:", step.get("observation"))


def _render_profiles(endpoint: str, api_key: str, profiles: list[dict]) -> None:
    st.caption("Create reusable agent settings, including a persona and optional avatar.")
    labels = ["Create a profile"] + [p["name"] for p in profiles]
    profile_by_name = {p["name"]: p for p in profiles}
    selected = st.selectbox("Profile to edit", labels, key="agent_edit_profile")
    editing = profile_by_name.get(selected)

    models_result = _request("GET", f"{endpoint}/profiles/models", api_key)
    models = models_result.get("available_models", []) if isinstance(models_result, dict) else []
    current_model = editing.get("model") if editing else None
    model_options = ["Use service default"] + models
    if current_model and current_model not in model_options:
        model_options.append(current_model)

    form_key = f"agent_profile_form_{editing['id'] if editing else 'new'}"
    with st.form(form_key):
        name = st.text_input("Name", value=editing.get("name", "") if editing else "")
        persona = st.text_area(
            "Persona / additional instructions",
            value=editing.get("persona", "") if editing else "",
            max_chars=2000,
            help="Added to the agent system prompt; evidence and validation rules remain in force.",
        )
        model_label = st.selectbox(
            "Model",
            model_options,
            index=model_options.index(current_model) if current_model in model_options else 0,
        )
        efforts = ["Use service default", "minimal", "low", "medium", "high"]
        effort_value = editing.get("reasoning_effort") if editing else None
        effort = st.selectbox(
            "Reasoning effort",
            efforts,
            index=efforts.index(effort_value) if effort_value in efforts else 0,
        )
        max_iterations = st.number_input(
            "Maximum iterations",
            min_value=1,
            max_value=20,
            value=editing.get("max_iterations") or 10 if editing else 10,
        )
        search_top_k = st.number_input(
            "Neighbors per search",
            min_value=1,
            max_value=30,
            value=editing.get("search_top_k") or 5 if editing else 5,
        )
        distance_threshold = st.number_input(
            "Maximum cosine distance",
            min_value=0.0,
            max_value=2.0,
            step=0.05,
            value=editing.get("search_distance_threshold") or 0.6 if editing else 0.6,
        )
        existing_avatar = editing.get("avatar_base64") if editing else None
        existing_avatar_type = editing.get("avatar_content_type") if editing else None
        if existing_avatar:
            st.image(base64.b64decode(existing_avatar), width=72, caption="Current avatar")
        avatar = st.file_uploader(
            "Avatar (PNG, JPEG, GIF or WEBP; max 512 KiB)",
            type=["png", "jpg", "jpeg", "gif", "webp"],
        )
        make_default = st.checkbox(
            "Default profile",
            value=bool(editing and editing.get("is_default")),
        )
        saved = st.form_submit_button("Save profile", type="primary")

    if saved:
        avatar_data = existing_avatar
        avatar_type = existing_avatar_type
        if avatar:
            raw = avatar.getvalue()
            if len(raw) > 512 * 1024:
                st.error("Avatar must be no larger than 512 KiB.")
                return
            avatar_data = base64.b64encode(raw).decode("ascii")
            avatar_type = avatar.type
        payload = {
            "name": name,
            "persona": persona,
            "model": model_label if model_label != "Use service default" else None,
            "reasoning_effort": effort if effort != "Use service default" else None,
            "max_iterations": int(max_iterations),
            "search_top_k": int(search_top_k),
            "search_distance_threshold": float(distance_threshold),
            "is_default": make_default,
            "avatar_base64": avatar_data,
            "avatar_content_type": avatar_type,
        }
        method = "PUT" if editing else "POST"
        url = f"{endpoint}/profiles/{editing['id']}" if editing else f"{endpoint}/profiles"
        if _request(method, url, api_key, json=payload) is not None:
            st.success("Profile saved.")
            st.rerun()

    if (
        editing
        and st.button("Delete profile", type="secondary")
        and _request("DELETE", f"{endpoint}/profiles/{editing['id']}", api_key) is not None
    ):
        st.success("Profile deleted.")
        st.rerun()


def render_agent_console(endpoint: str, api_key: str | None) -> None:
    st.subheader("Agent console")
    if not api_key:
        st.error("Configure ESTIMATE_API_KEY to use the agent console.")
        return
    profiles = _load_profiles(endpoint, api_key)
    if profiles is None:
        return
    run_tab, profiles_tab = st.tabs(["Run agent", "Profiles"])
    with run_tab:
        _render_run(endpoint, api_key, profiles)
    with profiles_tab:
        _render_profiles(endpoint, api_key, profiles)
