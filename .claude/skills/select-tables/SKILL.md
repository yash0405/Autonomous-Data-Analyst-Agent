---
name: select-tables
description: Stage 2 of the data-analyst pipeline. Picks 1–3 database tables most relevant to the user's question, drastically narrowing the context for the SQL generator. Uses metadata/index.yaml if present; otherwise falls back to live schema introspection. Use this skill after route-question allows the input and before plan-query.
---

# Select Tables — Stage 2

Identify the small set of tables this question actually needs.

## Procedure

### If `metadata/index.yaml` exists (preferred)

1. Read `metadata/index.yaml`. Each entry has: `name`, `description`,
   `answers`, `keywords`.
2. For each table, count how many tokens from the user's question (lowercase,
   alphanumeric) appear in the `keywords` list. Add +2 to the score if the
   table name itself appears in the question.
3. Pick the top 1–3 tables by score.
4. If a question mentions a *person* word (rep, name, who, manager, employee,
   person) AND a fact-table is picked, ensure the `employee` (or equivalent
   person master) table is also selected for join purposes.

### Fallback (no metadata)

1. Run once: `python scripts/get_schema.py` → read all table names + columns.
2. Score each table by how many tokens from the question match its column
   names + table name.
3. Pick the top 1–3.

## Output

Return a JSON-ish object kept in your working memory:

```json
{
  "tables": ["employee", "sts_dsr_call"],
  "rationale": "question mentions 'reps' and 'calls' — call table + employee master for names"
}
```

Pass this to the next stage. No need to output to the user.

## Why this stage exists

Loading every table's full metadata into the SQL generator's context is
wasteful and noisy. By narrowing to 1–3 tables first, you give the SQL
generator a clear focus and save tokens.

## Edge cases

- **Zero matches**: fall back to including the largest fact-style table (highest row count) plus the canonical person master table if one exists. Better to over-include than answer "I don't know which table".
- **Ambiguous question** (multiple equally-relevant tables): include up to 3.
- **Cross-schema question** ("compare X across Y and Z"): may need all 3 of your slot picks.

## Hand-off to next stage

After selecting tables, immediately fetch their schema once via:

```bash
python scripts/get_schema.py <table1> <table2> <table3>
```

Store the output — both `plan-query` (stage 3) and `generate-sql` (stage 4)
will read from it.
