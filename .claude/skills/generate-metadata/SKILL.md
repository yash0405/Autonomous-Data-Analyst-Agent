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

## Step 3 — One consolidated clarification (only what the user uniquely knows)

This step is **mandatory but minimal**. Send the user **one** clarification
message per table (at most two if they reply with partial answers). Do
NOT walk through every column — that wastes the user's time. Ask only
about the handful of columns whose meaning is **not derivable from the
schema, the samples, or basic domain conventions** — i.e. things only
the data owner would know.

### Decide what to ask (be selective)

Resolve as much as you can yourself first. Only escalate a column to
the user if it meets this bar:

> "I cannot tell what this column means from its name + distinct values
> + the domain context the user already gave in Step 1. Guessing here
> would corrupt the metadata."

Typical examples that DO meet the bar:
- Unfamiliar in-house acronym in the column name (`shl`, `tbro`, `pncr`)
- A column whose name suggests one thing but the distinct values clearly
  mean another (`redis_bucket` populated with business-type tokens)
- Low-cardinality codes with no master table and no human-readable labels
- Structured tokens whose format is obviously a convention (`{PoolGlid}`,
  `MERP-S%`) but whose semantics aren't documented anywhere accessible

Examples that do NOT meet the bar (resolve these yourself, don't ask):
- Standard timestamps (`created_at`, `*_date`, `updated_on`)
- Self-evident FK columns (`fk_employee_id`, `fk_iil_vertical_id`)
- Free-text or URL fields where the type + name already tell the story
- Anything you can confirm with one more `SELECT DISTINCT` call

### Before asking, pre-fetch the data

For each column you plan to ask about, run:

```bash
python scripts/run_sql.py "SELECT DISTINCT <col> FROM <table> WHERE <col> IS NOT NULL ORDER BY 1 LIMIT 30"
```

This gives the user concrete values to label, not abstract column names,
and often resolves the question for you without needing to ask at all.

### How to ask

Send **one** message that:
- Lists each truly-opaque column as a short bullet (name + type + the
  distinct values you pulled).
- Frames it as "this isn't derivable from the data — could you tell me…",
  not as a per-column survey.
- Caps the total at ~5 columns per table. If you have more than 5,
  prioritise the ones whose codes will most influence WHERE-clause SQL
  (status / type / flag columns); skip the rest and document them with
  `needs_mapping: true` + an observation-only description.

If the user replies with partial information, accept it and move on —
do not loop with a third round. Anything still unknown gets
`needs_mapping: true` and a description starting with
`"Meaning not confirmed by data owner — "` followed only by what is
observable from the data. Never invent expansions for abbreviations
or labels for codes.

### Failure modes this step exists to prevent

- ❌ Expanding an unknown abbreviation by analogy (e.g. "SHL → Secondary Hot Lead")
- ❌ Inventing English labels for short codes (e.g. "dhlGst → Data-Hotlead GST pipeline")
- ❌ Trusting a misleading column name when the values contradict it
- ❌ Marking a guess as "uncertain" inside the description and shipping
  anyway — uncertain content still flows into the agent's prompt context
  and biases generated SQL
- ❌ Going the other way and bombarding the user with per-column
  questions for things you could have resolved with one more SELECT

## Step 4 — For each table, write `metadata/tables/<table>.yaml`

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
- ✅ "Coded status: 1 = verified, 0 = pending, 2 = rejected" *(only with a mapping the user confirmed in Step 3 — never invented)*
- ❌ "A status code"
- ✅ "Meet-fix status: 1 = meeting scheduled, 0 = no meeting" *(after user confirmation)*
- ❌ "SHL trigger fired" *(SHL is an unverified abbreviation expansion)*

When the sample rows show a clear pattern (e.g. all values are dates in
`YYYY-MM-DD` format, or a column has only 3 distinct integers), say so.
If a code mapping or abbreviation expansion is **not** confirmed by Step 3,
do not invent one — write "Meaning not confirmed by data owner — " and
describe only what is observable from the data itself.

## Step 5 — Write `metadata/index.yaml`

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

## Step 6 — (If requested) seed `data_dictionary.json`

Look for common patterns in the schema and propose 3–5 starter entries:

| Pattern detected | Proposed entry |
|---|---|
| `deleted_at` / `is_deleted` column | `"active <thing>"` → `"deleted_at IS NULL"` |
| `created_at` / `*_date` timestamp | `"this week"` → `"<col> >= NOW() - INTERVAL '7 days'"` |
| Status column with values 1, 0 | `"completed"` / `"pending"` → `"<col> = 1"` / `"= 0"` |

Write them as a starter file with a `_comment` field saying the user should
review and edit.

## Step 7 — Report back to the user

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
