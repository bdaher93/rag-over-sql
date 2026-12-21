"""
Chart Renderer — Layer 6
Converts a DataFrame into a Plotly figure spec (JSON).
The frontend renders it with Plotly.js — no server-side image generation needed.
"""

from __future__ import annotations
from typing import Literal
import json

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from app.models import ChartPayload

ChartType = Literal["bar", "line", "pie", "scatter", "area"]


class ChartRenderer:

    def render(self, df: pd.DataFrame, sql: str, chart_type: ChartType = "bar") -> ChartPayload:
        fig = self._build_figure(df, chart_type)
        return ChartPayload(
            chart_type=chart_type,
            plotly_spec=json.loads(fig.to_json()),
            sql_used=sql,
        )

    def _build_figure(self, df: pd.DataFrame, chart_type: ChartType) -> go.Figure:
        if df.empty:
            return go.Figure()

        # Infer x (first non-numeric col) and y (first numeric col)
        numeric_cols = df.select_dtypes(include="number").columns.tolist()
        categorical_cols = df.select_dtypes(exclude="number").columns.tolist()

        x_col = categorical_cols[0] if categorical_cols else df.columns[0]
        y_col = numeric_cols[0] if numeric_cols else df.columns[-1]
        color_col = categorical_cols[1] if len(categorical_cols) > 1 else None

        # Use log scale when max/min ratio > 20 (prevents small values being invisible)
        use_log = False
        if y_col in df.columns:
            y_vals = df[y_col].dropna()
            positive = y_vals[y_vals > 0]
            if len(positive) > 1 and positive.max() / positive.min() > 20:
                use_log = True

        common = dict(data_frame=df, x=x_col, y=y_col, color=color_col)

        if chart_type == "bar":
            fig = px.bar(**common, barmode="group", text_auto=True, log_y=use_log)
        elif chart_type == "line":
            fig = px.line(**common, log_y=use_log)
        elif chart_type == "pie":
            fig = px.pie(df, names=x_col, values=y_col)
        elif chart_type == "scatter":
            fig = px.scatter(**common, text=x_col, log_y=use_log)
        elif chart_type == "area":
            fig = px.area(**common, log_y=use_log)
        else:
            fig = px.bar(**common, barmode="group", text_auto=True, log_y=use_log)

        fig.update_traces(textposition="outside")
        fig.update_layout(
            template="plotly_white",
            font_family="DM Sans",
            margin=dict(l=40, r=20, t=40, b=40),
            uniformtext_minsize=8,
            uniformtext_mode="hide",
        )
        return fig
