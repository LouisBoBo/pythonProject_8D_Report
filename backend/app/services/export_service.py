from __future__ import annotations

import io
from pathlib import Path

from docx import Document
from docx.shared import Pt

from app.schemas.report import ReportContent

TEMPLATES_DIR = Path(__file__).resolve().parents[3] / "templates"


def _add_heading(doc: Document, text: str) -> None:
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.bold = True
    run.font.size = Pt(12)


def _add_lines(doc: Document, lines: list[str]) -> None:
    for line in lines:
        if line.strip():
            doc.add_paragraph(line.strip())


def export_report_docx(content: ReportContent) -> bytes:
    template_path = TEMPLATES_DIR / "8d_report.docx"
    if template_path.exists():
        doc = Document(str(template_path))
    else:
        doc = Document()
        doc.add_heading("PCB 品质 8D 报告", level=0)

    meta = content.meta
    doc.add_paragraph(f"料号：{meta.part_no}")
    doc.add_paragraph(f"客户：{meta.customer}")
    doc.add_paragraph(f"状态：{meta.status}")
    doc.add_paragraph(f"8D编号：{meta.c8d_number}")
    doc.add_paragraph(f"问题描述：{meta.summary}")
    doc.add_paragraph("")

    _add_heading(doc, "D1 成立团队")
    doc.add_paragraph(content.d1_team.content)

    _add_heading(doc, "D2 问题描述")
    d2 = content.d2_problem
    _add_lines(
        doc,
        [
            f"【产品】{d2.product}",
            f"【现象】{d2.phenomenon}",
            f"【发现工序】{d2.discovery_process}",
            f"【影响数量】{d2.affected_qty}",
        ],
    )

    _add_heading(doc, "D3 临时措施")
    doc.add_paragraph(f"【{content.d3_containment.title}】")
    for i, item in enumerate(content.d3_containment.items, 1):
        doc.add_paragraph(f"{i}. {item}")

    _add_heading(doc, "D4 根本原因分析")
    doc.add_paragraph(f"不良现象：{content.d4_root_cause.defect_phenomenon}")
    for step in content.d4_root_cause.why_chain:
        doc.add_paragraph(f"↓ {step.why}")
        doc.add_paragraph(f"→ {step.answer}")

    _add_heading(doc, "D5 永久纠正措施")
    for i, item in enumerate(content.d5_corrective.items, 1):
        doc.add_paragraph(f"{i}. {item}")

    _add_heading(doc, "D6 措施验证")
    doc.add_paragraph("【验收标准】")
    for item in content.d6_verification.criteria:
        doc.add_paragraph(f"• {item}")

    _add_heading(doc, "D7 预防再发")
    doc.add_paragraph("【预防再发措施】")
    for i, item in enumerate(content.d7_prevention.items, 1):
        doc.add_paragraph(f"{i}. {item}")

    _add_heading(doc, "D8 团队表彰与关闭")
    doc.add_paragraph("【团队成果确认】")
    for item in content.d8_closure.confirmations:
        doc.add_paragraph(f"• {item}")

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
