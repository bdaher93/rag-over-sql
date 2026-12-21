# RAG-over-SQL: setup against your own SQL Server

Natural language queries over SQL Server, returning text, charts, tables, or Excel files depending on the data shape.

---

## Where Each File Lives

This project runs entirely on your **application server** (any Linux VM, container host, or cloud instance). Nothing is installed on SQL Server itself. The app connects to it remotely over ODBC, using a read-only service account.

```
APPLICATION SERVER                          SQL SERVER
──────────────────────────────────────────  ──────────────────────────────
rag-over-sql/                              Your existing SQL Server
├── app/                  ← FastAPI app     - No files installed here
├── migrations/           ← Postgres init   - You only need to create one
├── scripts/              ← CLI utilities     read-only login (see Step 2)
├── docker-compose.yml    ← Orchestration
├── Dockerfile            ← API image
├── requirements.txt      ← Python deps
└── .env                  ← Your secrets
```

The `docker compose up` command spins up three containers on your app server:

| Container  | Role                                      | Port  |
|------------|-------------------------------------------|-------|
| `api`      | FastAPI app, all 6 layers of the system  | 8000  |
| `postgres` | pgvector, stores schema + few-shot embeddings | 5432 |
| `redis`    | Query result cache                        | 6379  |

SQL Server is never containerised here. The app connects to it as an external service.

---

## Prerequisites

Install these on your application server before starting:

- **Docker Desktop** (or Docker Engine + Compose plugin): https://docs.docker.com/get-docker/
- **Git** (to clone/copy the project)
- A running **SQL Server** instance (on-premise or Azure SQL) accessible from the app server over port 1433
- An **Anthropic API key**: https://console.anthropic.com
- A **Voyage AI API key** (for embeddings): https://www.voyageai.com

---

## Step 1: Copy the project to your app server

```bash
# If you received this as a zip, unzip it and navigate in:
unzip rag-sql-scaffold.zip
cd rag-sql-scaffold

# Or clone from your repo:
git clone <your-repo-url>
cd rag-sql-scaffold
```

---

## Step 2: Create a read-only SQL Server login

Run this on your SQL Server (as a sysadmin) to create the service account the app will use.
Replace `YourDatabaseName` and `StrongPasswordHere` with your values.

```sql
-- Create the login at server level
CREATE LOGIN rag_readonly WITH PASSWORD = 'StrongPasswordHere';

-- Switch to your database
USE YourDatabaseName;

-- Create a user mapped to the login
CREATE USER rag_readonly FOR LOGIN rag_readonly;

-- Grant SELECT only, nothing else
GRANT SELECT ON SCHEMA::dbo TO rag_readonly;
```

This account can only read. The SQL Safety Gate in the app also blocks any DDL/DML
at the application layer, giving you two independent safety layers.

---

## Step 3: Configure your environment

Copy the example file and fill it in:

```bash
cp .env.example .env
```

Open `.env` and set every value. The ones you must change are marked below.

```env
# ── REQUIRED: LLM ────────────────────────────────────────────────────────────
ANTHROPIC_API_KEY=sk-ant-...          # Your Anthropic key

# ── REQUIRED: Embeddings ──────────────────────────────────────────────────────
VOYAGE_API_KEY=pa-...                 # Your Voyage AI key

# ── REQUIRED: SQL Server connection ──────────────────────────────────────────
SQLSERVER_HOST=your-server.database.windows.net   # hostname or IP
SQLSERVER_PORT=1433
SQLSERVER_DATABASE=YourDatabaseName
SQLSERVER_USERNAME=rag_readonly       # the login you created in Step 2
SQLSERVER_PASSWORD=StrongPasswordHere

# ── Optional tuning (defaults are fine to start) ─────────────────────────────
SQLSERVER_ROW_CAP=10000              # max rows per query
SQLSERVER_TIMEOUT=30                 # seconds before query is killed
CACHE_TTL=300                        # seconds to cache identical queries
SCHEMA_TOP_K=10                      # schema objects retrieved per query
FEWSHOT_TOP_K=5                      # example pairs retrieved per query
```

The Postgres and Redis connection strings (`POSTGRES_DSN`, `REDIS_URL`) point to the
Docker containers by default. Do not change them unless you are running Postgres/Redis
externally.

---

## Step 4: Add your few-shot examples

Open `scripts/seed_fewshot.py` and edit the `PAIRS` list to match your actual schema.
These examples teach the system what your tables and columns are called in your business.

```python
PAIRS = [
    {
        "nl_question": "Show me total revenue by region for this year",
        "sql_query": """
            SELECT region, SUM(net_sales) AS total_revenue
            FROM   dbo.orders WITH (NOLOCK)
            WHERE  YEAR(order_date) = YEAR(GETDATE())
            GROUP  BY region
            ORDER  BY total_revenue DESC
        """,
        "tags": ["revenue", "region"],
    },
    # Add 20-50 more pairs covering your most common query patterns
]
```

Rules for good few-shot pairs:
- Use your **real table and column names** exactly as they appear in SQL Server
- Cover the query patterns your users will actually ask (revenue, counts, trends, top-N)
- One pair per distinct query pattern. You do not need hundreds, 30-50 is enough
- The SQL must be a valid, tested SELECT statement against your schema

---

## Step 5: Start the application

```bash
docker compose up --build
```

On first run this will:
1. Build the Python API image (installs the ODBC driver, all Python packages)
2. Start Postgres with pgvector and run `migrations/001_init.sql` automatically
3. Start Redis
4. Start the FastAPI app on port 8000

