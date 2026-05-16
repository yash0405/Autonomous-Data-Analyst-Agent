---
name: plan-query
description: Stage 3 of the data-analyst pipeline. Decomposes the user's question and the selected tables into a structured plan (TABLES / JOINS / FILTERS / AGGREGATION / EXPECTED_SHAPE / RATIONALE) before any SQL is written. This chain-of-thought separation materially improves accuracy on multi-table or multi-condition questions. Use this skill after select-tables and before generate-sql.
---

# Plan Query — Stage 3

Think before you type. Produce a SHORT structured plan that the SQL generator
follows. This is pure reasoning — no script call.

## Required output format

Plain text, exactly 7 lines, no commentary:

```
TABLES: <comma-separated table names>
JOINS: <one-line description of joins, or "none">
FILTERS: <plain-English filters the user implied>
AGGREGATION: <e.g. "count", "sum(price)", "group by vertical", or "none">
EXPECTED_SHAPE: <scalar | list:<n>cols | grouped:<groupby_col> | time-series>
UNCERTAINTY: <column names or values you had to assume, or "none">
RATIONALE: <one short sentence>
```

### EXPECTED_SHAPE values (machine-readable — pick exactly one)

| Value | Meaning |
|---|---|
| `scalar` | Single number (COUNT, SUM, AVG with no GROUP BY) |
| `list:<n>cols` | Flat list of rows, e.g. `list:2cols` |
| `grouped:<col>` | Aggregation grouped by a column, e.g. `grouped:vertical` |
| `time-series` | Values over time, grouped by date/week/month |

## Inputs you already have

- The user's question
- The list of tables + confidence from stage 2
- The fetched schema DDL (from `scripts/get_schema.py`)
- Any matched jargon from `data_dictionary.json` (if it exists)

## Column validation rule

Before writing the plan, **cross-check every column name you intend to use
against the schema DDL you received from stage 2.**

- If a column name exists in the schema → use it.
- If you cannot find the right column → write `<UNKNOWN:description>` as a
  placeholder (e.g. `<UNKNOWN:date column for meetings>`).
  Do NOT guess a plausible-sounding column name.
  The self-healing loop in stage 5 will surface the real name on error.

This replaces the old "write your best guess" guidance. Hallucinated column
names waste one retry attempt and delay the answer.

## Multi-step queries

If the question requires a CTE or subquery (e.g., "top 5 reps by calls, then
show their verified meet rate"), add optional lines:

```
STEP_2_TABLES: <tables for the second part>
STEP_2_AGGREGATION: <what the second part computes>
```

## What "good planning" looks like

**Question:** *"Average sale price for hot leads vs warm leads"*

```
TABLES: sts_dsr_sales
JOINS: none
FILTERS: bm_prospect_status IN ('hot', 'warm')
AGGREGATION: avg(sts_dsr_sales_price), group by bm_prospect_status
EXPECTED_SHAPE: grouped:bm_prospect_status
UNCERTAINTY: none
RATIONALE: Direct aggregation on a single fact table with a categorical split.
```

**Question:** *"Top 5 reps by name and their calls this week"*

```
TABLES: sts_dsr_call, employee
JOINS: sts_dsr_call.sts_dsr_call_by = employee.employeeid
FILTERS: sts_dsr_call_entrydate >= NOW() - INTERVAL '7 days'
AGGREGATION: count(*) per employeename, order by count DESC, LIMIT 5
EXPECTED_SHAPE: list:2cols
UNCERTAINTY: none
RATIONALE: Per-rep rollup over the last 7 days; join needed to surface names.
```

**Question with uncertainty:** *"Show me this quarter's revenue"*

```
TABLES: sts_dsr_sales
JOINS: none
FILTERS: <UNKNOWN:date column for sales> >= date_trunc('quarter', NOW())
AGGREGATION: sum(sts_dsr_sales_price)
EXPECTED_SHAPE: scalar
UNCERTAINTY: assumed sts_dsr_sales_entrydate as the date column — verify in schema
RATIONALE: Revenue aggregate for current quarter; date column name not confirmed.
```

## Rules

- Keep it to 7 lines (+ optional STEP_2 lines). The SQL generator reads the
  structure, not the prose.
- Use real column names from the schema DDL — or `<UNKNOWN:hint>` if unsure.
- Never invent a column name that "sounds right." If in doubt, flag it in
  UNCERTAINTY and let the heal loop correct it.
- If table selection confidence was "low" (from stage 2 output), note it in
  RATIONALE: *"low-confidence table selection — may need revision."*

## Hand-off

Pass the plan text verbatim to stage 4 (generate-sql).
