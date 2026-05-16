"""
Autonomous Data Analyst Agent — LangGraph state machine.

Graph topology:

    START → planner → jargon_translator → sql_generator
                                              │
                                              ▼
                                          executor ─── error ───┐
                                              │                  │
                                              ▼ success          │ retry (attempt < MAX)
                                          explainer              │
                                              │                  ▼
                                              ▼              sql_generator
                                       followup_suggester
                                              │
                                              ▼
                                             END

Each node mutates a typed state dict (AgentState). The cycle between executor
and sql_generator is the "self-healing SQL loop": on any DB error, the SQL is
regenerated with the error string in context, up to MAX_REPAIR_ATTEMPTS.

LLM provider is pluggable via env (OPENAI / ANTHROPIC). Defaults to OpenAI
gpt-4o-mini for hackathon speed + cost.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, TypedDict

import pandas as pd
import yaml
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

load_dotenv()

ROOT = Path(__file__).parent
METADATA_PATH = ROOT / "metadata.yaml"
DICTIONARY_PATH = ROOT / "data_dictionary.json"
MAX_REPAIR_ATTEMPTS = 3
ROW_LIMIT = 500  # hard cap on returned rows to keep UI/LLM token-bounded


# ---------------------------------------------------------------------------
# LLM provider abstraction
# ---------------------------------------------------------------------------

def get_llm(temperature: float = 0.0):
    """Return a LangChain chat model. Reads provider from env.

    OpenAI-compatible gateways (LiteLLM, OpenRouter, internal LLM proxies, etc.)
    are supported by setting OPENAI_BASE_URL to the gateway and OPENAI_MODEL
    to whatever model name that gateway exposes.
    """
    provider = os.getenv("LLM_PROVIDER", "openai").lower()
    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic  # type: ignore
        model = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-6")
        return ChatAnthropic(model=model, temperature=temperature)
    # default: openai-compatible (includes gateways like imllm.intermesh.net)
    from langchain_openai import ChatOpenAI
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    base_url = os.getenv("OPENAI_BASE_URL") or os.getenv("OPENAI_API_BASE")
    kwargs: dict = {"model": model, "temperature": temperature}
    if base_url:
        kwargs["base_url"] = base_url
    return ChatOpenAI(**kwargs)


# ---------------------------------------------------------------------------
# DB connection + live schema introspection
# ---------------------------------------------------------------------------

def build_engine() -> Engine:
    url = os.getenv("DATABASE_URL")
    if not url:
        user = os.getenv("POSTGRES_USER", "ada")
        pw = os.getenv("POSTGRES_PASSWORD", "ada_pw")
        host = os.getenv("POSTGRES_HOST", "localhost")
        port = os.getenv("POSTGRES_PORT", "5433")
        db = os.getenv("POSTGRES_DB", "ada_db")
        url = f"postgresql+psycopg2://{user}:{pw}@{host}:{port}/{db}"
    return create_engine(url, future=True, pool_pre_ping=True)


def get_live_schema(engine: Engine) -> str:
    """Lightweight DDL-style text for the SQL generator."""
    insp = inspect(engine)
    lines = []
    for table in sorted(insp.get_table_names(schema="public")):
        lines.append(f"TABLE {table} (")
        cols = insp.get_columns(table, schema="public")
        for c in cols:
            lines.append(f"  {c['name']} {c['type']},")
        lines.append(")")
        lines.append("")
    return "\n".join(lines)


def load_metadata() -> dict:
    with open(METADATA_PATH) as f:
        return yaml.safe_load(f)


def load_dictionary() -> dict:
    with open(DICTIONARY_PATH) as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# Safety: strip markdown, enforce SELECT-only
# ---------------------------------------------------------------------------

_FENCE_RE = re.compile(r"^```(?:sql|json)?\s*|\s*```$", re.MULTILINE)
_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE|COPY)\b",
    re.IGNORECASE,
)
_SQL_STMT_RE = re.compile(r"\b(WITH|SELECT)\b.+", re.IGNORECASE | re.DOTALL)
_JSON_OBJ_RE = re.compile(r"\{.*\}", re.DOTALL)
_JSON_ARR_RE = re.compile(r"\[.*\]", re.DOTALL)


def clean_sql(raw: str) -> str:
    sql = _FENCE_RE.sub("", raw).strip()
    # Some models prefix with "Here's the SQL:" or trailing commentary.
    # Grab from the first WITH/SELECT to the end, then trim a trailing semicolon.
    match = _SQL_STMT_RE.search(sql)
    if match:
        sql = match.group(0).strip()
    return sql.rstrip(";").strip()


def extract_json(raw: str, expect: str = "object") -> Any:
    """Robust JSON parse: strips fences, finds first {...} or [...] block."""
    text = _FENCE_RE.sub("", raw).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    pattern = _JSON_OBJ_RE if expect == "object" else _JSON_ARR_RE
    m = pattern.search(text)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass
    return None


def is_safe_select(sql: str) -> tuple[bool, str]:
    s = sql.lstrip().lower()
    if not (s.startswith("select") or s.startswith("with")):
        return False, "Only SELECT / WITH queries are allowed."
    if _FORBIDDEN.search(sql):
        return False, "DDL/DML keywords are not allowed."
    return True, ""


# ---------------------------------------------------------------------------
# Agent state
# ---------------------------------------------------------------------------

class AgentState(TypedDict, total=False):
    user_question: str
    plan: str               # planner's reasoning + table list
    jargon_hints: list[dict]
    schema: str
    sql: str
    attempt: int
    error: str | None
    rows: list[dict]
    columns: list[str]
    row_count: int
    explanation: str
    followups: list[str]
    trace: list[str]        # human-readable log for the UI


# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------

PLANNER_SYSTEM = """You are the Planner sub-agent of an Autonomous Data Analyst.
Given a natural-language question and rich table metadata, decide WHICH tables
are needed and HOW they relate. You do NOT write SQL — you write a short plan
that the SQL Generator will follow.

