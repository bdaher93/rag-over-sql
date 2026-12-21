"""
Excel Renderer — Layer 6
Generates a formatted .xlsx file and returns a download URL.
File is written to /tmp with a UUID filename; served by GET /download/{file_id}.
"""

from __future__ import annotations

import uuid
import asyncio
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from app.models import ExcelPayload

HEADER_FILL = PatternFill("solid", fgColor="043A4A")   # dark teal
HEADER_FONT = Font(name="Calibri", bold=True, color="FFFFFF", size=11)
ALT_ROW_FILL = PatternFill("solid", fgColor="F4F7F9")
THIN_BORDER = Border(
    bottom=Side(style="thin", color="E5E7EB"),
)
EXPORT_DIR = Path("/tmp")


class ExcelRenderer:

    async def render(self, df: pd.DataFrame, sql: str) -> ExcelPayload:
        file_id = uuid.uuid4().hex[:12]
        filename = f"export_{file_id}.xlsx"
        path = EXPORT_DIR / f"rag_excel_{file_id}.xlsx"

        # Run synchronous openpyxl work in executor so we don't block the event loop
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, self._write_xlsx, df, path)

        return ExcelPayload(
            download_url=f"/download/{file_id}",
            filename=filename,
            row_count=len(df),
            sql_used=sql,
        )

    def _write_xlsx(self, df: pd.DataFrame, path: Path) -> None:
        # Write via pandas first, then reopen with openpyxl to apply formatting
        df.to_excel(path, index=False, engine="openpyxl")

        wb = load_workbook(path)
        ws = wb.active

        # Format header row
        for cell in ws[1]:
            cell.fill = HEADER_FILL
            cell.font = HEADER_FONT
            cell.alignment = Alignment(horizontal="left", vertical="center")

        # Alternate row shading + bottom border on all cells
        for row_idx, row in enumerate(ws.iter_rows(min_row=2), start=2):
            fill = ALT_ROW_FILL if row_idx % 2 == 0 else None
            for cell in row:
                if fill:
                    cell.fill = fill
                cell.border = THIN_BORDER

        # Auto-fit column widths (cap at 50)
        for col_idx, col_cells in enumerate(ws.columns, start=1):
            max_len = max(
                (len(str(c.value)) if c.value is not None else 0 for c in col_cells),
                default=10,
            )
            ws.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 4, 50)

        # Freeze header row
        ws.freeze_panes = "A2"

        wb.save(path)
