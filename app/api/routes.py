import re
import time
import uuid
import structlog
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.exc import ProgrammingError, OperationalError

from app.config import get_settings
from app.models import (
    QueryRequest, QueryResponse, ErrorResponse,
    SchemaRefreshRequest, FewShotAddRequest,
)
from app.layer2_schema.crawler import SchemaCrawler
from app.layer2_schema.embedder import Embedder
from app.layer2_schema.vector_store import VectorStore
from app.layer3_query.context_assembler import ContextAssembler
from app.layer3_query.sql_generator import SQLGenerator
from app.layer3_query.sql_safety import SQLSafetyGate, SafetyError
from app.layer4_execution.executor import QueryExecutor
from app.layer4_execution.cache import get_cache
from app.layer5_router.output_classifier import OutputClassifier
from app.layer6_renderers.text_renderer import TextRenderer
from app.layer6_renderers.chart_renderer import ChartRenderer
from app.layer6_renderers.table_renderer import TableRenderer
from app.layer6_renderers.excel_renderer import ExcelRenderer

router = APIRouter()
settings = get_settings()
log = structlog.get_logger()

_NOLOCK_RE = re.compile(r"\s*\bWITH\s*\(\s*NOLOCK\s*\)", re.IGNORECASE)

def _strip_nolock(sql: str) -> str:
    return _NOLOCK_RE.sub("", sql)


@router.post("/query", response_model=QueryResponse)
async def query(req: QueryRequest):
    t0 = time.monotonic()
    log.info("query.received", prompt=req.prompt[:80], session=str(req.session_id))

    # ── Check cache ───────────────────────────────────────────────────────────
    cache = get_cache()
    cached = await cache.get(req.prompt)
    if cached:
        log.info("query.cache_hit", session=str(req.session_id))
        return cached

    embedder = Embedder(settings)

    # ── Layer 2: retrieve relevant schema + few-shot pairs ────────────────────
    prompt_embedding = await embedder.embed(req.prompt)
    schema_hits = await VectorStore.search_schema(prompt_embedding, k=settings.schema_top_k)
    fewshot_hits = await VectorStore.search_fewshot(prompt_embedding, k=settings.fewshot_top_k)

    # ── Layer 3: assemble context → generate SQL → validate ───────────────────
    assembler = ContextAssembler()
    context = assembler.build(req.prompt, schema_hits, fewshot_hits, req.conversation_history)

    generator = SQLGenerator(settings)
    safety = SQLSafetyGate(settings)

    generated = await generator.generate(context)
    generated.sql = _strip_nolock(generated.sql)
    try:
        validated_sql = safety.validate(generated.sql)
    except SafetyError as e:
        # one retry with error feedback
        context_with_error = assembler.build_with_error(req.prompt, schema_hits, fewshot_hits, str(e), req.conversation_history)
        generated = await generator.generate(context_with_error)
        generated.sql = _strip_nolock(generated.sql)          # was missing — the bug
        try:
            validated_sql = safety.validate(generated.sql)
        except SafetyError as e2:
            raise HTTPException(status_code=422, detail=f"Could not generate a safe SQL query: {e2}")

    # ── Layer 4: execute (with one SQL-error retry) ───────────────────────────
    executor = QueryExecutor(settings)
    try:
        result_df = await executor.run(validated_sql)
    except (ProgrammingError, OperationalError) as db_err:
        # SQL Server rejected the query (e.g. wrong data type for SUM).
        # Feed the exact error back to the LLM for one corrective attempt.
        error_msg = str(db_err.orig) if hasattr(db_err, "orig") else str(db_err)
        log.warning("query.sql_execution_error", error=error_msg, sql=validated_sql)
        context_with_error = assembler.build_with_error(
            req.prompt, schema_hits, fewshot_hits, error_msg, req.conversation_history
        )
        generated = await generator.generate(context_with_error)
        generated.sql = _strip_nolock(generated.sql)
        try:
            validated_sql = safety.validate(generated.sql)
        except SafetyError as e2:
            raise HTTPException(status_code=422, detail=f"Could not generate a safe SQL query after execution error: {e2}")
        result_df = await executor.run(validated_sql)

    # ── Layer 5: classify output type ─────────────────────────────────────────
    output_type = req.force_output_type
    chart_type = None
    if not output_type:
        classifier = OutputClassifier(settings)
        classification = await classifier.classify(req.prompt, result_df)
        output_type = classification.output_type
        chart_type = classification.chart_type

    # ── Layer 6: render ───────────────────────────────────────────────────────
    if output_type == "text":
        renderer = TextRenderer(settings)
        payload = await renderer.render(req.prompt, result_df, validated_sql)
    elif output_type == "chart":
        renderer = ChartRenderer()
        payload = renderer.render(result_df, validated_sql, chart_type or "bar")
    elif output_type == "table":
        renderer = TableRenderer()
        payload = renderer.render(result_df, validated_sql)
    else:
        renderer = ExcelRenderer()
        payload = await renderer.render(result_df, validated_sql)

    latency_ms = int((time.monotonic() - t0) * 1000)
    response = QueryResponse(
        session_id=req.session_id,
        prompt=req.prompt,
        data=payload,
        latency_ms=latency_ms,
    )

    await cache.set(req.prompt, response, ttl=settings.cache_ttl)
    log.info("query.done", output_type=output_type, latency_ms=latency_ms)
    return response


@router.post("/schema/refresh", status_code=202)
async def refresh_schema(req: SchemaRefreshRequest):
    """Re-crawl and re-embed schema objects. Can be scoped to specific tables."""
    crawler = SchemaCrawler(settings)
    embedder = Embedder(settings)

    objects = crawler.crawl(tables=req.tables)
    for obj in objects:
        obj.embedding = await embedder.embed(obj.content)
        await VectorStore.upsert_schema_object(obj)

    return {"status": "ok", "objects_indexed": len(objects)}


@router.post("/fewshot", status_code=201)
async def add_fewshot(req: FewShotAddRequest):
    """Add a verified NL→SQL pair to the few-shot library."""
    embedder = Embedder(settings)
    from app.models import FewShotPair
    pair = FewShotPair(**req.model_dump())
    pair.embedding = await embedder.embed(pair.nl_question)
    await VectorStore.upsert_fewshot_pair(pair)
    return {"status": "ok"}


@router.get("/download/{file_id}")
async def download_excel(file_id: str):
    """Serve a previously generated Excel file by ID."""
    import os
    path = f"/tmp/rag_excel_{file_id}.xlsx"
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="File not found or expired")
    return FileResponse(path, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        filename=f"export_{file_id}.xlsx")


@router.get("/health")
async def health():
    return {"status": "ok"}
