"""
Output Classifier — Layer 5
Uses Claude (Haiku — cheap and fast) to decide the best output format
given the user's intent and the shape of the result DataFrame.
"""

from __future__ import annotations

import json
import structlog
import pandas as pd

import anthropic

from app.config import Settings
from app.models import ClassifiedOutput

log = structlog.get_logger()

_CLASSIFIER_TOOL = {
    "name": "classify_output",
    "description": "Decide the best output type for the query result.",
    "input_schema": {
        "type": "object",
        "properties": {
            "output_type": {
                "type": "string",
                "enum": ["text", "chart", "table", "excel"],
                "description": (
                    "text: single value or narrative; "
                    "chart: numeric data over categories/time; "
                    "table: paginated tabular exploration; "
                    "excel: large or wide dataset for download"
                ),
            },
            "chart_type": {
                "type": "string",
                "enum": ["bar", "line", "pie", "scatter", "area"],
                "description": "Required when output_type is 'chart'",
            },
            "reasoning": {
                "type": "string",
                "description": "One sentence explaining the choice",
            },
        },
        "required": ["output_type", "reasoning"],
    },
}


class OutputClassifier:
    def __init__(self, settings: Settings):
        self._client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
        self._model = settings.classifier_model

    async def classify(self, prompt: str, df: pd.DataFrame) -> ClassifiedOutput:
        shape_summary = self._describe_shape(df)
        user_msg = (
            f"User question: {prompt}\n\n"
            f"Result shape: {shape_summary}\n\n"
            "Choose the best output type."
        )

        response = await self._client.messages.create(
            model=self._model,
            max_tokens=256,
            system=(
                "You classify query results into the best output format. "
                "Choose 'text' for single values or narrative answers, "
                "'chart' for numeric trends or comparisons, "
                "'table' for multi-row tabular data the user wants to explore, "
                "'excel' if there are more than 500 rows or more than 15 columns."
            ),
            messages=[{"role": "user", "content": user_msg}],
            tools=[_CLASSIFIER_TOOL],
            tool_choice={"type": "tool", "name": "classify_output"},
        )

        block = next((b for b in response.content if b.type == "tool_use"), None)
        if not block:
            # Fallback
            return ClassifiedOutput(output_type="table", reasoning="fallback")

        data = block.input
        log.info("classifier.done", output_type=data["output_type"])
        return ClassifiedOutput(
            output_type=data["output_type"],
            chart_type=data.get("chart_type"),
            reasoning=data["reasoning"],
        )

    def _describe_shape(self, df: pd.DataFrame) -> str:
        rows, cols = df.shape
        col_types = {c: str(df[c].dtype) for c in df.columns}
        numeric_cols = [c for c, t in col_types.items() if "int" in t or "float" in t]
        return (
            f"{rows} rows x {cols} columns. "
            f"Columns: {list(df.columns)}. "
            f"Numeric columns: {numeric_cols}."
        )
