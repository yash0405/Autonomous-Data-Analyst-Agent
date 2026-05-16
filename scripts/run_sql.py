#!/usr/bin/env python3
"""Execute ONE read-only SQL statement via the Redash REST API.

This is the ONLY executor for the agent. It talks to Redash over HTTPS
using the API key in `.env` — there is no direct Postgres path.

Required .env entries:
    REDASH_URL=https://redash.your-org.com
    REDASH_API_KEY=<your personal API key>
    REDASH_DATA_SOURCE_ID=<numeric id of the Postgres data source>

Usage:
    python scripts/run_sql.py "SELECT COUNT(*) FROM employee"

Output JSON (stdout): {"ok", "rows", "columns", "row_count", "truncated", "error"}.

Safety: SELECT/WITH-only regex on the SQL string BEFORE it leaves this process.
Row cap and timeout are enforced by Redash itself plus a hard ROW_CAP truncation here.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time

import requests
from dotenv import load_dotenv

load_dotenv()

ROW_CAP = int(os.getenv("ROW_CAP", "500"))
POLL_TIMEOUT_S = int(os.getenv("REDASH_POLL_TIMEOUT_S", "60"))
POLL_INTERVAL_S = 1.5

FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|TRUNCATE|ALTER|CREATE|GRANT|REVOKE|COPY|VACUUM|REINDEX)\b",
    re.IGNORECASE,
)
SELECT_OR_WITH = re.compile(r"^\s*(with|select)\b", re.IGNORECASE)


def _err(msg: str) -> dict:
    return {"ok": False, "error": msg, "rows": [], "columns": [], "row_count": 0, "truncated": False}


def _redash_url() -> str:
    u = os.getenv("REDASH_URL", "").rstrip("/")
    if not u:
        raise RuntimeError("REDASH_URL is not set in .env")
    return u


def _headers() -> dict:
    key = os.getenv("REDASH_API_KEY", "")
    if not key:
        raise RuntimeError("REDASH_API_KEY is not set in .env")
    return {"Authorization": f"Key {key}", "Content-Type": "application/json"}


def _data_source_id() -> int:
    ds = os.getenv("REDASH_DATA_SOURCE_ID", "")
    if not ds:
        raise RuntimeError("REDASH_DATA_SOURCE_ID is not set in .env")
    return int(ds)


def _fetch_result(result_id: int) -> dict:
    """GET /api/query_results/<id> and shape it for the agent."""
    r = requests.get(
        f"{_redash_url()}/api/query_results/{result_id}",
        headers=_headers(), timeout=30,
    )
    r.raise_for_status()
    qr = r.json().get("query_result", {})
    data = qr.get("data", {})
    rows_raw = data.get("rows", []) or []
    cols_raw = data.get("columns", []) or []
    columns = [c.get("name") if isinstance(c, dict) else str(c) for c in cols_raw]
    truncated = len(rows_raw) > ROW_CAP
    rows = rows_raw[:ROW_CAP]
    for row in rows:
        for k, v in list(row.items()):
            if v is None or isinstance(v, (str, int, float, bool, list, dict)):
                continue
            row[k] = str(v)
    return {
        "ok": True, "error": None,
        "rows": rows, "columns": columns,
        "row_count": len(rows), "truncated": truncated,
    }


def run(sql: str) -> dict:
    if not SELECT_OR_WITH.match(sql):
        return _err("Only SELECT/WITH queries are allowed.")
    if FORBIDDEN.search(sql):
        return _err("DDL/DML keywords are not allowed.")

    try:
        url = _redash_url()
        headers = _headers()
        ds_id = _data_source_id()
    except RuntimeError as e:
        return _err(str(e))

    try:
        resp = requests.post(
            f"{url}/api/query_results",
            headers=headers, timeout=30,
            json={"query": sql, "data_source_id": ds_id, "max_age": 0},
        )
        resp.raise_for_status()
        body = resp.json()
    except requests.RequestException as e:
        return _err(f"Redash POST failed: {e}")

    if "query_result" in body:
        return _fetch_result(body["query_result"]["id"])

    job = body.get("job") or {}
    job_id = job.get("id")
    if not job_id:
        return _err(f"Unexpected Redash response: {json.dumps(body)[:300]}")

    # Poll the job. status: 1=queued, 2=started, 3=success, 4=failed, 5=cancelled.
    deadline = time.monotonic() + POLL_TIMEOUT_S
    while True:
        if time.monotonic() > deadline:
            return _err(f"Redash job timed out after {POLL_TIMEOUT_S}s.")
        try:
            jr = requests.get(f"{url}/api/jobs/{job_id}", headers=headers, timeout=15)
            jr.raise_for_status()
            j = jr.json().get("job", {})
        except requests.RequestException as e:
            return _err(f"Redash poll failed: {e}")

        status = j.get("status")
        if status == 3:  # success
            result_id = j.get("query_result_id") or j.get("result_id")
            if not result_id:
                return _err("Redash reported success but no result_id was returned.")
            return _fetch_result(result_id)
        if status in (4, 5):  # failed / cancelled
            return _err(f"Redash query failed: {(j.get('error') or '')[:300]}")
        time.sleep(POLL_INTERVAL_S)


if __name__ == "__main__":
    sql = " ".join(sys.argv[1:]).strip()
    if not sql:
        print(json.dumps(_err('No SQL provided. Usage: run_sql.py "SELECT ..."')))
        sys.exit(1)
    print(json.dumps(run(sql), indent=2, default=str))
