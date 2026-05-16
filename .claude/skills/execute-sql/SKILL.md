---
name: execute-sql
description: Stage 5 of the data-analyst pipeline. Executes the SQL produced in stage 4 against Postgres via the `scripts/run_sql.py` helper, captures the result or error, and on any error feeds the error back to generate-sql (stage 4) for up to 3 self-healing retries. Use this skill after generate-sql and before summarize-result.
---

# Execute SQL + Self-Heal — Stage 5

Run the SQL safely. If it fails, fix it and retry — up to 3 attempts total.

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
  "error": null | "Postgres error string"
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
    # error path
    invoke generate-sql skill with:
        - the same plan + schema + question
        - prior_sql = sql
        - prior_error = result.error
    sql = <new SQL from generate-sql>
    attempt += 1

if not result.ok:
    proceed to stage 6 with error message
```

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
- The number of attempts (1 = first try, your demo brag)
