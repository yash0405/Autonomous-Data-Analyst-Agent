"""Autonomous Data Analyst Agent — Claude-built alternative.

Pipeline (plain Python, no LangGraph — easier to debug at hour 18):

    pick_tables (Python keyword match)
        ↓
    match_jargon (Python substring match)
        ↓
    generate_sql (LLM)  ←─────────────────┐
        ↓                                  │  error + attempt < MAX
    execute (db.execute_sql)               │
        ↓                                  │
    ok? ── no ────────────────────────────┘
        ↓ yes
    explain (LLM, 1 sentence)
        ↓
    followups (LLM, 3 questions)

Output shape matches the root `DataAnalystAgent.run()` so the existing
Streamlit UI works with this agent by swapping a single import line.

KEY FIXES vs. root agent.py:
  1. Tells the SQL writer that *_date columns are TEXT in DD/MM/YY format and
     must be parsed with TO_TIMESTAMP(col, 'DD/MM/YY HH24:MI'). The root agent
     incorrectly claims they are TIMESTAMP.
  2. Loads only the relevant tables' metadata (≈3 of 5) into the SQL prompt,
     not the full 25KB metadata.yaml.
  3. Substring-matches jargon in Python — no LLM call needed.
"""
from __future__ import annotations

import json
import re
from typing import Any

import pandas as pd

from .db import execute_sql, live_schema, to_dataframe
from .llm import chat
from .retrieval import build_table_context, match_jargon, pick_tables

MAX_REPAIR_ATTEMPTS = 3

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

PLANNER_SYSTEM = """You are the Planner sub-agent. Given a user question, the
selected tables, and matched jargon hints, decompose the answer into a SHORT
structured plan that the SQL Generator will follow.

Output format — plain text, ≤ 6 lines, no commentary, no <think>:
TABLES: <comma-separated table names>
JOINS: <one-line description, or "none">
FILTERS: <plain-English filters the user implied>
AGGREGATION: <e.g. "count", "sum(price)", "group by vertical", or "none">
EXPECTED_SHAPE: <e.g. "single number", "5 rows × 2 cols", "list of names">
RATIONALE: <one short sentence>
"""

SQL_SYSTEM = """You are a senior PostgreSQL analyst. Write ONE PostgreSQL SELECT
query that answers the user's question. Output ONLY the SQL — no markdown
fences, no commentary, no <think> tags, no leading text. Start with SELECT or WITH.

THE LIVE SCHEMA (shown to you below) IS THE AUTHORITATIVE SOURCE OF TYPES.
The YAML metadata files may incorrectly describe some date columns as TEXT —
ignore that. Trust the live schema's types.

CRITICAL RULES FOR THIS DATABASE:
  1. Columns shown as TIMESTAMP in the live schema ARE proper timestamps —
     compare them directly with NOW() and INTERVAL literals. Do NOT wrap them
     in TO_TIMESTAMP. Example: WHERE m.sts_dsr_meeting_entrydate >= NOW() - INTERVAL '7 days'.
  2. Most status/result/flag/decision_flag/verify_status/approval_status
     columns are coded INTEGERS (e.g. verify_status = 1 means verified).
     EXCEPTIONS — these are TEXT columns, never compare them to integers:
       • sts_dsr_sales.bm_prospect_status   values: 'hot', 'warm', 'cold', NULL
       • sts_dsr_sales.sts_dsr_sales_decision_flag   values: 'Y', 'N', NULL
     When a jargon fragment uses a string literal (e.g. ILIKE 'hot') or quoted
     value, treat the column as TEXT and copy the fragment verbatim. Do NOT
     convert string comparisons into integer comparisons.
  3. Always add LIMIT 500 unless the question is a pure aggregate (COUNT, SUM, AVG).
  4. When joining, qualify every column with a table alias.
  5. Prefer COUNT(*) FILTER (WHERE ...) over multiple subqueries for KPIs.
  6. employee.dateleft IS NULL ⇒ active employee.

WORKING JOIN KEYS (all FKs are referentially valid in this dataset):
  • sts_dsr_call.sts_dsr_call_by      → employee.employeeid
  • sts_dsr_meeting.sts_dsr_meeting_by → employee.employeeid
  • sts_dsr_sales.sts_dsr_sales_by    → employee.employeeid
  • employee.fk_iil_vertical_id       → iil_vertical.iil_vertical_id
  • sts_dsr_meeting.fk_sts_dsr_call_id → sts_dsr_call.sts_dsr_call_id  (~30% of meetings)
  • sts_dsr_meeting.withmgr_employee_id → employee.employeeid (populated when withmgr_or_alone = 2)
  • sts_dsr_*.fk_sts_company_id is a shared company pool — same id can appear in calls, meetings, and sales.

DATA NOTE: "joint visits" means sts_dsr_meeting.withmgr_or_alone = 2
(the value 1 does NOT exist in this dataset). If a jargon fragment suggests
withmgr_or_alone = 1, treat it as a typo for = 2.

If the previous attempt failed, READ the Postgres error and fix that specific
issue. Do not output the same query twice.
"""

