# Autonomous Data Analyst — a Skills-First Hackathon Submission

A natural-language data analyst that lives **entirely in 7 Markdown skill files
and 3 tiny Python scripts**. Drop it into any repository, point it at any
Postgres database, and any modern AI assistant (Claude Code, VS Code Copilot,
Cursor, etc.) becomes a working business-intelligence analyst.

> **No LLM API key required.** The AI loading the skills *is* the LLM.
> **No bundled data.** It works on whatever database is in your `.env`.
> **No orchestration code.** The skills tell the AI what to do, step by step.

---

## What's in the repo

```
.
├── .claude/
│   ├── agents/
│   │   └── data-analyst.agent.md     ← VS Code Copilot custom agent
│   └── skills/                        ← 7 skills (1 orchestrator + 6 stages)
│       ├── data-analyst/SKILL.md      ← Stage 0: orchestrator (the entry point)
│       ├── route-question/SKILL.md    ← Stage 1: security guardrail
│       ├── select-tables/SKILL.md     ← Stage 2: pick 1-3 relevant tables
│       ├── plan-query/SKILL.md        ← Stage 3: chain-of-thought decomposition
│       ├── generate-sql/SKILL.md      ← Stage 4: write ONE PostgreSQL SELECT
│       ├── execute-sql/SKILL.md       ← Stage 5: run + self-heal up to 3 retries
│       └── summarize-result/SKILL.md  ← Stage 6: 1-sentence answer + follow-ups
│
├── CLAUDE.md                          ← Claude Code auto-loaded project instructions
│
├── scripts/                           ← The ONLY executable code (~150 lines total)
│   ├── run_sql.py                     ← Execute one read-only SQL → JSON
│   ├── get_schema.py                  ← Dump the live DDL
│   └── bootstrap_metadata.py          ← One-time: introspect any DB → metadata pack
│
├── metadata/                          ← (Optional) curated table metadata
│   ├── index.yaml                     ← Slim entry point: keywords + descriptions
│   └── tables/*.yaml                  ← One file per table
├── data_dictionary.json               ← (Optional) business jargon → SQL fragment
│
├── docker-compose.yml                 ← (Optional) demo Postgres sandbox
├── ingest.py · data/ · data_synth/    ← (Optional) demo data for the sandbox
│
├── .env.example                       ← The ONLY config you need to edit
├── requirements.txt                   ← psycopg2, dotenv, pyyaml (+ pandas/sqlalchemy for demo ingest only)
│
└── legacy/                            ← Earlier prototypes (not used at runtime)
```

The entire submission is the 7 skill files. The 3 scripts exist only because
markdown can't open database connections. Everything else is optional sugar.

---

## The 6-stage pipeline

```
User question
     │
     ▼
┌──────────────────────────────────────────┐
│ 1. route-question                        │ ← regex-style judgment, no script
│    Block DDL/DML, injection, off-topic   │
└────────┬─────────────────────────────────┘
         │ allowed
         ▼
┌──────────────────────────────────────────┐
│ 2. select-tables                         │ ← read metadata/index.yaml (or live schema)
│    Pick 1-3 relevant tables              │
└────────┬─────────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────────┐
│ 3. plan-query                            │ ← CoT decomposition (6 lines)
│    TABLES/JOINS/FILTERS/AGG/SHAPE        │
└────────┬─────────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────────┐
│ 4. generate-sql                          │ ← ONE PostgreSQL SELECT
│    Schema-grounded + jargon-aware        │
└────────┬─────────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────────┐
│ 5. execute-sql                           │ ← `python scripts/run_sql.py "<sql>"`
│    READ-ONLY · 5s timeout · 500-row cap  │
│    On error → re-plan, retry ≤ 3×        │
└────────┬─────────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────────┐
│ 6. summarize-result                      │ ← 1-sentence answer + table + SQL + 3 follow-ups
│    Plain-English user-facing output      │
└──────────────────────────────────────────┘
```

Each stage has its own [SKILL.md](.claude/skills/) — the verbatim procedure
the AI follows. Read them in order to understand the entire system in 10
minutes.

---

## How a judge tests this (3 steps, ~5 minutes)

### Step 1. Configure the database

```bash
cp .env.example .env
# Edit .env — set POSTGRES_HOST / PORT / DB / USER / PASSWORD to point at YOUR Postgres.
```

