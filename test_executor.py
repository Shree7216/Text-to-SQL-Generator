"""
tests/test_executor.py - the executor must be safe AND convenient.

A tiny throw-away SQLite file is created for each test, so the real dataset is
never touched.
"""
import os
import sqlite3

import pytest

from rag.executor import SQLExecutionError, SQLExecutor


@pytest.fixture()
def small_db(tmp_path):
    """A 3-row database used by every test below."""
    path = os.path.join(str(tmp_path), "test.db")
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE products (product_id INTEGER, "
                 "product_name TEXT, price REAL)")
    conn.executemany("INSERT INTO products VALUES (?, ?, ?)",
                     [(1, "Phone", 20000.0), (2, "Laptop", 90000.0),
                      (3, "Mouse", 500.0)])
    conn.commit()
    conn.close()
    return path


def test_select_returns_columns_and_rows(small_db):
    ex = SQLExecutor(small_db)
    result = ex.execute("SELECT product_name, price FROM products ORDER BY price DESC")
    assert result["columns"] == ["product_name", "price"]
    assert result["row_count"] == 3
    assert result["rows"][0][0] == "Laptop"


def test_auto_limit_is_added(small_db):
    """A query with no LIMIT gets one, so it can never flood the browser."""
    ex = SQLExecutor(small_db, max_rows=2)
    result = ex.execute("SELECT * FROM products")
    assert result["added_limit"] is True
    assert result["row_count"] == 2
    # The executor capped the query itself, so nothing was lost.
    assert result["truncated"] is False


def test_truncated_flag_set_when_query_limit_exceeds_max_rows(small_db):
    """A query asking for MORE rows than allowed is trimmed and flagged."""
    ex = SQLExecutor(small_db, max_rows=2)
    result = ex.execute("SELECT * FROM products LIMIT 100")
    assert result["added_limit"] is False
    assert result["row_count"] == 2
    assert result["truncated"] is True


def test_existing_limit_is_respected(small_db):
    ex = SQLExecutor(small_db, max_rows=500)
    sql, added = ex.apply_limit("SELECT * FROM products LIMIT 1")
    assert added is False and "LIMIT 1" in sql


def test_has_limit_detects_limit(small_db):
    assert SQLExecutor.has_limit("SELECT * FROM products LIMIT 5") is True
    assert SQLExecutor.has_limit("SELECT * FROM products") is False


def test_bad_sql_raises_execution_error(small_db):
    ex = SQLExecutor(small_db)
    with pytest.raises(SQLExecutionError):
        ex.execute("SELECT no_such_column FROM products")


def test_database_is_read_only(small_db):
    """The connection is opened read-only, so a write must fail."""
    ex = SQLExecutor(small_db)
    with pytest.raises(SQLExecutionError):
        ex.execute("INSERT INTO products VALUES (99, 'Ghost', 1.0)",
                   apply_limit=False)


def test_missing_database_raises_file_not_found(tmp_path):
    ex = SQLExecutor(os.path.join(str(tmp_path), "nope.db"))
    with pytest.raises(FileNotFoundError):
        ex.connect()


def test_sample_rows(small_db):
    ex = SQLExecutor(small_db)
    columns, rows = ex.sample_rows("products", n=2)
    assert "product_name" in columns
    assert len(rows) == 2
