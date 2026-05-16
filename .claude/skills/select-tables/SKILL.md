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
2. Tokenize the user's question (lowercase, alphanumeric words only).
   For each table, count how many question tokens appear in the table's
   `keywords` list — use **partial / stem matching** too:
   - "employees" matches keyword "employee"
   - "meetings" matches keyword "meeting"
   - "verified" matches keyword "verify" or "verification"
3. Add +2 to the score if the table name itself appears in the question.
4. Pick the top 1–3 tables by score.
   - If confidence is **low** (top score ≤ 1), expand to up to **5 tables**
     to reduce the chance of missing a relevant one.
5. If a question mentions a *person* word (rep, name, who, manager, employee,
   person) AND a fact-table is picked, ensure the `employee` (or equivalent
   person master) table is also selected for join purposes.

### Fallback (no metadata)

1. Run once: `python scripts/get_schema.py` → read all table names + columns.
2. Score each table by how many tokens from the question match its column
   names + table name (same stem-matching rules as above).
3. Pick the top 1–3 (up to 5 on low confidence).

## Confidence assessment

After scoring, assess confidence:

- **high** — top-scored table has score ≥ 3, clear winner
- **medium** — top score is 2, one or two plausible tables
- **low** — top score ≤ 1, or multiple tables tied — pick more tables and
  flag uncertainty for the planner

## Output

Return a **structured JSON object** — not just a list stored in working memory.
Pass this explicitly to the next stage:

```json
{
  "tables": ["employee", "sts_dsr_call"],
  "confidence": "high",
  "rationale": "question mentions 'reps' and 'calls' — call table + employee master for names"
}
```

No need to output to the user. Pass the object to stage 3 (plan-query) and
make the schema available to stages 3 and 4.

## Why this stage exists

Loading every table's full metadata into the SQL generator's context is
wasteful and noisy. By narrowing to 1–3 tables first, you give the SQL
generator a clear focus and save tokens.

## Edge cases

- **Zero matches**: fall back to including the two most-used fact tables
  (highest estimated row count in index.yaml) plus the canonical person
  master. Better to over-include than to answer "I don't know which table."
- **Ambiguous question** (multiple equally-relevant tables): include up to 5,
  set confidence to "low".
- **Domain alias in question**: e.g. "BM data" or "DSR records" — check
  the `description` and `answers` fields in index.yaml for matches, not
  just keywords.
- **Junction / bridge table needed**: if the question requires linking two
  non-adjacent tables (e.g. employee ↔ sales via a mapping table), include
  the bridge table even if it scores 0.

## Schema fetch — do this immediately after selecting tables

After selecting tables, fetch their DDL **once** and store the result.
Both `plan-query` (stage 3) and `generate-sql` (stage 4) will read from it —
do not call `get_schema.py` again in those stages.

```bash
python scripts/get_schema.py <table1> <table2> <table3>
```

If `get_schema.py` returns an error or empty output, **stop the pipeline**
and surface: *"Could not read the database schema. Check that the database
is reachable and credentials are correct."*
Do not proceed with empty schema — the downstream SQL generator will hallucinate.
