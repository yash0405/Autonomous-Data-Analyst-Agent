#!/usr/bin/env python3
"""Dump the live database schema as compact DDL-style text.

Usage:
    python scripts/get_schema.py              # all public tables
    python scripts/get_schema.py employee     # just one table

Goes through the Redash REST API (same transport as run_sql.py) — there is
no direct Postgres connection. The AI agent feeds this output into its SQL
prompt so it's grounded in actual column names + types from production.
"""
from __future__ import annotations

import os
import sys
from typing import Iterable

from dotenv import load_dotenv

from run_sql import run as run_redash  # same module — Redash transport

load_dotenv()

# Comma-separated list of schemas the agent should see. Defaults cover the
# common cases (`public`) plus this deployment's actual home (`redash`).
DB_SCHEMAS = [s.strip() for s in os.getenv("DB_SCHEMAS", "public,redash").split(",") if s.strip()]


def _quote_list(items: Iterable[str]) -> str:
    return ", ".join("'" + str(x).replace("'", "''") + "'" for x in items)


def schema(only: list[str]) -> str:
    schemas_in = _quote_list(DB_SCHEMAS)
    # 1. List tables across the configured schemas (optionally filtered by name).
    if only:
        tbl_sql = (
            "SELECT table_schema, table_name FROM information_schema.tables "
            f"WHERE table_schema IN ({schemas_in}) AND table_name IN ({_quote_list(only)}) "
            "ORDER BY table_name"
        )
    else:
        tbl_sql = (
            "SELECT table_schema, table_name FROM information_schema.tables "
            f"WHERE table_schema IN ({schemas_in}) ORDER BY table_name"
        )
    res = run_redash(tbl_sql)
    if not res.get("ok"):
        return f"# ERROR fetching table list via Redash: {res.get('error')}"
    rows = res.get("rows", [])
    if not rows:
        return f"# (no tables found in schemas: {', '.join(DB_SCHEMAS)})"
    tables = [r["table_name"] for r in rows]

    # 2. Pull all columns for those tables in one round-trip.
    col_sql = (
        "SELECT table_name, column_name, data_type, is_nullable, ordinal_position "
        "FROM information_schema.columns "
        f"WHERE table_schema IN ({schemas_in}) AND table_name IN ({_quote_list(tables)}) "
        "ORDER BY table_name, ordinal_position"
    )
    cres = run_redash(col_sql)
    if not cres.get("ok"):
        return f"# ERROR fetching columns via Redash: {cres.get('error')}"

    by_table: dict[str, list[dict]] = {}
    for row in cres.get("rows", []):
        by_table.setdefault(row["table_name"], []).append(row)

    # 3. (Best-effort) row counts via a UNION ALL — cheap on Redash, one round-trip.
    count_sql = " UNION ALL ".join(
        f"SELECT '{t}' AS t, COUNT(*) AS n FROM \"{t}\"" for t in tables
    )
    counts: dict[str, int] = {}
    nres = run_redash(count_sql)
    if nres.get("ok"):
        for row in nres.get("rows", []):
            counts[row["t"]] = row["n"]

    lines: list[str] = []
    for t in tables:
        n = counts.get(t, "?")
        lines.append(f"TABLE {t}  (rows: {n})")
        for col in by_table.get(t, []):
            name = col["column_name"]
            dtype = col["data_type"]
            null_suffix = "" if col["is_nullable"] == "YES" else " NOT NULL"
            lines.append(f"  {name:30s} {dtype}{null_suffix}")
        lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    only = sys.argv[1:]
    print(schema(only))
