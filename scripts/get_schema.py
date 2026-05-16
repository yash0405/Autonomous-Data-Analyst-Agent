#!/usr/bin/env python3
"""Dump the live database schema as compact DDL-style text.

Usage:
    python scripts/get_schema.py              # all public tables
    python scripts/get_schema.py employee     # just one table

Output is plain text on stdout. The AI agent feeds this into its SQL prompt
so it's grounded in actual column names + types, not stale documentation.
"""
from __future__ import annotations
import os, sys
import psycopg2
from dotenv import load_dotenv

load_dotenv()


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


def schema(only: list[str]) -> str:
    with psycopg2.connect(dsn()) as conn, conn.cursor() as cur:
        if only:
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema='public' AND table_name = ANY(%s) ORDER BY 1",
                (only,),
            )
        else:
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema='public' ORDER BY 1"
            )
        tables = [r[0] for r in cur.fetchall()]
        lines = []
        for t in tables:
            cur.execute(
                "SELECT column_name, data_type, is_nullable "
                "FROM information_schema.columns "
                "WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position",
                (t,),
            )
            cols = cur.fetchall()
            cur.execute(f'SELECT COUNT(*) FROM "{t}"')
            n = cur.fetchone()[0]
            lines.append(f"TABLE {t}  (rows: {n})")
            for name, dtype, nullable in cols:
                lines.append(f"  {name:30s} {dtype}{'' if nullable=='YES' else ' NOT NULL'}")
            lines.append("")
        return "\n".join(lines)


if __name__ == "__main__":
    only = sys.argv[1:]
    print(schema(only))
