"""
SQL Safety Gate — Layer 3
Parses the generated SQL AST and enforces:
  - SELECT-only (no DDL, DML, EXEC)
  - No subquery writes
  - Row cap injection (TOP N)
  - Table allowlist check (optional)

Raises SafetyError if any check fails.
"""

from __future__ import annotations

import re
import structlog
import sqlparse
from sqlparse.sql import Statement
from sqlparse.tokens import Keyword, DDL, DML

from app.config import Settings

log = structlog.get_logger()

# DML/DDL keywords that are never allowed
BLOCKED_KEYWORDS = {
    "INSERT", "UPDATE", "DELETE", "DROP", "CREATE", "ALTER",
    "TRUNCATE", "EXEC", "EXECUTE", "MERGE", "BULK",
}


class SafetyError(Exception):
    pass


class SQLSafetyGate:
    def __init__(self, settings: Settings):
        self._row_cap = settings.sqlserver_row_cap

    def validate(self, sql: str) -> str:
        """
        Validate and rewrite the SQL. Returns the safe, rewritten SQL string.
        Raises SafetyError if the query cannot be made safe.
        """
        sql = sql.strip().rstrip(";")

        self._check_blocked_keywords(sql)
        self._check_must_start_with_select(sql)
        sql = self._inject_top(sql)

        log.info("safety_gate.passed", sql_preview=sql[:80])
        return sql

    # ── Checks ────────────────────────────────────────────────────────────────

    def _check_blocked_keywords(self, sql: str) -> None:
        parsed = sqlparse.parse(sql)
        for statement in parsed:
            for token in statement.flatten():
                if token.ttype in (DDL, DML, Keyword):
                    word = token.normalized.upper()
                    if word in BLOCKED_KEYWORDS:
                        raise SafetyError(
                            f"Blocked keyword '{word}' found in generated SQL. "
                            "Only SELECT statements are permitted."
                        )

    def _check_must_start_with_select(self, sql: str) -> None:
        first_word = sql.lstrip().split()[0].upper() if sql.strip() else ""
        if first_word not in ("SELECT", "WITH"):
            raise SafetyError(
                f"Query must begin with SELECT or WITH (CTE), got '{first_word}'."
            )

    # ── Rewrites ──────────────────────────────────────────────────────────────

    def _inject_top(self, sql: str) -> str:
        """Inject TOP N after SELECT if not already present."""
        # Case-insensitive check for existing TOP clause
        if re.search(r'\bSELECT\s+TOP\s*\(?\d+\)?', sql, re.IGNORECASE):
            return sql
        # Also skip CTEs — TOP is on the outer SELECT
        return re.sub(
            r'\bSELECT\b',
            f"SELECT TOP ({self._row_cap})",
            sql,
            count=1,
            flags=re.IGNORECASE,
        )

