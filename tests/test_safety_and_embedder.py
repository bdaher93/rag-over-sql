"""Unit tests that need no database, no Docker and no API keys."""
import asyncio
from types import SimpleNamespace

import pytest

from app.layer2_schema.embedder import Embedder, hash_embed
from app.layer3_query.sql_safety import SafetyError, SQLSafetyGate
from app.layer4_execution.executor import QueryExecutor

gate = SQLSafetyGate(SimpleNamespace(sqlserver_row_cap=500))


def test_select_passes_and_gets_row_cap():
    sql = gate.validate("SELECT CustomerName FROM [sales].[Customer];")
    assert sql.startswith("SELECT TOP (500)")
    assert not sql.endswith(";")


def test_existing_top_is_kept():
    assert gate.validate("SELECT TOP (10) * FROM t") == "SELECT TOP (10) * FROM t"


def test_cte_allowed():
    assert gate.validate("WITH x AS (SELECT 1 AS a) SELECT a FROM x").startswith("WITH")


@pytest.mark.parametrize("sql", [
    "DELETE FROM [sales].[Customer]",
    "UPDATE t SET a = 1",
    "DROP TABLE t",
    "SELECT 1; DROP TABLE t",
    "EXEC sp_who",
    "INSERT INTO t VALUES (1)",
    "TRUNCATE TABLE t",
    "MERGE t USING s ON 1=1 WHEN MATCHED THEN DELETE;",
])
def test_writes_and_exec_blocked(sql):
    with pytest.raises(SafetyError):
        gate.validate(sql)


def test_must_start_with_select():
    with pytest.raises(SafetyError):
        gate.validate("SHOW TABLES")


def test_nolock_hint_removed():
    assert "NOLOCK" not in QueryExecutor._clean_sql("SELECT * FROM t WITH (NOLOCK)")


def test_hash_embedding_is_normalised_and_deterministic():
    a = hash_embed("Total revenue by region")
    assert len(a) == 1536
    assert abs(sum(v * v for v in a) - 1.0) < 1e-9
    assert a == hash_embed("Total revenue by region")


def test_hash_embedding_ranks_related_text_higher():
    def cos(x, y):
        return sum(i * j for i, j in zip(x, y))

    q = hash_embed("how many orders per customer")
    related = hash_embed("Table: [sales].[SalesOrder]. Columns: OrderID, CustomerID, OrderDate")
    unrelated = hash_embed("Table: [sales].[Category]. Columns: CategoryID, CategoryName")
    assert cos(q, related) > cos(q, unrelated)


def test_embedder_hash_provider_needs_no_key():
    emb = Embedder(SimpleNamespace(embedding_provider="hash", embedding_dim=64, embedding_model="x", voyage_api_key=""))
    vecs = asyncio.run(emb.embed_batch(["a b", "c d"]))
    assert len(vecs) == 2 and len(vecs[0]) == 64
