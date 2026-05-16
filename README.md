# Autonomous Data Analyst — a Skills-First Hackathon Submission

A natural-language data analyst that lives **entirely in 7 Markdown skill
files and 3 tiny Python scripts**. Drop it into any repository, point it at
any Postgres database, and any modern AI assistant becomes a working
business-intelligence analyst.

> **The submission is `.claude/` + `scripts/`.**
> A separate `demo/` folder provides a browser-based test harness so
> non-technical evaluators can verify the skills work without installing
> Claude Code or VS Code Copilot.

---

## What's in the repo

```
.
├── .claude/                                ← THE SUBMISSION (graded on its own merits)
│   ├── agents/
│   │   ├── data-analyst.agent.md           ← VS Code Copilot custom agent — answers questions
│   │   ├── data-visualizer.agent.md        ← VS Code Copilot custom agent — visualizes results
│   │   └── metadata-generator.agent.md     ← VS Code Copilot custom agent — onboards a NEW DB
│   └── skills/                             ← 9 skills (1 orchestrator + 6 pipeline stages + 1 on-demand + 1 onboarding)
│       ├── data-analyst/SKILL.md           ← Orchestrator: the entry point for any question
│       ├── route-question/SKILL.md         ← Stage 1: security guardrail
│       ├── select-tables/SKILL.md          ← Stage 2: pick 1-3 relevant tables
│       ├── plan-query/SKILL.md             ← Stage 3: CoT decomposition
│       ├── generate-sql/SKILL.md           ← Stage 4: write ONE PostgreSQL SELECT
│       ├── execute-sql/SKILL.md            ← Stage 5: run via Redash + self-heal up to 3 retries
│       ├── summarize-result/SKILL.md       ← Stage 6: 1-sentence answer + follow-ups
│       ├── visualize-result/SKILL.md       ← Stage 7 (on-demand): chart spec + insight
│       └── generate-metadata/SKILL.md      ← Onboarding: interactively document any new DB
│
├── CLAUDE.md                               ← Claude Code auto-loaded project instructions
│
├── scripts/                                ← The ONLY DB-touching code (~150 lines total)
│   ├── run_sql.py                          ← Execute one read-only SQL via Redash → JSON
│   ├── get_schema.py                       ← Dump the live DDL (via Redash)
│   └── bootstrap_metadata.py               ← One-time: introspect any DB → metadata pack
│
├── metadata/                               ← Curated table metadata (auto-generatable)
├── data_dictionary.json                    ← Business jargon → SQL fragment
│
├── demo/                                   ← TEST HARNESS (not the submission)
│   ├── runner.py                           ← Loads skills as LLM system prompt
│   ├── app.py                              ← Streamlit chat UI + Visualize button
│   └── README.md                           ← Explains why this folder exists
│
├── .env.example                            ← The ONLY config you need to edit
└── requirements.txt
```

---

## The 6-stage pipeline (lives entirely in `.claude/skills/`)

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
│ 2. select-tables                         │ ← reads metadata/index.yaml
│    Pick 1-3 relevant tables              │
└────────┬─────────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────────┐
│ 3. plan-query                            │ ← 6-line CoT decomposition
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
│ 5. execute-sql                           │ ← calls scripts/run_sql.py
│    READ-ONLY · 5s timeout · 500-row cap  │
│    On error → re-plan, retry ≤ 3×        │
└────────┬─────────────────────────────────┘
         │
         ▼
┌──────────────────────────────────────────┐
│ 6. summarize-result                      │ ← 1-sentence answer + table + follow-ups
└──────────────────────────────────────────┘
```

Read [.claude/skills/](.claude/skills/) to see the verbatim procedure each
stage follows. The system is ~600 lines of Markdown + ~150 lines of helper
scripts. That's it.

---

## How to test — THREE paths, pick whichever suits your environment

### Path A — Non-technical (just open a browser)

Best for judges who don't want to install Claude Code / Copilot.

```bash
# 1. Configure the database (only step you must do)
cp .env.example .env
# Edit .env — set POSTGRES_HOST / PORT / DB / USER / PASSWORD
# (Optional for the demo: also set OPENAI_API_KEY + OPENAI_BASE_URL if you want
#  the harness to drive the skills via an LLM gateway — see .env.example.)

# 2. Install deps
pip install -r requirements.txt

