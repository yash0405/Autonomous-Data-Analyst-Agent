---
name: generate-sql
description: Stage 4 of the data-analyst pipeline. Writes ONE PostgreSQL SELECT statement that answers the user's question, given the schema, plan, and jargon hints. Use this skill after plan-query produces a structured plan and before execute-sql runs the SQL. Also called by execute-sql to rewrite SQL on errors during the self-heal loop.
---

# Generate SQL — Stage 4

Produce ONE PostgreSQL SELECT (or WITH) statement. Nothing else.

## Inputs

- The user's question (verbatim)
- The plan from stage 3 (the 7-line decomposition)
- The schema DDL (from `scripts/get_schema.py <tables>`)
- Matched jargon hints from `data_dictionary.json` (if any apply)
- (On retry only) The previous SQL + the Postgres error string

## Output

Emit the SQL inside `<sql>` tags so the executor can parse it cleanly
even if your response contains any surrounding explanation:

```
<sql>
SELECT ...
FROM ...
WHERE ...
</sql>
```

No other text. No markdown fences. No `<think>` blocks. Just the tags + pure SQL.

## Hard rules

1. **SELECT-only.** Anything else is rejected by the executor.
2. **Trust the live schema.** If the metadata says a column is TEXT but the
   schema DDL says TIMESTAMP, **the schema wins.** Compare TIMESTAMP columns
   directly with `NOW()` and `INTERVAL` literals — do NOT wrap in `TO_TIMESTAMP`.
3. **Column type overrides — these are TEXT, not integers.**
   These apply to the current default schema; if `data_dictionary.json`
   lists different overrides for your DB, those take precedence:
   - `bm_prospect_status` ∈ {'hot', 'warm', 'cold', NULL}
   - `sts_dsr_sales_decision_flag` ∈ {'Y', 'N', NULL}
   - Any column whose sample value in the schema is a quoted string.
4. **Add `LIMIT 500`** unless:
   - The answer is a pure aggregate (`COUNT/SUM/AVG` with no `GROUP BY`), OR
   - The query uses a window function (ROW_NUMBER, RANK, DENSE_RANK) — in that
     case, wrap the window query in a subquery and apply `LIMIT N` outside:
     ```sql
     SELECT * FROM (
       SELECT *, ROW_NUMBER() OVER (PARTITION BY ... ORDER BY ...) AS rn
       FROM ...
     ) ranked
     WHERE rn = 1
     LIMIT 500;
     ```
5. **Qualify every column with a table alias** on joins.
6. **Prefer `COUNT(*) FILTER (WHERE ...)`** over correlated subqueries.
7. **`employee.dateleft IS NULL`** ⇒ active employee.
8. **NULL safety.** When filtering or comparing on a nullable column, use
   `IS NOT NULL` guards or `COALESCE` to avoid silently dropping rows.
   - Ratio queries: always `NULLIF(denominator, 0)` to prevent division by zero.
   - Aggregates on nullable columns: `COUNT(col)` (not `COUNT(*)`) if NULLs
     should be excluded.
9. **Reserved-word columns.** If a column or table name is a SQL reserved word
   (e.g. `order`, `group`, `user`), wrap it in double-quotes: `"order"`.

## Schema-specific overrides live in data_dictionary.json

To keep this skill schema-agnostic, column-type overrides and business-term
mappings belong in `data_dictionary.json`, not hardcoded here. If you're
deploying against a new DB, add your overrides there rather than editing this file.

## Jargon — use the dictionary verbatim

If `data_dictionary.json` has an entry whose phrase or synonym appears in the
question, copy its `sql_fragment` directly into your `WHERE` clause. Example:

```
"verified meets": { "sql_fragment": "sts_dsr_meeting_verify_status = 1" }
```

⇒ your WHERE includes `sts_dsr_meeting_verify_status = 1` verbatim.

## Plan UNCERTAINTY handling

If the plan from stage 3 contains `<UNKNOWN:hint>` placeholders, resolve them
using the schema DDL before writing SQL:
- Search the schema for a column that matches the hint description.
- Substitute the real column name.
- If no match found, pick the closest candidate and note it will be validated
  by the executor.

## On a retry (heal loop)

When `execute-sql` (stage 5) calls you back with an error, READ the error
carefully and fix exactly that problem. **Do not output the same SQL twice.**

| Postgres error | Likely cause | Fix |
|---|---|---|
| `operator does not exist: text = integer` | TEXT column compared to integer | Use string literal or cast |
| `function to_timestamp(timestamp without time zone, unknown) does not exist` | Wrapped an already-TIMESTAMP column | Remove `TO_TIMESTAMP`, compare directly |
| `column "x" does not exist` | Hallucinated or misspelled column | Check the live schema, use the closest real column |
| `relation "x" does not exist` | Hallucinated table | Check the schema |
| `division by zero` | Missing NULLIF guard | Add `NULLIF(denominator, 0)` |
| `column reference "x" is ambiguous` | Same column name in multiple joined tables | Add table alias prefix |
| `syntax error at or near "x"` | Reserved word used unquoted | Wrap in double-quotes |
| `could not determine data type of parameter` | Missing explicit CAST | Add `::type` cast |

If you cannot fix the error, output your best attempt and let stage 5 give up gracefully.

## Hand-off

Wrap the final SQL in `<sql>...</sql>` and pass to stage 5 (execute-sql).
