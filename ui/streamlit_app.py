"""Streamlit chat UI for the Multi-Agent RAG Technical Assistant."""

from __future__ import annotations

import os
import uuid
from typing import Any

import httpx
import streamlit as st

API_URL = os.getenv("API_URL", "http://localhost:8000").rstrip("/")

st.set_page_config(
    page_title="Tech Assistant — Java · Docker · Databases",
    page_icon="🤖",
    layout="wide",
)

if "session_id" not in st.session_state:
    st.session_state.session_id = f"ui-{uuid.uuid4().hex[:10]}"
if "messages" not in st.session_state:
    st.session_state.messages = []
if "pending_prompt" not in st.session_state:
    st.session_state.pending_prompt = None


def check_readiness() -> dict[str, Any] | None:
    try:
        r = httpx.get(f"{API_URL}/ready", timeout=3.0)
        return r.json() if r.status_code == 200 else None
    except Exception:
        return None


def send_message(prompt: str) -> dict[str, Any]:
    r = httpx.post(
        f"{API_URL}/v1/chat",
        json={"message": prompt, "session_id": st.session_state.session_id},
        timeout=125.0,
    )
    r.raise_for_status()
    return r.json()


def reset_session() -> None:
    import contextlib

    with contextlib.suppress(Exception):
        httpx.delete(f"{API_URL}/v1/sessions/{st.session_state.session_id}", timeout=5.0)
    st.session_state.session_id = f"ui-{uuid.uuid4().hex[:10]}"
    st.session_state.messages = []


# --- Sidebar ---------------------------------------------------------------
with st.sidebar:
    st.title("Multi-Agent RAG")
    st.caption("Java · Docker · Databases")

    ready = check_readiness()
    if ready and ready.get("status") == "ok":
        cols = ready.get("details", {}).get("collections", [])
        st.success(f"API ready ({len(cols)} Qdrant collections)")
    elif ready:
        missing = ready.get("details", {}).get("missing", [])
        st.warning(f"API degraded — missing collections: {', '.join(missing)}")
    else:
        st.error(f"Cannot reach API at {API_URL}")

    st.text_input("Session ID", value=st.session_state.session_id, disabled=True)
    if st.button("New conversation", use_container_width=True):
        reset_session()
        st.rerun()

    st.divider()
    st.subheader("Try an example")
    examples = [
        "How do virtual threads work in Java 21?",
        "My Docker container exits with code 137—why?",
        "Explain PostgreSQL default isolation vs MySQL InnoDB.",
        "How do I Dockerize a Java Spring Boot app with PostgreSQL?",
        "It is slow, how do I fix it?",
    ]
    for ex in examples:
        if st.button(ex, use_container_width=True):
            st.session_state.pending_prompt = ex
            st.rerun()

# --- Main chat area --------------------------------------------------------
st.header("Technical Assistant")

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        meta = msg.get("meta")
        if meta:
            agents = ", ".join(meta.get("agents") or []) or "manager"
            usage = meta.get("usage") or {}
            st.caption(
                f"Action: `{meta.get('action')}` · Agents: `{agents}` · "
                f"Latency: `{meta.get('latency_ms', 0)} ms` · "
                f"Tokens: `{usage.get('total_tokens', 0)}` "
                f"(${usage.get('cost_usd', 0.0):.5f}) · "
                f"Trace: `{meta.get('trace_id', '')[:12]}…`"
            )
            for warn in meta.get("warnings") or []:
                st.warning(warn)
            citations = meta.get("citations") or []
            if citations:
                with st.expander(f"Sources & Citations ({len(citations)})"):
                    for c in citations:
                        section = f" — {c['section']}" if c.get("section") else ""
                        title = c.get("title") or c.get("source")
                        st.markdown(
                            f"**[{c['id']}] {title}{section}** "
                            f"(`{c['source']}`, score `{c.get('score', 0):.2f}`)"
                        )
                        if c.get("snippet"):
                            st.caption(c["snippet"])

prompt = st.chat_input("Ask about Java, Docker, or databases...")
if st.session_state.pending_prompt:
    prompt = st.session_state.pending_prompt
    st.session_state.pending_prompt = None

if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"), st.spinner("Thinking..."):
        try:
            data = send_message(prompt)
            answer = data.get("answer", "")
            st.markdown(answer)
            st.session_state.messages.append(
                {"role": "assistant", "content": answer, "meta": data}
            )
            st.rerun()
        except httpx.HTTPStatusError as exc:
            st.error(f"API error ({exc.response.status_code}): {exc.response.text}")
        except Exception as exc:
            st.error(f"Request failed: {exc}")