Output format (plain text, ≤ 6 lines):
TABLES: <comma-separated table names>
JOINS: <one-line description of joins if any, else "none">
FILTERS: <plain-English filters the user implied>
AGGREGATION: <e.g. "count", "sum of X", "group by Y", or "none — return rows">
RATIONALE: <one sentence: why these tables>
"""

JARGON_SYSTEM = """You are the Jargon Translator sub-agent.
Given the user's question and a business dictionary of phrase → SQL fragment
mappings, identify which dictionary entries apply.

Return ONLY valid JSON:
{"matches": [{"phrase": "<phrase>", "sql_fragment": "<fragment>", "applies_to": "<table>"}]}

If nothing matches, return {"matches": []}.
Match on synonyms too. Be permissive — better to include a fragment that the
SQL generator can ignore than to miss one.
"""

SQL_SYSTEM = """You are the SQL Generator sub-agent.
Write ONE PostgreSQL SELECT query that answers the user's question, given:
  - the live database schema
  - the Planner's plan (tables, joins, filters)
  - the Jargon Translator's matched fragments (use them as authoritative)
  - (on retry) the prior SQL and the PostgreSQL error message

Rules:
  1. Output ONLY the SQL — no commentary, no markdown fences.
  2. Use ONLY tables/columns that appear in the schema.
  3. Always add LIMIT 500 unless the user explicitly asks for a count/aggregate.
  4. Prefer COUNT(*) FILTER (WHERE ...) over multiple subqueries for KPI math.
  5. Date columns are TIMESTAMP. Use DATE(col), col::date, or comparisons with
     INTERVAL literals — NOT string comparisons.
  6. When joining, qualify all columns with table aliases.
  7. If a jargon fragment uses {column}, substitute the appropriate date column
     from the chosen table (e.g. sts_dsr_meeting_entrydate for meetings).
"""

EXPLAINER_SYSTEM = """You are the Explainer sub-agent.
Given the user's question, the SQL that was run, and a preview of the result
(first 5 rows + total row count), write ONE concise sentence (≤ 25 words)
that explains in plain business English what the data shows.

Do NOT mention SQL, tables, or technical terms. Talk like a colleague.
Examples:
  "There were 359 verified meetings last week across all reps."
  "Rajesh Kumar leads the team with 47 calls and 12 verified meets this month."
"""

FOLLOWUP_SYSTEM = """You are the Follow-up Suggester sub-agent.
Given the user's question and the result shape (columns + row count), suggest
exactly 3 natural next questions a curious business user would ask. Each must
be answerable from the same tables (do not invent data).

