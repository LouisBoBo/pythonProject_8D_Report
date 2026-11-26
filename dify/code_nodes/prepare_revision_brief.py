"""Dify 代码节点 — 从评估结果提炼「下一轮生成」修订指令（智能体 Observe → Think 桥梁）。

入参:
  evaluation_json   string  parse_evaluation_json.evaluation_json
  total_score       string  当前加权总分
  agent_round       string  当前轮次（1 起）
  previous_report_json  string  上一轮定稿 report_json（可选）

出参:
  revision_brief    string  供生成 LLM 阅读的修订清单（Markdown 纯文本）
  revision_targets_json string  结构化修订章节键，如 ["d4_root_cause","d5_corrective"]
  should_continue   string  true | false — 是否继续循环（未合格且未达上限）
  agent_round_next  string  下一轮轮次编号
  message           string  成功 | 失败原因
"""

from __future__ import annotations

import json
from typing import Any

PASS_THRESHOLD = 85.0
DEFAULT_MAX_ROUNDS = 5
MAX_BRIEF_CHARS = 6000

# 低分优先修订（与 parse_evaluation_json 权重一致）
SECTION_PRIORITY: tuple[str, ...] = (
    "d4_root_cause",
    "d5_corrective",
    "d6_verification",
    "d3_containment",
    "d2_problem",
    "d7_prevention",
    "d1_team",
    "d8_closure",
)

SECTION_LABELS: dict[str, str] = {
    "d1_team": "D1 成立团队",
    "d2_problem": "D2 问题描述",
    "d3_containment": "D3 临时遏制",
    "d4_root_cause": "D4 根因分析",
    "d5_corrective": "D5 永久对策",
    "d6_verification": "D6 措施验证",
    "d7_prevention": "D7 预防再发",
    "d8_closure": "D8 结案表彰",
}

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

SECTION_WEIGHTS: dict[str, int] = {
    "d1_team": 5,
    "d2_problem": 8,
    "d3_containment": 10,
    "d4_root_cause": 25,
    "d5_corrective": 20,
    "d6_verification": 15,
    "d7_prevention": 10,
    "d8_closure": 7,
}


