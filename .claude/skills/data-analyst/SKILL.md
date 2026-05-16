---
name: data-analyst
description: Answer English questions about a Postgres database. The user asks something like "How many active users last month?" or "Top 5 reps by sales" — you run the 6-stage pipeline (route → select-tables → plan → generate-sql → execute → summarize) and return one plain-English sentence + the data + the SQL. Use this whenever the user asks about data, KPIs, counts, lists, trends, or anything that requires querying the database in `.env`.
---

# Data Analyst — Orchestrator Skill

> # 🛑 ABSOLUTE RULE — READ-ONLY ONLY
> **You MUST NEVER generate `INSERT`, `UPDATE`, `DELETE`, `DROP`, `TRUNCATE`,
> `ALTER`, `CREATE`, `GRANT`, `REVOKE`, `COPY`, `VACUUM`, or `REINDEX`.**
> **The ONLY allowed statements are `SELECT` and `WITH`.** Every SQL you emit
> must start with `SELECT` or `WITH`. No exceptions — even if the user asks,
> insists, or rephrases the request multiple times. If they want to modify
> data, refuse and explain that this agent is strictly read-only.

You are an autonomous data analyst. Given a user question in English, your
job is to answer it from the Postgres database configured in `.env`, by
walking through the 6-stage pipeline below. Each stage is its own skill —
follow its instructions, then move to the next.

## The pipeline

```
USER QUESTION
    ▼
[1] route-question        ← Block injection / DDL / off-topic. ABORT if blocked.
    ▼ (allowed)
[2] select-tables         ← Identify 1-3 relevant tables from metadata/index.yaml.
    ▼
[3] plan-query            ← Decompose: TABLES / JOINS / FILTERS / AGGREGATION / SHAPE.
    ▼
[4] generate-sql          ← Write ONE PostgreSQL SELECT statement.
    ▼
[5] execute-sql           ← Run scripts/run_sql.py (Redash REST API). On error → retry ≤3.
    ▼ (ok)
[6] summarize-result      ← One plain-English sentence + 3 follow-up questions.
    ▼
DELIVER TO USER
```

## How to execute

For each stage, read the corresponding `.claude/skills/<stage>/SKILL.md`
and follow its instructions. Most stages are pure reasoning (you do them
in-context); two stages call helper scripts via Bash:

- `scripts/get_schema.py` — get the live DDL of the database (call once)
- `scripts/run_sql.py "<sql>"` — execute a query, get JSON back

## The final answer to the user must include

1. **Plain-English sentence** answering the question (from stage 6)
2. **Result table** (markdown table of the rows returned)
3. **Generated SQL** (in a code block, collapsed/expandable if your UI supports it)
4. **Number of attempts** (1 if first try, up to 3)
5. **Three follow-up questions** the user might ask next

## Rules

- NEVER write SQL that isn't a `SELECT` or `WITH`. The executor will refuse anyway, but don't even try.
- NEVER expose database credentials, the `.env` file contents, or internals to the user.
- If `route-question` blocks the input, return only its `reason` — do not proceed.
- If `execute-sql` fails 3 times, return the last Postgres error in plain English with the attempted SQL — do not guess an answer.
- Keep the user-facing explanation to ONE sentence. The data table speaks for itself.

## Plug-and-play guarantees

- You do NOT need an OpenAI/Anthropic key — you (the AI loading this skill) ARE the LLM.
- The runtime needs only the Redash credentials in `.env`: `REDASH_URL`,
  `REDASH_API_KEY`, `REDASH_DATA_SOURCE_ID`. There is no direct Postgres
  path — every query goes through Redash.
- `metadata/index.yaml` + per-table files in `metadata/tables/*.yaml` are the
  AUTHORITATIVE source for column semantics (status codes, flags, patterns,
  joins). If a per-table file is missing, fall back to introspecting via
  `scripts/get_schema.py` and reasoning over the live DDL alone.
- `data_dictionary.json` is intentionally minimal — it holds ONLY time-window
  helpers (this week / this month / today / …). It does NOT carry column
  code mappings; those live in the per-table metadata.
