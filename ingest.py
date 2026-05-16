"""
Ingest every CSV in ./data into Postgres.

- Normalizes column names: lowercase, strip, replace non-alphanumerics with `_`.
- Parses DD/MM/YY HH:MM dates into TIMESTAMP.
- Casts `*_id` columns with nulls to nullable Int64 (avoids the 1341.0 problem).
- Replaces existing tables on every run so re-ingesting is safe.

Usage:
    docker compose up -d
    python ingest.py
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

DATA_DIR = Path(__file__).parent / "data"
DATE_RE = re.compile(r"^\d{2}/\d{2}/\d{2}\s+\d{2}:\d{2}$")


def normalize_col(name: str) -> str:
    name = name.strip().lower()
    name = re.sub(r"[^a-z0-9]+", "_", name)
    return name.strip("_")


def looks_like_date_col(series: pd.Series, sample_size: int = 50) -> bool:
    sample = series.dropna().astype(str).head(sample_size)
    if sample.empty:
        return False
    hits = sample.map(lambda v: bool(DATE_RE.match(v))).sum()
    return hits / len(sample) >= 0.7


def coerce_types(df: pd.DataFrame) -> pd.DataFrame:
    for col in df.columns:
        s = df[col]
        if s.dtype == object and looks_like_date_col(s):
            df[col] = pd.to_datetime(s, format="%d/%m/%y %H:%M", errors="coerce", dayfirst=True)
            continue
        # Cast id-ish floats (e.g. 1341.0 from null-bearing int columns) to nullable Int64.
        if pd.api.types.is_float_dtype(s) and (col.endswith("_id") or col == "employeeid" or col == "managerid"):
            try:
                df[col] = s.astype("Int64")
            except (TypeError, ValueError):
                pass
    return df


def build_engine() -> Engine:
    load_dotenv()
    url = os.getenv("DATABASE_URL")
    if not url:
        user = os.getenv("POSTGRES_USER", "ada")
        pw = os.getenv("POSTGRES_PASSWORD", "ada_pw")
        host = os.getenv("POSTGRES_HOST", "localhost")
        port = os.getenv("POSTGRES_PORT", "5433")
        db = os.getenv("POSTGRES_DB", "ada_db")
        url = f"postgresql+psycopg2://{user}:{pw}@{host}:{port}/{db}"
    return create_engine(url, future=True)


def ingest_one(path: Path, engine: Engine) -> tuple[str, int, int]:
    table = normalize_col(path.stem)
    df = pd.read_csv(path, low_memory=False)
    df.columns = [normalize_col(c) for c in df.columns]
    df = coerce_types(df)
    df.to_sql(table, engine, if_exists="replace", index=False, chunksize=500, method="multi")
    return table, len(df), len(df.columns)


def main() -> int:
    if not DATA_DIR.exists():
        print(f"[!] {DATA_DIR} does not exist. Create it or symlink your CSV folder.", file=sys.stderr)
        return 1

    csvs = sorted(p for p in DATA_DIR.glob("*.csv") if not p.name.startswith("."))
    if not csvs:
        print(f"[!] No CSVs found in {DATA_DIR}", file=sys.stderr)
        return 1

    engine = build_engine()
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as e:
        print(f"[!] Cannot reach Postgres: {e}", file=sys.stderr)
        print("    Did you run `docker compose up -d`?", file=sys.stderr)
        return 2

    print(f"[*] Ingesting {len(csvs)} CSV(s) from {DATA_DIR}\n")
    summary = []
    for path in csvs:
        try:
            table, rows, cols = ingest_one(path, engine)
            summary.append((path.name, table, rows, cols, "OK"))
            print(f"  [OK]  {path.name:30s} -> {table:25s} rows={rows:>6}  cols={cols}")
        except Exception as e:
            summary.append((path.name, "-", 0, 0, f"FAIL: {e}"))
            print(f"  [ERR] {path.name}: {e}", file=sys.stderr)

    print("\n[*] Done. Tables in database:")
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='public' ORDER BY table_name"
        )).fetchall()
        for (t,) in rows:
            print(f"    - {t}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
