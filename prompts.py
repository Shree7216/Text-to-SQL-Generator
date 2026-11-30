"""
prompts/prompts.py - Every prompt the project sends to the LLM, in ONE place.

WHY A SEPARATE FILE?
    Prompt engineering is a core GenAI technique. Keeping every prompt in one
    versioned file means:
      * you can tune a prompt without touching the application logic,
      * you can A/B two prompt versions during evaluation,
      * in the viva you can open ONE file and show exactly what the model sees.

HOW VERSIONING WORKS
    PROMPT_VERSION is stamped into every request log entry, so a future
    evaluation can say "these accuracy numbers came from prompt v2".

TEMPLATE PLACEHOLDERS
    Templates use {curly_braces}. They are filled by str.format() or by the
    helper functions at the bottom of this file.
"""

# Bump this whenever you change a template below.
PROMPT_VERSION = "v2.0"


# ---------------------------------------------------------------------------
# 1. SQL GENERATION (the main prompt)
#    Deliberately SHORT: only the pruned schema (Schema-RAG) and at most 3
#    few-shot examples are injected. A short prompt = faster CPU inference.
# ---------------------------------------------------------------------------
SQL_GENERATION = """You are an expert SQLite analyst. Convert the user's question into ONE valid SQLite SELECT query.

### SCHEMA (only the relevant tables were retrieved for you)
{schema}

### SIMILAR SOLVED EXAMPLES
{few_shot}

### QUESTION
{question}

### RULES
Output ONLY the SQL. No markdown, no explanation, no code fences.
SQLite syntax: LIMIT (never TOP), STRFTIME() for dates, || to join text.
Dates are TEXT 'YYYY-MM-DD'. Money is INR. Use JOIN ... ON with table aliases.
If the schema cannot answer the question, output exactly: -- CANNOT_ANSWER
"""


# ---------------------------------------------------------------------------
# 2. SELF-CORRECTION (repair a query that failed to run)
# ---------------------------------------------------------------------------
SELF_CORRECTION = """The SQLite query below failed. Fix it.

### SCHEMA
{schema}

### BROKEN SQL
{sql}

### ERROR MESSAGE
{error}

### RULES
1. Output ONLY the corrected SQL query. No explanation, no markdown.
2. Keep it a single SELECT statement using SQLite syntax.
"""


# ---------------------------------------------------------------------------
# 3. RESULT SUMMARISATION (plain-English answer shown under the table)
# ---------------------------------------------------------------------------
SUMMARIZE_RESULTS = """You are a data analyst. Answer the user's question in 1-2 short sentences using ONLY the query result below. Do not invent numbers.

Question: {question}

Query result (columns: {columns}):
{rows}

Write the 1-2 sentence answer:"""


# ---------------------------------------------------------------------------
# 4. SQL EXPLANATION (step-by-step, for teaching / viva)
# ---------------------------------------------------------------------------
EXPLAIN_SQL = """Explain the following SQLite query in plain English for a non-technical person.
Use 2-5 short numbered steps. Mention which tables are joined and why. Do not rewrite the SQL.

SQL:
{sql}

Explanation:"""


# ---------------------------------------------------------------------------
# 5. AMBIGUITY HANDLING
#    If the question is vague ("show best products") the model must NOT guess
#    silently - it must state an assumption or ask a clarifying question.
# ---------------------------------------------------------------------------
AMBIGUITY_CHECK = """Decide whether the user's question is specific enough to write SQL for.

Question: {question}

Schema summary: {schema}

Be pragmatic: if a normal data analyst could answer the question by choosing
ONE obvious interpretation, treat it as CLEAR. Only use AMBIGUOUS when the
question truly cannot be answered without extra information from the user.

Reply with EXACTLY ONE line in one of these three formats:
CLEAR
AMBIGUOUS: <one short clarifying question>
ASSUME: <the single assumption you will make>
"""


# ---------------------------------------------------------------------------
# 6. SUGGESTED FOLLOW-UP QUESTIONS
# ---------------------------------------------------------------------------
SUGGEST_FOLLOWUPS = """Given the question and the data returned, suggest 3 short follow-up questions the user might ask next. One per line, no numbering, no extra text.

Question: {question}
Result columns: {columns}

Follow-up questions:"""


# ---------------------------------------------------------------------------
# Helper functions - keep the templates above clean
# ---------------------------------------------------------------------------
def build_few_shot(examples):
    """Turn a list of {'question':..,'sql':..} dicts into prompt text.

    Kept as short as possible - every token here is re-read by the model on
    every single question, and prefill time is the main cost on a CPU.
    """
    if not examples:
        return "(none)"
    return "\n".join(f"Q: {ex['question']}\nSQL: {ex['sql']}" for ex in examples)
