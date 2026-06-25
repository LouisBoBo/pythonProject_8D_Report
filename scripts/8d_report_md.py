"""将定稿 report_json + evaluation_json 渲染为 Markdown。"""

from __future__ import annotations

from typing import Any

SECTION_ORDER: list[tuple[str, str]] = [
    ("d1_team", "D1 成立团队"),
    ("d2_problem", "D2 问题描述"),
    ("d3_containment", "D3 临时遏制"),
    ("d4_root_cause", "D4 根本原因分析"),
    ("d5_corrective", "D5 永久纠正措施"),
    ("d6_verification", "D6 措施验证"),
    ("d7_prevention", "D7 预防再发"),
    ("d8_closure", "D8 结案表彰"),
]

DIMENSION_LABELS: dict[str, str] = {
    "safety": "安全性",
    "reliability": "可靠性",
    "feasibility": "可行性",
    "usability": "可用性",
    "confidence": "置信度",
    "stakeholder_acceptance": "多方认可",
    "completeness": "完整性",
    "logical_consistency": "逻辑一致性",
}


def _esc(text: Any) -> str:
    return str(text or "").replace("|", "\\|").strip()


def render_report_body(report: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    meta = report.get("meta") if isinstance(report.get("meta"), dict) else {}
    if meta:
        for key, label in (
            ("part_no", "料号"),
            ("c8d_number", "8D编号"),
            ("customer", "客户"),
            ("abnormal_reason", "异常原因"),
            ("summary", "摘要"),
        ):
            val = meta.get(key)
            if val:
                lines.append(f"- **{label}**：{_esc(val)}")
        if lines:
            lines.append("")

    d1 = report.get("d1_team") if isinstance(report.get("d1_team"), dict) else {}
    content = d1.get("content")
    if content:
        lines.extend(["#### D1 成立团队", "", _esc(content), ""])

    d2 = report.get("d2_problem") if isinstance(report.get("d2_problem"), dict) else {}
    if d2:
        lines.append("#### D2 问题描述")
        lines.append("")
        for key, label in (
            ("product", "产品"),
            ("phenomenon", "现象"),
            ("discovery_process", "发现工序"),
            ("affected_qty", "影响数量"),
        ):
            val = d2.get(key)
            if val:
                lines.append(f"- **{label}**：{_esc(val)}")
        lines.append("")

    d3 = report.get("d3_containment") if isinstance(report.get("d3_containment"), dict) else {}
    items = d3.get("items") if isinstance(d3.get("items"), list) else []
    if items or d3.get("title"):
        lines.append(f"#### D3 {_esc(d3.get('title') or '临时遏制措施')}")
        lines.append("")
        for i, item in enumerate(items, 1):
            lines.append(f"{i}. {_esc(item)}")
        lines.append("")

    d4 = report.get("d4_root_cause") if isinstance(report.get("d4_root_cause"), dict) else {}
    if d4:
        lines.append("#### D4 根本原因分析")
        lines.append("")
        if d4.get("defect_phenomenon"):
            lines.append(f"**不良现象**：{_esc(d4['defect_phenomenon'])}")
            lines.append("")
        chain = d4.get("why_chain") if isinstance(d4.get("why_chain"), list) else []
        for step in chain:
            if not isinstance(step, dict):
                continue
            why = _esc(step.get("why"))
            ans = _esc(step.get("answer"))
            if why:
                lines.append(f"- **{why}**")
            if ans:
                lines.append(f"  - → {ans}")
        lines.append("")

    d5 = report.get("d5_corrective") if isinstance(report.get("d5_corrective"), dict) else {}
    d5_items = d5.get("items") if isinstance(d5.get("items"), list) else []
    if d5_items:
        lines.append("#### D5 永久纠正措施")
        lines.append("")
        for i, item in enumerate(d5_items, 1):
            lines.append(f"{i}. {_esc(item)}")
        lines.append("")

    d6 = report.get("d6_verification") if isinstance(report.get("d6_verification"), dict) else {}
    criteria = d6.get("criteria") if isinstance(d6.get("criteria"), list) else []
    if criteria:
        lines.append("#### D6 措施验证")
        lines.append("")
        for item in criteria:
            lines.append(f"- {_esc(item)}")
        lines.append("")

    d7 = report.get("d7_prevention") if isinstance(report.get("d7_prevention"), dict) else {}
    d7_items = d7.get("items") if isinstance(d7.get("items"), list) else []
    if d7_items:
        lines.append("#### D7 预防再发")
        lines.append("")
        for i, item in enumerate(d7_items, 1):
            lines.append(f"{i}. {_esc(item)}")
        lines.append("")

    d8 = report.get("d8_closure") if isinstance(report.get("d8_closure"), dict) else {}
    confirmations = d8.get("confirmations") if isinstance(d8.get("confirmations"), list) else []
    if confirmations:
        lines.append("#### D8 结案表彰")
        lines.append("")
        for i, item in enumerate(confirmations, 1):
            lines.append(f"{i}. {_esc(item)}")
        lines.append("")

    return lines


def render_evaluation_detail(ev: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    overall = ev.get("overall") if isinstance(ev.get("overall"), dict) else {}
    summary = ev.get("summary") if isinstance(ev.get("summary"), dict) else {}
    total = overall.get("total_score") or ev.get("total_score")
    qualified = overall.get("qualified") or ev.get("qualified")
    grade = overall.get("grade") or ""

    lines.append("### 评分概览")
    lines.append("")
    lines.append(f"- **总分**：{total} | **结论**：{_esc(qualified)} | **等级**：{_esc(grade)}")
    if summary.get("executive_summary"):
        lines.append(f"- **摘要**：{_esc(summary['executive_summary'])}")
    lines.append("")

    sections = ev.get("sections") if isinstance(ev.get("sections"), dict) else {}
    if sections:
        lines.append("#### 各章节得分")
        lines.append("")
        lines.append("| 章节 | 原始分 | 权重 | 加权贡献 |")
        lines.append("|------|--------|------|----------|")
        for key, label in SECTION_ORDER:
            sec = sections.get(key)
            if not isinstance(sec, dict):
                continue
            raw = sec.get("raw_score", "-")
            weight = sec.get("weight", "-")
            contrib = sec.get("weighted_contribution", "-")
            lines.append(f"| {label} | {raw} | {weight}% | {contrib} |")
        lines.append("")

    cross = ev.get("cross_cutting") if isinstance(ev.get("cross_cutting"), dict) else {}
    if cross:
        lines.append("#### 跨章节评价")
        lines.append("")
        for key, label in (
            ("d4_to_d8_chain", "D4→D8 逻辑链"),
            ("mes_traceability", "MES 可追溯性"),
            ("pcb_industry_fit", "PCB 行业专业度"),
        ):
            if key in cross:
                lines.append(f"- **{label}**：{cross[key]}")
        if cross.get("notes"):
            lines.append(f"- **备注**：{_esc(cross['notes'])}")
        lines.append("")

    for key, label in SECTION_ORDER:
        sec = sections.get(key)
        if not isinstance(sec, dict):
            continue
        issues = sec.get("issues") if isinstance(sec.get("issues"), list) else []
        highlights = sec.get("highlights") if isinstance(sec.get("highlights"), list) else []
        if not issues and not highlights:
            continue
        lines.append(f"<details><summary>{label} — 评估细节</summary>")
        lines.append("")
        if highlights:
            lines.append("**亮点**")
            for h in highlights:
                lines.append(f"- {_esc(h)}")
            lines.append("")
        if issues:
            lines.append("**问题**")
            for issue in issues:
                lines.append(f"- {_esc(issue)}")
            lines.append("")
        lines.append("</details>")
        lines.append("")

    return lines


def render_case_section(
    *,
    idx: int,
    part_no: str,
    reason: str,
    expected_rule: str,
    report: dict[str, Any] | None,
    evaluation: dict[str, Any] | None,
    total_score: Any,
    qualified: str,
    elapsed_s: float | None = None,
) -> str:
    lines = [
        f"## 用例 #{idx}：{part_no}",
        "",
        f"- **异常描述**：{_esc(reason)}",
        f"- **期望规则**：`{expected_rule}`",
        f"- **评估总分**：**{total_score}**（{_esc(qualified)}）",
    ]
    if elapsed_s is not None:
        lines.append(f"- **生成耗时**：{elapsed_s}s")
    lines.append("")

    if evaluation:
        lines.extend(render_evaluation_detail(evaluation))
    else:
        lines.extend([
            "### 评分概览",
            "",
            f"- **总分**：{total_score} | **结论**：{_esc(qualified)}",
            "- *各章节八维评分明细需 Dify 工作流输出 `evaluation_json`（请确认结束节点已绑定并发布）。*",
            "",
        ])

    if report:
        lines.append("### 8D 报告全文")
        lines.append("")
        lines.extend(render_report_body(report))
    else:
        lines.append("*（未获取到 report_json）*")
        lines.append("")

    lines.append("---")
    lines.append("")
    return "\n".join(lines)


def _score_val(row: dict[str, Any]) -> float:
    try:
        return float(row.get("total_score") or 0)
    except (TypeError, ValueError):
        return 0.0


def render_passed_report(
    rows: list[dict[str, Any]],
    *,
    title: str,
    mode: str,
    baseline: str = "",
    qualified_only: bool = False,
) -> str:
    from datetime import datetime

    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    qualified_rows = [r for r in rows if r.get("include_in_report")]
    all_qualified = qualified_only or all(
        str(r.get("qualified", "")) == "合格" and _score_val(r) >= 85
        for r in qualified_rows
    )
    lines = [
        f"# {title}",
        "",
        f"- **生成时间**：{ts}",
        f"- **运行模式**：{mode}",
        f"- **合格线**：≥85 分",
    ]
    if baseline:
        lines.append(f"- **基线参考**：{baseline}")
    lines.append(f"- **收录用例**：{len(qualified_rows)} 条")
    lines.append("")

    lines.append("## 汇总表")
    lines.append("")
    if all_qualified:
        lines.append("| # | 料号 | 异常 | 总分 | 结论 |")
        lines.append("|---|------|------|------|------|")
        for r in qualified_rows:
            lines.append(
                "| {idx} | {part} | {reason} | **{score}** | {qual} |".format(
                    idx=r.get("idx", ""),
                    part=r.get("part_no", ""),
                    reason=_esc(r.get("reason", ""))[:16],
                    score=r.get("total_score", "-"),
                    qual=r.get("qualified", "-"),
                )
            )
    else:
        lines.append("| # | 料号 | 异常 | 总分 | 结论 | 本次≥85 |")
        lines.append("|---|------|------|------|------|---------|")
        for r in qualified_rows:
            ok_now = str(r.get("qualified", "")) == "合格" and _score_val(r) >= 85
            lines.append(
                "| {idx} | {part} | {reason} | **{score}** | {qual} | {ok} |".format(
                    idx=r.get("idx", ""),
                    part=r.get("part_no", ""),
                    reason=_esc(r.get("reason", ""))[:16],
                    score=r.get("total_score", "-"),
                    qual=r.get("qualified", "-"),
                    ok="✓" if ok_now else "✗",
                )
            )
    lines.append("")
    lines.append("---")
    lines.append("")

    for r in qualified_rows:
        lines.append(
            render_case_section(
                idx=int(r.get("idx") or 0),
                part_no=str(r.get("part_no") or ""),
                reason=str(r.get("reason") or ""),
                expected_rule=str(r.get("expected_rule") or ""),
                report=r.get("report") if isinstance(r.get("report"), dict) else None,
                evaluation=r.get("evaluation_json")
                if isinstance(r.get("evaluation_json"), dict)
                else None,
                total_score=r.get("total_score", "-"),
                qualified=str(r.get("qualified") or "-"),
                elapsed_s=r.get("elapsed_s"),
            )
        )

    return "\n".join(lines)
