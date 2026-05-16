#!/usr/bin/env python3
"""Execute ONE read-only SQL statement against the Postgres in .env.

Usage:
    python scripts/run_sql.py "SELECT COUNT(*) FROM employee"

Output: JSON on stdout — {"ok": bool, "rows": [...], "columns": [...], "row_count": N, "truncated": bool, "error": str|None}

Safety (defense in depth):
  1. Application-level regex blocks anything not starting with SELECT/WITH and any DDL/DML keyword.
  2. Connection forces `SET TRANSACTION READ ONLY` + `statement_timeout = 5000`.
  3. Result is wrapped to enforce LIMIT 500.
"""
from __future__ import annotations
import json, os, re, sys
import psycopg2
import psycopg2.extras
from dotenv import load_dotenv

load_dotenv()

ROW_CAP = int(os.getenv("ROW_CAP", "500"))
TIMEOUT_MS = int(os.getenv("STATEMENT_TIMEOUT_MS", "5000"))

FORBIDDEN = re.compile(r"\b(INSERT|UPDATE|DELETE|DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE|COPY|VACUUM|REINDEX)\b", re.I)
SELECT_OR_WITH = re.compile(r"^\s*(with|select)\b", re.I)


def dsn() -> str:
    if u := os.getenv("DATABASE_URL"):
        return u
    return ("dbname=%s user=%s password=%s host=%s port=%s" % (
        os.getenv("POSTGRES_DB", "ada_db"),
        os.getenv("POSTGRES_USER", "ada"),
        os.getenv("POSTGRES_PASSWORD", "ada_pw"),
        os.getenv("POSTGRES_HOST", "localhost"),
        os.getenv("POSTGRES_PORT", "5433"),
    ))


def run(sql: str) -> dict:
    if not SELECT_OR_WITH.match(sql):
        return {"ok": False, "error": "Only SELECT/WITH queries are allowed.", "rows": [], "columns": [], "row_count": 0, "truncated": False}
    if FORBIDDEN.search(sql):
        return {"ok": False, "error": "DDL/DML keywords are not allowed.", "rows": [], "columns": [], "row_count": 0, "truncated": False}
    try:
        with psycopg2.connect(dsn()) as conn:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute(f"SET LOCAL statement_timeout = {TIMEOUT_MS}")
                cur.execute(f"SELECT * FROM ({sql.rstrip(';')}) _sub LIMIT {ROW_CAP + 1}")
                rows = [dict(r) for r in cur.fetchall()]
                cols = [d[0] for d in cur.description]
        truncated = len(rows) > ROW_CAP
        rows = rows[:ROW_CAP]
        # JSON-safe serialization for dates / decimals
        for r in rows:
            for k, v in list(r.items()):
                if hasattr(v, "isoformat"):
                    r[k] = v.isoformat()
                elif not isinstance(v, (str, int, float, bool, type(None), list, dict)):
                    r[k] = str(v)
        return {"ok": True, "rows": rows, "columns": cols, "row_count": len(rows), "truncated": truncated, "error": None}
    except Exception as e:
        return {"ok": False, "error": str(e)[:400], "rows": [], "columns": [], "row_count": 0, "truncated": False}


if __name__ == "__main__":
    sql = " ".join(sys.argv[1:]).strip()
    if not sql:
        print(json.dumps({"ok": False, "error": "No SQL provided. Usage: run_sql.py \"SELECT ...\""}))
        sys.exit(1)
    print(json.dumps(run(sql), indent=2, default=str))
