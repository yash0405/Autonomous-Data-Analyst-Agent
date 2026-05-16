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


def _load_metadata_as_prompt() -> str:
    """Inline metadata/index.yaml + every metadata/tables/*.yaml so the LLM
    has authoritative code maps without needing Bash to read them. These
    files are the SINGLE source of truth for column codes / patterns / FKs.
    """
    parts: list[str] = []
    idx = ROOT / "metadata" / "index.yaml"
    if idx.exists():
        parts.append(f"# metadata/index.yaml\n{idx.read_text()}")
    tables_dir = ROOT / "metadata" / "tables"
    if tables_dir.exists():
        for f in sorted(tables_dir.glob("*.yaml")):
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


def _get_schema() -> str:
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "get_schema.py")],
                       capture_output=True, text=True, timeout=15)
    return r.stdout


def answer(question: str) -> dict[str, Any]:
    """Run the 6-stage skill pipeline. Returns {explanation, sql, rows, columns, attempts, error, trace}."""
    trace: list[str] = []
    system = (
        _load_skills_as_prompt()
        + "\n\n" + _load_metadata_as_prompt()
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

    # Stage 6 — summarize-result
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


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or "Top 5 reps by sales this month"
    out = answer(q)
    print(f"\n💡 {out['explanation']}\n")
    if out.get("rows"):
        print(f"Rows: {out['row_count']}, attempts: {out['attempts']}")
        for r in out["rows"][:10]:
            print(f"  {r}")
    print(f"\nSQL: {out.get('sql','')}")