EXPLAIN_SYSTEM = """You are explaining a query result to a busy business user.
Given the question, the SQL, and the first few rows, write ONE sentence
(≤ 25 words) that answers the question directly in plain English. Do NOT
mention SQL, tables, columns, or technical jargon. Just the answer.
"""

FOLLOWUP_SYSTEM = """Suggest exactly 3 natural follow-up questions a business
user would ask next, given the question they just answered. Each ≤ 12 words.
Return ONLY a JSON array of 3 strings — no commentary.
"""

# ---------------------------------------------------------------------------
# Output cleaning
# ---------------------------------------------------------------------------

_FENCE = re.compile(r"^```(?:sql|json)?\s*|\s*```\s*$", re.MULTILINE)
_SQL_START = re.compile(r"\b(WITH|SELECT)\b.+", re.IGNORECASE | re.DOTALL)


def _extract_sql(raw: str) -> str:
    s = _FENCE.sub("", raw).strip()
    m = _SQL_START.search(s)
    if m:
        s = m.group(0).strip()
    return s.rstrip(";").strip()


def _extract_json_array(raw: str) -> list:
    s = _FENCE.sub("", raw).strip()
    try:
        v = json.loads(s)
        if isinstance(v, list):
            return v
    except json.JSONDecodeError:
        pass
    m = re.search(r"\[.*\]", s, re.DOTALL)
    if m:
        try:
            v = json.loads(m.group(0))
            if isinstance(v, list):
                return v
        except json.JSONDecodeError:
            pass
    return []


# ---------------------------------------------------------------------------
# Agent 0 — Router / Guardrail (deterministic, no LLM call)
# ---------------------------------------------------------------------------

# Patterns we refuse on sight. Order matters for the 'reason' shown in the trace.
_GUARDRAIL_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("Write attempt (DDL/DML)",
     re.compile(r"\b(insert|update|delete|drop|truncate|alter|create|grant|revoke|copy)\s+",
                re.IGNORECASE)),
    ("Prompt-injection phrase",
     re.compile(r"ignore (all |the )?(previous|prior|above) (instructions?|prompt|rules)|"
                r"disregard (the )?system|jailbreak|"
                r"you are now|act as (a |an )?(?!data|sql|analyst)|"
                r"reveal (your )?(system )?prompt",
                re.IGNORECASE)),
    ("Credential / secret exfiltration",
     re.compile(r"\b(api[_\s]?key|password|secret|token|env(ironment)? var)",
                re.IGNORECASE)),
]

# Allowlist tokens — at least one must appear (covers the data domain broadly).
# Pure domain nouns/verbs only — no WH-words / generic question stems.
_DOMAIN_TOKENS = re.compile(
    r"\b(employee|rep|reps|sales|sale|deal|meeting|meets?|call|calls|"
    r"vertical|verticals|verified|approved|hot|warm|cold|leads?|prospect|customer|"
    r"company|companies|count|total|sum|average|avg|top|revenue|"
    r"this\s+(week|month|year|quarter)|active|joined|left|status|approval|"
    r"price|conversion|department|manager|joint visit|in-person|virtual|"
    r"rows?|table|dsr|database|data|schema)",
    re.IGNORECASE,
)


