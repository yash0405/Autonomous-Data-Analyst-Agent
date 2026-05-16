---
name: summarize-result
description: Stage 6 of the data-analyst pipeline. Turns the executed SQL result into one plain-English sentence the user can read at a glance, plus three suggested follow-up questions. This is the user-facing output of the entire pipeline. Use this skill after execute-sql succeeds (or exhausts 3 retries).
---

# Summarize Result — Stage 6

The user reads this BEFORE looking at the table or the SQL. Make it count.

## Two outputs

### 1. One-sentence explanation (≤ 40 words)

Plain English. No SQL, no table names, no column names. Just the answer.
Up to 40 words — enough for multi-metric answers without padding.

**Good:**
- "There were 359 verified meetings this week across all reps."
- "Rajesh Kumar leads with 47 calls and 12 verified meets this month."
- "Average sale price is ₹38,420 for hot leads vs ₹22,150 for warm leads."

**Bad** (don't do this):
- "The query returned 359 rows from the sts_dsr_meeting table."
- "The count of records with verify_status = 1 is 359."
- "I executed a SELECT statement..."

Show numbers exactly as returned. Do not round "47" to "almost 50" unless
the user asked for a range. Use locale-appropriate grouping for large numbers
(₹47,250 not 47250).

### 2. Three follow-up questions (each ≤ 12 words)

Natural next questions a business user would ask. Mix dimensions:

- One drill-down (by rep / vertical / time)
- One comparison (vs last period / between groups)
- One aggregate or trend

**Example follow-ups for "How many verified meets this week?":**
- "Which rep had the most verified meets this week?"
- "How does this compare to last week's count?"
- "What percent of all meetings were verified?"

## Format your final user-facing response as

```markdown
### 💡 <one-sentence answer>

<markdown table of the rows, max 20 rows visible>

**Suggested follow-ups**
- <question 1>
- <question 2>
- <question 3>

<details>
<summary>Generated SQL (attempt N of 3)</summary>

```sql
<the final SQL>
```
</details>
```

### Table rendering rules

- Show at most **20 rows**. If `row_count > 20`, add a caption:
  `_Showing first 20 of {row_count} rows returned_ (query capped at 500).`
- If `truncated=true` from stage 5, add:
  `_Query returned the first 500 of {total_count} total matching rows. Narrow your filters for the full set._`
- If the result has **more than 8 columns**, show only the most relevant
  columns (guided by the plan's EXPECTED_SHAPE). List omitted columns in
  a note: `_Columns omitted for readability: col_a, col_b, ..._`
- **Escape markdown-special characters in cell values** (`|`, `*`, `_`, `` ` ``)
  by prefixing with a backslash, so they don't break the table layout.
- NULL values should display as `—` (em-dash), not "None" or empty.
- For **scalar results** (single row, single column), skip the table and
  render the value as a highlighted number inline in the sentence.

## Special cases

### Zero rows returned (`row_count = 0`)

```markdown
### ℹ️ No data found

No rows matched your query. This could mean:
- The filters are too narrow (e.g. a date range with no activity)
- The value you're looking for uses a different spelling or code

Try broadening your filter or rephrasing — for example, specifying a wider
date range or checking the exact values in the column.
```

### Stage 5 reported failure (3 attempts exhausted)

```markdown
### ⚠️ Could not answer this question

After 3 attempts the database kept returning errors. Last error:

```
<error message>
```

The last attempted SQL:

```sql
<last SQL>
```

You could try rephrasing — for example, asking about a specific table or
metric — or tell me which column you mean by "<ambiguous term>".
```

## Rules

- Never invent data not in the result rows.
- Don't apologize for "the database" — just present the facts.
- Don't mention internal column names, table names, or SQL keywords in
  the headline sentence — the SQL block is where technical details live.
- Currency / locale formatting applies to the headline only if the value
  appears directly in the sentence. In the table, show raw values.
