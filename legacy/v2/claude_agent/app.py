"""Streamlit UI for the Claude-built agent (segregated).

Run from the repo root:
    streamlit run claude_agent/app.py

Differs from root app.py in three small but visible ways:
  * Header shows which tables were chosen and which jargon phrases matched —
    so judges can see retrieval work happen.
  * Auto-renders a bar chart when the result has 1 categorical + 1 numeric col.
  * Attempt badge is color-coded (1 = green, 2 = amber, 3 = red).
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

# Make the parent package importable when launched via `streamlit run`.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from claude_agent.agent import Agent  # noqa: E402

load_dotenv()

st.set_page_config(page_title="ADA · Claude Agent", page_icon="🧠", layout="wide")

with st.sidebar:
    st.title("🧠 ADA · Claude")
    st.caption("Autonomous Data Analyst — Claude-built variant")
    st.markdown("---")
    st.markdown("**Pipeline**")
    st.code(
        "pick_tables  →  match_jargon  →  generate_sql\n"
        "                                     ↓\n"
        "  explain  ←  ok?  ←─  execute  ←──┘\n"
        "    ↓                ↑\n"
        "  followups          retry (≤3)\n",
        language="text",
    )
    st.markdown("**Try asking**")
    starters = [
        "How many verified meets did we have this week?",
        "Top 5 reps by number of calls",
        "What % of meetings were virtual?",
        "Which vertical generated the most meetings?",
        "How many hot leads do we have?",
        "Joint visits done with a manager this week",
    ]
    for q in starters:
        if st.button(q, use_container_width=True, key=f"s_{q}"):
            st.session_state.pending = q
            st.rerun()
    st.markdown("---")
    if st.button("🗑️  Clear chat", use_container_width=True):
        st.session_state.messages = []
        st.rerun()


@st.cache_resource(show_spinner="Warming up agent…")
def get_agent() -> Agent:
    return Agent()


agent = get_agent()

if "messages" not in st.session_state:
    st.session_state.messages = []
if "pending" not in st.session_state:
    st.session_state.pending = None


def _attempts_badge(n: int) -> str:
    color = {1: "🟢", 2: "🟡", 3: "🔴"}.get(n, "⚪")
    return f"{color} attempt {n}"


def render(payload: dict) -> None:
    # 1. Headline answer
    if payload.get("explanation"):
        st.markdown(f"### 💡 {payload['explanation']}")

    if payload.get("error"):
        st.error(f"Agent could not finish.\n\n`{payload['error']}`")

    # 2. Retrieval summary chips
    chips = []
    if payload.get("tables_used"):
        chips.append("**Tables:** " + ", ".join(f"`{t}`" for t in payload["tables_used"]))
    if payload.get("jargon_matches"):
        chips.append("**Jargon:** " + ", ".join(f"`{j['phrase']}`" for j in payload["jargon_matches"]))
    chips.append(_attempts_badge(payload.get("attempts", 0)))
    st.caption(" · ".join(chips))

    # 3. DataFrame
    df = payload.get("dataframe")
    if df is not None and not df.empty:
        st.dataframe(df, use_container_width=True, height=min(40 + 35 * len(df), 420))
        # Auto-chart: 1 categorical/string col + 1 numeric col
        num_cols = df.select_dtypes(include=["number"]).columns.tolist()
        other_cols = [c for c in df.columns if c not in num_cols]
        if len(df) >= 2 and len(num_cols) == 1 and len(other_cols) == 1 and len(df) <= 50:
            try:
                chart_df = df.set_index(other_cols[0])[num_cols[0]]
                st.bar_chart(chart_df)
            except Exception:
                pass

    # 4. SQL
    if payload.get("sql"):
        with st.expander("🔍 Generated SQL", expanded=False):
            st.code(payload["sql"], language="sql")

    # 5. Follow-ups
    if payload.get("followups"):
        st.markdown("**Suggested follow-ups**")
        cols = st.columns(len(payload["followups"]))
        for i, fq in enumerate(payload["followups"]):
            if cols[i].button(fq, key=f"fu_{time.time()}_{i}", use_container_width=True):
                st.session_state.pending = fq
                st.rerun()

    # 6. Trace
    if payload.get("trace"):
        with st.expander("🪜 Trace"):
            for line in payload["trace"]:
                st.markdown(f"```\n{line}\n```")


st.title("Chat with your data")
st.caption("Ask in plain English. The agent generates SQL, self-heals on errors, and explains the result.")

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        if msg["role"] == "user":
            st.markdown(msg["content"])
        elif "payload" in msg:
            render(msg["payload"])

question = st.chat_input("Ask anything about your sales data…")
if st.session_state.pending:
    question = st.session_state.pending
    st.session_state.pending = None

if question:
    st.session_state.messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        with st.spinner("Thinking…"):
            try:
                payload = agent.run(question)
            except Exception as e:
                payload = {
                    "sql": "", "rows": [], "columns": [], "row_count": 0,
                    "explanation": "", "followups": [], "attempts": 0,
                    "trace": [f"💥 crashed: {e}"], "error": str(e),
                    "dataframe": None, "tables_used": [], "jargon_matches": [],
                }
        render(payload)
    st.session_state.messages.append(
        {"role": "assistant", "payload": payload, "content": payload.get("explanation", "")}
    )
