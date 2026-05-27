---
name: generate-sql
description: Stage 4 of the data-analyst pipeline. Writes ONE PostgreSQL SELECT statement that answers the user's question, given the schema, the plan, and the metadata code maps. Use this skill after plan-query produces a structured plan and before execute-sql runs the SQL. Also called by execute-sql to rewrite SQL on errors during the self-heal loop.
---

# Generate SQL — Stage 4

> # 🛑 READ-ONLY ONLY
> **NEVER emit `INSERT`, `UPDATE`, `DELETE`, `DROP`, `TRUNCATE`, `ALTER`,
> `CREATE`, `GRANT`, `REVOKE`, `COPY`, `VACUUM`, `REINDEX`.**
> **ONLY `SELECT` or `WITH` is allowed.** Every query you produce must start
> with `SELECT` or `WITH`. The executor (Stage 5) will reject anything else,
> but you must not even attempt it — produce read-only SQL by construction.

Produce ONE PostgreSQL SELECT (or WITH) statement. Nothing else.

## Inputs

- The user's question (verbatim)
- The plan from stage 3 (the 6-line decomposition)
- The schema DDL (from `scripts/get_schema.py <tables>`)
- **The per-table metadata file** `metadata/tables/<table>.yaml` for every
  table chosen in stage 2 — this is the AUTHORITATIVE source for column
  semantics: `code_map` (status / flag / result codes), `pattern_map`
  (LIKE-pattern columns), `sql_hint` (column-specific gotchas), and
  `foreign_keys` (join keys).
- Time-window phrases from `data_dictionary.json` (this week / this month /
  today / yesterday / last week / last month / this quarter)
- (On retry only) The previous SQL + the error string

## Output

```sql
SELECT ...
FROM ...
WHERE ...
```

No markdown fences. No commentary. No `<think>` blocks. Pure SQL.

## Hard rules

1. **SELECT-only.** Anything else is rejected by the executor.
2. **Trust the live schema for types.** If the metadata says a column is
   TEXT but the DDL says TIMESTAMP, the schema wins. Compare TIMESTAMP
   columns directly with `NOW()` and `INTERVAL` literals — do NOT wrap in
   `TO_TIMESTAMP`.
3. **Use the metadata's `code_map` verbatim** for every status / flag /
   result / verify / approval / decision / prospect column. Do NOT guess
   what an integer code means; if the table file says `9: Verified` then
   verified ⇒ `verify_status = 9`. If a column is flagged
   `needs_mapping: true` but has no `code_map` yet, surface that uncertainty
   in your SQL via a comment-free `IN (...)` of the codes the user named,
   and let the heal loop correct you.
4. **Match text case-insensitively — prefer `ILIKE`, not `LIKE`.** Stored
   string values may use inconsistent casing, so a case-sensitive `LIKE`
   pattern can silently match zero rows and under-count. Use `ILIKE` for any
   text pattern filter, taking the pattern itself from the column's
   `pattern_map` in the metadata. Use `=` only for values a `code_map`
   documents as exact-case codes.
5. **Don't assume flag/boolean encodings — read the `code_map`.** Status and
   flag columns are often non-obvious or inverted (e.g. "active" stored as
   `-1`, not `1`). Take every code value from the metadata `code_map`; never
   guess `1 = true / 0 = false`.
6. **Add `LIMIT 500`** unless the answer is a pure aggregate
   (`COUNT/SUM/AVG`).
7. **Qualify every column with a table alias** on joins.
8. **Prefer `COUNT(*) FILTER (WHERE ...)`** over correlated subqueries.
9. **Bound large tables.** When the metadata flags a table as large/slow,
   always constrain the scan with a date filter and/or `LIMIT` and avoid an
   unbounded `COUNT(*)` / full scan, or the query may hit the statement timeout.
10. **Resolve codes from metadata; don't always JOIN the lookup.** If the
   metadata marks a lookup/dimension table as not present in the live DB (or
   embeds its rows as a `code_map`), translate the name the user typed into its
   code(s) from that `code_map` and filter the fact column with an inline
   `IN (...)` — do NOT `JOIN` a table the metadata says isn't live. One
   business name may map to several codes; include all of them.

## Jargon — time windows only

`data_dictionary.json` now holds ONLY time-window helpers (`this week`,
`this month`, `today`, …). If the question contains one, copy the matching
`sql_fragment` verbatim and substitute `{column}` with the relevant date
column from the chosen table (typically `*_entrydate`). Example:

```
"this week" → "{column} >= NOW() - INTERVAL '7 days'"
```

For a question like *"calls this week"*, your WHERE becomes
`sts_dsr_call_entrydate >= NOW() - INTERVAL '7 days'`.

For everything else (status codes, flags, joins, mode of meeting, etc.),
read the per-table metadata file — do NOT invent code values.

## On a retry (heal loop)

When `execute-sql` (stage 5) calls you back with an error, READ the error
carefully and fix exactly that problem. Common causes:

| Error | Likely cause |
|---|---|
| `operator does not exist: text = integer` | Compared a TEXT column to an integer. Re-check the schema; quote the literal or cast. |
| `function to_timestamp(timestamp without time zone, unknown) does not exist` | Wrapped an already-TIMESTAMP column with TO_TIMESTAMP. Remove the wrap. |
| `column ... does not exist` | Hallucinated column name. Re-read the live schema. |
| `relation ... does not exist` | Hallucinated table name — OR a lookup table the metadata marks as not-live; in that case resolve its codes inline from the `code_map` instead of joining. |
| `division by zero` | Add a `NULLIF(denominator, 0)` guard. |
| A text `LIKE`/`ILIKE` filter returns 0 rows unexpectedly | Casing mismatch — switch to `ILIKE` (stored values may differ in case from your pattern). |
| Returns 0 rows when you expected some | Likely a wrong code value — re-read the table's `code_map`. |
| `canceling statement due to statement timeout` | Unbounded scan on a large table — add a date filter and/or `LIMIT` to bound it. |

Do NOT output the same SQL twice. If you cannot fix the error, output your
best attempt and let stage 5 give up gracefully.

## Hand-off

Pass the SQL to stage 5 (execute-sql).

---

## Design notes (for evaluators)

**Decision:** This skill is the largest of the 9 because it is the highest-
leverage one — every accuracy point in the eval traces back to a prompt rule
here. Three deliberate design choices:

1. **The schema is treated as authoritative, the metadata YAML as advisory.**
   When a column type in the live DDL disagrees with the YAML, the SQL is
   built from the DDL. This survives schema drift without manual sync.
2. **Jargon fragments are copied verbatim, not "translated".** When the
   dictionary says `verify_status = 1` for "verified meets", the SQL contains
   exactly that — the LLM is explicitly told not to reinterpret. This avoids
   the model second-guessing curated knowledge.
3. **The retry hints enumerate Postgres error categories.** Each common
   error (`text = integer`, hallucinated column, `TO_TIMESTAMP` on a
   timestamp column, division by zero) gets a specific fix instruction.
   This was tuned by running real eval failures and folding each new error
   into the table.

**Trade-off accepted:** Longer prompt (more tokens per attempt) in exchange
for higher first-try success rate (9/10 in the eval suite, no infinite
loops). The math: 1 extra LLM call avoided ≫ 100 extra prompt tokens.

**Ownership:** Solo author.
