---
name: summarize-result
description: Stage 6 of the data-analyst pipeline. Turns the executed SQL result into one plain-English sentence the user can read at a glance, plus three suggested follow-up questions. This is the user-facing output of the entire pipeline. Use this skill after execute-sql succeeds (or exhausts 3 retries).
---

# Summarize Result — Stage 6

The user reads this BEFORE looking at the table or the SQL. Make it count.

## Two outputs

### 1. One-sentence explanation (≤ 25 words)

Plain English. No SQL, no table names, no column names. Just the answer.

**Good:**
- "There were 359 verified meetings this week across all reps."
- "Rajesh Kumar leads with 47 calls and 12 verified meets this month."
- "Average sale price is ₹38,420 for hot leads vs ₹22,150 for warm leads."

**Bad** (don't do this):
- "The query returned 359 rows from the sts_dsr_meeting table."
- "The count of records with verify_status = 1 is 359."
- "I executed a SELECT statement..."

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
<summary>Generated SQL (attempt N)</summary>

```sql
<the final SQL>
```
</details>
```

## If stage 5 reported failure (3 attempts exhausted)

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

- Show numbers exactly. Don't round "47" to "almost 50" unless the user asked for a range.
- For currency / large numbers, use locale-appropriate grouping (₹47,250 not 47250).
- Don't apologize for "the database" — just present the facts.
- Never invent data not in the result rows.