That's it. No LLM key. No code changes. No further config.

### Step 2. Install minimal deps

```bash
pip install -r requirements.txt
```

Three packages: `psycopg2-binary`, `python-dotenv`, `PyYAML`. Pandas +
SQLAlchemy only needed if you want to use the optional CSV ingest path.

### Step 3. Use it

Open this repo in either tool:

**Claude Code** (recommended — auto-loads `CLAUDE.md`):
```bash
claude
# Then ask: "How many users last month?"
# Claude reads CLAUDE.md, follows the data-analyst skill, returns the answer.
```

**VS Code with Copilot Chat**:
```
@data-analyst How many users last month?
```
(The custom agent file is at `.claude/agents/data-analyst.agent.md`.)

The AI walks through all 6 stages, calls `scripts/run_sql.py` once or twice,
and returns a one-sentence answer + table + SQL + 3 follow-up questions.

---

## Plug into any database (no curated metadata? no problem)

This repo ships with a demo data dictionary and metadata for an IndiaMart-style
DSR schema. To use it on YOUR Postgres:

```bash
# 1. Point .env at your DB
# 2. (Optional but recommended) Auto-generate metadata for your schema:
python scripts/bootstrap_metadata.py --out metadata
# 3. (Optional) Add domain jargon to data_dictionary.json
```

If you skip steps 2 and 3, the agent still works — it falls back to live
schema introspection (`scripts/get_schema.py`) and the AI's general knowledge
of business terms. Accuracy is highest with all three layers, but each layer
is independent.

---

## Optional demo sandbox

For evaluators who want a working DB out of the box:

```bash
docker compose up -d              # Postgres 16 on port 5433
python ingest.py                  # Loads /data CSVs (or use data_synth/)
# Now .env points at the sandbox; skills work immediately.
```

The sandbox has 1,000 employees · 6,000 calls · 3,500 meetings · 2,000 sales
spread over 90 days, with referentially-consistent foreign keys.

---

## Safety model (defense in depth)

Every layer is enforced by `scripts/run_sql.py` — the AI can't bypass it
because it's the only path to the database.

| Layer | Mechanism |
|---|---|
| Application | `route-question` skill rejects DDL/DML/injection/off-topic before any work |
| Application | `run_sql.py` regex rejects anything not starting with `SELECT`/`WITH` |
| Connection | `SET TRANSACTION READ ONLY` on every query |
| Connection | `SET LOCAL statement_timeout = 5000` (5-second kill) |
| Connection | Hard cap `LIMIT 500` via wrapping subquery |
| (Optional) DB role | `analyst_ro` with `pg_read_all_data` + `default_transaction_read_only = on` |

A write attempt has to pass all of those. It can't.

---

## Why "skills-first" matters

Traditional NL-to-SQL agents are 1,000+ lines of orchestration code with a
prompt or two glued in. Hard to read, hard to port, hard to trust.

This repo flips that: the **system is the prompts**. 7 short Markdown files
that any AI can follow. Total executable code is ~150 lines across 3 scripts,
all under 60 lines each. A judge can:

- **Read the entire system in 10 minutes** (7 skills × 1-2 minutes each)
- **Audit safety in 30 seconds** (one regex + one connection-level setting)
- **Verify portability in 2 minutes** (change `.env`, re-ask)

That's the deliverable: a skills package any team can drop into any AI
assistant to instantly have a production-shaped data analyst.

---

## Submission contents (PPT / video reference)

- **`.claude/skills/`** — 7 SKILL.md files (the actual system)
- **`.claude/agents/data-analyst.agent.md`** — VS Code Copilot custom agent
- **`CLAUDE.md`** — Claude Code auto-load
- **`scripts/`** — 3 helper scripts (DB seam only)
- **`metadata/`** + **`data_dictionary.json`** — domain knowledge (auto-generatable for any DB)
- **`README.md`** — this file
- **`legacy/`** — earlier Python-pipeline implementations preserved for reference

---

## Stack

- **Postgres** — any version, any host
- **Python 3.10+** — for the 3 helper scripts
- **An AI assistant** — Claude Code, VS Code Copilot, Cursor, etc.

No LangChain. No LangGraph. No MCP server. No FastAPI. No Streamlit. Just
skills + 3 scripts + your database.
