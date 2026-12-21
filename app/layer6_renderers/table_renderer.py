"""
Table Renderer — Layer 6
Returns a paginated JSON payload the frontend can render in a grid.
"""

from __future__ import annotations
from typing import Any

import pandas as pd

from app.models import TablePayload

DEFAULT_PAGE_SIZE = 100


class TableRenderer:

    def render(
        self,
        df: pd.DataFrame,
        sql: str,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> TablePayload:
        total = len(df)
        start = (page - 1) * page_size
        end = start + page_size
        page_df = df.iloc[start:end]

        # Convert to list-of-lists; coerce non-JSON-safe types
        rows: list[list[Any]] = [
            [self._coerce(v) for v in row]
            for row in page_df.itertuples(index=False, name=None)
        ]

        return TablePayload(
            columns=list(df.columns),
            rows=rows,
            total_rows=total,
            page=page,
            page_size=page_size,
            sql_used=sql,
        )

    @staticmethod
    def _coerce(value: Any) -> Any:
        """Make pandas NA / Timestamp / Decimal JSON-safe."""
        import math
        import decimal
        from datetime import date, datetime
        if value is None:
            return None
        if isinstance(value, float) and math.isnan(value):
            return None
        if isinstance(value, decimal.Decimal):
            return float(value)
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        # pandas NA
        try:
            if pd.isna(value):
                return None
        except (TypeError, ValueError):
            pass
        return value