def _parse_eval(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _to_int(value: Any, default: int = 1) -> int:
    try:
        return max(1, int(float(str(value or default))))
    except (TypeError, ValueError):
        return default


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(str(value or default))
    except (TypeError, ValueError):
        return default


def _section_gaps(sections: dict[str, Any]) -> list[dict[str, Any]]:
    gaps: list[dict[str, Any]] = []
    for key in SECTION_PRIORITY:
        block = sections.get(key)
        if not isinstance(block, dict):
            continue
        raw = _to_float(block.get("raw_score"))
        if raw >= 85:
            continue
        gaps.append(
            {
                "key": key,
                "label": SECTION_LABELS.get(key, key),
                "raw_score": raw,
                "issues": [str(x).strip() for x in (block.get("issues") or []) if str(x).strip()],
                "suggestions": [str(x).strip() for x in (block.get("suggestions") or []) if str(x).strip()],
            }
        )
    # 分越低越优先；同分则章节权重越高越优先（避免同分 80 时误选 D8/D1）
    gaps.sort(
        key=lambda g: (
            g["raw_score"],
            -SECTION_WEIGHTS.get(g["key"], 0),
            SECTION_PRIORITY.index(g["key"]),
        )
    )
    return gaps


def _infer_sections_from_text(lines: list[str]) -> list[str]:
    """从 critical_gaps / priority_actions 文本推断必改章节。"""
    blob = " ".join(lines).lower()
    mapping: tuple[tuple[str, str], ...] = (
        ("d2", "d2_problem"),
        ("d3", "d3_containment"),
        ("d4", "d4_root_cause"),
        ("d5", "d5_corrective"),
        ("d6", "d6_verification"),
        ("d7", "d7_prevention"),
        ("d8", "d8_closure"),
        ("d1", "d1_team"),
        ("问题描述", "d2_problem"),
        ("围堵", "d3_containment"),
        ("根因", "d4_root_cause"),
        ("永久对策", "d5_corrective"),
        ("验证", "d6_verification"),
        ("预防", "d7_prevention"),
        ("结案", "d8_closure"),
        ("团队", "d1_team"),
    )
    found: list[str] = []
    for hint, key in mapping:
        if hint in blob and key not in found:
            found.append(key)
    return found


def _order_gaps_for_rewrite(
    gaps: list[dict[str, Any]],
    *,
    critical_lines: list[str],
    priority_lines: list[str],
) -> list[dict[str, Any]]:
    forced_keys = _infer_sections_from_text(critical_lines + priority_lines)
    by_key = {g["key"]: g for g in gaps}
    ordered: list[dict[str, Any]] = []
    for key in forced_keys:
        if key in by_key:
            ordered.append(by_key[key])
    for g in gaps:
        if g["key"] not in forced_keys:
            ordered.append(g)
    return ordered


def _weak_dimensions(block: dict[str, Any], threshold: float = 7.0) -> list[str]:
    dims = block.get("dimensions") if isinstance(block.get("dimensions"), dict) else {}
    weak: list[str] = []
    for key, label in DIMENSION_LABELS.items():
        try:
            score = float(dims.get(key, 10))
        except (TypeError, ValueError):
            score = 10.0
        if score < threshold:
            weak.append(f"{label}={score:.0f}")
    return weak


def _rewrite_focus(gaps: list[dict[str, Any]], limit: int = 3) -> list[str]:
    focus: list[str] = []
    for g in gaps[:limit]:
        key = g["key"]
        weight = SECTION_WEIGHTS.get(key, 0)
        label = g["label"]
        if key == "d4_root_cause":
            focus.append(f"**{label}（权重{weight}%）**：重写 why_chain 4 层 answer，保留【维度】前缀与证据标注，修正 issues 中指出的逻辑/证据问题")
        elif key == "d5_corrective":
            focus.append(f"**{label}（权重{weight}%）**：每条对策须【D4-Ln】对应 why 层，解决 issues 中的逻辑断裂，禁止空泛套话")
        elif key == "d1_team":
            focus.append(
                f"**{label}（权重{weight}%）**：补充设备工程师、MES/IT、SQE 接口人（可【待指定】）及职责范围"
            )
        elif key == "d7_prevention":
            focus.append(
                f"**{label}（权重{weight}%）**：须含 MES 数据完整性系统防错（必填校验/自动拦截）"
            )
        elif key == "d6_verification":
            focus.append(f"**{label}（权重{weight}%）**：每条须【验D5-Ln】可量化验证 D5，补 numbers/批次/比例")
        else:
            focus.append(f"**{label}（权重{weight}%）**：按 issues/suggestions 重写该节")
    return focus


def _collect_revision_targets(
    gaps: list[dict[str, Any]],
    *,
    gap_limit: int,
) -> list[str]:
    """结构化修订目标，供 compose/parse 直接消费，避免 regex 再解析 brief。"""
    seen: list[str] = []
    for g in gaps[:gap_limit]:
        key = g.get("key")
        if key and key not in seen:
            seen.append(str(key))
    return seen


def _score_lift_hints(gaps: list[dict[str, Any]], total_score: float) -> list[str]:
    """按章节权重估算提分优先级，写入 R2 brief 供生成 LLM 参考。"""
    need = max(0.0, PASS_THRESHOLD - total_score)
    if need <= 0 or not gaps:
        return []
    lines = [
        f"**距离合格线 {PASS_THRESHOLD:.0f} 还差 {need:.1f} 分**，按权重优先提分：",
    ]
    for g in gaps[:5]:
        w = SECTION_WEIGHTS.get(g["key"], 0)
        raw = g.get("raw_score", 0)
        target = min(95.0, max(raw + 6.0, 88.0))
        lines.append(
            f"- **{g['label']}**（权重 {w}%）：当前节分 {raw:.1f} → 目标 ≥{target:.0f}"
        )
    lines.append(
        "- **D4+D5+D6 合计权重 60%**：三节同时补强通常可提升 8–15 加权分"
    )
    return lines


def _sanitize_revision_line(text: str) -> str:
    """评估建议与修订原则冲突时软化表述（如：禁止删除待现场确认标注）。"""
    t = text.strip()
    if "删除" in t and "待现场确认" in t:
        return t.replace(
            "删除'[待现场确认]'",
            "减少'[待现场确认]'占位、补充已握证据",
        ).replace(
            "删除'待现场确认'",
            "减少'待现场确认'占位、补充已握证据",
        )
    if "移除所有" in t and "待确认" in t:
        return t.replace("移除所有'待确认'字样", "减少'待确认'占位、补充已握证据")
    return t


def _build_brief(
    *,
    eval_data: dict[str, Any],
    total_score: float,
    agent_round: int,
    max_rounds: int = DEFAULT_MAX_ROUNDS,
) -> str:
    overall = eval_data.get("overall") if isinstance(eval_data.get("overall"), dict) else {}
    qualified = str(overall.get("qualified") or "").strip()
    summary = eval_data.get("summary") if isinstance(eval_data.get("summary"), dict) else {}
    cross = eval_data.get("cross_cutting") if isinstance(eval_data.get("cross_cutting"), dict) else {}
    sections = eval_data.get("sections") if isinstance(eval_data.get("sections"), dict) else {}

    critical = [str(x).strip() for x in (summary.get("critical_gaps") or []) if str(x).strip()]
    priorities = [str(x).strip() for x in (summary.get("priority_actions") or []) if str(x).strip()]

    gaps = _order_gaps_for_rewrite(
        _section_gaps(sections),
        critical_lines=critical,
        priority_lines=priorities,
    )
    # 双轮模式：D4(25%)+D5(20%)+D2(8%) 是过线关键，强制排在 brief 前列
    if max_rounds <= 2:
        must_keys = (
            "d4_root_cause",
            "d5_corrective",
            "d2_problem",
            "d7_prevention",
            "d3_containment",
            "d1_team",
        )
        by_key = {g["key"]: g for g in gaps}
        gaps = [by_key[k] for k in must_keys if k in by_key] + [g for g in gaps if g["key"] not in must_keys]
    is_final_revision = (agent_round + 1) >= max_rounds
    near_pass = total_score >= (PASS_THRESHOLD - 5.0)  # ≥80 视为临近合格
    # 临近合格或终轮：扩大修订面，避免只改 2 节差 1–2 分仍不过线
    if is_final_revision and max_rounds >= 3 and not near_pass:
        gap_limit = 2
        rewrite_limit = 2
    else:
        gap_limit = min(6, len(gaps)) if gaps else 5
        rewrite_limit = min(6, len(gaps)) if gaps else 3
        if near_pass:
            gap_limit = min(8, max(gap_limit, len(gaps)))
            rewrite_limit = gap_limit
    rewrite = _rewrite_focus(gaps, limit=rewrite_limit)
    revision_targets = _collect_revision_targets(gaps, gap_limit=gap_limit)

    lines: list[str] = [
        f"## 修订指令摘要（承接第 {agent_round} 轮评估，目标第 {agent_round + 1} 轮生成）",
        "",
        f"**上一轮总分：** {total_score:.1f} / 100（合格线 {PASS_THRESHOLD}，当前：{qualified or '不合格'}）",
        f"**本轮目标：** 总分 ≥ {PASS_THRESHOLD:.0f}（至少再提升 {max(0.0, PASS_THRESHOLD - total_score):.1f} 分）",
        f"**修订章节键：** {','.join(revision_targets) if revision_targets else 'd2_problem,d4_root_cause'}",
        "",
    ]
    if max_rounds <= 2 and is_final_revision:
        lines.append(
            "**双轮模式：** 本轮为最后一次修订，须**一次性**消除下方全部 critical_gaps 与低分章节问题，勿拆留到下一轮。"
        )
        lines.append("")
    lines.extend(
        [
        "## 你的任务",
        "1. 阅读 MES 上下文与上一轮报告，**针对下列全部扣分项重写对应章节**",
        "2. 保持 D2 现象 / MES 事实一致；修正 D4→D5→D6 逻辑链断裂",
        "3. 禁止空泛套话；对策须可执行、可验证",
        "4. 输出完整 D1–D8 JSON（不是 diff）",
        "",
        ]
    )

    if rewrite:
        lines.append("## 本轮必改章节（优先 critical_gaps，其次低分高权重节）")
        lines.extend(f"- {x}" for x in rewrite)
        lines.append("")

    if near_pass or (max_rounds <= 2 and is_final_revision):
        lift = _score_lift_hints(gaps, total_score)
        if lift:
            lines.append(
                "## 提分策略（临近合格线，须一次性过线）"
                if near_pass
                else "## 提分策略（终轮修订，须一次性过线）"
            )
            lines.extend(lift)
            lines.append("")

    exec_summary = str(summary.get("executive_summary") or "").strip()
    if exec_summary:
        lines.extend(["## 评审总评", exec_summary, ""])

    if critical:
        lines.append("## 关键缺口（必须在本轮修订中消除）")
        lines.extend(f"- {x}" for x in critical[:6])
        lines.append("")

    if priorities:
        lines.append("## 优先动作")
        lines.extend(f"- {x}" for x in priorities[:6])
        lines.append("")

    if gaps:
        lines.append("## 分章节扣分与修改要求（按优先级）")
        for g in gaps[:gap_limit]:
            lines.append(f"### {g['label']}（节分 {g['raw_score']:.1f}/100，权重 {SECTION_WEIGHTS.get(g['key'], 0)}%）")
            block = sections.get(g["key"]) if isinstance(sections.get(g["key"]), dict) else {}
            weak_dims = _weak_dimensions(block)
            if weak_dims:
                lines.append(f"- **低分维度：** {', '.join(weak_dims[:5])}")
            for issue in g["issues"][:4]:
                lines.append(f"- **问题：** {_sanitize_revision_line(issue)}")
            for sug in g["suggestions"][:3]:
                lines.append(f"- **建议：** {_sanitize_revision_line(sug)}")
            if not g["issues"] and not g["suggestions"]:
                lines.append("- **问题：** 该节综合质量不足，请对照 MES 与 5Why 逻辑链全面重写")
            lines.append("")

    cross_notes = str(cross.get("notes") or "").strip()
    cross_scores = {
        "D4→D8 逻辑链": _to_float(cross.get("d4_to_d8_chain")),
        "MES 可追溯": _to_float(cross.get("mes_traceability")),
        "PCB 专业度": _to_float(cross.get("pcb_industry_fit")),
    }
    weak_cross = [f"{k}={v:.1f}" for k, v in cross_scores.items() if v < 7]
    if weak_cross or cross_notes:
        lines.append("## 跨章节")
        if weak_cross:
            lines.append(f"- 薄弱项：{', '.join(weak_cross)}")
        if cross_notes:
            lines.append(f"- {cross_notes}")
        lines.append("")

    lines.extend(
        [
            "## 修订原则",
            "- D4 根因须与 MES 主因、用户异常说明一致（现象≠根因时须分层表述）",
            "- D5 每条须对应 D4 某层 why；D6 须可量化验证 D5",
            "- 保留 `[MES:…]` / `[待现场确认:…]` / `[规则:…]` 证据标注习惯",
            "",
        ]
    )
    text = "\n".join(lines).strip()
    if len(text) > MAX_BRIEF_CHARS:
        text = text[:MAX_BRIEF_CHARS] + "\n\n... [修订指令已截断，请优先处理上文必改章节]"
    return text, revision_targets


def _json_recovery_brief(agent_round: int, parse_message: str) -> str:
    hint = (parse_message or "").strip() or "上一轮 report_json 为空或评估失败"
    return "\n".join(
        [
            f"# 第 {agent_round + 1} 轮强制重写（解析/评估失败恢复）",
            "",
            "## 失败原因",
            hint,
            "",
            "## 必做",
            "1. **只输出一个合法 JSON 对象**（不要 Markdown 代码块、不要注释、禁止尾逗号）",
            "2. 必须包含 d1_team、d2_problem、d3_containment、d4_root_cause、d5_corrective、d6_verification、d7_prevention、d8_closure",
            "3. 优先调用 read_skeleton / read_mes_context，在骨架上润色 D4–D8，勿整篇自由发挥",
            "4. 字符串内不要裸换行；不要使用中文弯引号 “ ”",
            "5. D4 why_chain ≥3 层，D5 ≥3 条且对齐 D4，D6 可量化验证 D5",
            "",
        ]
    )


def main(
    evaluation_json: str = "",
    total_score: str = "0",
    qualified: str = "",
    agent_round: str = "1",
    max_agent_rounds: str = "5",
    previous_report_json: str = "",
    parse_message: str = "",
) -> dict[str, str]:
    round_num = _to_int(agent_round, 1)
    max_rounds = _to_int(max_agent_rounds, DEFAULT_MAX_ROUNDS)
    score = _to_float(total_score)

    eval_data = _parse_eval(evaluation_json)
    if not eval_data and qualified != "合格":
        # 解析失败导致评估为空时，仍应继续循环，否则会 1 轮 0 分直接停环、报告为空
        if round_num < max_rounds:
            targets = ["d4_root_cause", "d5_corrective", "d6_verification"]
            return {
                "revision_brief": _json_recovery_brief(round_num, parse_message),
                "revision_targets_json": json.dumps(targets, ensure_ascii=False),
                "should_continue": "true",
                "agent_round_next": str(round_num + 1),
                "message": "评估缺失，已生成 JSON 修复修订指令并继续",
            }
        return {
            "revision_brief": "",
            "revision_targets_json": "[]",
            "should_continue": "false",
            "agent_round_next": str(round_num),
            "message": "evaluation_json 为空且已达最大轮次，无法继续",
        }

    is_pass = qualified == "合格" or score >= PASS_THRESHOLD
    if is_pass:
        return {
            "revision_brief": "",
            "revision_targets_json": "[]",
            "should_continue": "false",
            "agent_round_next": str(round_num),
            "message": f"已合格（{score:.1f} 分），无需继续",
        }

    if round_num >= max_rounds:
        return {
            "revision_brief": "",
            "revision_targets_json": "[]",
            "should_continue": "false",
            "agent_round_next": str(round_num),
            "message": f"已达最大轮次 {max_rounds}（{score:.1f} 分），停止循环",
        }

    brief, targets = _build_brief(
        eval_data=eval_data,
        total_score=score,
        agent_round=round_num,
        max_rounds=max_rounds,
    )
    return {
        "revision_brief": brief,
        "revision_targets_json": json.dumps(targets, ensure_ascii=False),
        "should_continue": "true",
        "agent_round_next": str(round_num + 1),
        "message": "成功",
    }
