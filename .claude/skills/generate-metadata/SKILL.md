---
name: generate-metadata
description: Interactively generate the `metadata/index.yaml` + `metadata/tables/*.yaml` documentation pack for any Postgres database, so the data-analyst agent can answer questions about it. Use this skill when a user says "set up the analyst for this database", "generate metadata", "document my tables", or is plugging the agent into a brand-new schema. The skill interviews the user about which tables to cover, samples data for grounding, and writes one YAML file per table plus a slim index — exactly the format `select-tables` and `plan-query` consume.
---

# Generate Metadata — onboarding skill

Walk the user through producing a clean `metadata/` pack for their Postgres
database. The output is consumed by `select-tables`, `plan-query`, and
`generate-sql` at query time — so a thoughtful metadata pack directly drives
agent accuracy.

> # 🛑 READ-ONLY ONLY
> This skill never modifies the database. It only reads schema metadata + a
> few sample rows via `scripts/run_sql.py` (which enforces SELECT-only).

## Step 1 — Interview the user (ask, don't assume)

Ask these questions, **one at a time**. Don't proceed until you get an answer.

1. **Which tables?** "All public-schema tables, or a specific list?"
   - If they say "all", get the list yourself:
     `python scripts/run_sql.py "SELECT table_name FROM information_schema.tables WHERE table_schema='public' ORDER BY 1"`
   - If they list names, validate each exists (run the same query and intersect).
2. **Sample real rows for grounding?** *(default: yes, 3 rows per table)*
   "Should I sample ~3 rows from each table so I can write accurate column
   descriptions? Yes is recommended — without samples I'm guessing from
   column names alone."
3. **Domain context?** "In one or two sentences, what is this database for?
   (e.g. 'IndiaMart DSR sales activity', 'e-commerce orders + inventory',
   'school student records'.) I'll use this to write better business
   descriptions."
4. **Jargon starter?** "Should I include 3–5 starter entries in
   `data_dictionary.json` based on common patterns I see? You can edit them
   later." (e.g. `"active users" → "deleted_at IS NULL"`)
5. **Output folder?** *(default: `metadata/`)* "Where should I write the YAML
   files? Default is `metadata/` (overwrites existing); pick a different
   folder if you want to keep both."

If the user just says "go ahead" or "use defaults", apply the defaults shown
above and proceed.

## Step 2 — Discover the schema (one cheap round-trip per table)

For each chosen table:

```bash
python scripts/get_schema.py <table_name>
```

That gives you table name + every column + type + nullability + row count.

If sampling was requested, also run:

```bash
python scripts/run_sql.py "SELECT * FROM <table_name> LIMIT 3"
```

Inspect the returned rows — they're your strongest signal for what each
column actually stores.

## Step 3 — For each table, write `metadata/tables/<table>.yaml`

Use this exact shape (the `select-tables` and `plan-query` skills expect it):

```yaml
table: <name>
description: <one sentence — what this table holds, derived from cols + samples>
business_purpose: <one sentence — what questions it answers>
grain: <"one row per X" — e.g. "one row per order line">
estimated_rows: <number from get_schema>
primary_key: <column name, or null if you can't tell>
foreign_keys:
  - column: <col>
    references: <other_table.col>
    relationship: many-to-one
columns:
  - name: <col>
    type: <pg type>
    description: <one short clause — be specific, not "An ID column">
    jargon_aliases: []
    is_status_code: <true if name has 'status'/'flag'/'result' AND type is numeric>
    needs_mapping: <same condition>
common_user_questions:
  - <3–5 plausible English questions a business user would ask>
join_recipes:
  - <one line per FK: "JOIN other_table o ON o.col = <name>.fk_col">
```

### Rules for high-quality column descriptions

- ✅ "Identifier of the salesperson who logged the call"
- ❌ "An ID column"
- ✅ "Coded status: 1 = verified, 0 = pending, 2 = rejected"
- ❌ "A status code"

When the sample rows show a clear pattern (e.g. all values are dates in
`YYYY-MM-DD` format, or a column has only 3 distinct integers), say so.

## Step 4 — Write `metadata/index.yaml`

Slim format — this is what `select-tables` loads on every question:

```yaml
tables:
  - name: <table>
    file: tables/<table>.yaml
    description: <copy from per-table description>
    answers: <copy from business_purpose>
    keywords: [<5–25 lowercase tokens drawn from table name + column names + domain context>]
```

The `keywords` list is THE most important field — it drives table routing.
Include real user-spoken terms (e.g. `verified`, `revenue`, `signups`) plus
technical column-name tokens.

## Step 5 — (If requested) seed `data_dictionary.json`

Look for common patterns in the schema and propose 3–5 starter entries:

| Pattern detected | Proposed entry |
|---|---|
| `deleted_at` / `is_deleted` column | `"active <thing>"` → `"deleted_at IS NULL"` |
| `created_at` / `*_date` timestamp | `"this week"` → `"<col> >= NOW() - INTERVAL '7 days'"` |
| Status column with values 1, 0 | `"completed"` / `"pending"` → `"<col> = 1"` / `"= 0"` |

Write them as a starter file with a `_comment` field saying the user should
review and edit.

## Step 6 — Report back to the user

After writing all files, summarize:

```
Generated metadata for <N> tables:
  ✓ metadata/index.yaml         (N entries, X total keywords)
  ✓ metadata/tables/*.yaml      (N files)
  ✓ data_dictionary.json        (M starter jargon entries — please review)

You can now ask the data-analyst questions about this database.
Try: "<one sample question synthesized from one of the tables>"
```

## Token / time budget

For ~10 tables this skill costs roughly one LLM "thinking round" per table.
For ≥ 50 tables, warn the user up front and offer to process them in batches
of 20.

## When NOT to use this skill

- The user already has working `metadata/` — they want a DIFFERENT skill
  (probably `data-analyst` to ask questions).
- The user wants an unattended bulk run (no questions) — they should use
  `python scripts/bootstrap_metadata.py` directly; this skill is the
  interactive, higher-quality alternative.
