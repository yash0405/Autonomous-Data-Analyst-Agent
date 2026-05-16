"""DB access layer — the ONLY module that talks to Postgres from this agent.

Design choices (vs. root agent.py):
  * Single read-only entry point: `execute_sql(query)` -> dict.
  * Defense-in-depth: regex guard + SET TRANSACTION READ ONLY + statement_timeout.
  * Uses `analyst_ro` role if PG_RO_PASSWORD is set; otherwise falls back to
    the ingest role (still safe — we force READ ONLY at the transaction level).
"""
from __future__ import annotations

import os
import re
from functools import lru_cache
from typing import Any

import pandas as pd
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

ROW_LIMIT = 500
STATEMENT_TIMEOUT_MS = 5000

_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE|COPY|VACUUM|REINDEX)\b",
    re.IGNORECASE,
)
_SELECT_OR_WITH = re.compile(r"^\s*(with|select)\b", re.IGNORECASE)


def _build_url() -> str:
    if url := os.getenv("DATABASE_URL"):
        return url
    # Prefer read-only role if configured.
    ro_pw = os.getenv("PG_RO_PASSWORD")
    if ro_pw:
        user, pw = "analyst_ro", ro_pw
    else:
        user = os.getenv("POSTGRES_USER", "ada")
        pw = os.getenv("POSTGRES_PASSWORD", "ada_pw")
    host = os.getenv("POSTGRES_HOST", "localhost")
    port = os.getenv("POSTGRES_PORT", "5433")
    db = os.getenv("POSTGRES_DB", "ada_db")
    return f"postgresql+psycopg2://{user}:{pw}@{host}:{port}/{db}"


@lru_cache(maxsize=1)
def engine() -> Engine:
    return create_engine(_build_url(), future=True, pool_pre_ping=True, pool_size=5)


def is_safe_select(sql: str) -> tuple[bool, str]:
    if not _SELECT_OR_WITH.match(sql):
        return False, "Only SELECT / WITH queries are allowed."
    if _FORBIDDEN.search(sql):
        return False, "DDL/DML keywords are not allowed."
    return True, ""


def execute_sql(sql: str) -> dict[str, Any]:
    """Run a SELECT/WITH query under a read-only transaction with row + time caps.

    Returns: {ok, rows, columns, row_count, truncated, error}
    """
    safe, why = is_safe_select(sql)
    if not safe:
        return {"ok": False, "error": why, "rows": [], "columns": [], "row_count": 0, "truncated": False}
    try:
        with engine().connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            conn.execute(text(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}"))
            # Wrap as subquery so we can enforce LIMIT even if the LLM forgot one.
            wrapped = f"SELECT * FROM ({sql}) _agent_sub LIMIT {ROW_LIMIT + 1}"
            result = conn.execute(text(wrapped))
            rows = [dict(r._mapping) for r in result]
            cols = list(result.keys())
        truncated = len(rows) > ROW_LIMIT
        if truncated:
            rows = rows[:ROW_LIMIT]
        return {
            "ok": True,
            "rows": rows,
            "columns": cols,
            "row_count": len(rows),
            "truncated": truncated,
            "error": None,
        }
    except SQLAlchemyError as e:
        msg = str(getattr(e, "orig", e)).strip()
        return {"ok": False, "error": msg, "rows": [], "columns": [], "row_count": 0, "truncated": False}


@lru_cache(maxsize=1)
def live_schema() -> str:
    """Compact DDL text for the SQL prompt (introspected from the live DB)."""
    insp = inspect(engine())
    lines: list[str] = []
    for table in sorted(insp.get_table_names(schema="public")):
        lines.append(f"TABLE {table} (")
        for c in insp.get_columns(table, schema="public"):
            lines.append(f"  {c['name']} {c['type']},")
        lines.append(")")
    return "\n".join(lines)


def to_dataframe(rows: list[dict], columns: list[str]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=columns or None)
