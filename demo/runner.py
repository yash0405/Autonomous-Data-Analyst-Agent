"""TEST HARNESS ONLY — not part of the hackathon submission.

The submission is `.claude/skills/` + `scripts/`. This file is provided so
non-technical evaluators can test those skills in a web browser without
installing Claude Code or VS Code Copilot.

How it works:
  1. Reads CLAUDE.md + every .claude/skills/<name>/SKILL.md and concatenates
     them as the LLM's system prompt — exactly what Claude Code auto-loads.
  2. The LLM emits SQL. We extract it, run scripts/run_sql.py, feed back the
     JSON result, and let the model summarize.
  3. On SQL error, we feed the error back to the LLM (heal loop, max 3).

The Python is JUST plumbing. The SKILLS are the system.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
ROOT = Path(__file__).resolve().parent.parent   # repo root (one level up from demo/)
MAX_HEAL_ATTEMPTS = 3
_THINK = re.compile(r"<think>.*?</think>\s*", re.DOTALL | re.IGNORECASE)
_FENCE = re.compile(r"```(?:sql)?\s*(.+?)\s*```", re.DOTALL | re.IGNORECASE)
_SELECT = re.compile(r"\b(WITH|SELECT)\b.+", re.IGNORECASE | re.DOTALL)


def _client() -> OpenAI:
    return OpenAI(
        api_key=os.environ["OPENAI_API_KEY"],
        base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        timeout=60.0,
    )


def _load_skills_as_prompt() -> str:
    parts: list[str] = []
    claude_md = ROOT / "CLAUDE.md"
    if claude_md.exists():
        parts.append(f"# CLAUDE.md\n{claude_md.read_text()}")
    for d in sorted((ROOT / ".claude" / "skills").iterdir()):
        f = d / "SKILL.md"
        if f.exists():
            parts.append(f"# .claude/skills/{d.name}/SKILL.md\n{f.read_text()}")
    return "\n\n".join(parts)


def _load_metadata_as_prompt(question: str = "") -> str:
    """Always include metadata/index.yaml (small, ~6KB). Per-table files are
    loaded only when the table name OR one of its index `keywords` appears in
    the question — keeps the system prompt within the model's 32K window.

    The skills' `select-tables` stage describes this exact policy.
    """
    parts: list[str] = []
    idx = ROOT / "metadata" / "index.yaml"
    if idx.exists():
        parts.append(f"# metadata/index.yaml\n{idx.read_text()}")

    tables_dir = ROOT / "metadata" / "tables"
    if not tables_dir.exists():
        return "\n\n".join(parts)

    q = (question or "").lower()
    # Cheap keyword index: for each per-table file, read the index entry
    # and decide if the question references it.
    idx_text = idx.read_text() if idx.exists() else ""
    # Build a {table_name: keywords-blob} map from the index.
    blocks = re.split(r'^\s+- name:\s+', idx_text, flags=re.MULTILINE)
    name_to_blob: dict[str, str] = {}
    for b in blocks[1:]:
        name = b.splitlines()[0].strip()
        name_to_blob[name] = b.lower()

    selected: list[Path] = []
    for f in sorted(tables_dir.glob("*.yaml")):
        tname = f.stem
        blob = name_to_blob.get(tname, "")
        # Pull keyword tokens out of the index block (anything between [...] after `keywords:`)
        kw_match = re.search(r'keywords:\s*\[([^\]]*)\]', blob)
        keywords: list[str] = []
        if kw_match:
            keywords = [t.strip().strip('"\'').lower() for t in kw_match.group(1).split(',')]
        hit = (tname.lower() in q) or any(kw and kw in q for kw in keywords)
        if hit or not q:  # if no question (CLI debug), include everything
            selected.append(f)

    # Fallback: if NOTHING matched (unusual question phrasing), include the
    # two transactional fact tables — they answer the broad majority of asks.
    if q and not selected:
        for f in sorted(tables_dir.glob("*.yaml")):
            if f.stem in ("sts_dsr_sales", "sts_dsr_meeting"):
                selected.append(f)

    for f in selected:
        parts.append(f"# metadata/tables/{f.name}\n{f.read_text()}")
    return "\n\n".join(parts)


def _load_dictionary_as_prompt() -> str:
    """Inline data_dictionary.json (time-window helpers only)."""
    d = ROOT / "data_dictionary.json"
    return f"# data_dictionary.json\n{d.read_text()}" if d.exists() else ""


def _chat(messages: list[dict], max_tokens: int = 1024) -> str:
    client = _client()
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    for budget in (max_tokens, max_tokens * 2):
        r = client.chat.completions.create(
            model=model, messages=messages, temperature=0.0, max_tokens=budget,
        )
        out = _THINK.sub("", r.choices[0].message.content or "").strip()
        if out:
            return out
    return ""


def _extract_sql(text: str) -> str:
    if m := _FENCE.search(text):
        text = m.group(1)
    if m := _SELECT.search(text):
        text = m.group(0)
    return text.strip().rstrip(";").strip()


def _run_sql(sql: str) -> dict:
    """Execute SQL via the Redash REST API (the only supported transport)."""
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "run_sql.py"), sql],
        capture_output=True, text=True, timeout=90,
    )
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return {"ok": False, "error": (r.stderr or r.stdout)[:300], "rows": [], "columns": []}


def _documented_tables() -> list[str]:
    """Read the table names from metadata/index.yaml to scope schema fetch.

    Avoids dumping the full 130+ tables in the Redash data source (which
    blows past the model's context window).
    """
    idx = ROOT / "metadata" / "index.yaml"
    if not idx.exists():
        return []
    names: list[str] = []
    for line in idx.read_text().splitlines():
        m = re.match(r'^\s+-\s+name:\s+(\S+)\s*$', line)
        if m:
            names.append(m.group(1))
    return names


def _get_schema() -> str:
    tables = _documented_tables()
    cmd = [sys.executable, str(ROOT / "scripts" / "get_schema.py"), *tables]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    return r.stdout


def answer(question: str, on_stage=None) -> dict[str, Any]:
    """Run the 6-stage skill pipeline. Returns {explanation, sql, rows, columns, attempts, error, trace}.

    on_stage: optional callable(stage: str, msg: str) invoked at each pipeline stage for live UI updates.
    """
    def _notify(stage: str, msg: str = "") -> None:
        if on_stage:
            try:
                on_stage(stage, msg)
            except Exception:
                pass

    trace: list[str] = []
    system = (
        _load_skills_as_prompt()
        + "\n\n" + _load_metadata_as_prompt(question)
        + "\n\n" + _load_dictionary_as_prompt()
        + "\n\n# Live database schema\n" + _get_schema()
    )

    sql_msgs = [
        {"role": "system", "content": system},
        {"role": "user", "content": (
            f"Question: {question}\n\n"
            "Walk through stages 1-4 (route → select-tables → plan → generate-sql) "
            "and output ONLY the final SQL. Start with SELECT or WITH. "
            "If route-question would block, reply with exactly: BLOCKED: <reason>."
        )},
    ]

    sql, error, exec_res = "", None, None
    for attempt in range(1, MAX_HEAL_ATTEMPTS + 1):
        if attempt == 1:
            _notify("route → generate-sql", "Routing question, selecting tables, planning, and writing SQL…")
        else:
            _notify(f"heal — attempt {attempt}/{MAX_HEAL_ATTEMPTS}", f"SQL failed — rewriting query…")
        raw = _chat(sql_msgs, max_tokens=1024)
        if raw.startswith("BLOCKED:"):
            reason = raw[len("BLOCKED:"):].strip()
            return {"explanation": reason, "sql": "", "rows": [], "columns": [],
                    "attempts": 0, "error": reason, "trace": [f"🛑 Router: {reason}"], "blocked": True}
        sql = _extract_sql(raw)
        trace.append(f"✍️ Attempt {attempt}: {sql}")
        if not sql:
            error = "Model returned no parseable SQL"
            trace.append(f"❌ {error}")
            continue
        _notify("execute-sql", "Running query against Redash…")
        exec_res = _run_sql(sql)
        if exec_res["ok"]:
            trace.append(f"✅ {exec_res['row_count']} row(s)")
            error = None; break
        error = exec_res["error"]
        trace.append(f"❌ {error[:150]}")
        sql_msgs.append({"role": "assistant", "content": sql})
        sql_msgs.append({"role": "user", "content": (
            f"Postgres rejected that SQL with:\n{error}\n\n"
            "Per the generate-sql skill, re-read the error and output a corrected SQL. "
            "Output ONLY SQL starting with SELECT or WITH."
        )})

    if not exec_res or not exec_res["ok"]:
        return {"explanation": f"Could not answer after {attempt} attempts. Last error: {(error or '')[:200]}",
                "sql": sql, "rows": [], "columns": [], "attempts": attempt, "error": error, "trace": trace, "blocked": False}

    _notify("summarize-result", "Generating natural-language answer…")
    summary_raw = _chat([
        {"role": "system", "content": system},
        {"role": "user", "content": (
            f"Question: {question}\nSQL ran successfully. Result:\n"
            f"{json.dumps({'columns': exec_res['columns'], 'rows': exec_res['rows'][:10], 'row_count': exec_res['row_count']}, default=str)}\n\n"
            "Follow the summarize-result skill: produce ONLY one plain-English sentence (≤25 words) answering the question. "
            "No SQL, no table names, no jargon. Just the answer."
        )},
    ], max_tokens=200)
    explanation = summary_raw.strip().strip('"').splitlines()[0] if summary_raw else "(no summary)"

    return {"explanation": explanation, "sql": sql, "rows": exec_res["rows"],
            "columns": exec_res["columns"], "row_count": exec_res["row_count"],
            "attempts": attempt, "error": None, "trace": trace, "blocked": False}


def visualize(question: str, sql: str, rows: list[dict], columns: list[str]) -> dict[str, Any]:
    """Stage 7 (on-demand) — invokes the visualize-result skill.

    Returns the chart spec JSON described by .claude/skills/visualize-result/SKILL.md.
    The caller (demo/app.py) renders the chart from that spec.
    """
    if not rows:
        return {"chart_type": "table", "x": None, "y": None, "color": None,
                "orientation": "v", "title": "No data", "insight": "No rows to visualize."}

    # Skills + the visualize-result skill specifically are the system prompt.
    system = _load_skills_as_prompt()

    sample = json.dumps({"columns": columns, "rows": rows[:50], "row_count": len(rows)}, default=str)
    user_msg = (
        f"# Original question\n{question}\n\n"
        f"# SQL used\n{sql}\n\n"
        f"# Result (sample, up to 50 rows)\n{sample}\n\n"
        "Follow the visualize-result skill. Output ONLY the single JSON object — "
        "chart_type / x / y / color / orientation / title / insight. No commentary."
    )
    raw = _chat([{"role": "system", "content": system},
                 {"role": "user", "content": user_msg}], max_tokens=400)

    # Tolerant JSON parse — strip fences, find first {...} block
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    text = m.group(0) if m else raw
    try:
        spec = json.loads(text)
    except json.JSONDecodeError:
        spec = {}

    # Backfill defaults so the UI never crashes on malformed output
    return {
        "chart_type": spec.get("chart_type", "table"),
        "x": spec.get("x"),
        "y": spec.get("y"),
        "color": spec.get("color"),
        "orientation": spec.get("orientation", "v"),
        "title": spec.get("title", question[:60]),
        "insight": spec.get("insight", ""),
    }


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or "Top 5 reps by sales this month"
    out = answer(q)
    print(f"\n💡 {out['explanation']}\n")
    if out.get("rows"):
        print(f"Rows: {out['row_count']}, attempts: {out['attempts']}")
        for r in out["rows"][:10]:
            print(f"  {r}")
    print(f"\nSQL: {out.get('sql','')}")
