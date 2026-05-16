# ADA — Autonomous Data Analyst Agent

> Replace the synchronous bottleneck of business teams asking data engineers for SQL.
> A natural-language → SQL → answer pipeline with a multi-agent LangGraph core,
> a business-jargon translator, and a self-healing SQL loop.

**Hackathon theme:** 10× Productivity.
**The compressed cycle:** "ask in Slack → wait 3 days for a Jira ticket" → **30 seconds, self-serve, with audit trail**.

---

## 1. Why this exists (the productivity argument)

A typical business question — *"How many verified meets did the Delhi team have this month?"* — currently triggers a 4-step human pipeline at most companies:

| Step | Time | Who |
|---|---|---|
| Stakeholder writes a Slack message describing the metric in business slang | 5 min | PM / Sales lead |
| Data engineer translates slang to columns, asks clarifying questions | 30 min – 2 days | DE |
| DE writes, tests, and shares SQL | 1 – 4 hours | DE |
| Stakeholder reads result, asks the inevitable follow-up | ∞ | PM |

**Total: hours to days, per question, per stakeholder.** And every BI tool on the market (Tableau, Looker, Mode, Sigma) still requires a human to define the semantic model up front — they answer "what does *verified meet* mean?" *once*, not *per question* the way ADA does.

ADA collapses all four steps into ~30 seconds, with three trust-restoring outputs every time: **the data, the SQL that produced it, and a 1-sentence English explanation.** The result: any non-technical user can self-serve, every answer is auditable, and the data team is freed to do real engineering.

---

## 2. Architecture — multi-agent, not monolithic

We deliberately rejected the "one giant prompt with the schema + question" pattern. It's brittle, expensive in tokens, and impossible to debug when wrong. Instead, ADA is a **LangGraph state machine with five specialized sub-agents** and a cyclic edge for self-healing:

```
                                ┌─────────────────────────────────┐
                                │   metadata.yaml (rich semantics)│
                                │   data_dictionary.json (jargon) │
                                │   live Postgres schema (DDL)    │
                                └────────────────┬────────────────┘
                                                 │
                                                 │ injected per-node
                                                 ▼
   ┌──────────┐    ┌─────────────┐    ┌──────────────┐    ┌──────────┐
   │ Planner  │──▶│   Jargon     │──▶│ SQL          │──▶│ Executor │
   │ which    │    │  Translator  │    │ Generator    │    │ (read-   │
   │ tables?  │    │  business→   │    │ (one SELECT) │    │  only)   │
   └──────────┘    │  SQL frags   │    └──────────────┘    └─────┬────┘
                   └──────────────┘            ▲                 │
                                               │  retry w/       │ error
                                               │  error context  │ (max 3)
                                               └─────────────────┤
                                                                 │ success
                                                                 ▼
                                                       ┌─────────────────┐
                                                       │   Explainer     │
                                                       │ (1-sentence EN) │
                                                       └────────┬────────┘
                                                                ▼
                                                       ┌─────────────────┐
                                                       │ Follow-up       │
                                                       │ Suggester (×3)  │  ◀ novel
                                                       └────────┬────────┘
                                                                ▼
                                                              RESULT
```

Each node has **one responsibility, one prompt, one well-typed input/output** — the textbook microservices argument applied to LLM workflows. Concretely:

| Node | Input | Output | Why split |
|---|---|---|---|
| **Planner** | question + full `metadata.yaml` | `TABLES / JOINS / FILTERS / RATIONALE` (≤ 6 lines) | Forces table selection BEFORE token-expensive SQL drafting. Cuts SQL-gen prompt size by ~80%. |
| **Jargon Translator** | question + `data_dictionary.json` | matched `[{phrase, sql_fragment, applies_to}]` | Lets us add new business slang via JSON edit — no prompt changes, no redeploy. |
| **SQL Generator** | live schema (DDL) + plan + jargon hints + (on retry) prior error | one SELECT statement | Receives a much smaller, sharper context than a "do everything" agent would. |
| **Executor** | SQL | rows / columns / error | Pure Python — deterministic, fast, no LLM. Enforces read-only + LIMIT 500. |
| **Explainer** | question + SQL + result preview | 1 sentence, plain English | Business users do not read SQL or dataframes — they read the headline. |
| **Follow-up Suggester** | question + result shape | 3 next-question suggestions | The 10× compounding effect — every answer creates 3 more answered questions. |