Rules:
  - Each suggestion ≤ 12 words.
  - Avoid repeating the user's original question.
  - Mix dimensions: at least one drill-down (by rep/vertical/time), one
    comparison (vs last period / between groups), and one aggregate.

Return ONLY a JSON array of 3 strings: ["...", "...", "..."]
"""


def node_planner(state: AgentState, llm, metadata: dict) -> dict:
    md_text = yaml.safe_dump(metadata, sort_keys=False, default_flow_style=False)
    msgs = [
        SystemMessage(content=PLANNER_SYSTEM),
        HumanMessage(content=f"# Metadata\n{md_text}\n\n# Question\n{state['user_question']}"),
    ]
    plan = llm.invoke(msgs).content.strip()
    return {"plan": plan, "trace": state.get("trace", []) + [f"📋 Planner:\n{plan}"]}


def node_jargon(state: AgentState, llm, dictionary: dict) -> dict:
    # Compact dictionary for the prompt — drop comment/meta keys.
    compact = {k: v for k, v in dictionary.items() if not k.startswith("_")}
    msgs = [
        SystemMessage(content=JARGON_SYSTEM),
        HumanMessage(content=f"# Dictionary\n{json.dumps(compact, indent=2)}\n\n# Question\n{state['user_question']}"),
    ]
    raw = llm.invoke(msgs).content
    parsed = extract_json(raw, expect="object")
    matches = (parsed or {}).get("matches", []) if isinstance(parsed, dict) else []
    trace_line = (
        f"🔤 Jargon matched: {[m['phrase'] for m in matches]}" if matches
        else "🔤 Jargon: no business-jargon phrases matched"
    )
    return {"jargon_hints": matches, "trace": state.get("trace", []) + [trace_line]}


def node_sql_generator(state: AgentState, llm, schema: str) -> dict:
    attempt = state.get("attempt", 0) + 1
    parts = [
        f"# Live schema\n{schema}",
        f"# Planner's plan\n{state.get('plan', '(none)')}",
        f"# Jargon hints (use these as authoritative)\n{json.dumps(state.get('jargon_hints', []), indent=2)}",
        f"# Question\n{state['user_question']}",
    ]
    if state.get("error"):
        parts.append(
            f"# Previous attempt FAILED\nSQL:\n{state.get('sql', '')}\n"
            f"Postgres error:\n{state['error']}\n"
            f"Rewrite the SQL to fix this specific error. Do not repeat the same query."
        )
    msgs = [SystemMessage(content=SQL_SYSTEM), HumanMessage(content="\n\n".join(parts))]
    raw = llm.invoke(msgs).content
    sql = clean_sql(raw)
    label = f"✍️  SQL attempt {attempt}:\n{sql}"
    return {"sql": sql, "attempt": attempt, "trace": state.get("trace", []) + [label]}


def node_executor(state: AgentState, engine: Engine) -> dict:
    sql = state["sql"]
    safe, why = is_safe_select(sql)
    if not safe:
        return {
            "error": f"Safety check failed: {why}",
            "trace": state.get("trace", []) + [f"⛔ {why}"],
        }
    try:
        # Wrap in read-only transaction for defense-in-depth.
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            result = conn.execute(text(f"SELECT * FROM ({sql}) _sub LIMIT {ROW_LIMIT}"))
            rows = [dict(r._mapping) for r in result]
            cols = list(result.keys())
        return {
            "rows": rows,
            "columns": cols,
            "row_count": len(rows),
            "error": None,
            "trace": state.get("trace", []) + [f"✅ Executor: {len(rows)} row(s) returned"],
        }
    except SQLAlchemyError as e:
        msg = str(e.orig if hasattr(e, "orig") else e).strip()
        return {
            "error": msg,
            "trace": state.get("trace", []) + [f"❌ Executor error: {msg[:200]}"],
        }


def route_after_executor(state: AgentState) -> str:
    if state.get("error") is None:
        return "explainer"
    if state.get("attempt", 0) >= MAX_REPAIR_ATTEMPTS:
        return "explainer"  # bail out — explainer will report failure
    return "sql_generator"


def node_explainer(state: AgentState, llm) -> dict:
    if state.get("error"):
        explanation = (
            f"Could not answer this question after {state.get('attempt', 0)} attempt(s). "
            f"Last error: {state['error'][:150]}"
        )
        return {"explanation": explanation, "trace": state.get("trace", []) + ["📣 Explainer: bailed out"]}

    preview = state.get("rows", [])[:5]
    msgs = [
        SystemMessage(content=EXPLAINER_SYSTEM),
        HumanMessage(content=(
            f"Question: {state['user_question']}\n"
            f"SQL: {state['sql']}\n"
            f"Rows returned: {state.get('row_count', 0)}\n"
            f"First rows: {json.dumps(preview, default=str, indent=2)}"
        )),
    ]
    explanation = llm.invoke(msgs).content.strip().strip('"')
    return {"explanation": explanation, "trace": state.get("trace", []) + [f"📣 Explainer: {explanation}"]}


def node_followups(state: AgentState, llm) -> dict:
    if state.get("error"):
        return {"followups": []}
    msgs = [
        SystemMessage(content=FOLLOWUP_SYSTEM),
        HumanMessage(content=(
            f"Question: {state['user_question']}\n"
            f"Columns in result: {state.get('columns', [])}\n"
            f"Row count: {state.get('row_count', 0)}\n"
            f"First row: {json.dumps(state.get('rows', [{}])[0] if state.get('rows') else {}, default=str)}"
        )),
    ]
    raw = llm.invoke(msgs).content
    parsed = extract_json(raw, expect="array")
    followups = parsed if isinstance(parsed, list) else []
    return {"followups": followups[:3], "trace": state.get("trace", []) + [f"💡 Follow-ups: {followups}"]}


# ---------------------------------------------------------------------------
# Build & expose the graph
# ---------------------------------------------------------------------------

class DataAnalystAgent:
    def __init__(self):
        self.engine = build_engine()
        self.llm = get_llm()
        self.metadata = load_metadata()
        self.dictionary = load_dictionary()
        self.schema = get_live_schema(self.engine)
        self.graph = self._build_graph()

    def _build_graph(self):
        g = StateGraph(AgentState)
        g.add_node("planner", lambda s: node_planner(s, self.llm, self.metadata))
        g.add_node("jargon", lambda s: node_jargon(s, self.llm, self.dictionary))
        g.add_node("sql_generator", lambda s: node_sql_generator(s, self.llm, self.schema))
        g.add_node("executor", lambda s: node_executor(s, self.engine))
        g.add_node("explainer", lambda s: node_explainer(s, self.llm))
        g.add_node("followup_suggester", lambda s: node_followups(s, self.llm))

        g.add_edge(START, "planner")
        g.add_edge("planner", "jargon")
        g.add_edge("jargon", "sql_generator")
        g.add_edge("sql_generator", "executor")
        g.add_conditional_edges("executor", route_after_executor, {
            "sql_generator": "sql_generator",
            "explainer": "explainer",
        })
        g.add_edge("explainer", "followup_suggester")
        g.add_edge("followup_suggester", END)
        return g.compile()

    def run(self, question: str) -> dict[str, Any]:
        initial: AgentState = {"user_question": question, "attempt": 0, "trace": []}
        final = self.graph.invoke(initial)
        return {
            "question": question,
            "sql": final.get("sql", ""),
            "rows": final.get("rows", []),
            "columns": final.get("columns", []),
            "row_count": final.get("row_count", 0),
            "explanation": final.get("explanation", ""),
            "followups": final.get("followups", []),
            "attempts": final.get("attempt", 0),
            "trace": final.get("trace", []),
            "error": final.get("error"),
            "dataframe": pd.DataFrame(final.get("rows", []), columns=final.get("columns") or None),
        }


# ---------------------------------------------------------------------------
# CLI dry-run: `python agent.py "your question"`
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys
    q = " ".join(sys.argv[1:]) or "How many verified meets did we have in the last 7 days?"
    print(f"\n🧠 Question: {q}\n")
    agent = DataAnalystAgent()
    out = agent.run(q)
    print("\n--- TRACE ---")
    for line in out["trace"]:
        print(line)
    print("\n--- FINAL SQL ---")
    print(out["sql"])
    print(f"\n--- RESULT ({out['row_count']} rows, {out['attempts']} attempt(s)) ---")
    print(out["dataframe"].head(20).to_string(index=False))
    print(f"\n--- EXPLANATION ---\n{out['explanation']}")
    print(f"\n--- FOLLOW-UPS ---")
    for f in out["followups"]:
        print(f"  • {f}")
