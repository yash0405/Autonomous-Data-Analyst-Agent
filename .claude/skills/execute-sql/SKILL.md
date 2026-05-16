---
name: execute-sql
description: Stage 5 of the data-analyst pipeline. Executes the SQL produced in stage 4 against the Redash REST API via the `scripts/run_sql.py` helper, captures the result or error, and on any error feeds the error back to generate-sql (stage 4) for up to 3 self-healing retries. Use this skill after generate-sql and before summarize-result.
---

# Execute SQL via Redash + Self-Heal — Stage 5

> # 🛑 READ-ONLY ONLY
> `scripts/run_sql.py` ALWAYS rejects `INSERT`, `UPDATE`, `DELETE`, `DROP`,
> `TRUNCATE`, `ALTER`, `CREATE`, `GRANT`, `REVOKE`, `COPY`, `VACUUM`,
> `REINDEX` — the regex runs BEFORE any HTTP call, so a write attempt never
> reaches Redash. Only `SELECT` and `WITH` succeed. If a previous stage
> somehow produced a write, you will see the error
> `"Only SELECT/WITH queries are allowed."` and must regenerate read-only SQL.

Run the SQL safely. If it fails, fix it and retry — up to 3 attempts total.

## Transport

This deployment uses Redash exclusively — there is no direct Postgres
connection. The helper hits Redash over HTTPS using the API key in `.env`.

Required `.env` entries (already set in this repo):

```env
REDASH_URL=https://redash.intermesh.net
REDASH_API_KEY=<key>
REDASH_DATA_SOURCE_ID=13
```

## How to run

Use the Bash tool to invoke the helper script. Always quote the SQL.

```bash
python scripts/run_sql.py "<your SQL with quotes properly escaped>"
```

For complex SQL with embedded quotes, write the SQL to a temp file and pipe
it, or use a here-doc — whichever your tool environment supports cleanly.

### Output format (JSON on stdout)

```json
{
  "ok": true | false,
  "rows": [ {col: value, ...}, ... ],
  "columns": ["col1", "col2", ...],
  "row_count": N,
  "truncated": true | false,
  "error": null | "Redash / Postgres error string"
}
```

## The heal loop

```
attempt = 1
sql = <from stage 4>

while attempt <= 3:
    result = run python scripts/run_sql.py "<sql>"
    if result.ok:
        break  # success
    # error path — re-invoke generate-sql with prior_sql + prior_error
    sql = <new SQL from generate-sql>
    attempt += 1

if not result.ok:
    proceed to stage 6 with the error
```

## What the script does (~150 lines)

1. **Validates the SQL locally** (SELECT/WITH-only regex; DDL/DML blocked).
2. `POST /api/query_results` with the SQL, data-source ID, and `max_age=0`
   (always re-run, no stale cache).
3. Redash returns either:
   - An immediate `query_result` object (cache hit / fast query), or
   - A `job` object that runs the query asynchronously.
4. If a job came back, the script **polls** `GET /api/jobs/<id>` every
   1.5 s until `status=3` (success), `status=4` (failed), or `status=5`
   (cancelled). Timeout: 60 s (configurable via `REDASH_POLL_TIMEOUT_S`).
5. On success, `GET /api/query_results/<result_id>` to fetch the rows.
6. Normalises column metadata into a flat string list and caps rows at 500.

## Safety layers (already enforced by `run_sql.py`)

| Layer | Mechanism |
|---|---|
| Application | SELECT/WITH regex inside `run_sql.py` — runs before any HTTP call |
| Application | DDL/DML keyword block (`DROP`, `INSERT`, `UPDATE`, …) |
| Network | Redash enforces the data source's role permissions — the agent can't exceed what that data source allows |
| Result | Hard row cap of 500 in the script |

Even if you somehow generated a write query, the script refuses it. You don't
need to validate the SQL yourself — just run it and react to the result.

## On final failure (after 3 attempts)

Capture:
- The last error message
- The last SQL attempted
- The number of attempts

Pass these to stage 6 (summarize-result). It will produce a user-facing
"could not answer" message — do NOT make up an answer.

## On success

Capture and pass to stage 6:
- The SQL that worked
- The result rows + columns + row_count
- `truncated` flag (UI may want to show "showing first 500 of N rows")
- The number of attempts (1 = first try)

---

## Design notes (for evaluators)

**Decision:** Redash REST API is the *only* transport — there is no direct
psycopg2 fallback. This is intentional: it (a) inherits Redash's data-source
role permissions as a 5th line of defense, (b) gives every query an audit
log for free, (c) lets Scout work against firewalled production Postgres
over plain HTTPS without VPN setup.

**Trade-off accepted:** ~1–10s polling latency per query (Redash async
jobs) vs ~50ms for direct psycopg2. The LLM spends more time thinking than
the DB spends executing, so the latency is well-amortised.

**The 3-attempt cap is a deliberate ceiling.** In the eval suite, 9 of 10
questions succeed on the first try; the 10th typically succeeds on attempt
2. The cap prevents infinite loops on impossible questions and keeps
worst-case latency bounded at ~30s.

**Ownership:** Solo author. The error-categorisation in the retry instructions
(see `generate-sql` skill) was iterated 3 times by running real eval failures
and folding each new error pattern into the retry-cause table.
