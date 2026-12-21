# RAG-over-SQL

[![tests](https://github.com/bdaher93/rag-over-sql/actions/workflows/ci.yml/badge.svg)](https://github.com/bdaher93/rag-over-sql/actions/workflows/ci.yml)

Ask a SQL Server database a question in plain English. The system finds the relevant tables with vector search, has Claude write T-SQL, checks it in a safety gate, runs it on a read-only login, then decides whether the answer is best shown as text, a chart, a table or an Excel file.

![Architecture](rag_sql_architecture.svg)

## Try it with the demo database

You need Docker and an Anthropic API key. The demo starts a SQL Server container with a fictional sales database (60 customers, 30 products, 1,200 orders over 2025 and 2026), indexes its schema and seeds the few-shot library.

```bash
git clone https://github.com/bdaher93/rag-over-sql.git && cd rag-over-sql
cp .env.demo .env                      # then set ANTHROPIC_API_KEY in .env
docker compose --profile demo up -d --build api
docker compose --profile demo run --rm demo-setup
```

Then open `chat.html` in your browser and try:

- How many active customers do we have?
- Revenue by region this year as a chart
- Top 10 products by units sold
- Export all orders over 1,000 to Excel

Or call the API directly:

```bash
curl -s localhost:8000/query -H 'Content-Type: application/json' \
  -d '{"prompt": "Monthly revenue in 2026"}'
```

The demo uses offline hashed embeddings (`EMBEDDING_PROVIDER=hash`), so no Voyage key is needed. Set `EMBEDDING_PROVIDER=voyage` and `VOYAGE_API_KEY` for semantic retrieval. Stop with `docker compose --profile demo down` (add `-v` to wipe the data).

To point it at your own database, follow [docs/SETUP.md](docs/SETUP.md).

## How a question becomes an answer

| Layer | Module | What it does |
|---|---|---|
| 2. Schema intelligence | `app/layer2_schema/` | Crawls `INFORMATION_SCHEMA` (tables, columns, keys, row counts), embeds each object into pgvector, and keeps a library of verified question/SQL pairs |
| 3. Query engine | `app/layer3_query/` | Builds the prompt from the top-k schema objects and few-shot pairs, asks Claude for T-SQL through a forced tool call, then validates it: SELECT or CTE only, no DML, DDL or EXEC, row cap injected |
| 4. Execution | `app/layer4_execution/` | Runs the SQL on the read-only login with a timeout and row cap. A database error goes back to Claude once for a corrected query. Results are cached in Redis |
| 5. Output routing | `app/layer5_router/` | Looks at the shape of the result and the question to pick text, chart, table or Excel |
| 6. Rendering | `app/layer6_renderers/` | Narrated answer, Plotly chart spec, paginated table, or a formatted `.xlsx` download |

## Tests

```bash
pip install -r requirements.txt pytest
pytest -q
```

The unit tests cover the safety gate (writes, `EXEC`, stacked statements and non-SELECT queries are rejected, row caps injected) and the offline embedder. CI also builds the full demo stack on every push: SQL Server, pgvector, Redis and the API, then crawls the schema and checks the vector store is populated.

## Stack

FastAPI, Claude (SQL generation, output classification, narration), pgvector on Postgres, Redis, SQLAlchemy with pyodbc and ODBC Driver 18, sqlparse, Plotly, openpyxl, Docker Compose.

## Licence

MIT
