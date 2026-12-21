"""
refresh_schema.py
Re-crawl SQL Server schema and re-embed all objects into pgvector.
Run whenever schema changes (new tables, renamed columns, etc.):

    docker compose exec api python scripts/refresh_schema.py

Pass --tables to limit scope:
    docker compose exec api python scripts/refresh_schema.py --tables orders customers
"""

import asyncio
import argparse
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.config import get_settings
from app.layer2_schema.crawler import SchemaCrawler
from app.layer2_schema.embedder import Embedder
from app.layer2_schema.vector_store import VectorStore


async def main(tables: list[str] | None = None) -> None:
    settings = get_settings()
    await VectorStore.connect(settings.postgres_dsn)

    crawler = SchemaCrawler(settings)
    embedder = Embedder(settings)

    print(f"Crawling schema{' (scoped to: ' + ', '.join(tables) + ')' if tables else ''}...")
    objects = crawler.crawl(tables=tables)
    print(f"  Found {len(objects)} schema objects.")

    print("Embedding and upserting...")
    texts = [obj.content for obj in objects]
    embeddings = await embedder.embed_batch(texts)

    for obj, emb in zip(objects, embeddings):
        obj.embedding = emb
        await VectorStore.upsert_schema_object(obj)

    await VectorStore.disconnect()
    print(f"Done. {len(objects)} objects indexed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tables", nargs="*", help="Specific tables to crawl")
    args = parser.parse_args()
    asyncio.run(main(tables=args.tables))
