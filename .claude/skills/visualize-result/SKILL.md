---
name: visualize-result
description: On-demand Stage 7 of the data-analyst pipeline. Given the result rows + columns from a successful SQL execution, pick the BEST chart type (bar, line, scatter, pie, histogram, big-number) for that data and write a one-line analytical insight. Use this skill when the user clicks a "Visualize" button or explicitly asks for a chart / graph / plot of an existing result.
---

# Visualize Result — Stage 7 (on-demand)

Turn the data table from Stage 5 into a chart spec + a one-line insight.
This stage does NOT run automatically — it runs only when the user requests
visualization (button click or follow-up like "chart this").

## Inputs

- The user's original question (for context)
- The final SQL that produced the data
- The result rows (first 50) + columns + total row_count
- Column types inferred from the rows (string, number, date)

## Output (strict JSON, single object)

```json
{
  "chart_type": "bar" | "line" | "scatter" | "pie" | "histogram" | "kpi" | "table",
  "x": "<column name or null>",
  "y": "<column name or null>",
  "color": "<column name or null>",
  "orientation": "v" | "h",
  "title": "<≤ 60 chars, business-English>",
  "insight": "<one analytical sentence ≤ 30 words — what the data SAYS, not what the chart shows>"
}
```

Output ONLY that JSON object. No markdown fence, no commentary, no `<think>`.

## Chart-type decision rules (apply in order)

| Data shape | Chart | Notes |
|---|---|---|
| Exactly 1 row × 1 numeric column | `kpi` | A big-number tile. Set `y` to the numeric column. |
| 1 categorical + 1 numeric, ≤ 25 rows | `bar` | Horizontal (`orientation: "h"`) if labels are long; else vertical. |
| 1 date / time + 1 numeric, ≥ 5 rows | `line` | Use the date column as `x`. |
| 1 categorical + 1 numeric, ≤ 6 rows, values are PARTS OF A WHOLE | `pie` | Only if the numbers sum to something the user would naturally compare (shares, percentages). Default to `bar` if unsure. |
| 2 numeric columns | `scatter` | Use `color` for an optional categorical 3rd column. |
| 1 numeric column, many rows | `histogram` | Distribution analysis. |
| Anything else | `table` | If nothing else fits, fall back to showing the table — the harness will hide the chart panel. |

## Insight rules (≤ 30 words)

Describe what the **numbers say**, not what the chart looks like.

✅ Good
- "Top 3 reps generate 38% of monthly revenue — concentration risk."
- "Verified-meeting rate has climbed 22% over the last 30 days."
- "Sales are skewed left: 80% of deals are under ₹40K, but the top decile averages ₹2L."

❌ Bad
- "This is a bar chart showing reps and their revenue." *(describes the chart, not the data)*
- "The data is interesting." *(zero analytical content)*
- "Revenue varies by rep." *(trivially true, no number)*

Use real values from the result rows. Round large numbers (₹24,60,377 → ₹24.6 L).

## Examples

### Example A — top-5 list

**Question**: "Top 5 reps by sales this month"
**Rows**:
```json
[{"employeename": "Om Naik", "total_revenue": 2460377},
 {"employeename": "Ati Bali", "total_revenue": 2156763},
 {"employeename": "Dakshesh Trivedi", "total_revenue": 1713350},
 {"employeename": "Liam Luthra", "total_revenue": 1433181},
 {"employeename": "Geetika Merchant", "total_revenue": 1370586}]
```
**Output**:
```json
{"chart_type": "bar", "x": "employeename", "y": "total_revenue",
 "color": null, "orientation": "v",
 "title": "Top 5 reps by sales revenue this month",
 "insight": "Om Naik leads with ₹24.6L — 14% ahead of #2 Ati Bali and nearly 2× #5 Geetika Merchant."}
```

### Example B — single KPI

**Question**: "How many verified meets this week?"
**Rows**: `[{"verified_meets": 46}]`
**Output**:
```json
{"chart_type": "kpi", "x": null, "y": "verified_meets",
 "color": null, "orientation": "v",
 "title": "Verified meetings — last 7 days",
 "insight": "46 meetings verified this week — the baseline KPI for sales-quality control."}
```

### Example C — time series

**Question**: "Daily sales for the last 30 days"
**Rows**: `[{"day": "2026-04-16", "sales": 12}, ...]`  (30 rows)
**Output**:
```json
{"chart_type": "line", "x": "day", "y": "sales",
 "color": null, "orientation": "v",
 "title": "Daily sales — last 30 days",
 "insight": "Sales trend is rising 1.4× over 30 days with a weekly seasonal dip on weekends."}
```

## Hand-off

Pass the JSON object to the demo harness (`demo/app.py`), which renders the
chart with Plotly and shows the insight beside it. When invoked by a
non-harness AI (Claude Code, Copilot), output the same JSON and the calling
environment can render however it likes (Plotly, matplotlib, Vega-Lite, …).
