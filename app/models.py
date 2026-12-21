"""
Pydantic schemas — API request/response contracts and internal data types.

API INPUT
─────────
QueryRequest          POST /query
SchemaRefreshRequest  POST /schema/refresh
FewShotAddRequest     POST /fewshot

API OUTPUT
──────────
QueryResponse         wraps one of the four renderer payloads
TextPayload           output_type = "text"
ChartPayload          output_type = "chart"
TablePayload          output_type = "table"
ExcelPayload          output_type = "excel"

INTERNAL
────────
SchemaObject          one crawled table or column
FewShotPair           one NL→SQL example pair
GeneratedSQL          output of the SQL generator
ClassifiedOutput      output of the output classifier
"""

from __future__ import annotations
from typing import Any, Literal, Optional, Union
from uuid import UUID, uuid4
from pydantic import BaseModel, Field


# ── API Input ────────────────────────────────────────────────────────────────

class ConversationTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class QueryRequest(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=2000,
                        description="Natural language question about the data")
    session_id: UUID = Field(default_factory=uuid4)
    force_output_type: Optional[Literal["text", "chart", "table", "excel"]] = None
    conversation_history: list[ConversationTurn] = Field(default_factory=list)


class SchemaRefreshRequest(BaseModel):
    tables: Optional[list[str]] = Field(
        default=None,
        description="Specific tables to re-crawl. Omit to crawl all tables."
    )


class FewShotAddRequest(BaseModel):
    nl_question: str = Field(..., min_length=5)
    sql_query: str = Field(..., min_length=10)
    tags: list[str] = Field(default_factory=list)
    source: Literal["manual", "feedback"] = "manual"


# ── Renderer payloads ────────────────────────────────────────────────────────

class TextPayload(BaseModel):
    output_type: Literal["text"] = "text"
    answer: str
    sql_used: str


class ChartPayload(BaseModel):
    output_type: Literal["chart"] = "chart"
    chart_type: Literal["bar", "line", "pie", "scatter", "area"]
    plotly_spec: dict[str, Any]   # full Plotly figure JSON — render with Plotly.js
    sql_used: str


class TablePayload(BaseModel):
    output_type: Literal["table"] = "table"
    columns: list[str]
    rows: list[list[Any]]
    total_rows: int
    page: int = 1
    page_size: int = 100
    sql_used: str


class ExcelPayload(BaseModel):
    output_type: Literal["excel"] = "excel"
    download_url: str             # served by /download/{file_id}
    filename: str
    row_count: int
    sql_used: str


RendererPayload = Union[TextPayload, ChartPayload, TablePayload, ExcelPayload]


class QueryResponse(BaseModel):
    session_id: UUID
    prompt: str
    data: RendererPayload = Field(discriminator="output_type")
    latency_ms: int


class ErrorResponse(BaseModel):
    session_id: UUID
    prompt: str
    error: str
    detail: Optional[str] = None


# ── Internal types ────────────────────────────────────────────────────────────

class SchemaObject(BaseModel):
    object_type: Literal["table", "column"]
    table_name: str
    column_name: Optional[str] = None
    data_type: Optional[str] = None
    is_nullable: bool = True
    is_pk: bool = False
    is_fk: bool = False
    fk_references: Optional[str] = None
    row_count_est: Optional[int] = None
    description: Optional[str] = None
    content: str                  # text sent to the embedder
    embedding: Optional[list[float]] = None


class FewShotPair(BaseModel):
    nl_question: str
    sql_query: str
    tags: list[str] = Field(default_factory=list)
    source: str = "manual"
    verified: bool = True
    embedding: Optional[list[float]] = None


class GeneratedSQL(BaseModel):
    sql: str
    reasoning: str                # surfaced to user as "what I looked up"
    tables_used: list[str]


class ClassifiedOutput(BaseModel):
    output_type: Literal["text", "chart", "table", "excel"]
    chart_type: Optional[Literal["bar", "line", "pie", "scatter", "area"]] = None
    reasoning: str
