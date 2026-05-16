"""Self-eval: run 10 hand-picked questions, score the agent.

Scoring per question:
  + 1 if the agent produced any SQL
  + 1 if execution succeeded (no error)
  + 1 if the result has at least 1 row
  + 1 if expected_tokens ALL appear in the generated SQL (case-insensitive)
  + 1 if attempts == 1 (got it on the first try)

Max 5 per question; max 50 overall. Prints a scoreboard.

Run:
    python -m claude_agent.eval
"""
from __future__ import annotations

import time
from dotenv import load_dotenv

from .agent import Agent

load_dotenv()

CASES: list[dict] = [
    {
        "q": "How many verified meets did we have in the last 7 days?",
        "expect": ["verify_status", "sts_dsr_meeting"],
    },
    {
        "q": "List the top 5 reps by name and their number of calls this week",
        "expect": ["count", "sts_dsr_call", "employee", "join", "limit"],
    },
    {
        "q": "What percentage of meetings were virtual?",
        "expect": ["sts_dsr_meeting", "meeting_mode"],
    },
    {
        "q": "Show me joint visits this week with the manager's name",
        "expect": ["withmgr_or_alone", "= 2", "employee"],
    },
    {
        "q": "How many hot leads do we have right now?",
        "expect": ["sts_dsr_sales", "bm_prospect_status"],
    },
    {
        "q": "How many active employees do we have?",
        "expect": ["employee", "dateleft"],
    },
    {
        "q": "Top 3 verticals by number of active employees",
        "expect": ["iil_vertical", "employee", "fk_iil_vertical_id", "group by"],
    },
    {
        "q": "Total sales revenue by vertical last month",
        "expect": ["sts_dsr_sales", "sts_dsr_sales_price", "iil_vertical", "join"],
    },
    {
        "q": "What fraction of calls were connected?",
        "expect": ["sts_dsr_call", "sts_dsr_call_result"],
    },
    {
        "q": "Average sale price for hot leads vs warm leads",
        "expect": ["sts_dsr_sales", "bm_prospect_status", "avg", "sts_dsr_sales_price"],
    },
]


def score_case(agent: Agent, case: dict) -> dict:
    t0 = time.time()
    out = agent.run(case["q"])
    elapsed = time.time() - t0
    sql_lc = (out.get("sql") or "").lower()
    has_sql = bool(out.get("sql"))
    no_error = out.get("error") is None
    has_rows = out.get("row_count", 0) > 0
    tokens_ok = all(t.lower() in sql_lc for t in case["expect"])
    first_try = out.get("attempts", 99) == 1
    score = sum([has_sql, no_error, has_rows, tokens_ok, first_try])
    return {
        "q": case["q"],
        "score": score,
        "has_sql": has_sql,
        "no_error": no_error,
        "has_rows": has_rows,
        "tokens_ok": tokens_ok,
        "first_try": first_try,
        "attempts": out.get("attempts", 0),
        "row_count": out.get("row_count", 0),
        "elapsed_s": round(elapsed, 1),
        "error": out.get("error"),
        "sql": out.get("sql", ""),
    }


def main() -> None:
    agent = Agent()
    results = []
    print(f"{'#':>2}  {'score':<5}  {'att':<3}  {'rows':<5}  {'sec':<4}  question")
    print("-" * 100)
    for i, case in enumerate(CASES, 1):
        r = score_case(agent, case)
        results.append(r)
        flag = " ".join([
            "S" if r["has_sql"] else "-",
            "E" if r["no_error"] else "-",
            "R" if r["has_rows"] else "-",
            "T" if r["tokens_ok"] else "-",
            "F" if r["first_try"] else "-",
        ])
        print(f"{i:>2}  {r['score']}/5 {flag}  {r['attempts']:<3}  {r['row_count']:<5}  "
              f"{r['elapsed_s']:<4}  {r['q'][:70]}")

    total = sum(r["score"] for r in results)
    max_total = 5 * len(CASES)
    print("-" * 100)
    print(f"TOTAL: {total} / {max_total}   ({100*total/max_total:.0f}%)")
    fails = [r for r in results if r["score"] < 4]
    if fails:
        print("\nFailures / partials:")
        for r in fails:
            print(f"  • {r['q']}\n      attempts={r['attempts']} rows={r['row_count']} "
                  f"err={(r['error'] or '')[:100]}\n      sql: {r['sql'][:160]}")


if __name__ == "__main__":
    main()
