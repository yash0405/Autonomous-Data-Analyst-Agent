# Scout — Autonomous Data Analyst

Natural-language → SQL → answer, in **9 Markdown skill files + 3 Python scripts (~250 lines)**.
User asks an English question → AI follows the skills → queries Postgres via Redash (read-only) → returns one-sentence answer + table + SQL + optional chart.

> **Submission = `.claude/` + `scripts/`.** `demo/` is a browser test harness for non-tech judges; it's not graded.

---

## Repo

```
.claude/
  agents/          data-analyst · data-visualizer · metadata-generator   (Copilot custom agents)
  skills/          9 SKILL.md files (1 orchestrator + 6 pipeline + 1 on-demand + 1 onboarding)
CLAUDE.md          Claude Code auto-loaded project instructions
scripts/
  run_sql.py       Redash REST API executor → JSON
  get_schema.py    Live DDL dump (via Redash)
  bootstrap_metadata.py   Non-interactive metadata generator
metadata/          index.yaml + per-table YAML docs
data_dictionary.json    Business jargon → SQL fragment
demo/              Streamlit harness (runner.py + app.py + README.md)
.env.example       Template; copy to .env and fill in 3 lines
requirements.txt   7 packages
```

---

## Pipeline

```
User question
  ▼  1. route-question      ← block DDL/DML, injection, PII, off-topic
  ▼  2. select-tables       ← pick 1-3 from metadata/index.yaml
  ▼  3. plan-query          ← 6-line CoT decomposition
  ▼  4. generate-sql        ← ONE PostgreSQL SELECT
  ▼  5. execute-sql         ← run via Redash; self-heal ≤ 3 retries
  ▼  6. summarize-result    ← 1-sentence answer + 3 follow-ups
  ▼  7. visualize-result    ← (on-demand) chart spec + analytical insight
```

---

## Setup (5 minutes)

### 1. Get the Redash API key
Redash → profile (top-right) → **Edit Profile** → **API Key** → Show → copy.

### 2. Find the Redash data source ID

**Method A (admin):** Redash → Settings → Data Sources → click your Postgres source → the URL ends with `/data_sources/<ID>`.

**Method B (anyone):**
```bash
curl -H "Authorization: Key YOUR_KEY" https://redash.your-org.com/api/data_sources
```
Pick the `id` of the right Postgres entry from the JSON list. **Use a dev/staging source for testing**, not prod-live.

### 3. Configure `.env`
```bash
cp .env.example .env
```
Edit `.env`:
```env
REDASH_URL=https://redash.your-org.com
REDASH_API_KEY=<from step 1>
REDASH_DATA_SOURCE_ID=<from step 2>
```
Optional (only for browser demo path): `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL`.

### 4. Install
```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
```

### 5. Run — pick one
```bash
streamlit run demo/app.py     # Path A — browser at http://localhost:8501
claude                        # Path B — Claude Code (auto-loads CLAUDE.md)
# Path C — VS Code Copilot: type @data-analyst <question>
```

For Path B/C **no LLM key is needed** — the AI loading the skills IS the LLM.

---

## Tables Scout already knows about

Metadata is curated for these **5 tables** (under `metadata/tables/`):

| Table | What it holds |
|---|---|
| `employee` | Master roster of IndiaMart employees |
| `iil_vertical` | Vertical ID → vertical name + active/inactive flag |
| `sts_dsr_call` | Records when any user updates a call disposition |
| `sts_dsr_meeting` | Records when a CSD executive updates a meeting on MERP |
| `sts_dsr_sales` | Records when an NSD executive updates a meeting on MERP |

> **Want more tables?** Open Scout in Claude Code / Copilot and say *"Set up the analyst for this database"* (or *"generate metadata for table X"*). The `generate-metadata` skill asks 5 short questions, samples rows from each chosen table, and writes the new `metadata/tables/<name>.yaml` + updates `metadata/index.yaml` — ~5 minutes for 5–10 tables.
>
> Non-interactive fallback: `python scripts/bootstrap_metadata.py --out metadata`.

---

## Safety — 5 layers

A write attempt has to pass all five. It can't.

1. `route-question` skill — blocks write **intent** in the user's question
2. `generate-sql` skill — instructed to NEVER emit non-SELECT (🛑 banner)
3. `CLAUDE.md` + every agent + every Stage-3/4/5 skill — 🛑 banner listing 12 forbidden keywords
4. `scripts/run_sql.py` — regex rejects anything not starting with `SELECT/WITH` and blocks `INSERT/UPDATE/DELETE/DROP/TRUNCATE/ALTER/CREATE/GRANT/REVOKE/COPY/VACUUM/REINDEX`
5. Redash data source's role permissions at the database level

Plus: 5-second statement timeout, hard 500-row cap.

---

## PII protection

Asking for any of these returns **only** *"This is PII information, we can't show — please ask the DB admin for such info."* — no SQL generated:

- Contact / mobile / phone number
- Email address
- Aadhaar card number
- PAN card
- Passport

Aggregate counts (*"how many users have a verified email?"*) are still allowed — only values are blocked.

---

## Visualization

After a successful query, click **📊 Visualize** in the browser. The `visualize-result` skill picks the best chart (bar / line / scatter / pie / histogram / KPI) and writes a one-sentence **analytical** insight (*"Top 3 reps make 38% of revenue — concentration risk"*, not *"this is a bar chart"*). Renders with Plotly Express.

---

## The 9 skills

| Skill | Role |
|---|---|
| `data-analyst` | Orchestrator — walks stages 1–6 |
| `route-question` | Guardrail: DDL/DML, injection, PII, off-topic |
| `select-tables` | Pick 1–3 tables via keyword match |
| `plan-query` | CoT decomposition |
| `generate-sql` | Write ONE PostgreSQL SELECT |
| `execute-sql` | Run via Redash + self-heal ≤ 3 |
| `summarize-result` | 1-sentence answer + 3 follow-ups |
| `visualize-result` | (On-demand) chart + insight |
| `generate-metadata` | Onboard any new DB |

All 9 are [agentskills.io](https://agentskills.io) spec-compliant.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `REDASH_URL is not set` | `cp .env.example .env` then edit |
| `401 Authorization failed` | Re-copy API key (Step 1) |
| `relation does not exist` | Wrong `REDASH_DATA_SOURCE_ID` — verify with Method B (Step 2) |
| `Redash job timed out` | Filter date range, or raise `REDASH_POLL_TIMEOUT_S` in `.env` |
| "Out of scope" on a real question | Rephrase using a domain noun (e.g. add "sales", "users", "table") |
| Streamlit port busy | `pkill -f streamlit` then re-run |

Trace every stage in the **🪜 Pipeline trace** expander in the UI.

---

## Stack

Postgres (via Redash REST API · read-only) · Python 3.10+ · An AI assistant (Claude Code / VS Code Copilot / Cursor / API). No LangChain. No LangGraph. No MCP. No FastAPI.