# 3. Start the harness
streamlit run demo/app.py
# Browser opens at http://localhost:8501 — type a question
```

The harness loads every `.claude/skills/*/SKILL.md` file as the LLM's system
prompt at runtime — the skills are still doing the work. See
[demo/README.md](demo/README.md) for the architecture diagram.

### Path B — Claude Code (the way the skills are designed for)

```bash
cp .env.example .env  # set POSTGRES_* fields
cd /path/to/this/repo
claude
# Then ask in the new session: "How many verified meets this week?"
```

Claude Code auto-loads `CLAUDE.md`, sees the data-analyst skill, walks the
pipeline. No LLM key needed — Claude IS the LLM.

### Path C — VS Code with Copilot Chat

```
@data-analyst How many active users last month?
```

Copilot loads `.claude/agents/data-analyst.agent.md` (the custom agent) which
references the skills.

---

## Plug into any Postgres (no curated metadata required)

The submission works on ANY schema:

```bash
# Point .env at your Postgres
# (Optional but recommended) Auto-generate starter metadata:
python scripts/bootstrap_metadata.py --out metadata
# (Optional) Add domain jargon to data_dictionary.json
```

If you skip the optional steps, the agent still works — it falls back to live
schema introspection (`scripts/get_schema.py`) and the AI's general knowledge.

## Two execution paths — direct or Redash (auto-detected)

| Path | When to use | Skill | Script |
|---|---|---|---|
| **Direct psycopg2** | DB host is reachable from the agent's environment | `execute-sql` | `scripts/run_sql.py` |
| **Redash API** | DB is firewalled / governance requires Redash audit logs | `execute-sql-redash` | `scripts/run_sql_redash.py` |

Configure Path B by setting these in `.env`:

```env
REDASH_URL=https://redash.your-org.com
REDASH_API_KEY=<your personal API key>
REDASH_DATA_SOURCE_ID=<numeric id of the Postgres data source>
```

If both `REDASH_URL` and `REDASH_API_KEY` are present, `demo/runner.py`
**auto-switches** to the Redash path. The two scripts share an identical
JSON output contract, so no other file changes are needed.

---

## Safety model (defense in depth)

Every layer is enforced inside `scripts/run_sql.py` — the AI cannot bypass it
because it's the only path to the database.

| Layer | Mechanism |
|---|---|
| Application | `route-question` skill rejects DDL/DML/injection/off-topic before any work |
| Application | `run_sql.py` regex rejects anything not starting with `SELECT`/`WITH` |
| Connection | `SET TRANSACTION READ ONLY` on every query |
| Connection | `SET LOCAL statement_timeout = 5000` (5-second kill) |
| Connection | Hard cap `LIMIT 500` via wrapping subquery |

---

## Why "skills-first" matters

Most NL-to-SQL agents are 1,000+ lines of Python orchestrating prompts.
Hard to read, hard to port, hard to trust.

This submission flips that:

- **The system IS the prompts.** 7 short Markdown files any AI can follow.
- **Total executable code:** 3 helper scripts (~150 lines), under 60 lines each.
- **The test harness** (`demo/`) is ~200 lines of optional glue so non-technical evaluators can verify the skills in a browser — explicitly NOT the graded artifact.

A judge can read the entire system in 10 minutes (7 skills × 1-2 min each)
and audit the safety in 30 seconds.

---

## For the video / PPT

The 60-second demo flow:

1. Show `.claude/skills/` — 7 Markdown files (the system).
2. Show `scripts/run_sql.py` — 70 lines, the only DB code.
3. Open browser to the harness, ask "How many verified meets this week?"
4. Point at the trace: each of the 6 stages fired in order.
5. Ask a malicious query (`DROP TABLE …`) — show route-question blocking it.
6. Point at `.env` — change one line, agent works on a totally different DB.

That's the entire pitch: **portable, auditable, plug-and-play.**

---

## Stack

- **Postgres** — any version, any host
- **Python 3.10+** — for the 3 helper scripts (psycopg2, dotenv, pyyaml)
- **An AI assistant** — Claude Code, VS Code Copilot, Cursor, etc. (Path A bundles its own LLM client for non-tech demos)

No LangChain. No LangGraph. No MCP server. No FastAPI. The skills + 3 scripts
+ your database are the entire system.
