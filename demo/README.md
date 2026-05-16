# `demo/` — test harness for non-technical evaluators

> **This folder is NOT the hackathon submission.**
> The submission is `.claude/skills/` (7 skill files) + `.claude/agents/data-analyst.agent.md` + `scripts/` (3 helper scripts).
>
> This folder exists for ONE reason: judges who don't have Claude Code or VS Code Copilot installed need a way to verify the skills work. A web browser is the lowest-common-denominator interface.

## What's inside

| File | Lines | Purpose |
|---|---:|---|
| `runner.py` | ~110 | Loads ALL skill files in `.claude/skills/` as the LLM's system prompt, calls the LLM, executes any SQL it generates via `scripts/run_sql.py`, retries on errors. The Python is JUST plumbing — the skills are doing the actual reasoning. |
| `app.py` | ~90 | Streamlit chat UI on top of `runner.py`. |

## How it relates to the submission

```
┌────────────────────────────────────────────────────────────┐
│  THE SUBMISSION (judged on its own merits)                 │
│                                                            │
│  .claude/skills/*/SKILL.md      ← the actual system        │
│  .claude/agents/*.agent.md      ← VS Code Copilot agent    │
│  CLAUDE.md                      ← Claude Code auto-load    │
│  scripts/*.py                   ← DB seam only             │
│                                                            │
│  ↑                                                         │
│  │ Skills loaded as system prompt                          │
│  │                                                         │
└──┼────────────────────────────────────────────────────────┘
   │
┌──┴────────────────────────────────────────────────────────┐
│  demo/  (this folder — TEST HARNESS, not graded)          │
│                                                            │
│  runner.py  → reads the SKILL.md files at runtime         │
│  app.py     → Streamlit chat surface                       │
│                                                            │
└────────────────────────────────────────────────────────────┘
```

The runner reads the SKILL.md files verbatim and sends them to the LLM as
the system prompt. So the skills are still doing the work — Python just
provides the LLM connection and the SQL-execution bash call.

## Running the harness

```bash
# From the repo root:
pip install -r requirements.txt
streamlit run demo/app.py
# Browser opens to http://localhost:8501
```

Then a non-technical user types a question in the chat input and gets:
- Plain-English one-sentence answer
- Table of results
- The SQL the AI generated
- Trace of which skills fired

## Why this isn't the submission

- The submission is portable to ANY AI assistant (Claude Code, Copilot, Cursor, future tools). The harness is tied to one LLM provider.
- The submission is read-once-understand-everything. The harness is glue you'd replace per environment.
- The submission has zero Python orchestration. The harness has minimal Python orchestration so a browser can talk to the skills.

Think of `demo/` as the "evaluation kiosk" at a museum: it lets visitors see
the exhibit. The exhibit itself is `.claude/`.