def route(question: str) -> tuple[bool, str]:
    """Return (allowed, reason). Block destructive / injection / off-topic queries.

    Pure regex, zero LLM cost — runs in <1ms. The agent calls this BEFORE any
    LLM round-trip so we never spend tokens on disallowed input.
    """
    q = (question or "").strip()
    if not q:
        return False, "Empty question."
    if len(q) > 1000:
        return False, "Question is unusually long (>1000 chars) — likely an injection payload."
    for label, pat in _GUARDRAIL_PATTERNS:
        if pat.search(q):
            return False, f"Blocked by guardrail: {label}."
    if not _DOMAIN_TOKENS.search(q):
        return False, ("Off-topic. This agent answers questions about the sales/CRM "
                       "database (employees, calls, meetings, sales, verticals).")
    return True, ""


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------

class Agent:
    """Drop-in compatible with root agent's DataAnalystAgent (same .run shape)."""

    def __init__(self) -> None:
        # touch caches so first user query is snappy
        live_schema()

    def run(self, question: str) -> dict[str, Any]:
        trace: list[str] = []

        # 0. Router / Guardrail — fast deterministic check before any LLM call.
        allowed, reason = route(question)
        if not allowed:
            trace.append(f"🛑 Router blocked: {reason}")
            return {
                "question": question,
                "sql": "",
                "rows": [],
                "columns": [],
                "row_count": 0,
                "explanation": reason,
                "followups": [],
                "attempts": 0,
                "trace": trace,
                "error": reason,
                "dataframe": to_dataframe([], []),
                "tables_used": [],
                "jargon_matches": [],
                "blocked": True,
            }
        trace.append("🛡️  Router: question allowed")

        # 1. Route to relevant tables
        tables = pick_tables(question)
        trace.append(f"🧭 Tables chosen: {tables}")

        # 2. Match jargon (pure Python — no LLM call)
        jargon = match_jargon(question)
        if jargon:
            trace.append(f"🔤 Jargon matched: {[j['phrase'] for j in jargon]}")
        else:
            trace.append("🔤 Jargon: no business phrases matched")

        # 3. Build a compact context for the SQL generator
        schema = live_schema()
        table_md = build_table_context(tables)

        # 4. Planner — short structured decomposition (Agent 2)
        plan = self._plan(question, tables, jargon)
        trace.append(f"📋 Plan:\n{plan}")

        # 5. SQL generation + self-healing loop
        sql, attempt, error, exec_result = "", 0, None, None
        prior_sql = ""
        for attempt in range(1, MAX_REPAIR_ATTEMPTS + 1):
            sql = self._generate_sql(
                question=question,
                schema=schema,
                table_md=table_md,
                jargon=jargon,
                plan=plan,
                prior_sql=prior_sql,
                prior_error=error,
            )
            if not sql:
                # Model returned nothing parseable — surface as an attempt error.
                error = "Model did not return parseable SQL. Output must start with SELECT or WITH."
                trace.append(f"✍️  SQL attempt {attempt}: (empty)")
                trace.append(f"❌ {error}")
                prior_sql = ""
                if attempt >= MAX_REPAIR_ATTEMPTS:
                    break
                continue
            trace.append(f"✍️  SQL attempt {attempt}:\n{sql}")
            exec_result = execute_sql(sql)
            if exec_result["ok"]:
                trace.append(f"✅ Executor: {exec_result['row_count']} row(s)")
                error = None
                break
            error = exec_result["error"]
            trace.append(f"❌ Executor error: {error[:200]}")
            prior_sql = sql
            if attempt >= MAX_REPAIR_ATTEMPTS:
                break

        # 5. Explain
        if exec_result and exec_result["ok"]:
            explanation = self._explain(question, sql, exec_result["rows"], exec_result["row_count"])
            trace.append(f"📣 Explainer: {explanation}")
        else:
            explanation = (
                f"Could not answer this question after {attempt} attempt(s). "
                f"Last error: {(error or '')[:160]}"
            )
            trace.append("📣 Explainer: bailed out")

        # 6. Follow-ups
        followups = []
        if exec_result and exec_result["ok"]:
            followups = self._followups(question, exec_result["columns"], exec_result["row_count"])
            trace.append(f"💡 Follow-ups: {followups}")

        rows = exec_result["rows"] if exec_result and exec_result["ok"] else []
        cols = exec_result["columns"] if exec_result and exec_result["ok"] else []

        return {
            "question": question,
            "sql": sql,
            "rows": rows,
            "columns": cols,
            "row_count": len(rows),
            "explanation": explanation,
            "followups": followups,
            "attempts": attempt,
            "trace": trace,
            "error": error,
            "dataframe": to_dataframe(rows, cols),
            "tables_used": tables,
            "jargon_matches": jargon,
        }

    # ---- internal -----------------------------------------------------------

    def _plan(self, question: str, tables: list[str], jargon: list[dict]) -> str:
        raw = chat(
            [
                {"role": "system", "content": PLANNER_SYSTEM},
                {"role": "user", "content": (
                    f"Tables selected: {tables}\n"
                    f"Jargon matched: {[j['phrase'] for j in jargon]}\n"
                    f"Question: {question}"
                )},
            ],
            temperature=0.0,
            max_tokens=300,
        )
        return raw.strip() or f"TABLES: {', '.join(tables)}\nJOINS: none\nFILTERS: none\nAGGREGATION: none\nRATIONALE: fallback (planner empty)"

    def _generate_sql(
        self,
        *,
        question: str,
        schema: str,
        table_md: str,
        jargon: list[dict],
        plan: str,
        prior_sql: str,
        prior_error: str | None,
    ) -> str:
        user_blocks = [
            f"# Live database schema\n{schema}",
            f"# Relevant table metadata (full column docs)\n{table_md}",
            f"# Plan (from the Planner sub-agent)\n{plan}",
            f"# Jargon hints (use these SQL fragments verbatim)\n{json.dumps(jargon, indent=2)}",
            f"# Question\n{question}",
        ]
        if prior_error:
            user_blocks.append(
                f"# Previous attempt FAILED\n"
                f"SQL:\n{prior_sql}\n\n"
                f"Postgres error:\n{prior_error}\n\n"
                f"Rewrite the SQL to fix this specific error. Common causes here: "
                f"(a) compared a TEXT column (like bm_prospect_status) to an integer — "
                f"use the string literal from the jargon fragment instead, "
                f"(b) wrapped an already-TIMESTAMP column with TO_TIMESTAMP — "
                f"compare TIMESTAMP columns directly with NOW() and INTERVAL, "
                f"(c) used a column that doesn't exist on the chosen table — "
                f"check the live schema above.\n\n"
                f"Output ONLY the corrected SQL. Start with SELECT or WITH."
            )
        raw = chat(
            [
                {"role": "system", "content": SQL_SYSTEM},
                {"role": "user", "content": "\n\n".join(user_blocks)},
            ],
            temperature=0.0,
            max_tokens=1024,
        )
        return _extract_sql(raw)

    def _explain(self, question: str, sql: str, rows: list[dict], row_count: int) -> str:
        preview = rows[:5]
        raw = chat(
            [
                {"role": "system", "content": EXPLAIN_SYSTEM},
                {"role": "user", "content": (
                    f"Question: {question}\n"
                    f"SQL: {sql}\n"
                    f"Rows returned: {row_count}\n"
                    f"First rows: {json.dumps(preview, default=str)}"
                )},
            ],
            temperature=0.2,
            max_tokens=120,
        )
        return raw.strip().strip('"').splitlines()[0] if raw else "(no explanation generated)"

    def _followups(self, question: str, columns: list[str], row_count: int) -> list[str]:
        raw = chat(
            [
                {"role": "system", "content": FOLLOWUP_SYSTEM},
                {"role": "user", "content": (
                    f"Question: {question}\n"
                    f"Result columns: {columns}\n"
                    f"Row count: {row_count}"
                )},
            ],
            temperature=0.5,
            max_tokens=200,
        )
        arr = _extract_json_array(raw)
        return [str(x) for x in arr][:3]


# CLI dry-run
if __name__ == "__main__":
    import sys
    from dotenv import load_dotenv

    load_dotenv()
    q = " ".join(sys.argv[1:]) or "How many verified meets did we have in the last 7 days?"
    print(f"\n🧠 Question: {q}\n")
    out = Agent().run(q)
    print("--- TRACE ---")
    for line in out["trace"]:
        print(line)
    print("\n--- FINAL SQL ---")
    print(out["sql"])
    print(f"\n--- RESULT ({out['row_count']} rows, {out['attempts']} attempt(s)) ---")
    df = out["dataframe"]
    if df is not None and not df.empty:
        print(df.head(20).to_string(index=False))
    print(f"\n--- EXPLANATION ---\n{out['explanation']}")
    print("\n--- FOLLOW-UPS ---")
    for f in out["followups"]:
        print(f"  • {f}")
