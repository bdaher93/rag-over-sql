"""
Vector Store — Layer 2
Thin asyncpg wrapper around the pgvector tables defined in migrations/001_init.sql.
All methods are class-level so the connection pool is shared across requests.
"""

from __future__ import annotations
from typing import Optional

import asyncpg
import structlog

from app.models import SchemaObject, FewShotPair

log = structlog.get_logger()
_pool: Optional[asyncpg.Pool] = None


class VectorStore:

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    @classmethod
    async def connect(cls, dsn: str) -> None:
        global _pool
        clean_dsn = dsn.replace("postgresql+asyncpg://", "postgresql://")
        _pool = await asyncpg.create_pool(
            clean_dsn,
            min_size=2,
            max_size=10,
            init=cls._init_connection,
        )
        # Ensure the extension exists (once is enough)
        async with _pool.acquire() as conn:
            await conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        log.info("vector_store.connected")

    @classmethod
    async def disconnect(cls) -> None:
        if _pool:
            await _pool.close()

    @staticmethod
    async def _init_connection(conn) -> None:
        """Called by asyncpg for every new pool connection — registers the vector codec."""
        await conn.set_type_codec(
            "vector",
            encoder=lambda v: "[" + ",".join(str(x) for x in v) + "]",
            decoder=lambda s: [float(x) for x in s.strip("[]").split(",")],
            schema="public",
            format="text",
        )

    # ── Schema embeddings ─────────────────────────────────────────────────────

    @classmethod
    async def upsert_schema_object(cls, obj: SchemaObject) -> None:
        async with _pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO schema_embeddings
                    (object_type, table_name, column_name, data_type, is_nullable,
                     is_pk, is_fk, fk_references, row_count_est, content, embedding, updated_at)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11::vector,NOW())
                ON CONFLICT (table_name, COALESCE(column_name,''))
                DO UPDATE SET
                    data_type     = EXCLUDED.data_type,
                    is_nullable   = EXCLUDED.is_nullable,
                    is_pk         = EXCLUDED.is_pk,
                    is_fk         = EXCLUDED.is_fk,
                    fk_references = EXCLUDED.fk_references,
                    row_count_est = EXCLUDED.row_count_est,
                    content       = EXCLUDED.content,
                    embedding     = EXCLUDED.embedding,
                    updated_at    = NOW()
                """,
                obj.object_type, obj.table_name, obj.column_name,
                obj.data_type, obj.is_nullable, obj.is_pk, obj.is_fk,
                obj.fk_references, obj.row_count_est, obj.content,
                obj.embedding,
            )

    @classmethod
    async def search_schema(cls, embedding: list[float], k: int = 10) -> list[SchemaObject]:
        async with _pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT object_type, table_name, column_name, data_type,
                       is_nullable, is_pk, is_fk, fk_references, row_count_est,
                       description, content
                FROM   schema_embeddings
                ORDER  BY embedding <=> $1::vector
                LIMIT  $2
                """,
                embedding, k,
            )
        return [SchemaObject(**dict(r)) for r in rows]

    # ── Few-shot pairs ────────────────────────────────────────────────────────

    @classmethod
    async def upsert_fewshot_pair(cls, pair: FewShotPair) -> None:
        async with _pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO fewshot_pairs (nl_question, sql_query, tags, source, verified, embedding)
                VALUES ($1, $2, $3, $4, $5, $6::vector)
                """,
                pair.nl_question, pair.sql_query,
                pair.tags, pair.source, pair.verified,
                pair.embedding,
            )

    @classmethod
    async def search_fewshot(cls, embedding: list[float], k: int = 5) -> list[FewShotPair]:
        async with _pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT nl_question, sql_query, tags, source, verified
                FROM   fewshot_pairs
                WHERE  verified = TRUE
                ORDER  BY embedding <=> $1::vector
                LIMIT  $2
                """,
                embedding, k,
            )
        return [FewShotPair(**dict(r)) for r in rows]

    # ── Query log ─────────────────────────────────────────────────────────────

    @classmethod
    async def log_query(cls, **kwargs) -> None:
        async with _pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO query_log
                    (session_id, user_prompt, generated_sql, validated_sql,
                     output_type, row_count, latency_ms, error)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
                """,
                kwargs.get("session_id"), kwargs.get("user_prompt"),
                kwargs.get("generated_sql"), kwargs.get("validated_sql"),
                kwargs.get("output_type"), kwargs.get("row_count"),
                kwargs.get("latency_ms"), kwargs.get("error"),
            )
