---
name: execute-sql
description: Stage 5 of the data-analyst pipeline. Executes the SQL produced in stage 4 against Postgres via the `scripts/run_sql.py` helper, captures the result or error, and on any error feeds the error back to generate-sql (stage 4) for up to 3 self-healing retries. Use this skill after generate-sql and before summarize-result.
---

# Execute SQL + Self-Heal — Stage 5

Run the SQL safely. If it fails, fix it and retry — up to 3 attempts total.

## Extracting the SQL from stage 4 output

Stage 4 wraps its output in `<sql>...</sql>` tags. Strip the tags before
running. If no tags are present, fall back to extracting the first
`SELECT` or `WITH` block from the raw text.

## How to run

**Preferred: write SQL to a temp file to avoid shell quoting issues.**

```bash
cat > /tmp/agent_query.sql << 'SQLEOF'
<your SQL here>
SQLEOF
python scripts/run_sql.py --file /tmp/agent_query.sql
```

This avoids shell-injection risk from SQL containing single quotes,
dollar signs, or backticks.

**Fallback (simple queries only):**

```bash
python scripts/run_sql.py "<sql with quotes escaped>"
```

Only use the inline form for simple queries with no string literals that
could break shell quoting.

### Output format (JSON on stdout)

```json
{
  "ok": true | false,
  "rows": [ {col: value, ...}, ... ],
  "columns": ["col1", "col2", ...],
  "row_count": N,
  "total_count": N | null,
  "truncated": true | false,
  "error": null | "Postgres error string"
}
```

(`total_count` is returned when `truncated=true` — the script runs a
`COUNT(*)` wrapper to give the true total. If the DB is large this adds
a small cost; it is still valuable for the UI.)

## The heal loop

```
attempt = 1
sql = <from stage 4>

while attempt <= 3:
    write sql → /tmp/agent_query.sql
    result = run python scripts/run_sql.py --file /tmp/agent_query.sql

    if result.ok:
        break  # success

    # Dedup guard: if the new SQL is identical to the prior SQL, skip
    # execution and go straight to the next attempt to avoid wasting a
    # retry on the same broken query.
    new_sql = invoke generate-sql with (plan + schema + question + prior_sql + error)
    if new_sql == sql:
        attempt += 1
        continue

    sql = new_sql
    attempt += 1

if not result.ok:
    proceed to stage 6 with error context
```

## Handling non-JSON output from run_sql.py

If `run_sql.py` exits non-zero or returns non-JSON output, treat it as:

```json
{ "ok": false, "error": "script error: <raw stderr>", "rows": [], "columns": [], "row_count": 0, "truncated": false }
```

Do NOT let a script crash silently pass as a success.

## Safety layers (already enforced by `run_sql.py` — you don't manage them)

| Layer | Enforced by |
|---|---|
| Regex: only `SELECT/WITH`, no DDL/DML keywords | `scripts/run_sql.py` |
| `SET TRANSACTION READ ONLY` | `scripts/run_sql.py` |
| `SET LOCAL statement_timeout = 5000` (5s) | `scripts/run_sql.py` |
| Hard cap `LIMIT 500` via wrapping subquery | `scripts/run_sql.py` |
| (Optional) DB role `analyst_ro` if configured | Postgres itself |

Even if you somehow generated a write query, the script refuses it. You don't
need to validate the SQL yourself — just run it and react to the result.

## Zero-row result

A query that returns `ok=true` with `row_count=0` is **a valid success** —
it means no data matched the filters. Pass it to stage 6 as-is.
Stage 6 has a specific template for the "no rows found" case.
Do NOT treat 0 rows as an error or retry.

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
- `truncated` flag + `total_count` (UI shows "showing first 500 of N rows")
- The number of attempts (1 = first try)
