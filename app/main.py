import structlog
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.api.routes import router
from app.layer2_schema.vector_store import VectorStore
from app.layer4_execution.cache import get_cache

settings = get_settings()

logging.basicConfig(level=settings.log_level.upper())
log = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("startup", msg="Connecting to Postgres and Redis")
    await VectorStore.connect(settings.postgres_dsn)
    await get_cache().connect()
    yield
    log.info("shutdown", msg="Closing connections")
    await VectorStore.disconnect()
    await get_cache().disconnect()


app = FastAPI(
    title="RAG-over-SQL API",
    version="0.1.0",
    description="Natural language queries over SQL Server with multi-modal output.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # tighten for production
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
