# `claude_agent/` — developer notes

The Python package implementing the 6-agent pipeline. See the top-level
[README.md](../README.md) for the project overview and quick start; this file
is the engineering deep-dive.

## File map

| File | What it owns | Used by |
|---|---|---|
| [agent.py](agent.py) | Orchestrates the 6-agent pipeline. Contains `route()`, `_plan()`, `_generate_sql()`, `_explain()`, `_followups()` and the heal loop. | CLI entry, [app.py](app.py), [api.py](api.py) |
| [db.py](db.py) | The ONLY module that opens a Postgres connection. `execute_sql()`, `live_schema()`, `engine()` (cached). | [agent.py](agent.py), [api.py](api.py), [bootstrap.py](bootstrap.py), [generate_data.py](generate_data.py) |
| [llm.py](llm.py) | Thin OpenAI-compatible client. Strips Qwen `<think>` blocks. Retries on empty content. | every step that calls an LLM |
| [retrieval.py](retrieval.py) | Table selector (keyword overlap) + jargon matcher (substring). Pure Python — no LLM calls. Respects `METADATA_DIR` + `DATA_DICT_PATH` env vars. | [agent.py](agent.py) |
| [api.py](api.py) | FastAPI app. `POST /sql`, `GET /schema`, `GET /health`. Bearer-token auth via `API_TOKEN`. | run with `uvicorn claude_agent.api:app` |
| [app.py](app.py) | Streamlit chat UI. Live trace, auto-chart, attempt badge, retrieval chips. | `streamlit run claude_agent/app.py` |
| [bootstrap.py](bootstrap.py) | Plug-and-play metadata generator for any Postgres. CLI: `python -m claude_agent.bootstrap`. | one-time per new DB |
| [generate_data.py](generate_data.py) | Deterministic synthetic-data generator. Drops + reloads the DB. CLI: `python -m claude_agent.generate_data`. | re-seeding the demo DB |
| [eval.py](eval.py) | 10-question scoreboard. CLI: `python -m claude_agent.eval`. | regression check after prompt changes |
| [setup_readonly.sql](setup_readonly.sql) | Creates `analyst_ro` role with `pg_read_all_data` + RO transactions + 5s timeout. | one-time, recommended for prod |

## The 6 agents — code pointers

| # | Agent | Where in agent.py |
|---|---|---|
| 0 | Router / Guardrail | top-level `route()` function — pure regex |
| 1 | Table Selector | `pick_tables()` in [retrieval.py](retrieval.py) |
| 2 | Planner | `Agent._plan()` + `PLANNER_SYSTEM` |
| 3 | SQL Generator | `Agent._generate_sql()` + `SQL_SYSTEM` |
| 4 | Executor + Healer | `execute_sql()` in [db.py](db.py) + the `for attempt in range(MAX_REPAIR_ATTEMPTS)` loop in `Agent.run()` |
| 5 | Insight Summarizer | `Agent._explain()` + `Agent._followups()` |

Each has its own `.claude/skills/<name>/SKILL.md` documenting role, prompt, I/O, and tuning notes.

## Output shape (`Agent.run()` returns)

```python
{
    "question": str,
    "sql": str,
    "rows": list[dict],
    "columns": list[str],
    "row_count": int,
    "explanation": str,
    "followups": list[str],        # 3 suggested next questions
    "attempts": int,                # how many SQL tries before success / bail
    "trace": list[str],             # human-readable log for the UI
    "error": str | None,
    "dataframe": pd.DataFrame,
    "tables_used": list[str],
    "jargon_matches": list[dict],
    "blocked": bool,                # True if Router rejected
}
```

Streamlit consumes this directly; FastAPI returns a JSON-safe subset.

## Caching

- `db.engine()` and `db.live_schema()` are `@lru_cache(maxsize=1)` → introspection runs once per process.
- `retrieval.load_index()`, `load_dictionary()`, `load_table_yaml()` are cached.
- Re-ingesting while the agent is running → cache is stale. Restart the process. `generate_data.py` calls `engine.cache_clear()` for you.

## Adding a new prompt rule

1. Edit `SQL_SYSTEM` in [agent.py](agent.py).
2. Keep total prompt under ~2 KB — every byte is `tokens × turns` cost.
3. Run `python -m claude_agent.eval` to confirm nothing regressed.

## Adding a new jargon term

1. Add an entry to `data_dictionary.json` with `synonyms`, `sql_fragment`, `applies_to`.
2. No code change needed — the substring matcher picks it up on next process restart.

## Adding a new table

1. Add an entry to `metadata/index.yaml` with `name`, `file`, `description`, `keywords`, `answers`.
2. Add `metadata/tables/<name>.yaml` with `columns`, `business_purpose`, `common_user_questions`, `join_recipes`.
3. Or for any database without curated metadata: just run `python -m claude_agent.bootstrap` and start over.

## Production-ization checklist

- [ ] Set `API_TOKEN` to something strong (current value is the hackathon default).
- [ ] Run `setup_readonly.sql` and switch the agent to `analyst_ro` via `PG_RO_PASSWORD`.
- [ ] Restrict the FastAPI CORS allowlist (currently `*`).
- [ ] Add Postgres indexes on `*_by`, `*_entrydate`, FK columns if querying >100K rows.
- [ ] Wire structured logging (currently `print()` + Streamlit traces).
- [ ] Add request-level rate limiting on `/sql` if exposed publicly.
