"""将生成引擎（Dify / LangGraph）产出的章节字典合并进 ReportContent。"""

from __future__ import annotations

from typing import Any

from app.schemas.report import ReportContent


def merge_generated_report(
    current: ReportContent,
    generated: dict[str, Any],
) -> ReportContent:
    data = current.model_dump()
    for key, value in (generated or {}).items():
        if key not in data:
            continue
        if isinstance(value, dict) and isinstance(data.get(key), dict):
            data[key] = {**data[key], **value}
        else:
            data[key] = value
    return ReportContent.model_validate(data)
