---
name: generate-sql
description: Stage 4 of the data-analyst pipeline. Writes ONE PostgreSQL SELECT statement that answers the user's question, given the schema, plan, and jargon hints. Use this skill after plan-query produces a structured plan and before execute-sql runs the SQL. Also called by execute-sql to rewrite SQL on errors during the self-heal loop.
---

# Generate SQL — Stage 4

Produce ONE PostgreSQL SELECT (or WITH) statement. Nothing else.

## Inputs

- The user's question (verbatim)
- The plan from stage 3 (the 6-line decomposition)
- The schema DDL (from `scripts/get_schema.py <tables>`)
- Matched jargon hints from `data_dictionary.json` (if any apply)
- (On retry only) The previous SQL + the Postgres error string

## Output

```sql
SELECT ...
FROM ...
WHERE ...
```

No markdown fences. No commentary. No `<think>` blocks. Pure SQL.

## Hard rules

1. **SELECT-only.** Anything else is rejected by the executor.
2. **Trust the live schema.** If the metadata says a column is TEXT but the
   schema DDL says TIMESTAMP, the schema wins. Compare TIMESTAMP columns
   directly with `NOW()` and `INTERVAL` literals — do NOT wrap in
   `TO_TIMESTAMP`.
3. **Status / flag / result / verify columns** are usually **coded INTEGERS**
   (e.g. `verify_status = 1` means verified). EXCEPTIONS — these are TEXT,
   compare with string literals:
   - `bm_prospect_status` ∈ {'hot', 'warm', 'cold', NULL}
   - `sts_dsr_sales_decision_flag` ∈ {'Y', 'N', NULL}
   - Any column whose sample row in the schema is text/string.
4. **Add `LIMIT 500`** unless the answer is a pure aggregate (`COUNT/SUM/AVG`).
5. **Qualify every column with a table alias** on joins.
6. **Prefer `COUNT(*) FILTER (WHERE ...)`** over correlated subqueries.
7. **`employee.dateleft IS NULL`** ⇒ active employee.

## Jargon — use the dictionary verbatim

If `data_dictionary.json` has an entry whose phrase or synonym appears in the
question, copy its `sql_fragment` directly into your `WHERE` clause. Don't
"translate" it. Example:

```
"verified meets": { "sql_fragment": "sts_dsr_meeting_verify_status = 1" }
```

⇒ your WHERE includes `sts_dsr_meeting_verify_status = 1` verbatim.

## On a retry (heal loop)

When `execute-sql` (stage 5) calls you back with an error, READ the error
carefully and fix exactly that problem. Common causes:

| Postgres error | Likely cause |
|---|---|
| `operator does not exist: text = integer` | Compared a TEXT column to an integer. Re-check the schema; use string literal or cast. |
| `function to_timestamp(timestamp without time zone, unknown) does not exist` | You wrapped an already-TIMESTAMP column with TO_TIMESTAMP. Remove the wrap and compare directly. |
| `column ... does not exist` | Hallucinated column name. Check the live schema, pick the closest real column. |
| `relation ... does not exist` | Hallucinated table name. Check the schema. |
| `division by zero` | Add a `NULLIF(denominator, 0)` guard. |

Do NOT output the same SQL twice. If you cannot fix the error, output your
best attempt and let stage 5 give up gracefully.

## Hand-off

Pass the SQL to stage 5 (execute-sql).
