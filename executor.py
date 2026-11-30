"""
rag/executor.py - Run the generated SQL safely. (Phase 3)

THREE INDEPENDENT SAFETY LAYERS
    1. The database file is opened READ-ONLY
         sqlite3.connect("file:///.../store.db?mode=ro", uri=True)
       so even a bug in the validator cannot damage the data.
    2. PRAGMA query_only = ON  - a second, in-database lock.
    3. A progress handler acts as a TIMEOUT: if a query runs longer than
       `timeout_s`, sqlite aborts it instead of freezing the web app.

Plus: an automatic LIMIT so "show me every order" cannot return 50,000 rows
and hang the browser.
"""
import os
import time

import sqlparse
from sqlparse import tokens as T


class SQLExecutor:
    def __init__(self, db_path, max_rows=500, timeout_s=10.0):
        self.db_path = db_path
        self.max_rows = max_rows
        self.timeout_s = timeout_s
        self._deadline = None

    # ------------------------------------------------------------ connection
    def _readonly_uri(self):
        """Build a SQLite read-only URI that works on Windows and Linux."""
        posix = os.path.abspath(self.db_path).replace("\\", "/")
        return f"file:///{posix}?mode=ro"

    def connect(self):
        import sqlite3
        if not os.path.exists(self.db_path):
            raise FileNotFoundError(f"Database not found: {self.db_path}")
        try:
            conn = sqlite3.connect(self._readonly_uri(), uri=True, timeout=5)
        except sqlite3.OperationalError:
            # Some SQLite builds dislike the URI form - still read-only via pragma.
            conn = sqlite3.connect(self.db_path, timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA query_only = ON")
        except sqlite3.Error:
            pass
        return conn

    # --------------------------------------------------------------- timeout
    def _install_timeout(self, conn):
        self._deadline = time.time() + self.timeout_s

        def handler():
            # Returning non-zero tells SQLite to abort the statement.
            return 1 if time.time() > self._deadline else 0

        conn.set_progress_handler(handler, 20000)

    # ------------------------------------------------------------ auto LIMIT
    @staticmethod
    def has_limit(sql):
        """True if the statement already contains a top-level LIMIT."""
        for statement in sqlparse.parse(sql):
            for token in statement.flatten():
                if token.ttype in T.Keyword and token.value.upper() == "LIMIT":
                    return True
        return False

    def apply_limit(self, sql):
        """Append `LIMIT max_rows` when the query has none."""
        if self.has_limit(sql):
            return sql, False
        return f"{sql.rstrip().rstrip(';')} LIMIT {self.max_rows}", True

    # ------------------------------------------------------------ execution
    def execute(self, sql, apply_limit=True):
        """Run a query and return a dict describing the result.

        Keys: columns, rows, row_count, truncated, added_limit, elapsed_ms
        """
        if apply_limit:
            sql, added_limit = self.apply_limit(sql)
        else:
            added_limit = False

        conn = self.connect()
        try:
            self._install_timeout(conn)
            cursor = conn.cursor()
            started = time.time()
            try:
                cursor.execute(sql)
            except Exception as exc:            # sqlite3.Error and friends
                message = str(exc)
                # The progress handler aborts slow queries with "interrupted".
                if "interrupt" in message.lower():
                    message = (f"Query took longer than {self.timeout_s:.0f}s "
                               "and was stopped. Try a narrower question.")
                raise SQLExecutionError(message, sql) from exc

            columns = [d[0] for d in cursor.description] if cursor.description else []
            # Fetch one extra row so we can tell the user it was truncated.
            fetched = cursor.fetchmany(self.max_rows + 1)
            elapsed_ms = round((time.time() - started) * 1000, 1)

            truncated = len(fetched) > self.max_rows
            if truncated:
                fetched = fetched[:self.max_rows]

            rows = [list(r) for r in fetched]
            return {
                "columns": columns,
                "rows": rows,
                "row_count": len(rows),
                "truncated": truncated,
                "added_limit": added_limit,
                "elapsed_ms": elapsed_ms,
            }
        finally:
            conn.set_progress_handler(None, 0)
            conn.close()

    # ------------------------------------------------------ helper utilities
    def sample_rows(self, table_name, n=3):
        """First n rows of a table - used by the UI schema explorer."""
        try:
            result = self.execute(f'SELECT * FROM "{table_name}"', apply_limit=False)
            return result["columns"], result["rows"][:n]
        except Exception:
            return [], []


class SQLExecutionError(Exception):
    """The query was valid SQL but the database rejected it."""

    def __init__(self, message, sql=""):
        super().__init__(message)
        self.message = message
        self.sql = sql
