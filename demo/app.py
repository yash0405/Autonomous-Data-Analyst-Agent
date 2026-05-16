"""Streamlit web UI — anyone with a browser can use the skill-driven agent.

Run:
    streamlit run app.py

Non-tech users:
    1. Make sure docker is up (Postgres on :5433)
    2. From a terminal: `streamlit run app.py`
    3. The browser opens to http://localhost:8501 — ask any question in English.

The agent is the SKILLS in `.claude/skills/`. This app just loads them and
gives the LLM (configured in .env) a chat surface to consume them through.
"""
from __future__ import annotations

import streamlit as st
import pandas as pd
from runner import answer

st.set_page_config(page_title="ADA — Autonomous Data Analyst", page_icon="📊", layout="wide")

with st.sidebar:
    st.title("📊 ADA")
    st.caption("Autonomous Data Analyst — skill-driven")
    st.markdown("**Pipeline**")
    st.code(
        "1. route-question    (guardrail)\n"
        "2. select-tables     (1-3 relevant)\n"
        "3. plan-query        (CoT)\n"
        "4. generate-sql      (PostgreSQL)\n"
        "5. execute-sql       (+ heal ≤3)\n"
        "6. summarize-result  (English answer)",
        language="text",
    )
    st.markdown("**Try asking**")
    examples = [
        "How many verified meets this week?",
        "Top 5 reps by sales revenue this month",
        "What percentage of meetings were virtual?",
        "How many hot leads do we have?",
        "Average sale price for hot leads vs warm leads",
        "Joint visits this week with the manager's name",
    ]
    for q in examples:
        if st.button(q, use_container_width=True, key=f"ex_{q}"):
            st.session_state["pending"] = q
            st.rerun()
    st.markdown("---")
    if st.button("🗑️  Clear chat", use_container_width=True):
        st.session_state["msgs"] = []
        st.rerun()

if "msgs" not in st.session_state:
    st.session_state["msgs"] = []
if "pending" not in st.session_state:
    st.session_state["pending"] = None

st.title("Chat with your data")
st.caption("Ask in plain English. The agent reads the skills, generates SQL, self-heals, explains in one sentence.")

# Replay history
for m in st.session_state["msgs"]:
    with st.chat_message(m["role"]):
        if m["role"] == "user":
            st.markdown(m["content"])
        else:
            p = m["payload"]
            if p.get("blocked"):
                st.error(p["explanation"])
            else:
                st.markdown(f"### 💡 {p['explanation']}")
                if p.get("rows"):
                    df = pd.DataFrame(p["rows"])
                    st.dataframe(df, use_container_width=True, height=min(40 + 35 * len(df), 420))
                    st.caption(f"{p.get('row_count', 0)} row(s) · {p.get('attempts', 1)} SQL attempt(s)")
                if p.get("sql"):
                    with st.expander("🔍 Generated SQL"):
                        st.code(p["sql"], language="sql")
                if p.get("trace"):
                    with st.expander("🪜 Trace"):
                        for line in p["trace"]:
                            st.markdown(f"```\n{line}\n```")

q = st.chat_input("Ask anything about your sales data…")
if st.session_state["pending"]:
    q = st.session_state["pending"]
    st.session_state["pending"] = None

if q:
    st.session_state["msgs"].append({"role": "user", "content": q})
    with st.chat_message("user"):
        st.markdown(q)
    with st.chat_message("assistant"):
        with st.spinner("Following the skills (route → select → plan → generate → execute → summarize)…"):
            try:
                payload = answer(q)
            except Exception as e:
                payload = {"explanation": f"💥 Agent crashed: {e}", "sql": "", "rows": [], "columns": [],
                           "attempts": 0, "error": str(e), "trace": [], "blocked": False}
        if payload.get("blocked"):
            st.error(payload["explanation"])
        else:
            st.markdown(f"### 💡 {payload['explanation']}")
            if payload.get("rows"):
                df = pd.DataFrame(payload["rows"])
                st.dataframe(df, use_container_width=True, height=min(40 + 35 * len(df), 420))
                st.caption(f"{payload.get('row_count', 0)} row(s) · {payload.get('attempts', 1)} SQL attempt(s)")
            if payload.get("sql"):
                with st.expander("🔍 Generated SQL"):
                    st.code(payload["sql"], language="sql")
            if payload.get("trace"):
                with st.expander("🪜 Trace"):
                    for line in payload["trace"]:
                        st.markdown(f"```\n{line}\n```")
    st.session_state["msgs"].append({"role": "assistant", "payload": payload})
