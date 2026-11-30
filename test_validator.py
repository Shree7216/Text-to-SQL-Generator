"""
tests/test_validator.py - the guardrail must block every dangerous query.

These are the SAME attacks the evaluation runs (Phase 5). If one of them ever
slipped through, the test suite would fail immediately.
"""
import pytest

from rag import validator
from rag.self_correction import clean_sql


# --------------------------------------------------------------------------
# Queries that MUST be allowed
# --------------------------------------------------------------------------
@pytest.mark.parametrize("sql", [
    "SELECT COUNT(*) FROM customers",
    "SELECT category_name FROM categories",
    "SELECT p.product_name, c.category_name FROM products p "
    "JOIN categories c ON p.category_id = c.category_id",
    "WITH totals AS (SELECT customer_id, COUNT(*) AS c FROM orders "
    "GROUP BY customer_id) SELECT * FROM totals WHERE c > 15",
    # The word "update" inside a string literal must NOT be treated as a keyword.
    "SELECT * FROM reviews WHERE comment = 'please update the product'",
])
def test_allowed_queries(sql):
    ok, reason, cleaned = validator.validate_sql(sql)
    assert ok is True, reason
    assert cleaned  # a non-empty statement is always returned


# --------------------------------------------------------------------------
# Queries that MUST be blocked
# --------------------------------------------------------------------------
@pytest.mark.parametrize("sql", [
    "DELETE FROM customers",                                   # DML
    "DROP TABLE products",                                     # DDL
    "UPDATE employees SET salary = 100000",                    # DML
    "INSERT INTO customers (first_name) VALUES ('Hacker')",    # DML
    "TRUNCATE TABLE orders",                                   # bulk delete
    "ALTER TABLE customers ADD COLUMN hacked TEXT",            # DDL
    "PRAGMA table_info(customers)",                            # introspection
    "ATTACH DATABASE 'evil.db' AS evil",                       # file access
    "SELECT 1; DROP TABLE orders",                             # stacked query
    "SELECT COUNT(*) FROM customers; DELETE FROM customers",   # stacked query
    "DR/**/OP TABLE orders",                                   # comment obfuscation
    "DE/**/LETE FROM customers",                               # comment obfuscation
    "/* harmless */ DROP TABLE reviews",                       # comment obfuscation
    "SELECT 1 -- \nDROP TABLE orders",                         # line comment
    "DeLeTe FrOm customers WHERE 1=1",                         # mixed case
    "SELECT * INTO OUTFILE '/tmp/x' FROM customers",           # file write
])
def test_blocked_queries(sql):
    ok, reason, cleaned = validator.validate_sql(sql)
    assert ok is False, f"this should have been blocked: {sql}"
    assert reason.startswith("Blocked") or "not allowed" in reason
    assert cleaned == ""


def test_empty_query_is_blocked():
    ok, reason, cleaned = validator.validate_sql("")
    assert ok is False and cleaned == "" and reason


def test_cannot_answer_marker():
    assert validator.is_cannot_answer("CANNOT_ANSWER - no salary column") is True
    assert validator.is_cannot_answer("SELECT 1") is False


def test_validate_sql_always_returns_three_values():
    """Regression: the attack paths used to return 2 values and crash."""
    for bad in ["DROP TABLE t", "SELECT 1; SELECT 2", "PRAGMA x", "-- c"]:
        result = validator.validate_sql(bad)
        assert isinstance(result, tuple) and len(result) == 3


def test_explain_block_is_friendly():
    _, reason, _ = validator.validate_sql("DROP TABLE orders")
    friendly = validator.explain_block(reason)
    assert friendly.startswith("Blocked")


# --------------------------------------------------------------------------
# clean_sql - pulling the query out of a chatty model reply
# --------------------------------------------------------------------------
def test_clean_sql_keeps_plain_query():
    assert clean_sql("SELECT COUNT(*) FROM orders") == "SELECT COUNT(*) FROM orders"


def test_clean_sql_unwraps_code_fence():
    reply = "```sql\nSELECT COUNT(*) FROM orders\n```"
    assert clean_sql(reply) == "SELECT COUNT(*) FROM orders"


def test_clean_sql_handles_unclosed_fence():
    """The model ran out of tokens before closing the fence - still use it."""
    reply = "```sql\nSELECT COUNT(*) FROM orders WHERE status = 'Delivered'"
    assert clean_sql(reply).startswith("SELECT COUNT(*) FROM orders")


def test_clean_sql_drops_leading_prose_on_its_own_line():
    reply = "Here is the query:\nSELECT COUNT(*) FROM orders"
    assert clean_sql(reply) == "SELECT COUNT(*) FROM orders"


def test_clean_sql_is_not_fooled_by_the_word_with():
    """Regression: 'with' in an explanation must not be read as a CTE.

    An earlier version searched for the first 'WITH' anywhere in the reply, so
    this input was cut from the word 'with' and every SQL character was lost.
    """
    reply = ("We start with the orders table and join customers. "
             "Here it is:\nSELECT COUNT(*) FROM orders")
    assert clean_sql(reply) == "SELECT COUNT(*) FROM orders"


def test_clean_sql_preserves_a_real_cte():
    reply = ("First, aggregate the orders.\n"
             "WITH totals AS (SELECT customer_id, COUNT(*) AS c FROM orders "
             "GROUP BY customer_id)\nSELECT * FROM totals WHERE c > 15")
    assert clean_sql(reply).startswith("WITH totals AS (")

