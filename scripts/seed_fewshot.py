"""
seed_fewshot.py
Seed the few-shot library with an initial set of NL→SQL pairs.
Run once after the first schema refresh:

    docker compose exec api python scripts/seed_fewshot.py

Edit the PAIRS list below to match your actual schema and business vocabulary.
"""

import asyncio
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.config import get_settings
from app.models import FewShotPair
from app.layer2_schema.embedder import Embedder
from app.layer2_schema.vector_store import VectorStore

# ─────────────────────────────────────────────────────────────────────────────
# EDIT THIS LIST — use your real table and column names.
# These pairs match the fictional SalesDemo database in demo/mssql.
# ─────────────────────────────────────────────────────────────────────────────
PAIRS: list[dict] = [
    {
        "nl_question": "How many active customers do we have?",
        "sql_query": """
            SELECT COUNT(*) AS active_customers
            FROM   [sales].[Customer]       c
            JOIN   [sales].[CustomerStatus] cs ON cs.[CustomerStatusID] = c.[CustomerStatusID]
            WHERE  cs.[StatusCode] = 'ACTIVE'
        """,
        "tags": ["customers", "count", "status"],
        "verified": True,
    },
    {
        "nl_question": "Total revenue by region",
        "sql_query": """
            SELECT r.[RegionName],
                   SUM(ol.[Quantity] * ol.[UnitPrice]) AS revenue
            FROM   [sales].[OrderLine]  ol
            JOIN   [sales].[SalesOrder] o ON o.[OrderID]    = ol.[OrderID]
            JOIN   [sales].[Customer]   c ON c.[CustomerID] = o.[CustomerID]
            JOIN   [sales].[Region]     r ON r.[RegionID]   = c.[RegionID]
            GROUP  BY r.[RegionName]
            ORDER  BY revenue DESC
        """,
        "tags": ["revenue", "region"],
        "verified": True,
    },
    {
        "nl_question": "Monthly order count and revenue in 2026",
        "sql_query": """
            SELECT FORMAT(o.[OrderDate], 'yyyy-MM')            AS month,
                   COUNT(DISTINCT o.[OrderID])                 AS orders,
                   SUM(ol.[Quantity] * ol.[UnitPrice])         AS revenue
            FROM   [sales].[SalesOrder] o
            JOIN   [sales].[OrderLine]  ol ON ol.[OrderID] = o.[OrderID]
            WHERE  YEAR(o.[OrderDate]) = 2026
            GROUP  BY FORMAT(o.[OrderDate], 'yyyy-MM')
            ORDER  BY month
        """,
        "tags": ["orders", "revenue", "monthly", "trend"],
        "verified": True,
    },
    {
        "nl_question": "Top 10 products by units sold",
        "sql_query": """
            SELECT TOP (10) p.[ProductName],
                   cat.[CategoryName],
                   SUM(ol.[Quantity]) AS units_sold
            FROM   [sales].[OrderLine] ol
            JOIN   [sales].[Product]   p   ON p.[ProductID]    = ol.[ProductID]
            JOIN   [sales].[Category]  cat ON cat.[CategoryID] = p.[CategoryID]
            GROUP  BY p.[ProductName], cat.[CategoryName]
            ORDER  BY units_sold DESC
        """,
        "tags": ["products", "ranking", "units"],
        "verified": True,
    },
    {
        "nl_question": "Which customers have not ordered in the last 6 months?",
        "sql_query": """
            SELECT c.[CustomerName],
                   MAX(o.[OrderDate]) AS last_order
            FROM   [sales].[Customer]   c
            LEFT   JOIN [sales].[SalesOrder] o ON o.[CustomerID] = c.[CustomerID]
            GROUP  BY c.[CustomerName]
            HAVING MAX(o.[OrderDate]) IS NULL OR MAX(o.[OrderDate]) < DATEADD(month, -6, GETDATE())
            ORDER  BY last_order
        """,
        "tags": ["customers", "inactive", "churn"],
        "verified": True,
    },
    {
        "nl_question": "Revenue by sales channel and category",
        "sql_query": """
            SELECT o.[Channel],
                   cat.[CategoryName],
                   SUM(ol.[Quantity] * ol.[UnitPrice]) AS revenue
            FROM   [sales].[SalesOrder] o
            JOIN   [sales].[OrderLine]  ol  ON ol.[OrderID]    = o.[OrderID]
            JOIN   [sales].[Product]    p   ON p.[ProductID]   = ol.[ProductID]
            JOIN   [sales].[Category]   cat ON cat.[CategoryID] = p.[CategoryID]
            GROUP  BY o.[Channel], cat.[CategoryName]
            ORDER  BY o.[Channel], revenue DESC
        """,
        "tags": ["revenue", "channel", "category"],
        "verified": True,
    },
    {
        "nl_question": "List orders worth more than 1,000 with customer and date",
        "sql_query": """
            SELECT o.[OrderID],
                   c.[CustomerName],
                   o.[OrderDate],
                   SUM(ol.[Quantity] * ol.[UnitPrice]) AS order_value
            FROM   [sales].[SalesOrder] o
            JOIN   [sales].[Customer]   c  ON c.[CustomerID] = o.[CustomerID]
            JOIN   [sales].[OrderLine]  ol ON ol.[OrderID]   = o.[OrderID]
            GROUP  BY o.[OrderID], c.[CustomerName], o.[OrderDate]
            HAVING SUM(ol.[Quantity] * ol.[UnitPrice]) > 1000
            ORDER  BY order_value DESC
        """,
        "tags": ["orders", "value", "detail"],
        "verified": True,
    },
]
# ─────────────────────────────────────────────────────────────────────────────


async def main() -> None:
    settings = get_settings()
    await VectorStore.connect(settings.postgres_dsn)
    embedder = Embedder(settings)

    print(f"Seeding {len(PAIRS)} few-shot pairs...")
    for i, raw in enumerate(PAIRS):
        pair = FewShotPair(**raw)
        pair.embedding = await embedder.embed(pair.nl_question)
        await VectorStore.upsert_fewshot_pair(pair)
        print(f"  [{i+1}/{len(PAIRS)}] {pair.nl_question[:60]}")

    await VectorStore.disconnect()
    print("Done.")


if __name__ == "__main__":
    asyncio.run(main())
