"""
rag/validator.py - Decide whether generated SQL is safe to run. (Phase 3)

WHY NOT JUST REGEX?
    The first version used `re.search(r'\\bDROP\\b', sql)`. An attacker can
    bypass that with a COMMENT:  DR/**/OP  TABLE orders;  ...or by writing
    `dro/**/p`. sqlparse turns SQL into a token tree, so we can:
        * count the statements properly,
        * see the real first keyword,
        * notice comments at all.

THE RULES (defence in depth - the database is ALSO opened read-only)
    1. Exactly ONE statement.  ("SELECT 1; DROP TABLE orders" -> blocked)
    2. No SQL comments at all. (blocks DR/**/OP obfuscation)
    3. Must start with SELECT or WITH.
    4. No forbidden keyword anywhere (INSERT/UPDATE/DELETE/PRAGMA/ATTACH...).
    5. No empty query.
"""
import re

import sqlparse
from sqlparse import tokens as T

# Keywords that must never appear in a read-only analytics query.
FORBIDDEN_KEYWORDS = {
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "TRUNCATE",
    "REPLACE", "GRANT", "REVOKE", "ATTACH", "DETACH", "PRAGMA", "VACUUM",
    "REINDEX", "ANALYZE", "BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT",
    "RELEASE", "EXEC", "EXECUTE", "INTO", "LOAD_EXTENSION", "COPY",
}

# Statement keywords we DO allow to start a query.
ALLOWED_START = {"SELECT", "WITH"}

# Marker the LLM returns when the question cannot be answered from the schema.
CANNOT_ANSWER_MARKER = "CANNOT_ANSWER"


def is_cannot_answer(sql):
    """True if the model replied with the 'I cannot answer' marker."""
    return CANNOT_ANSWER_MARKER in (sql or "").upper()


def _has_comment(sql):
    """True if the statement contains any SQL comment (`--` or `/* */`)."""
    for statement in sqlparse.parse(sql):
        for token in statement.flatten():
            if token.ttype in T.Comment:
                return True
    return False


def _first_keyword(statement):
    """The first meaningful keyword of a parsed statement, upper-cased."""
    for token in statement.tokens:
        if token.is_whitespace or token.ttype in T.Comment:
            continue
        if token.ttype in T.Keyword or token.ttype in T.Keyword.DML \
                or token.ttype in T.Keyword.CTE:
            return token.value.upper()
        # Fallback for tokens sqlparse classifies as Name.
        return token.value.split()[0].upper() if token.value.strip() else ""
    return ""


# Matches 'single quoted' and "double quoted" spans (SQL escaping is '' / "").
_LITERAL_RE = re.compile(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"")


def _strip_literals(sql):
    """Remove string literals so words INSIDE them are ignored.

    Without this, a harmless filter such as
        WHERE comment = 'update pending'
    would be wrongly blocked because of the word 'update'.
    """
    return _LITERAL_RE.sub(" ", sql)


def _forbidden_found(sql):
    """Return the first forbidden keyword present as a whole word, else None."""
    # Words only - avoids matching e.g. 'UPDATED_AT' as 'UPDATE'.
    words = set(re.findall(r"[A-Za-z_]+", _strip_literals(sql).upper()))
    for kw in FORBIDDEN_KEYWORDS:
        if kw in words:
            return kw
    return None


def validate_sql(sql):
    """Validate a generated query.

    Returns (is_valid: bool, reason: str, cleaned_sql: str).
    `cleaned_sql` is what the executor should run (comments stripped,
    trailing semicolon removed).
    """
    if not sql or not sql.strip():
        return False, "The model did not return any SQL.", ""

    # ---- Rule 1: exactly one statement ---------------------------------
    statements = [s for s in sqlparse.parse(sql) if str(s).strip()]
    if len(statements) == 0:
        return False, "No SQL statement found.", ""
    if len(statements) > 1:
        return False, (f"Blocked: {len(statements)} SQL statements detected. "
                       "Only one SELECT statement is allowed."), ""

    statement = statements[0]

    # ---- Rule 2: no comments (defeats DR/**/OP style obfuscation) ------
    if _has_comment(sql):
        return False, ("Blocked: SQL comments are not allowed. "
                       "They can be used to hide dangerous keywords."), ""

    # ---- Rule 3: must start with SELECT or WITH ------------------------
    keyword = _first_keyword(statement)
    if keyword not in ALLOWED_START:
        return False, (f"Blocked: only SELECT / WITH queries are allowed "
                       f"(found '{keyword or 'unknown'}')."), ""

    # ---- Rule 4: no forbidden keywords ---------------------------------
    # Check the comment-free text so nothing can hide inside a comment.
    cleaned = sqlparse.format(sql, strip_comments=True).strip().rstrip(";").strip()
    forbidden = _forbidden_found(cleaned)
    if forbidden:
        return False, (f"Blocked: the keyword '{forbidden}' is not allowed. "
                       "This database is read-only."), ""

    return True, "", cleaned


def explain_block(reason):
    """Turn a validation message into a friendlier one for the UI."""
    if reason.startswith("Blocked"):
        return reason + " Ask a read-only question about the data instead."
    return reason
