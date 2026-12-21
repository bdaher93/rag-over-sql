"""
Text Renderer — Layer 6
Uses Claude (Haiku) to narrate query results in natural language.
"""

from __future__ import annotations

import pandas as pd
import anthropic

from app.config import Settings
from app.models import TextPayload


class TextRenderer:
    def __init__(self, settings: Settings):
        self._client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
        self._model = settings.narrator_model

    async def render(self, prompt: str, df: pd.DataFrame, sql: str) -> TextPayload:
        # Summarise the dataframe as compact text to feed to the LLM
        if df.empty:
            data_str = "The query returned no results."
        elif len(df) == 1 and len(df.columns) == 1:
            data_str = f"Result: {df.iloc[0, 0]}"
        else:
            data_str = df.to_string(index=False, max_rows=50)

        response = await self._client.messages.create(
            model=self._model,
            max_tokens=512,
            system=(
                "You are a data analyst narrating query results to a business user. "
                "Be concise, specific, and cite the actual numbers. "
                "Do not repeat the SQL or the question. Plain prose only."
            ),
            messages=[{
                "role": "user",
                "content": f"Question: {prompt}\n\nData:\n{data_str}",
            }],
        )

        answer = response.content[0].text.strip()
        return TextPayload(answer=answer, sql_used=sql)
