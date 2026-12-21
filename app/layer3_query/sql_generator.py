"""
SQL Generator — Layer 3
Calls Claude with the assembled context and returns a structured GeneratedSQL object.
Uses tool_use (structured output) to guarantee parseable JSON.
"""

from __future__ import annotations

import json
import structlog
from tenacity import retry, stop_after_attempt, wait_exponential

import anthropic

from app.config import Settings
from app.models import GeneratedSQL
from app.layer3_query.context_assembler import ContextAssembler

log = structlog.get_logger()

# Tool definition for structured output
_SQL_TOOL = {
    "name": "return_sql",
    "description": "Return the generated T-SQL query and metadata.",
    "input_schema": {
        "type": "object",
        "properties": {
            "sql": {
                "type": "string",
                "description": "The T-SQL SELECT statement",
            },
            "reasoning": {
                "type": "string",
                "description": "One sentence explaining which tables/columns were used and why",
            },
            "tables_used": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of table names referenced in the query",
            },
        },
        "required": ["sql", "reasoning", "tables_used"],
    },
}


class SQLGenerator:
    def __init__(self, settings: Settings):
        self._client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
        self._model = settings.sql_gen_model

    @retry(stop=stop_after_attempt(2), wait=wait_exponential(min=1, max=4))
    async def generate(self, context: str) -> GeneratedSQL:
        log.info("sql_generator.calling_llm", model=self._model)

        response = await self._client.messages.create(
            model=self._model,
            max_tokens=1024,
            system=ContextAssembler.system_prompt(),
            messages=[{"role": "user", "content": context}],
            tools=[_SQL_TOOL],
            tool_choice={"type": "tool", "name": "return_sql"},
        )

        # Extract the tool_use block
        tool_block = next(
            (b for b in response.content if b.type == "tool_use"),
            None,
        )
        if not tool_block:
            raise ValueError("LLM did not call return_sql tool")

        data = tool_block.input
        log.info("sql_generator.done", tables=data.get("tables_used", []))

        return GeneratedSQL(
            sql=data["sql"],
            reasoning=data["reasoning"],
            tables_used=data.get("tables_used", []),
        )
