"""Excel 导出器：将 Grid 矩阵行集写成 .xlsx（TASK-015）。

工作簿结构：
- Sheet "Items"：矩阵数据，样式化表头（加粗/深色底/白字/边框）、自动筛选、冻结首行；
- Sheet "Metadata"：来源元数据（工作区、过滤条件、列清单、行数、截断告警、生成时间、版本）。
"""
from __future__ import annotations

import io
from datetime import UTC, datetime
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

APP_NAME = "webtest"
APP_VERSION = "0.1.0"

_HEADER_FILL = PatternFill("solid", fgColor="1F2937")
_HEADER_FONT = Font(name="Calibri", bold=True, color="FFFFFF", size=11)
_HEADER_ALIGN = Alignment(horizontal="left", vertical="center", wrap_text=True)
_THIN = Side(style="thin", color="D1D5DB")
_CELL_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_TITLE_FONT = Font(bold=True, size=13)


def _safe_str(value: Any) -> str:
    """单元格统一字符串化（None → 空串；bool/数字保留原样）。"""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def build_items_workbook(
    *,
    title: str | None,
    workspace_name: str,
    columns: list[dict[str, str]],  # [{header, kind, key}]
    rows: list[dict[str, Any]],  # [{"values": [...], }] 或 [{col_key: value}]
    row_values: list[list[Any]],
    filters: dict[str, str | None],
    truncated: bool,
    warnings: list[str] | None = None,
) -> bytes:
    """生成 xlsx 字节流。

    row_values 与 columns 等长对齐，由调用方负责列顺序。
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Items"

    headers = [str(col["header"]) for col in columns]
    n_cols = max(1, len(headers))

    # 表头样式
    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = _HEADER_ALIGN
        cell.border = _CELL_BORDER
    ws.row_dimensions[1].height = 22

    # 数据行
    for r_idx, values in enumerate(row_values, start=2):
        for c_idx in range(1, n_cols + 1):
            cell = ws.cell(row=r_idx, column=c_idx)
            raw = values[c_idx - 1] if c_idx <= len(values) else None
            if isinstance(raw, bool):
                cell.value = "true" if raw else "false"
            elif raw is None:
                cell.value = ""
            else:
                cell.value = raw
            cell.border = _CELL_BORDER

    # 列宽：按表头与采样内容估算（上限 48）
    for c_idx in range(1, n_cols + 1):
        samples = [str(headers[c_idx - 1])]
        for values in row_values[:80]:
            raw = values[c_idx - 1] if c_idx <= len(values) else None
            samples.append(_safe_str(raw))
        width = min(48, max(10, max(len(s) for s in samples) + 2))
        ws.column_dimensions[get_column_letter(c_idx)].width = width

    # 自动筛选 + 冻结首行（表头行有数据时才启用）
    last_col = get_column_letter(n_cols)
    ws.auto_filter.ref = f"A1:{last_col}{max(1, len(row_values) + 1)}"
    ws.freeze_panes = "A2"

    # Metadata 工作表
    meta = wb.create_sheet("Metadata")
    generated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    meta.column_dimensions["A"].width = 24
    meta.column_dimensions["B"].width = 80

    meta_rows: list[tuple[str, str]] = [
        ("Source", f"{APP_NAME} ({APP_VERSION})"),
        ("Title", title or ""),
        ("Workspace", workspace_name),
        ("Generated At", generated_at),
        ("Row Count", str(len(row_values))),
        ("Truncated", "true" if truncated else "false"),
    ]
    for i, (k, v) in enumerate(filters.items(), start=1):
        meta_rows.append((f"Filter: {k}", _safe_str(v) or "(all)"))
    meta_rows.append(("Columns", ", ".join(headers)))
    for i, col in enumerate(columns, start=1):
        meta_rows.append((f"Column {i:02d}", f"{col['header']} ({col['kind']}:{col['key']})"))
    for i, warning in enumerate(warnings or [], start=1):
        meta_rows.append((f"Warning {i:02d}", warning))

    meta.cell(row=1, column=1, value="Export Metadata").font = _TITLE_FONT
    for r_idx, (k, v) in enumerate(meta_rows, start=3):
        kc = meta.cell(row=r_idx, column=1, value=k)
        vc = meta.cell(row=r_idx, column=2, value=v)
        kc.font = Font(bold=True, size=10)
        vc.font = Font(size=10)
        vc.alignment = Alignment(wrap_text=True, vertical="top")

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
