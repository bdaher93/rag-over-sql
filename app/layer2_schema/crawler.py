"""
Schema Crawler — Layer 2
Introspects SQL Server INFORMATION_SCHEMA and sys tables to produce
SchemaObject records that get embedded and stored in pgvector.
"""

from __future__ import annotations
from typing import Optional

import structlog
from sqlalchemy import create_engine, text

from app.config import Settings
from app.models import SchemaObject

log = structlog.get_logger()

# Tables to always skip (system / audit tables)
EXCLUDED_TABLES: set[str] = {"sysdiagrams", "dtproperties"}


class SchemaCrawler:
    def __init__(self, settings: Settings):
        self._engine = create_engine(
            settings.sqlserver_connection_string,
            pool_pre_ping=True,
            connect_args={"timeout": 10},
        )

    def crawl(self, tables: Optional[list[str]] = None) -> list[SchemaObject]:
        """
        Return one SchemaObject per table + one per column.
        If `tables` is provided, only crawl those tables (as bare names or schema.table).
        Table names are stored fully-qualified as [SCHEMA].[TABLE] so the LLM generates
        correct T-SQL without needing to guess the schema prefix.
        """
        objects: list[SchemaObject] = []

        with self._engine.connect() as conn:
            table_rows = self._fetch_tables(conn, tables)
            for table in table_rows:
                schema_name = table["schema_name"]
                bare_name = table["table_name"]
                fq_name = f"[{schema_name}].[{bare_name}]"

                row_count = self._fetch_row_count(conn, schema_name, bare_name)
                pk_cols = self._fetch_pk_columns(conn, schema_name, bare_name)
                fk_map = self._fetch_fk_map(conn, schema_name, bare_name)
                column_rows = self._fetch_columns(conn, schema_name, bare_name)

                # Table-level object
                col_summary = ", ".join(r["column_name"] for r in column_rows)
                table_content = (
                    f"Table: {fq_name}. "
                    f"Schema: {schema_name}. "
                    f"Approximate rows: {row_count:,}. "
                    f"Columns: {col_summary}."
                )
                objects.append(SchemaObject(
                    object_type="table",
                    table_name=fq_name,
                    row_count_est=row_count,
                    content=table_content,
                ))

                # Column-level objects
                for col in column_rows:
                    col_name = col["column_name"]
                    is_pk = col_name in pk_cols
                    fk_ref = fk_map.get(col_name)
                    col_content = (
                        f"Column {col_name} in table {fq_name}. "
                        f"Type: {col['data_type']}. "
                        f"Nullable: {col['is_nullable']}. "
                        + (f"Primary key. " if is_pk else "")
                        + (f"Foreign key referencing {fk_ref}. " if fk_ref else "")
                    )
                    objects.append(SchemaObject(
                        object_type="column",
                        table_name=fq_name,
                        column_name=col_name,
                        data_type=col["data_type"],
                        is_nullable=col["is_nullable"] == "YES",
                        is_pk=is_pk,
                        is_fk=fk_ref is not None,
                        fk_references=fk_ref,
                        row_count_est=row_count,
                        content=col_content,
                    ))

        log.info("crawler.done", objects=len(objects))
        return objects

    # ── Private helpers ───────────────────────────────────────────────────────

    def _fetch_tables(self, conn, tables: Optional[list[str]]) -> list[dict]:
        where = "WHERE TABLE_TYPE = 'BASE TABLE'"
        params: dict = {}
        if tables:
            # Support both "TABLE_NAME" and "SCHEMA.TABLE_NAME" forms
            bare_names = [t.split(".")[-1].strip("[]") for t in tables]
            placeholders = ", ".join(f":t{i}" for i in range(len(bare_names)))
            where += f" AND TABLE_NAME IN ({placeholders})"
            params = {f"t{i}": t for i, t in enumerate(bare_names)}

        rows = conn.execute(
            text(
                f"SELECT TABLE_SCHEMA AS schema_name, TABLE_NAME AS table_name "
                f"FROM INFORMATION_SCHEMA.TABLES {where}"
            ),
            params,
        ).mappings().all()

        return [r for r in rows if r["table_name"] not in EXCLUDED_TABLES]

    def _fetch_columns(self, conn, schema_name: str, table_name: str) -> list[dict]:
        return conn.execute(
            text("""
                SELECT COLUMN_NAME  AS column_name,
                       DATA_TYPE    AS data_type,
                       IS_NULLABLE  AS is_nullable
                FROM   INFORMATION_SCHEMA.COLUMNS
                WHERE  TABLE_SCHEMA = :s AND TABLE_NAME = :t
                ORDER  BY ORDINAL_POSITION
            """),
            {"s": schema_name, "t": table_name},
        ).mappings().all()

    def _fetch_row_count(self, conn, schema_name: str, table_name: str) -> int:
        try:
            row = conn.execute(
                text("""
                    SELECT SUM(p.rows) AS cnt
                    FROM   sys.tables t
                    JOIN   sys.schemas s  ON t.schema_id = s.schema_id
                    JOIN   sys.partitions p ON t.object_id = p.object_id
                    WHERE  s.name = :s AND t.name = :t AND p.index_id IN (0, 1)
                """),
                {"s": schema_name, "t": table_name},
            ).mappings().one_or_none()
            return int(row["cnt"]) if row and row["cnt"] else 0
        except Exception:
            return 0

    def _fetch_pk_columns(self, conn, schema_name: str, table_name: str) -> set[str]:
        rows = conn.execute(
            text("""
                SELECT kcu.COLUMN_NAME
                FROM   INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc
                JOIN   INFORMATION_SCHEMA.KEY_COLUMN_USAGE kcu
                       ON tc.CONSTRAINT_NAME = kcu.CONSTRAINT_NAME
                WHERE  tc.CONSTRAINT_TYPE = 'PRIMARY KEY'
                AND    tc.TABLE_SCHEMA = :s AND tc.TABLE_NAME = :t
            """),
            {"s": schema_name, "t": table_name},
        ).mappings().all()
        return {r["COLUMN_NAME"] for r in rows}

    def _fetch_fk_map(self, conn, schema_name: str, table_name: str) -> dict[str, str]:
        rows = conn.execute(
            text("""
                SELECT kcu.COLUMN_NAME,
                       ccu.TABLE_SCHEMA AS ref_schema,
                       ccu.TABLE_NAME   AS ref_table,
                       ccu.COLUMN_NAME  AS ref_col
                FROM   INFORMATION_SCHEMA.REFERENTIAL_CONSTRAINTS rc
                JOIN   INFORMATION_SCHEMA.KEY_COLUMN_USAGE kcu
                       ON kcu.CONSTRAINT_NAME = rc.CONSTRAINT_NAME
                JOIN   INFORMATION_SCHEMA.CONSTRAINT_COLUMN_USAGE ccu
                       ON ccu.CONSTRAINT_NAME = rc.UNIQUE_CONSTRAINT_NAME
                WHERE  kcu.TABLE_SCHEMA = :s AND kcu.TABLE_NAME = :t
            """),
            {"s": schema_name, "t": table_name},
        ).mappings().all()
        return {r["COLUMN_NAME"]: f"[{r['ref_schema']}].[{r['ref_table']}].{r['ref_col']}" for r in rows}
