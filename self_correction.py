"""
rag/self_correction.py - When the SQL fails, let the model fix it. (Phase 2 #3)

WHY
    A 3B model occasionally writes `orders.customer_id` when the column is
    `orders.cust_id`, or forgets an alias. Instead of showing the user an
    ugly database error, we send the BROKEN SQL plus the EXACT ERROR MESSAGE
    back to the model and ask for a fix. Two attempts only - so the app stays
    fast even when a question is genuinely unanswerable.

This is a simple, verifiable agentic loop: generate -> run -> observe -> fix.
"""
import re

from . import llm, validator
from prompts import prompts


class SelfCorrectionLoop:
    def __init__(self, executor, max_attempts=2):
        self.executor = executor
        self.max_attempts = max_attempts

    def run(self, sql, schema_text, model=None):
        """Execute `sql`; repair and retry up to `max_attempts` times.

        Returns a dict:
            sql        the final SQL that was run (or last attempt)
            result     executor result dict, or None if it never worked
            attempts   every failed (sql, error) pair, in order
            repaired   True if a repair attempt succeeded
            error      final error message, or ""
        """
        attempts = []
        current_sql = sql

        for attempt_no in range(self.max_attempts + 1):
            try:
                result = self.executor.execute(current_sql)
                return {
                    "sql": current_sql,
                    "result": result,
                    "attempts": attempts,
                    "repaired": attempt_no > 0,
                    "repairs_used": attempt_no,
                    "error": "",
                }
            except Exception as exc:
                error_message = getattr(exc, "message", str(exc))
                attempts.append({"sql": current_sql, "error": error_message})

                if attempt_no == self.max_attempts:
                    return {
                        "sql": current_sql,
                        "result": None,
                        "attempts": attempts,
                        "repaired": False,
                        "repairs_used": attempt_no,
                        "error": error_message,
                    }

                # ---- ask the model to repair it -------------------------
                fix_prompt = prompts.SELF_CORRECTION.format(
                    schema=schema_text, sql=current_sql, error=error_message
                )
                try:
                    fixed, _meta = llm.generate(
                        fix_prompt, model=model, temperature=0.0,
                        num_predict=300, stop=["```", "\n\n\n"],
                    )
                except Exception as exc2:
                    return {
                        "sql": current_sql,
                        "result": None,
                        "attempts": attempts,
                        "repaired": False,
                        "repairs_used": attempt_no,
                        "error": f"Repair failed: {exc2}",
                    }

                fixed = clean_sql(fixed)
                is_valid, reason, cleaned = validator.validate_sql(fixed)
                if not is_valid:
                    attempts.append({"sql": fixed, "error": f"validator: {reason}"})
                    return {
                        "sql": fixed or current_sql,
                        "result": None,
                        "attempts": attempts,
                        "repaired": False,
                        "repairs_used": attempt_no + 1,
                        "error": reason,
                    }
                current_sql = cleaned

        # Unreachable, but keeps the type checker happy.
        return {"sql": current_sql, "result": None, "attempts": attempts,
                "repaired": False, "repairs_used": 0, "error": "unknown"}


# A ``` fenced block (the closing fence is optional: the model may have run
# out of tokens before writing it).
_FENCE_RE = re.compile(r"```[a-zA-Z0-9]*[ \t]*\n?(.*?)(?:```|\Z)", re.S)
# A SELECT/WITH that BEGINS A LINE - the only reliable "the query starts here".
_LINE_START_RE = re.compile(r"(?im)^[ \t]*(?:select|with)\b")
_ANY_SQL_RE = re.compile(r"(?i)\b(?:select|with)\b")


def clean_sql(text):
    """Extract just the SQL statement from the model's reply.

    Small models love to wrap the query in ``` fences, or to explain
    themselves first. We keep only the statement.

    The important subtlety: we must NOT be fooled by the ordinary English
    word "with". A reply like

        "...we join the tables, starting with the orders table. Here it is:
         SELECT COUNT(*) FROM orders"

    contains "with" BEFORE the real query. An earlier version searched for the
    first "WITH" anywhere and happily cut from there, throwing the SQL away.
    Only a SELECT/WITH that begins a LINE counts as the start of a query.
    """
    if not text:
        return ""
    out = text.strip()

    # 1. A fenced block is the most reliable signal - use its contents.
    fence = _FENCE_RE.search(out)
    if fence and _ANY_SQL_RE.search(fence.group(1)):
        return fence.group(1).strip()

    # 2. No usable fence: start at the first line that begins with SELECT/WITH.
    match = _LINE_START_RE.search(out)
    if match:
        return out[match.start():].strip()

    # 3. Nothing recognisable - hand it back and let the validator reject it
    #    politely instead of running something dangerous.
    return out