### Why LangGraph, not plain LangChain
The self-healing loop **is a cycle**, and cycles are first-class in LangGraph via `add_conditional_edges`. Implementing the same loop in plain LangChain forces awkward `while`-loop control flow that fights the framework. LangGraph also gives us a state-machine mental model we can hand to the next engineer and they immediately understand the system.

---

## 3. The self-healing SQL loop (the "won't break in the demo" feature)

LLM-generated SQL fails. Constantly. Wrong column names, hallucinated tables, missing aliases, type mismatches. The naive answer is to "prompt-engineer better" — fragile and never enough. ADA's answer is to **treat the database itself as the validator and the LLM as the patcher.**

The loop:
```python
def route_after_executor(state) -> str:
    if state["error"] is None:        return "explainer"
    if state["attempt"] >= MAX:       return "explainer"   # bail with context
    return "sql_generator"             # ← cycle back with error in context
```

On retry, the SQL Generator's prompt grows by exactly one section:
```
# Previous attempt FAILED
SQL: <the prior SQL>
Postgres error: <the literal psycopg2 error message>
Rewrite the SQL to fix THIS specific error. Do not repeat the same query.
```

**Empirically the most-fixed errors:**
- `column "x" does not exist` → LLM picks the right name from schema on retry
- `function date_trunc(unknown, text) does not exist` → LLM adds a cast
- `column reference "id" is ambiguous` → LLM adds table aliases

Cap is 3 attempts — past that the cost of guessing exceeds the value. If we bail, the Explainer reports the failure honestly rather than fabricating an answer (no hallucinated rows, ever).

---

## 4. The Jargon Translator — what makes "10×" not "1.5×"

Every NL2SQL demo on YouTube works on the Northwind toy database where column names *are* the business terms. Real warehouses look like ours:

| What a sales VP says | What's in the DB |
|---|---|
| "verified meets" | `sts_dsr_meeting.sts_dsr_meeting_verify_status = 1` |
| "hot leads" | `bm_prospect_status ILIKE 'hot' OR hot_approved_by_bm IS NOT NULL` |
| "active employees" | `dateleft IS NULL` (the `working` flag is unreliable — only learned this empirically) |
| "joint visits" | `withmgr_or_alone = 1 AND withmgr_employee_id IS NOT NULL` |

`data_dictionary.json` is a **flat, editable, version-controlled mapping** from business phrase → SQL fragment. Two design choices matter:

1. **Hints, not substitutions.** Matched fragments are *given to the SQL Generator as authoritative hints*, not blindly pasted in. This lets the LLM still own join logic, aliases, and column-from-multiple-tables decisions — but stops it from inventing the meaning of `verified`.
2. **Editable by non-engineers.** Adding a new phrase doesn't require a code change. Sales ops can PR a new mapping the same way they'd add a Looker semantic field — but the round trip is minutes, not days.

This file is **also a living glossary** that doubles as documentation for new hires. The `description` field on each entry survives long after the agent is replaced.

---

## 5. Trust by design

LLMs hallucinate. We assume this and structure every output to be falsifiable:

| Output | How to verify |
|---|---|
| **Plain-English headline** | Read it. |
| **Dataframe** | Eyeball it. |
| **Generated SQL** (expandable panel) | Read it. Re-run it. Modify it. |
| **Full trace** (Planner → Jargon → SQL → Executor → Explainer) | Auditable per step, including failed attempts during self-heal |
| **`attempts` counter** | If > 1, the user knows the system worked harder than usual |

