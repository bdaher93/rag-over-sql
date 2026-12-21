"""
Query Executor — Layer 4
Runs validated T-SQL against SQL Server and returns a pandas DataFrame.
Enforces timeout and logs execution time.
"""

from __future__ import annotations

import asyncio
import re
import time
import structlog
import pandas as pd
from sqlalchemy import create_engine, text, event
from sqlalchemy.exc import OperationalError, TimeoutError as SATimeout

from app.config import Settings

log = structlog.get_logger()


class ExecutionError(Exception):
    pass


class QueryExecutor:
    def __init__(self, settings: Settings):
        self._timeout = settings.sqlserver_timeout
        self._row_cap = settings.sqlserver_row_cap
        self._engine = create_engine(
            settings.sqlserver_connection_string,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10,
            connect_args={"timeout": settings.sqlserver_timeout},
        )

    async def run(self, sql: str) -> pd.DataFrame:
        """
        Execute SQL in a thread pool (SQLAlchemy is sync) and return a DataFrame.
        Raises ExecutionError on timeout or DB error.
        """
        loop = asyncio.get_event_loop()
        try:
            df = await asyncio.wait_for(
                loop.run_in_executor(None, self._execute_sync, sql),
                timeout=self._timeout,
            )
        except asyncio.TimeoutError:
            raise ExecutionError(f"Query timed out after {self._timeout}s")
        except (OperationalError, SATimeout) as e:
            raise ExecutionError(f"Database error: {e}")
        return df

    @staticmethod
    def _clean_sql(sql: str) -> str:
        return re.sub(r"\s*\bWITH\s*\(\s*NOLOCK\s*\)", "", sql, flags=re.IGNORECASE)

    def _execute_sync(self, sql: str) -> pd.DataFrame:
        sql = self._clean_sql(sql)
        # Also strip any TOP (N) the LLM may have added — row capping is done below
        sql = re.sub(r"\bSELECT\s+TOP\s*\(\s*\d+\s*\)\s+", "SELECT ", sql, flags=re.IGNORECASE)
        sql = re.sub(r"\bSELECT\s+TOP\s+\d+\s+", "SELECT ", sql, flags=re.IGNORECASE)
        t0 = time.monotonic()
        with self._engine.connect() as conn:
            result = conn.execute(text(sql))
            df = pd.DataFrame(result.fetchall(), columns=list(result.keys()))
        elapsed = round((time.monotonic() - t0) * 1000)
        if self._row_cap and len(df) > self._row_cap:
            log.warning("executor.row_cap_applied", total=len(df), cap=self._row_cap)
            df = df.head(self._row_cap)
        log.info("executor.done", rows=len(df), latency_ms=elapsed)
        return df
