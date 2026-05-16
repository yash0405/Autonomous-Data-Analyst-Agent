"""
Streamlit chat UI for the Autonomous Data Analyst Agent.

Run:
    streamlit run app.py
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from agent import DataAnalystAgent

load_dotenv()

st.set_page_config(
    page_title="ADA — Autonomous Data Analyst",
    page_icon="📊",
    layout="wide",
)

# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

with st.sidebar:
    st.title("📊 ADA")
    st.caption("Autonomous Data Analyst Agent")
    st.markdown("---")
    st.markdown("**Stack**")
    st.code("Postgres 16  •  LangGraph\nOpenAI / Anthropic  •  Streamlit", language="text")
    st.markdown("**Architecture**")
    st.markdown(
        "```\n"
        "User → Planner → Jargon\n"
        "       Translator → SQL Gen\n"
        "       ↑               ↓\n"
        "       └─ self-heal ─ Executor\n"
        "                       ↓\n"
        "                Explainer → Follow-ups\n"
        "```"
    )
    st.markdown("---")
    st.markdown("**Try asking**")
    starters = [
        "How many verified meets did we have?",
        "List the top 5 reps by number of calls",
        "What % of meetings were virtual?",
        "Which vertical generated the most meetings?",
        "Show ex-employees who left after Jan 2020",
    ]
    for q in starters:
        if st.button(q, use_container_width=True, key=f"starter_{q}"):
            st.session_state.pending_question = q
            st.rerun()
    st.markdown("---")
    if st.button("🗑️  Clear chat", use_container_width=True):
        st.session_state.messages = []
        st.rerun()

# ---------------------------------------------------------------------------
# Init agent once per session
# ---------------------------------------------------------------------------

@st.cache_resource(show_spinner="Loading agent (schema + metadata)...")
def get_agent() -> DataAnalystAgent:
    return DataAnalystAgent()


# Fail fast if API key missing — clearer error than a 401 from inside LangGraph.
key_missing = not (os.getenv("OPENAI_API_KEY") or os.getenv("ANTHROPIC_API_KEY"))
if key_missing:
    st.error(
        "⚠️ No LLM API key found.\n\n"
        "Add `OPENAI_API_KEY=sk-...` to your `.env` file and restart Streamlit. "
        "(Or set `LLM_PROVIDER=anthropic` and `ANTHROPIC_API_KEY=...`.)"
    )
    st.stop()

try:
    agent = get_agent()
except Exception as e:
    st.error(f"Failed to initialize agent: {e}")
    st.stop()

# ---------------------------------------------------------------------------
# Chat state
# ---------------------------------------------------------------------------

if "messages" not in st.session_state:
    st.session_state.messages = []
if "pending_question" not in st.session_state:
    st.session_state.pending_question = None

def render_answer(payload: dict):
    """Three-pane output: explanation, dataframe, SQL — plus follow-ups + trace."""
    # 1. Plain-English explanation (the most important thing for business users)
    if payload.get("explanation"):
        st.markdown(f"### 💡 {payload['explanation']}")

    if payload.get("error"):
        st.error(f"The agent could not complete this query.\n\n`{payload['error']}`")

    # 2. Dataframe
    df = payload.get("dataframe")
    if df is not None and not df.empty:
        st.dataframe(df, use_container_width=True, height=min(35 + 35 * len(df), 420))
        st.caption(
            f"{payload['row_count']} row(s) · {payload['attempts']} SQL attempt(s) · "
            f"{len(df.columns)} column(s)"
        )

    # 3. SQL — expandable
    if payload.get("sql"):
        with st.expander("🔍 Generated SQL", expanded=False):
            st.code(payload["sql"], language="sql")

    # Follow-up suggestions (novel feature)
    if payload.get("followups"):
        st.markdown("**Suggested follow-ups**")
        cols = st.columns(len(payload["followups"]))
        for i, fq in enumerate(payload["followups"]):
            if cols[i].button(fq, key=f"fu_{time.time()}_{i}", use_container_width=True):
                st.session_state.pending_question = fq
                st.rerun()

    # Full trace — for transparency / debugging / demo to judges
    if payload.get("trace"):
        with st.expander("🪜 Agent trace (Planner → Jargon → SQL → Executor → Explainer)"):
            for line in payload["trace"]:
                st.markdown(f"```\n{line}\n```")


st.title("Chat with your data")
st.caption("Ask questions in plain English. The agent generates SQL, self-heals on errors, and explains the result.")

# Replay history
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        if msg["role"] == "user":
            st.markdown(msg["content"])
        elif "payload" in msg:
            render_answer(msg["payload"])
        else:
            st.markdown(msg["content"])

# Input
question = st.chat_input("Ask anything about your sales data...")
if st.session_state.pending_question:
    question = st.session_state.pending_question
    st.session_state.pending_question = None

if question:
    st.session_state.messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        with st.spinner("Thinking… (planning → translating → SQL → executing → explaining)"):
            try:
                payload = agent.run(question)
            except Exception as e:
                payload = {
                    "sql": "", "rows": [], "columns": [], "row_count": 0,
                    "explanation": "", "followups": [], "attempts": 0,
                    "trace": [f"💥 Agent crashed: {e}"], "error": str(e), "dataframe": None,
                }
        render_answer(payload)

    st.session_state.messages.append({"role": "assistant", "payload": payload, "content": payload.get("explanation", "")})
