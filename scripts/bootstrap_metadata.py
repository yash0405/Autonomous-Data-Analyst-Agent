#!/usr/bin/env python3
"""One-time setup for ANY Postgres database.

Introspects every table in the public schema and writes:
  metadata/index.yaml         — slim entry point (keywords + descriptions)
  metadata/tables/<name>.yaml — per-table column docs (one file each)
  data_dictionary.json        — empty starter dict (you fill in jargon later)

Usage:
    python scripts/bootstrap_metadata.py
    python scripts/bootstrap_metadata.py --out metadata_clientX

The output is intentionally lightweight (no LLM enrichment) so it works in any
environment without API keys. The AI agent will still answer questions even
with this minimal metadata — the live schema introspection is the authoritative
source. Metadata just improves accuracy by routing the agent to relevant tables.
"""
from __future__ import annotations
import argparse, json, os, re, sys
from pathlib import Path
import psycopg2
import yaml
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


def keywords_from(table: str, cols: list[str]) -> list[str]:
    words: set[str] = set()
    for s in [table] + cols:
        for tok in re.split(r"[^a-z0-9]+", s.lower()):
            if tok and len(tok) > 2 and tok not in {"fk", "pk", "the", "and", "row", "col", "tbl", "id"}:
                words.add(tok)
    return sorted(words)[:25]


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="metadata", help="Output dir (default: ./metadata)")
    args = p.parse_args()
    out = Path(args.out)
    (out / "tables").mkdir(parents=True, exist_ok=True)

    with psycopg2.connect(dsn()) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='public' ORDER BY 1"
        )
        tables = [r[0] for r in cur.fetchall()]
        if not tables:
            print("[!] No tables in public schema.", file=sys.stderr)
            return 1

        index_entries: list[dict] = []
        for t in tables:
            cur.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position",
                (t,),
            )
            cols = cur.fetchall()
            cur.execute(f'SELECT COUNT(*) FROM "{t}"')
            row_count = cur.fetchone()[0]

            # Foreign keys
            cur.execute("""
                SELECT kcu.column_name, ccu.table_name, ccu.column_name
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu USING (constraint_name, table_schema)
                JOIN information_schema.constraint_column_usage ccu USING (constraint_name, table_schema)
                WHERE tc.constraint_type='FOREIGN KEY' AND tc.table_name=%s
            """, (t,))
            fks = [{"column": r[0], "references": f"{r[1]}.{r[2]}"} for r in cur.fetchall()]

            col_names = [c[0] for c in cols]
            table_yaml = {
                "table": t,
                "description": f"Table {t} from the public schema.",
                "estimated_rows": row_count,
                "foreign_keys": fks,
                "columns": [
                    {"name": c[0], "type": c[1], "description": f"Column {c[0]}."}
                    for c in cols
                ],
            }
            with (out / "tables" / f"{t}.yaml").open("w") as f:
                yaml.safe_dump(table_yaml, f, sort_keys=False, default_flow_style=False)

            index_entries.append({
                "name": t,
                "file": f"tables/{t}.yaml",
                "description": f"Table {t} ({row_count} rows, {len(cols)} columns).",
                "keywords": keywords_from(t, col_names),
            })
            print(f"  [✓] {t:30s}  rows={row_count:>7}  cols={len(cols)}")

    with (out / "index.yaml").open("w") as f:
        yaml.safe_dump({"tables": index_entries}, f, sort_keys=False, default_flow_style=False)

    # Starter (empty) jargon dictionary
    dict_path = out.parent / "data_dictionary.json" if args.out == "metadata" else out / "data_dictionary.json"
    if not dict_path.exists():
        dict_path.write_text(json.dumps({
            "_comment": "Add domain-specific jargon → SQL fragment mappings here. The agent works without entries, but they boost accuracy on jargon-heavy questions.",
            "_example": {
                "verified meets": {
                    "synonyms": ["verified meetings", "approved meets"],
                    "sql_fragment": "verify_status = 1",
                    "applies_to": "your_meeting_table"
                }
            }
        }, indent=2))
        print(f"  [+] starter dictionary at {dict_path}")

    print(f"\n[✓] Bootstrap complete → {out}/ ({len(tables)} table(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
