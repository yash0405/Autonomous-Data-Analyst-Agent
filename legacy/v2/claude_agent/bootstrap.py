"""Plug-and-play bootstrap: point at any Postgres, generate the metadata
pack the agent needs.

Usage:
    # default: use the .env DSN, write to ./metadata_auto/, LLM-enrich descriptions
    python -m claude_agent.bootstrap

    # explicit DSN + output folder
    python -m claude_agent.bootstrap \
        --dsn 'postgresql+psycopg2://ro_user:pw@10.0.0.5:5432/prod_db' \
        --out metadata_clientX/

    # skip LLM (faster, but tables get generic descriptions)
    python -m claude_agent.bootstrap --no-llm

After running, point the agent at the new metadata in .env:
    METADATA_DIR=metadata_auto
    DATA_DICT_PATH=metadata_auto/data_dictionary.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine

load_dotenv()

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_STATUS_HINTS = ("status", "flag", "result", "decision", "verify", "approval",
                 "prospect", "type", "mode", "purpose")


def _dsn_from_env() -> str:
    if url := os.getenv("DATABASE_URL"):
        return url
    user = os.getenv("POSTGRES_USER", "ada")
    pw = os.getenv("POSTGRES_PASSWORD", "ada_pw")
    host = os.getenv("POSTGRES_HOST", "localhost")
    port = os.getenv("POSTGRES_PORT", "5433")
    db = os.getenv("POSTGRES_DB", "ada_db")
    return f"postgresql+psycopg2://{user}:{pw}@{host}:{port}/{db}"


def _looks_like_status_code(col_name: str, sql_type: str) -> bool:
    n = col_name.lower()
    return any(h in n for h in _STATUS_HINTS) and any(
        t in sql_type.upper() for t in ("INT", "NUMERIC", "BIGINT", "SMALLINT", "DOUBLE")
    )


def _keywords_from(table: str, columns: list[dict]) -> list[str]:
    """Tokenize table + column names into keyword candidates."""
    words: set[str] = set()
    for s in [table] + [c["name"] for c in columns]:
        for tok in re.split(r"[^a-z0-9]+", s.lower()):
            if tok and len(tok) > 2 and tok not in {
                "fk", "pk", "the", "and", "for", "with", "row", "col", "tbl", "id"
            }:
                words.add(tok)
    return sorted(words)[:25]


def _sample_rows(engine: Engine, table: str, n: int = 3) -> list[dict]:
    try:
        with engine.connect() as conn:
            res = conn.execute(text(f'SELECT * FROM "{table}" LIMIT {n}'))
            return [dict(r._mapping) for r in res]
    except Exception:
        return []


def _row_count(engine: Engine, table: str) -> int:
    try:
        with engine.connect() as conn:
            return int(conn.execute(text(f'SELECT COUNT(*) FROM "{table}"')).scalar() or 0)
    except Exception:
        return -1


def _foreign_keys(engine: Engine, table: str) -> list[dict]:
    insp = inspect(engine)
    out = []
    try:
        for fk in insp.get_foreign_keys(table, schema="public"):
            for src, dst in zip(fk["constrained_columns"], fk["referred_columns"]):
                out.append({
                    "column": src,
                    "references": f"{fk['referred_table']}.{dst}",
                    "relationship": "many-to-one",
                })
    except Exception:
        pass
    return out


# ---------------------------------------------------------------------------
# LLM enrichment (optional)
# ---------------------------------------------------------------------------

LLM_SYSTEM = """You are a senior data analyst documenting a database table for
downstream LLM agents. You receive: table name, column list with types, 3
sample rows, and a row count. Produce ONLY valid JSON with this exact shape:

{
  "description": "<one sentence: what this table holds>",
  "business_purpose": "<one sentence: what questions it answers>",
  "grain": "<one row per X>",
  "column_descriptions": {
    "<column_name>": "<one short clause describing the column>",
    ...
  },
  "common_user_questions": ["...", "...", "..."]
}