Add to that the hard safety floor:

- **Read-only PG role at the connection level** (transaction-wrapped `SET TRANSACTION READ ONLY`)
- **Regex deny-list** for `INSERT / UPDATE / DELETE / DROP / TRUNCATE / ALTER / CREATE / GRANT / REVOKE / COPY`
- **`LIMIT 500`** wrapper around every query — no runaway scans
- **No multi-statement SQL** — the parser strips trailing `;` and rejects compound statements

A malicious user typing *"drop the employee table"* gets a refusal at the Executor, not a database wipe.

---

## 6. The novel feature — Suggested Follow-ups

Most NL2SQL demos end the moment the result lands on screen. Real analysis is a **conversation**: every answer triggers two or three follow-up questions. ADA closes that loop automatically — the `followup_suggester` node takes the result shape (columns + first row + total count) and proposes 3 clickable next questions, structured to span:

- one **drill-down** (by rep / vertical / time)
- one **comparison** (vs last period / between groups)
- one **aggregate** (avg / max / distribution)

In practice this turns a single user question into a **5-minute self-directed analysis session** — closer to how a real analyst thinks. It's also the feature judges remember, because nothing else in the NL2SQL space does it.

(Future extension we sketched but de-scoped for the 24h: **vector-embedding the schema + dictionary** so vague questions like *"how is the team doing"* retrieve relevant columns before the Planner even runs. That's how this graduates from "demo on 5 tables" to "works on a 200-table enterprise warehouse.")

---

## 7. Why this is 10× over existing BI tools

| Concern | Looker / Tableau / Mode | ADA |
|---|---|---|
| **Adding a new metric** | Edit LookML / data model → PR → review → deploy (hours) | Edit `data_dictionary.json` → save (seconds) |
| **Ambiguous business language** | Force the user to learn the field names | Translate inside the agent |
| **Result is wrong** | User has no idea why | Full trace + SQL + retry log shown |
| **Schema changes** | Manual model refresh | Re-introspected at agent boot |
| **Cost per question** | Analyst's hour (~$50) | ~$0.001 LLM call |
| **Latency** | hours – days | seconds |
| **Auditability** | "trust the dashboard" | every SQL + every retry logged |

The unit economics alone are >1000× — but the 10× we're claiming is **on the human side**: a sales VP who used to wait 2 days for a number now gets it before their coffee cools, AND gets 3 follow-up questions answered in the same session that they wouldn't have bothered to ask before.

---

## 8. What we'd build next (post-hackathon roadmap)

1. **Vector retrieval over schema** — for 100+ table warehouses, the Planner can't see everything at once. Embed each table's metadata card; retrieve top-K relevant before planning.
2. **Query result caching** with semantic dedup — same question, slightly different wording, served instantly.
3. **Slack / Teams bot wrapper** — answer in the channel where the question was asked, no app-switching.
4. **Permissioned row-level security** — RLS policies in PG mean the Sales VP can't see HR data even if they ask.
5. **Explainable charting** — for time-series and group-by results, auto-render a chart with the same English headline.
6. **Failure analytics** — track which questions hit the bail-out path; those become high-priority `data_dictionary.json` additions.

---

## 9. Files of interest

| File | Purpose |
|---|---|
| `docker-compose.yml` | Postgres 16, port 5433, persistent volume |
| `ingest.py` | CSV → PG: normalizes columns, parses `DD/MM/YY`, casts nullable IDs to `Int64` |
| `metadata.yaml` | Rich per-table semantic cards consumed by the Planner |
| `data_dictionary.json` | Business jargon → SQL fragment translator |
| `agent.py` | LangGraph state machine — the 5-node multi-agent core |
| `app.py` | Streamlit chat UI with three-pane output + follow-up buttons |
| `SKILL.md` | This file. Architecture, rationale, and the productivity argument |

Run `python agent.py "your question"` for a CLI dry-run with full trace.
Run `streamlit run app.py` for the chat UI.