Wait until you see:
```
api  | INFO:     Application startup complete.
```

---

## Step 6: Index your schema

```bash
docker compose exec api python scripts/refresh_schema.py
```

This crawls your SQL Server schema (tables, columns, types, relationships), embeds everything
using Voyage AI, and stores the vectors in pgvector. Run this again any time your schema changes.

To re-crawl specific tables only:
```bash
docker compose exec api python scripts/refresh_schema.py --tables orders customers products
```

---

## Step 7: Seed the few-shot library

```bash
docker compose exec api python scripts/seed_fewshot.py
```

This embeds the pairs you defined in Step 4 and loads them into pgvector.
Run this once initially, then call `POST /fewshot` via the API to add more pairs over time.

---

## Step 8: Test a query

```bash
curl -X POST http://localhost:8000/query \
  -H "Content-Type: application/json" \
  -d '{"prompt": "How many orders were placed last month?"}'
```

The response will be a JSON object with `data.output_type` set to one of
`text`, `chart`, `table`, or `excel` depending on what the system determined
was the best format for the result.

To force a specific output format:
```bash
curl -X POST http://localhost:8000/query \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Show me revenue by region", "force_output_type": "chart"}'
```

---

## API Reference

| Method | Endpoint              | Description                                      |
|--------|-----------------------|--------------------------------------------------|
| POST   | `/query`              | Submit a natural language question               |
| POST   | `/schema/refresh`     | Re-crawl and re-embed schema (scoped or full)    |
| POST   | `/fewshot`            | Add a verified NL→SQL pair to the library        |
| GET    | `/download/{file_id}` | Download a generated Excel file                  |
| GET    | `/health`             | Health check                                     |

### POST /query: request body

```json
{
  "prompt": "Show me monthly revenue for the last 12 months",
  "session_id": "optional-uuid",
  "force_output_type": null
}
```

### POST /query: response (chart example)

```json
{
  "session_id": "...",
  "prompt": "Show me monthly revenue for the last 12 months",
  "data": {
    "output_type": "chart",
    "chart_type": "line",
    "plotly_spec": { ... },
    "sql_used": "SELECT TOP (10000) FORMAT(order_date, 'yyyy-MM') ..."
  },
  "latency_ms": 1842
}
```

---

## Files You Must Edit Before Running

| File                          | What to change                                              |
|-------------------------------|-------------------------------------------------------------|
| `.env`                        | All credentials and SQL Server connection details           |
| `scripts/seed_fewshot.py`     | The `PAIRS` list: replace examples with your real schema   |

---

## Files You Should Review But Probably Will Not Need to Change

| File                                      | Why you might change it                                     |
|-------------------------------------------|-------------------------------------------------------------|
| `app/layer3_query/sql_safety.py`          | Add extra blocked keywords or a table allowlist             |
| `app/layer2_schema/crawler.py`            | Add `EXCLUDED_TABLES` entries for tables you want to hide   |
| `app/layer6_renderers/excel_renderer.py`  | Change header colour or formatting to match your brand      |
| `app/layer5_router/output_classifier.py`  | Adjust the classifier prompt if output types are wrong      |
| `migrations/001_init.sql`                 | Only if you want to add extra columns to the audit log      |

---

## Operational Tasks

### Re-index after a schema change
```bash
docker compose exec api python scripts/refresh_schema.py
```

### Add a new few-shot pair via the API
```bash
curl -X POST http://localhost:8000/fewshot \
  -H "Content-Type: application/json" \
  -d '{
    "nl_question": "What is the total headcount by department?",
    "sql_query": "SELECT department, COUNT(*) AS headcount FROM dbo.employees GROUP BY department",
    "tags": ["hr", "headcount"]
  }'
```

### View logs
```bash
docker compose logs api -f
```

### Stop everything
```bash
docker compose down
```

### Stop and wipe all data (Postgres volume)
```bash
docker compose down -v
```

---

## Troubleshooting

**"Could not connect to SQL Server"**
- Check `SQLSERVER_HOST`, `SQLSERVER_PORT`, and credentials in `.env`
- Confirm port 1433 is open between the app server and SQL Server
- If using Azure SQL, confirm the app server's IP is in the firewall allowlist

**"Could not generate a safe SQL query"**
- The Safety Gate rejected the LLM output twice. Check `docker compose logs api` for the rejected SQL and the reason.
- Add more specific few-shot pairs in `seed_fewshot.py` for this query pattern and re-seed.

**"File not found or expired" on /download**
- Excel files are written to `/tmp` inside the container and are not persisted. If the container restarted, the file is gone. Mount a volume to `/tmp` in `docker-compose.yml` if you need persistence.

**Schema search returns wrong tables**
- Run `scripts/refresh_schema.py` to re-index after any schema changes.
- Add more few-shot pairs that demonstrate the correct tables for your query patterns.

---

## Security Checklist Before Production

- [ ] Replace `allow_origins=["*"]` in `app/main.py` with your actual frontend domain
- [ ] Put the API behind a reverse proxy (nginx, Caddy, or an API gateway) with TLS
- [ ] Store `.env` secrets in a secret manager (Azure Key Vault, AWS Secrets Manager) rather than a flat file
- [ ] Restrict the Postgres and Redis ports in `docker-compose.yml` so they are not exposed externally
- [ ] Enable SQL Server auditing on the `rag_readonly` login to log all queries
- [ ] Set `SQLSERVER_ROW_CAP` to a value appropriate for your data volume