Rules:
- Every column in the input MUST appear in column_descriptions.
- Be specific. "User identifier" beats "An ID column".
- Output ONLY the JSON object. No markdown fences, no commentary, no <think>.
"""


def _llm_describe(table: str, columns: list[dict], samples: list[dict], rows: int) -> dict:
    """Returns the dict above. Empty dict on any failure (caller falls back)."""
    try:
        from .llm import chat
    except ImportError:
        return {}

    col_lines = [f"  - {c['name']} ({c['type']})" for c in columns]
    sample_str = json.dumps(samples[:3], default=str, indent=2)[:2000]
    user = (
        f"Table: {table}\nRow count: {rows}\n\nColumns:\n"
        + "\n".join(col_lines)
        + f"\n\nSample rows:\n{sample_str}"
    )
    raw = chat(
        [{"role": "system", "content": LLM_SYSTEM},
         {"role": "user", "content": user}],
        temperature=0.0,
        max_tokens=2048,
    )
    if not raw:
        return {}
    # Tolerate stray prose around the JSON
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}


# ---------------------------------------------------------------------------
# Bootstrap
# ---------------------------------------------------------------------------

def bootstrap(dsn: str, out: Path, use_llm: bool = True, sample_n: int = 3) -> None:
    print(f"[*] Connecting to {dsn.split('@')[-1] if '@' in dsn else dsn}")
    engine = create_engine(dsn, future=True, pool_pre_ping=True)

    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))

    insp = inspect(engine)
    tables = sorted(insp.get_table_names(schema="public"))
    if not tables:
        print("[!] No tables found in public schema. Nothing to bootstrap.")
        return

    print(f"[*] Found {len(tables)} table(s): {tables}")
    out.mkdir(parents=True, exist_ok=True)
    (out / "tables").mkdir(exist_ok=True)

    index_entries: list[dict] = []

    for table in tables:
        cols = insp.get_columns(table, schema="public")
        col_dicts = [{"name": c["name"], "type": str(c["type"])} for c in cols]
        pks = insp.get_pk_constraint(table, schema="public").get("constrained_columns") or []
        fks = _foreign_keys(engine, table)
        rows = _row_count(engine, table)
        samples = _sample_rows(engine, table, sample_n)

        # LLM enrichment (one call per table)
        enriched = _llm_describe(table, col_dicts, samples, rows) if use_llm else {}
        if use_llm:
            ok = "✓" if enriched else "✗ (fell back to generic)"
            print(f"  [{ok}] {table:25s} ({rows} rows, {len(cols)} cols) LLM enriched")
        else:
            print(f"  [-] {table:25s} ({rows} rows, {len(cols)} cols) no-llm mode")

        desc = enriched.get("description") or f"Auto-generated description for table {table}."
        bizp = enriched.get("business_purpose") or f"Queryable data from {table}."
        grain = enriched.get("grain") or f"one row per {table[:-1] if table.endswith('s') else table}"
        col_desc = enriched.get("column_descriptions") or {}
        common_qs = enriched.get("common_user_questions") or []

        # Build columns block
        columns_block = []
        for c in col_dicts:
            n = c["name"]
            columns_block.append({
                "name": n,
                "type": c["type"],
                "description": col_desc.get(n, f"Column {n}."),
                "jargon_aliases": [],
                "is_status_code": _looks_like_status_code(n, c["type"]),
                "needs_mapping": _looks_like_status_code(n, c["type"]),
            })

        table_yaml = {
            "table": table,
            "description": desc,
            "business_purpose": bizp,
            "grain": grain,
            "estimated_rows": rows,
            "primary_key": pks[0] if pks else None,
            "foreign_keys": fks,
            "columns": columns_block,
            "common_user_questions": common_qs,
            "join_recipes": [
                f"JOIN {fk['references'].split('.')[0]} ON "
                f"{fk['references']} = {table}.{fk['column']}"
                for fk in fks
            ],
        }

        with (out / "tables" / f"{table}.yaml").open("w") as f:
            yaml.safe_dump(table_yaml, f, sort_keys=False, default_flow_style=False, width=120)

        index_entries.append({
            "name": table,
            "file": f"tables/{table}.yaml",
            "grain": grain,
            "description": desc,
            "answers": bizp,
            "keywords": _keywords_from(table, col_dicts),
        })

    # index.yaml
    with (out / "index.yaml").open("w") as f:
        yaml.safe_dump({"tables": index_entries}, f, sort_keys=False, default_flow_style=False, width=120)

    # starter data_dictionary.json — empty but valid; user fills in real jargon
    starter = {
        "_comment": "Business jargon dictionary. Each entry maps a user phrase to a SQL fragment. Add entries here as you discover org-specific terms.",
        "_format": 'phrase: {synonyms: [...], sql_fragment: "...", applies_to: "<table>", description: "..."}',
        "_example": {
            "synonyms": ["example synonym 1", "example synonym 2"],
            "sql_fragment": "<your SQL fragment here>",
            "applies_to": "<table_name>",
            "description": "Delete this _example entry once you add real ones.",
        },
    }
    with (out / "data_dictionary.json").open("w") as f:
        json.dump(starter, f, indent=2)

    print(f"\n[✓] Bootstrap complete. Wrote:")
    print(f"    {out}/index.yaml")
    print(f"    {out}/tables/*.yaml  ({len(index_entries)} files)")
    print(f"    {out}/data_dictionary.json  (starter — fill in your domain jargon)")
    print("\n[*] To point the agent at this metadata, add to your .env:")
    print(f"    METADATA_DIR={out}")
    print(f"    DATA_DICT_PATH={out}/data_dictionary.json")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dsn", default=None, help="Postgres DSN (default: build from .env)")
    p.add_argument("--out", default="metadata_auto", help="Output folder (default: metadata_auto/)")
    p.add_argument("--no-llm", action="store_true", help="Skip LLM enrichment")
    p.add_argument("--sample-rows", type=int, default=3, help="Sample rows per table for LLM context")
    args = p.parse_args()

    dsn = args.dsn or _dsn_from_env()
    out = Path(args.out).resolve()
    bootstrap(dsn=dsn, out=out, use_llm=not args.no_llm, sample_n=args.sample_rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
