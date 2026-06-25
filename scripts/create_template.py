"""生成 Word 模板：python scripts/create_template.py"""

from pathlib import Path

from docx import Document

out = Path(__file__).resolve().parents[1] / "templates" / "8d_report.docx"
out.parent.mkdir(parents=True, exist_ok=True)

doc = Document()
doc.add_heading("PCB 品质 8D 报告", level=0)
doc.add_paragraph("（本模板由系统自动填充各章节内容）")
doc.save(str(out))
print(f"Created {out}")
