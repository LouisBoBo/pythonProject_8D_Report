# AUTO-GENERATED — 勿手改。运行: python3 scripts/build_dify_workflow_yaml.py
# 用法：复制本文件全部内容 → Dify 节点「构建 D4 上下文」
# 规则源：dify/rules/d4_defect_rules.yaml

"""Dify 代码节点：构建 D4 根因分析上下文 — build_d4_context

独立节点：从 mes_context 生成 **D4 brief** 与 **完整 8D 骨架（report_skeleton）**。

【出参】
  d4_context       object  → parse_8d_json（含 report_skeleton）
  d4_context_json  string  → LLM Prompt（brief）
  report_skeleton_json string → LLM Prompt（8D 骨架，润色基准）
  message          string

规则唯一源文件：dify/rules/d4_defect_rules.yaml
改规则后：本地直接生效；Dify 需运行 python scripts/build_dify_workflow_yaml.py 重新生成 YAML
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

# 由 scripts/build_dify_workflow_yaml.py 生成 DSL 时注入（Dify 沙箱无 rules 文件时使用）
def _bt_g(row: dict | None, *keys: str, default: str = "") -> str:
    if not row:
        return default
    for key in keys:
        for variant in (key, key.lower(), key.upper()):
            if variant in row and row[variant] is not None:
                s = str(row[variant]).strip()
                if s and s.lower() != "null":
                    return s
    return default


def _normalize_process_label(text: str) -> str:
    return (text or "").strip().replace("工序", "")


def process_name_matches(focus: str, process_name: str) -> bool:
    f = _normalize_process_label(focus)
    p = _normalize_process_label(process_name)
    if not f or not p:
        return False
    return f in p or p in f


def _lot_match(row: dict, occurrence_lot: str) -> bool:
    lot = _bt_g(row, "mo_lot")
    return bool(lot) and lot == occurrence_lot


def _process_match(row: dict, occurrence_process: str) -> bool:
    proc = _bt_g(row, "process_name")
    return bool(proc) and process_name_matches(occurrence_process, proc)


def build_batch_trace(
    *,
    occurrence_lot: str,
    occurrence_process: str,
    ws_log_rows: list[dict],
    ws_param_rows: list[dict],
    inspect_rows: list[dict],
    package_rows: list[dict],
) -> dict[str, Any]:
    lot = (occurrence_lot or "").strip()
    proc = (occurrence_process or "").strip()
    empty: dict[str, Any] = {
        "occurrence_lot": lot,
        "occurrence_process": proc,
        "ws_log_at_occurrence": [],
        "ws_params_at_occurrence": [],
        "ipqc_at_occurrence": [],
        "packages_for_lot": [],
        "has_data": False,
    }
    if not lot:
        return empty

    ws_logs = [
        r for r in ws_log_rows
        if _lot_match(r, lot) and (not proc or _process_match(r, proc))
    ][:8]

    ws_log_ids = {_bt_g(r, "ws_log_id") for r in ws_logs if _bt_g(r, "ws_log_id")}
    ws_params: list[dict] = []
    seen_params: set[str] = set()
    for row in ws_param_rows:
        if _bt_g(row, "mo_lot") != lot:
            continue
        if proc and not _process_match(row, proc):
            continue
        ws_id = _bt_g(row, "ws_log_id")
        if ws_log_ids and ws_id and ws_id not in ws_log_ids:
            continue
        name = _bt_g(row, "param_name")
        if not name or name in ("备注",) or name in seen_params:
            continue
        seen_params.add(name)
        ws_params.append({
            "param_name": name,
            "param_value": _bt_g(row, "param_value"),
            "standard_value": _bt_g(row, "standard_value"),
            "result": _bt_g(row, "result"),
            "process_name": _bt_g(row, "process_name"),
        })
        if len(ws_params) >= 12:
            break

    ipqc = [
        r for r in inspect_rows
        if _lot_match(r, lot) and (not proc or _process_match(r, proc))
    ][:6]

    packages = [r for r in package_rows if _lot_match(r, lot)][:10]

    has_data = bool(ws_logs or ws_params or ipqc or packages)
    return {
        "occurrence_lot": lot,
        "occurrence_process": proc,
        "ws_log_at_occurrence": ws_logs,
        "ws_params_at_occurrence": ws_params,
        "ipqc_at_occurrence": ipqc,
        "packages_for_lot": packages,
        "has_data": has_data,
    }


def summarize_ws_log_line(row: dict) -> str:
    parts = [
        _bt_g(row, "equipment_name"),
        _bt_g(row, "shift"),
        f"操作员{_bt_g(row, 'operator_id')}" if _bt_g(row, "operator_id") else "",
        _bt_g(row, "start_time"),
        f"{_bt_g(row, 'work_qty')}PNL" if _bt_g(row, "work_qty") else "",
    ]
    return "，".join(p for p in parts if p)


_L2_PARAM_PRIORITY = (
    "上压力",
    "下压力",
    "压力",
    "PIN",
    "钉床",
    "对位",
    "平整",
    "治具",
    "显影",
)
_L2_PARAM_SKIP = ("油墨", "批号", "颜色", "备注")


def _compact_param_value(val: str, max_len: int = 18) -> str:
    s = (val or "").strip()
    if len(s) <= max_len:
        return s
    return s[: max_len - 1] + "…"


def _l2_param_score(name: str, abnormal_reason: str = "") -> int:
    score = 0
    for i, kw in enumerate(_L2_PARAM_PRIORITY):
        if kw in name:
            score += 200 - i * 10
    abn = abnormal_reason or ""
    for kw in ("钉床", "压伤", "压力", "PIN"):
        if kw in abn and kw in name:
            score += 40
    if any(skip in name for skip in _L2_PARAM_SKIP):
        score -= 80
    return score


def compact_ws_params_for_l2(
    params: list[dict],
    abnormal_reason: str = "",
    *,
    max_items: int = 4,
    max_chars: int = 68,
) -> str:
    """L2 证据标注：优先压力/PIN 类参数，控制总长度。"""
    scored: list[tuple[int, str]] = []
    for p in params:
        if not isinstance(p, dict):
            continue
        name = _bt_g(p, "param_name")
        val = _bt_g(p, "param_value")
        if not name or not val:
            continue
        part = f"{name}={_compact_param_value(val)}"
        scored.append((_l2_param_score(name, abnormal_reason), part))
    if not scored:
        return ""
    scored.sort(key=lambda x: x[0], reverse=True)
    picked: list[str] = []
    seen_names: set[str] = set()
    for score, part in scored:
        if score < 0:
            continue
        name = part.split("=", 1)[0]
        if name in seen_names:
            continue
        seen_names.add(name)
        picked.append(part)
        if len(picked) >= max_items:
            break
    if not picked:
        picked = [p for _, p in scored[:max_items]]
    text = "，".join(picked)
    if len(text) > max_chars:
        text = text[: max_chars - 1] + "…"
    return text


def compact_ws_log_for_l2(ws_log_lines: list[str], max_chars: int = 48) -> str:
    if not ws_log_lines:
        return ""
    text = ws_log_lines[0]
    if len(text) > max_chars:
        return text[: max_chars - 1] + "…"
    return text


def compact_equipment_for_l2(ws_logs: list[dict], max_chars: int = 20) -> str:
    for row in ws_logs:
        if not isinstance(row, dict):
            continue
        eq = _bt_g(row, "equipment_name")
        if eq:
            return eq[: max_chars - 1] + "…" if len(eq) > max_chars else eq
    return ""


def summarize_packages_detail(packages: list[dict]) -> dict[str, Any]:
    rows = [r for r in packages if isinstance(r, dict)]
    if not rows:
        return {"has_packages": False}

    pkg_qty = 0.0
    statuses: list[str] = []
    status_counts: dict[str, int] = {}
    barcodes: list[str] = []
    outbound_count = 0

    for row in rows:
        try:
            pkg_qty += float(row.get("qty") or 0)
        except (TypeError, ValueError):
            pass
        st = _bt_g(row, "inventory_status_label")
        if st:
            status_counts[st] = status_counts.get(st, 0) + 1
            if st not in statuses:
                statuses.append(st)
            if st == "已出库":
                outbound_count += 1
        bc = _bt_g(row, "barcode")
        if bc and bc not in barcodes:
            barcodes.append(bc)

    qty_text = str(int(pkg_qty)) if pkg_qty == int(pkg_qty) else str(pkg_qty)
    count = len(rows)
    status_part = "、".join(f"{k}×{v}" for k, v in status_counts.items())

    barcode_hint = ""
    if barcodes:
        barcode_hint = (
            f"条码{barcodes[0]}"
            if len(barcodes) == 1
            else f"条码{barcodes[0]}等{count}箱"
        )

    detail_d3 = f"包装{count}箱约{qty_text}PNL"
    if barcode_hint or status_part:
        inner = "，".join(p for p in (barcode_hint, status_part) if p)
        detail_d3 = f"{detail_d3}（{inner}）"

    package_summary = f"包装登记约{qty_text}PNL"
    if statuses:
        package_summary += f"（{'、'.join(statuses)}）"

    return {
        "has_packages": True,
        "pkg_count": count,
        "pkg_qty": pkg_qty,
        "qty_text": qty_text,
        "outbound_count": outbound_count,
        "statuses": statuses,
        "status_summary": status_part,
        "barcode_hint": barcode_hint,
        "detail_d3": detail_d3,
        "package_summary": package_summary,
    }


def package_shipment_context(ctx: dict[str, Any]) -> dict[str, Any]:
    batch_trace = ctx.get("batch_trace") if isinstance(ctx.get("batch_trace"), dict) else {}
    packages = batch_trace.get("packages_for_lot") or []
    info = summarize_packages_detail(packages)
    if info.get("has_packages"):
        lot = _bt_g(batch_trace, "occurrence_lot")
        if not lot:
            lot = str(ctx.get("occurrence_lot") or "").strip()
        info["occurrence_lot"] = lot
    return info


def summarize_batch_trace(trace: dict[str, Any], abnormal_reason: str = "") -> dict[str, Any]:
    if not trace or not trace.get("has_data"):
        return {"has_data": False}

    ws_logs = trace.get("ws_log_at_occurrence") or []
    params = trace.get("ws_params_at_occurrence") or []
    ipqc = trace.get("ipqc_at_occurrence") or []
    packages = trace.get("packages_for_lot") or []

    ws_log_lines = [summarize_ws_log_line(r) for r in ws_logs if isinstance(r, dict)]
    param_parts = [
        f"{_bt_g(p, 'param_name')}={_bt_g(p, 'param_value')}"
        for p in params
        if isinstance(p, dict) and _bt_g(p, "param_name") and _bt_g(p, "param_value")
    ]
    param_dicts = [p for p in params if isinstance(p, dict)]
    params_l2 = compact_ws_params_for_l2(param_dicts, abnormal_reason)
    ws_log_l2 = compact_ws_log_for_l2(ws_log_lines)

    ipqc_lines: list[str] = []
    for row in ipqc:
        if not isinstance(row, dict):
            continue
        label = _bt_g(row, "inspect_type_label") or _bt_g(row, "inspect_type")
        result = _bt_g(row, "result_label") or _bt_g(row, "result_code")
        when = _bt_g(row, "inspect_time")
        ipqc_lines.append(f"{label}{result}（{when}）" if when else f"{label}{result}")

    pkg_info = summarize_packages_detail(packages)
    package_summary = pkg_info.get("package_summary") or ""
    equipment_l2 = compact_equipment_for_l2(ws_logs)
    ipqc_l3 = mes_ipqc_l3_tag(trace)

    return {
        "has_data": True,
        "occurrence_lot": _bt_g(trace, "occurrence_lot"),
        "occurrence_process": _bt_g(trace, "occurrence_process"),
        "ws_log_summary": "；".join(ws_log_lines[:4]),
        "ws_log_summary_l2": ws_log_l2,
        "equipment_l2": equipment_l2,
        "ws_params_text": "，".join(param_parts[:8]),
        "ws_params_text_l2": params_l2,
        "ipqc_summary": "；".join(ipqc_lines[:4]),
        "ipqc_l3_tag": ipqc_l3,
        "package_summary": package_summary,
        "package_detail_d3": pkg_info.get("detail_d3") or "",
        "package_outbound_count": pkg_info.get("outbound_count") or 0,
    }


def mes_l2_evidence_tag(trace: dict[str, Any] | None, abnormal_reason: str = "") -> str:
    summary = summarize_batch_trace(trace or {}, abnormal_reason)
    if not summary.get("has_data"):
        return ""
    params = summary.get("ws_params_text_l2") or summary.get("ws_params_text")
    eq = summary.get("equipment_l2") or ""
    if params:
        if eq and len(params) + len(eq) + 1 <= 68:
            return f"[MES:{params}@{eq}]"
        return f"[MES:{params}]"
    ws = summary.get("ws_log_summary_l2") or summary.get("ws_log_summary")
    if ws:
        return f"[MES:{ws[:80]}]"
    return ""


def mes_ipqc_l3_tag(trace: dict[str, Any] | None, abnormal_reason: str = "") -> str:
    if not trace or not trace.get("has_data"):
        return ""
    ipqc = trace.get("ipqc_at_occurrence") or []
    for row in ipqc:
        if not isinstance(row, dict):
            continue
        label = _bt_g(row, "inspect_type_label") or _bt_g(row, "inspect_type") or "IPQC"
        result = _bt_g(row, "result_label") or _bt_g(row, "result_code")
        if not result:
            continue
        short = f"{label}{result}"
        if len(short) > 28:
            short = short[:27] + "…"
        return f"[MES:{short}]"
    return ""


def d6_criteria_from_batch_trace(
    trace: dict[str, Any] | None,
    process: str = "",
) -> list[str]:
    summary = summarize_batch_trace(trace or {})
    if not summary.get("has_data"):
        return []
    items: list[str] = []
    lot = summary.get("occurrence_lot") or "异常批次"
    proc = process or summary.get("occurrence_process") or "相关工序"

    if summary.get("ipqc_summary"):
        ipqc = summary["ipqc_summary"]
        if "不合格" in ipqc:
            items.append(
                f"【验D5-L3】批次{lot}在{proc} IPQC与D5点检/SOP修订后复测合格，"
                f"改善前记录为{ipqc[:36]}"
            )
        else:
            items.append(
                f"【验D5-L3】批次{lot}在{proc} IPQC首件/巡检连续合格（{ipqc[:36]}），"
                f"与D5点检标准一致"
            )

    if summary.get("package_summary"):
        outbound = int(summary.get("package_outbound_count") or 0)
        pkg = summary.get("package_summary") or ""
        if outbound > 0:
            items.append(
                f"【验D6-出货】核对{pkg}，异常批次已拦截/召回，"
                f"已出库{outbound}箱完成在途拦截与客户通报"
            )
        else:
            items.append(
                f"【验D6-出货】核对{pkg}，确认异常批次未出库或已完成隔离标识，禁止发运"
            )
    return items[:2]


def pending_items_from_batch_trace(
    trace: dict[str, Any] | None,
    abnormal_reason: str = "",
) -> list[str]:
    """有 MES 批次证据时，用已核对事实替代泛化「待现场确认」。"""
    summary = summarize_batch_trace(trace or {}, abnormal_reason)
    if not summary.get("has_data"):
        return []
    items: list[str] = []
    lot = summary.get("occurrence_lot")
    proc = summary.get("occurrence_process")
    ws_short = summary.get("ws_log_summary_l2")
    if ws_short:
        items.append(f"已核对MES：批次{lot}在{proc}过站 {ws_short}")
    params_short = summary.get("ws_params_text_l2")
    if params_short:
        items.append(f"已核对MES：批次{lot}在{proc}报工参数 {params_short}")
    if summary.get("ipqc_summary"):
        items.append(
            f"已核对MES：批次{lot}在{proc} IPQC {summary['ipqc_summary']}"
        )
    if summary.get("package_summary"):
        items.append(
            f"已核对MES：批次{lot} {summary['package_summary']}"
        )
    return items[:4]

_PROCESS_PLACEHOLDERS = frozenset({"", "待确认", "相关", "未知", "N/A", "无"})

_KEYWORD_PROCESS_RULES: list[tuple[tuple[str, ...], str]] = [
    (("MI做错", "MI错误", "阻焊颜色做错", "工程资料错误", "MI阻焊", "工程部做错"), "工程部"),
    (("混货", "混板", "贴错标签", "标签错误", "少板", "缺板"), "包装"),
    (("菲林擦花", "菲林擦伤", "菲林印", "菲林划伤", "定位菲林"), "外层线路"),
    (("PAD", "偏位", "BGA", "图形偏移", "对位", "Mark"), "阻焊"),
    (("过孔掉油", "掉油", "露铜", "VIA", "阻焊假性", "板面露铜"), "阻焊"),
    (("钉床", "压伤"), "阻焊"),
    (("显影不净", "显影不足", "显影残留", "阻焊显影"), "阻焊"),
    (("批量曝光", "曝光不良", "曝光曝反", "贴反", "干膜贴反"), "阻焊"),
    (("板厚", "厚度不合格", "厚度超差", "PP混", "PP用错", "铜箔用错"), "压合"),
    (("开路", "线路开路", "蚀刻开路", "蚀刻不净", "残铜"), "蚀刻"),
    (("短路", "图电短路", "线路短路"), "图电"),
    (("毛刺", "孔毛刺", "孔披锋", "披锋"), "钻孔"),
    (("漏钻", "掉刀", "断刀", "钻孔不良"), "钻孔"),
    (("孔偏", "孔位偏", "钻孔偏位"), "钻孔"),
    (("铜渣", "孔内铜渣"), "钻孔"),
    (("树脂塞孔", "塞孔空洞", "漏树脂"), "树脂塞孔"),
    (("分层", "板分层", "沉铜分层"), "沉铜"),
    (("字符模糊", "白油缺失", "字符缺失", "周期错误"), "字符"),
    (("多锣", "漏锣", "槽孔", "锣型曝边", "外形"), "成型"),
    (("立碑", "SMT"), "阻焊"),
    (("盐雾", "金手指"), "电镀"),
    (("OSP",), "OSP"),
]


def _rp_g(val: Any, default: str = "") -> str:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return str(val)
    return str(val).strip() if val else default


def is_valid_process(proc: str) -> bool:
    text = _rp_g(proc)
    return bool(text) and text not in _PROCESS_PLACEHOLDERS


def normalize_process_label(text: str) -> str:
    return _rp_g(text).replace("工序", "")


def abnormal_tokens(abnormal: str) -> list[str]:
    reason = (abnormal or "").strip()
    tokens: list[str] = []
    seen: set[str] = set()
    if reason:
        low = reason.lower()
        if low not in seen:
            seen.add(low)
            tokens.append(low)
    for part in re.split(r"[/、，,\s]+", reason):
        p = part.strip().lower()
        if len(p) >= 2 and p not in seen:
            seen.add(p)
            tokens.append(p)
    return tokens


def score_text_match(text: str, abnormal: str) -> int:
    if not text or not abnormal:
        return 0
    desc = text.lower()
    reason_lower = abnormal.lower()
    score = 0
    if reason_lower and reason_lower in desc:
        score += 12
    for token in abnormal_tokens(abnormal):
        if len(token) >= 2 and token in desc:
            score += 3
    return score


def extract_process_from_text(text: str) -> str:
    if not text:
        return ""
    matches = re.findall(r"在([^，,。；;\s]{2,20}?)工序", text)
    for proc in reversed(matches):
        proc = _rp_g(proc)
        if is_valid_process(proc) and "料号" not in proc:
            return proc
    m = re.search(r"([^，,。；;\s]{2,16}?)工序(?:发生|出现|检验发现|生产)", text)
    if m:
        proc = _rp_g(m.group(1))
        if is_valid_process(proc) and "料号" not in proc:
            return proc
    return ""


def infer_from_keywords(combined_text: str) -> str:
    text = combined_text or ""
    for keywords, label in _KEYWORD_PROCESS_RULES:
        if any(k in text for k in keywords):
            return label
    return ""


def _load_defect_rules() -> list[dict[str, Any]]:
    try:
        from pathlib import Path

        yaml_path = Path(__file__).resolve().parent.parent / "rules" / "d4_defect_rules.yaml"
    except Exception:
        return []
    if not yaml_path.is_file():
        return []
    try:
        import yaml

        data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        rules = data.get("rules") if isinstance(data, dict) else None
        return rules if isinstance(rules, list) else []
    except Exception:
        return []


def infer_from_defect_rules(combined_text: str, mes_hint: str = "") -> str:
    text = (combined_text or "").upper()
    hint = normalize_process_label(mes_hint)
    best_proc = ""
    best_score = 0
    for rule in _load_defect_rules():
        if not isinstance(rule, dict):
            continue
        hit = False
        score = 0
        for kw in rule.get("keywords") or []:
            kw_s = str(kw)
            if kw_s and kw_s.upper() in text:
                hit = True
                score += 10
                break
        if not hit:
            continue
        processes = [_rp_g(p) for p in (rule.get("processes") or []) if _rp_g(p)]
        if not processes:
            continue
        for proc in processes:
            proc_norm = normalize_process_label(proc)
            boost = 0
            if hint and (hint in proc_norm or proc_norm in hint):
                boost = 8
            elif proc_norm and proc_norm in (combined_text or ""):
                boost = 5
            total = score + boost
            if total > best_score:
                best_score = total
                best_proc = proc
    return best_proc


def _mes_primary_process(ctx: dict) -> tuple[str, str]:
    for key in ("excep_process", "duty_process", "occurrence_process"):
        val = _rp_g(ctx.get(key))
        if is_valid_process(val):
            return val, f"mes:{key}"
    return "", ""


def _historical_process(ctx: dict, abnormal: str) -> tuple[str, str]:
    hist = ctx.get("historical_cases")
    if not isinstance(hist, list):
        return "", ""
    best_proc = ""
    best_score = 0
    for case in hist:
        if not isinstance(case, dict):
            continue
        desc = _rp_g(case.get("problem_desc"))
        score = score_text_match(desc, abnormal)
        proc = _rp_g(case.get("occurrence_process")) or _rp_g(case.get("duty_process"))
        if not is_valid_process(proc):
            continue
        proc_in_abnormal = normalize_process_label(proc) in (abnormal or "")
        if proc_in_abnormal:
            score += 6
        if score > best_score:
            best_score = score
            best_proc = proc
    if best_proc and best_score >= 3:
        return best_proc, "historical_complaint"
    return "", ""


def _d1_focus_process(ctx: dict, abnormal: str) -> tuple[str, str]:
    d1 = ctx.get("d1_team")
    if not isinstance(d1, dict):
        return "", ""
    members = d1.get("members")
    if not isinstance(members, list):
        return "", ""
    for item in members:
        if not isinstance(item, dict):
            continue
        proc = _rp_g(item.get("process"))
        role = _rp_g(item.get("role"))
        if not is_valid_process(proc):
            continue
        if "责任人" in role:
            return proc, "d1_team"
        proc_norm = normalize_process_label(proc)
        if proc_norm in (abnormal or ""):
            return proc, "d1_team"
    return "", ""


def resolve_process_fields(ctx: dict[str, Any], abnormal_reason: str = "") -> dict[str, Any]:
    """返回应写入 mes_context 的工序字段及来源说明。"""
    abnormal = _rp_g(abnormal_reason) or _rp_g(ctx.get("abnormal_reason"))
    problem_desc = _rp_g(ctx.get("problem_desc"))
    defect_type = _rp_g(ctx.get("defect_type"))
    combined = " ".join(p for p in (abnormal, problem_desc, defect_type) if p)

    proc, source = _mes_primary_process(ctx)
    if not proc:
        proc, source = _historical_process(ctx, abnormal)
    if not proc:
        proc = extract_process_from_text(problem_desc) or extract_process_from_text(abnormal)
        if proc:
            source = "text_extract"
    if not proc:
        proc = infer_from_keywords(combined)
        if proc:
            source = "keyword"
    if not proc:
        mes_hint = _rp_g(ctx.get("excep_process")) or _rp_g(ctx.get("duty_process"))
        proc = infer_from_defect_rules(combined, mes_hint)
        if proc:
            source = "defect_rule"
    if not proc:
        proc, source = _d1_focus_process(ctx, abnormal)

    outflow = _rp_g(ctx.get("outflow_process"))
    if not is_valid_process(outflow):
        outflow = ""

    if not proc:
        return {
            "occurrence_process": _rp_g(ctx.get("occurrence_process")) or "待确认",
            "duty_process": _rp_g(ctx.get("duty_process")) or "待确认",
            "excep_process": _rp_g(ctx.get("excep_process")) or "待确认",
            "outflow_process": outflow,
            "process_resolution_source": "unresolved",
        }

    return {
        "occurrence_process": proc,
        "duty_process": _rp_g(ctx.get("duty_process")) if is_valid_process(_rp_g(ctx.get("duty_process"))) else proc,
        "excep_process": _rp_g(ctx.get("excep_process")) if is_valid_process(_rp_g(ctx.get("excep_process"))) else proc,
        "outflow_process": outflow,
        "process_resolution_source": source,
    }


def apply_process_resolution(ctx: dict[str, Any], abnormal_reason: str = "") -> dict[str, Any]:
    """就地更新 ctx 并返回。"""
    resolved = resolve_process_fields(ctx, abnormal_reason)
    ctx.update(resolved)
    return ctx


def patch_d2_d3_with_process(ctx: dict[str, Any], part_no: str = "", abnormal_reason: str = "") -> dict[str, Any]:
    """工序已解析但 D2/D3 仍带占位时，就地修正（build_d4 / parse_8d 兜底用）。"""
    abnormal = _rp_g(abnormal_reason) or _rp_g(ctx.get("abnormal_reason"))
    apply_process_resolution(ctx, abnormal)
    proc = _rp_g(ctx.get("occurrence_process"))
    if not is_valid_process(proc):
        return ctx

    pn = _rp_g(part_no) or _rp_g(ctx.get("part_no"))
    d2 = ctx.get("d2_problem")
    if isinstance(d2, dict):
        d2 = dict(d2)
        if not is_valid_process(_rp_g(d2.get("discovery_process"))):
            d2["discovery_process"] = proc
        phen = _rp_g(d2.get("phenomenon"))
        if phen:
            if "待确认" in phen:
                phen = phen.replace("在待确认工序", f"在{proc}工序")
                phen = phen.replace("待确认工序", f"{proc}工序")
            elif f"在{proc}工序" not in phen and pn and f"料号{pn}发生" in phen:
                phen = phen.replace(f"料号{pn}发生", f"料号{pn}在{proc}工序发生", 1)
            d2["phenomenon"] = phen
        ctx["d2_problem"] = d2

    d3 = ctx.get("d3_containment")
    if isinstance(d3, dict):
        items = d3.get("items")
        if isinstance(items, list):
            patched: list[str] = []
            for item in items:
                s = str(item)
                s = re.sub(r"【待确认·([^】]+)】", rf"【{proc}·\1】", s)
                s = s.replace("已过待确认", f"已过{proc}")
                s = s.replace("该料号待确认相关", f"该料号{proc}相关")
                s = s.replace("暂停该料号待确认工序", f"暂停该料号{proc}工序")
                s = s.replace("待确认相关成品", f"{proc}相关成品")
                s = s.replace("待确认工序", f"{proc}工序")
                patched.append(s)
            ctx["d3_containment"] = {**d3, "items": patched}
    return ctx

_EMBEDDED_RULES_PACK: dict[str, Any] | None = {"version": "2.0.0", "rules": [{"id": "nail_bed_crush", "keywords": ["钉床压伤ICPAD", "钉床", "钉床压伤", "压伤"], "processes": ["阻焊", "绿油", "字符"], "defect_types": [], "domain_keywords": ["钉床压伤ICPAD", "钉床", "压伤", "PIN", "压力", "对位", "钉床压伤"], "forbidden_terms": ["曝光", "CCD", "Mark对位", "PAD偏移", "钻咀", "掉刀", "断刀", "漏钻"], "l_m1e": ["机", "机", "法", "法"], "layer_semantics": {"l1": "钉床对位偏差或压力过大导致板面机械压伤（低不良率时仍可能因大出货量存在客户端风险）", "l2": "{process}钉床压力参数未随板厚/板型动态设定，PIN针平整度或对位偏差超出工艺窗口；因点检表对PIN/压力缺乏量化判定基准，当班点检无法有效识别贴合异常", "l3": "【执行层】{process}钉床相关SOP/WI及点检标准缺乏量化判定基准（如PIN平整度/压力窗口），导致当班无法有效识别异常并拦截；根因是标准缺失而非单纯人为执行偏差", "l4": "【管理层】Control Plan/PFMEA未将钉床压力/PIN对位纳入CCP管控、变更验证及ECN横展"}, "four_m1e": [{"dim": "机", "check": "钉床压力/对位/PIN平整度", "relevance": "高", "basis": "异常描述含钉床/压伤"}, {"dim": "法", "check": "阻焊钉床操作SOP、首件确认", "relevance": "高", "basis": "发生工序阻焊"}, {"dim": "人", "check": "当班操作员SOP执行与培训记录", "relevance": "中", "basis": "4M1E标准项"}, {"dim": "料", "check": "板翘曲/板厚是否影响钉床贴合", "relevance": "中", "basis": "机械压伤关联"}], "why_seed": [{"why": "为什么在{process}工序出现钉床压伤？（L1·【机】）", "answer": "钉床对位偏差或压力过大导致板面机械压伤；低不良率时仍须评估已出货/在制客户端风险", "evidence": "[规则:钉床压伤+{process}]"}, {"why": "为什么钉床压力/PIN对位会超出工艺窗口？（L2·【机】）", "answer": "待现场确认：钉床压力设定记录、PIN平整度点检、换型首件检验结果", "evidence": "[待现场确认:钉床压力/对位/PIN平整度]"}], "d5_hints": {"l1": "校准{process}钉床压力至工艺窗口，更换变形/磨损PIN并整平对位；低不良率场景仍须按MES登记出货/在制范围加严外观全检并通知客户", "l2": "建立钉床压力/PIN平整度/对位开班点检表，每班首件确认，超差停线调整并记录", "l3": "修订《{process}钉床操作SOP/WI》，明确压力/PIN量化标准与首件压伤检查，完成班组培训考核", "l4": "更新Control Plan/PFMEA，将钉床压力/PIN对位纳入CCP，完成ECN横展至同工序同结构产品"}, "d6_hints": {"l1": "连续3批次无钉床压伤类不良；低不良率或大出货量场景须加严出货全检/AQL，首件/换型确认记录完整", "l2": "点检表运行≥2周，开班前记录完整，超差停线处置率100%", "l3": "新版SOP/WI已受控发放，首件确认记录连续3批合格，培训考核100%", "l4": "Control Plan/PFMEA/ECN已批准生效，CCP监控记录连续3批无异常"}, "kb_refs": ["不良#31"]}, {"id": "pad_offset", "keywords": ["PAD偏移", "PAD位偏移", "偏位", "对位偏", "BGA偏位", "BGA偏", "图形偏位", "定位丝印不良", "外层光学点不良", "阻焊偏位"], "processes": ["阻焊", "曝光", "线路", "干膜", "外层线路", "字符"], "defect_types": ["外观", "尺寸"], "domain_keywords": ["PAD", "偏移", "对位", "曝光", "CCD", "Mark", "图形", "PAD位偏移", "BGA偏位", "定位丝印不良", "外层光学点不良", "阻焊偏位"], "forbidden_terms": ["钉床", "PIN针", "钻咀", "掉刀", "断刀", "漏钻"], "l_m1e": ["机", "机", "法", "法"], "layer_semantics": {"l1": "对位系统偏差或基板涨缩导致PAD/图形位置超差", "l2": "{process}曝光/对位精度点检未按Control Plan执行或点检记录缺乏量化监控窗口，导致CCD/对位偏差未在当班被识别并拦截", "l3": "【执行层】Control Plan/SOP未定义{process}Mark对位/X-RAY全尺寸测量标准及超限处置规则，导致首件与点检无法有效拦截PAD偏移；根因是标准缺失而非操作人员疏忽", "l4": "【管理层】PFMEA/Control Plan未将对位精度纳入CCP管控及变更横展验证"}, "four_m1e": [{"dim": "法", "check": "曝光/对位参数、菲林/对位Mark", "relevance": "高", "basis": "PAD偏移典型为对位问题"}, {"dim": "机", "check": "曝光机/对位机精度、CCD对位", "relevance": "高", "basis": "图形偏位"}, {"dim": "料", "check": "基板涨缩、TG值批次一致性", "relevance": "中", "basis": "材料尺寸稳定性"}, {"dim": "法", "check": "首件对位确认与全检记录", "relevance": "中", "basis": "4M1E标准项"}], "why_seed": [{"why": "为什么在{process}工序出现PAD/图形偏移？（L1·【机】）", "answer": "对位系统偏差、基板涨缩或CCD/Mark对位超差导致PAD/BGA图形位置超出图纸公差", "evidence": "[规则:PAD偏移+{process}]"}, {"why": "为什么对位/涨缩控制未能当班拦截？（L2·【机】）", "answer": "曝光/对位精度点检未按Control Plan执行，或首件X-RAY/AOI全尺寸测量缺失/未记录", "evidence": "[待现场确认:对位与测量记录]"}, {"why": "为什么首件/点检无法有效拦截PAD偏移？（L3·【法】）", "answer": "Control Plan/SOP未定义Mark对位与全尺寸测量标准及超限停线处置规则", "evidence": "[规则:PAD偏移标准缺失]"}], "d5_hints": {"l1": "校准{process}曝光/对位/CCD参数至Control Plan窗口，完成首件全尺寸X-RAY/AOI测量合格后再量产", "l2": "建立Mark对位/涨缩/CCD偏差开班点检表，每班首件全尺寸确认，超差停线调整", "l3": "修订{process}对位操作SOP/WI，明确Mark对位与首件全尺寸测量标准，完成培训考核", "l4": "更新Control Plan/PFMEA，将对位精度/涨缩纳入CCP，完成ECN横展"}, "d6_hints": {"l1": "连续3批次PAD/图形偏位无同类不良，首件全尺寸记录完整，AOI/X-RAY检出率100%", "l2": "点检表运行≥2周，首件全尺寸记录完整，超差停线处置率100%", "l3": "新版SOP/WI已受控发放，首件全尺寸连续3批合格，培训考核100%", "l4": "Control Plan/PFMEA/ECN已批准生效，CCP监控连续3批无异常"}, "kb_refs": ["不良#32", "不良#60", "不良#86", "不良#90"]}, {"id": "exposure_batch_defect", "keywords": ["批量曝光", "批量曝光不良", "曝光不良", "曝光不均", "曝光不足", "显影前曝光"], "processes": ["阻焊", "曝光", "线路", "干膜", "外层线路"], "defect_types": [], "domain_keywords": ["曝光", "菲林", "能量", "对位", "显影", "批量", "批量曝光不良"], "forbidden_terms": ["钉床", "PIN针", "钻咀", "掉刀", "PAD偏移", "曝反", "贴反"], "l_m1e": ["机", "法", "法", "法"], "layer_semantics": {"l1": "{process}曝光能量/对位/菲林状态异常导致批量图形不良", "l2": "曝光机能量/对位/菲林安装点检未按Control Plan执行，当班未识别偏差导致批量图形异常", "l3": "曝光SOP/Control Plan缺乏能量窗口、菲林版本与首件确认量化标准及批量异常停线规则", "l4": "PFMEA未将曝光能量/菲林版本纳入CCP及变更验证"}, "d5_hints": {"l1": "校准曝光能量/对位至规范窗口，确认菲林版本与安装正确，首件全检合格后再量产", "l2": "建立曝光能量/菲林/对位开班点检表，首件确认并记录", "l3": "修订曝光SOP/WI，明确能量/菲林/首件标准，完成培训考核", "l4": "更新Control Plan/PFMEA，曝光参数纳入CCP并完成ECN"}, "d6_hints": {"l1": "连续3批次无曝光类不良，首件记录完整", "l2": "点检表运行≥2周，超差停线处置率100%", "l3": "SOP/WI受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "机", "check": "曝光能量/对位/菲林安装", "relevance": "高", "basis": "曝光批量不良"}, {"dim": "法", "check": "曝光SOP、首件确认、菲林版本管控", "relevance": "高", "basis": "曝光工艺"}, {"dim": "料", "check": "菲林版本/有效期、干膜批次", "relevance": "中", "basis": "材料"}, {"dim": "人", "check": "当班操作与点检记录", "relevance": "中", "basis": "4M1E"}], "why_seed": [{"why": "为什么在{process}工序出现批量曝光不良？（L1·【机】）", "answer": "待结合本批不良率分析曝光能量/菲林/对位异常的批量影响", "evidence": "[规则:曝光不良+{process}]"}, {"why": "为什么曝光能量/菲林状态偏差未被当班识别？（L2·【机】）", "answer": "待现场确认：曝光能量设定记录、菲林版本/安装确认、首件检验结果", "evidence": "[待现场确认:曝光能量/菲林/首件]"}], "kb_refs": ["不良#52"]}, {"id": "exposure_reverse", "keywords": ["曝反", "贴反", "曝光曝反", "干膜贴反", "菲林贴反", "曝光贴反"], "processes": ["阻焊", "曝光", "线路", "干膜", "外层线路"], "defect_types": [], "domain_keywords": ["曝反", "贴反", "菲林", "干膜", "方向", "安装", "版本", "曝光曝反"], "forbidden_terms": ["钉床", "钻咀", "钻孔", "掉刀", "断刀", "漏钻", "PAD偏移", "刀具寿命", "MES锁机", "钉床压伤"], "l_m1e": ["法", "法", "法", "法"], "layer_semantics": {"l1": "{process}菲林/干膜贴装方向错误或版本混淆导致图形曝反（100%不良时整批方向/版本异常）", "l2": "贴装工位方向/版本防错标识缺失或开班核对表未按SOP执行，当班未识别贴反风险", "l3": "【执行层】贴装SOP/WI缺乏菲林/干膜方向防错、版本核对与双人复核及首件方向确认量化要求", "l4": "【管理层】PFMEA/Control Plan未将贴装方向/版本纳入CCP、防错验证及ECN横展"}, "d5_hints": {"l1": "立即隔离异常批次，按正确方向/版本重新贴装/曝光，100%首件全检图形方向合格后再量产", "l2": "贴装工位增加方向/版本防错标识与开班核对表，每班首件方向确认并记录", "l3": "修订{process}贴装SOP/WI，明确双人复核与首件方向/版本确认标准，完成培训考核", "l4": "更新Control Plan/PFMEA，贴装方向/版本纳入CCP并完成ECN横展至同工序"}, "d6_hints": {"l1": "连续3批次无曝反/贴反，首件方向/版本确认记录完整", "l2": "防错标识与核对表运行≥2周，超差停线处置率100%", "l3": "SOP/WI受控发放，双人复核记录连续3批完整", "l4": "Control Plan/PFMEA/ECN已生效，CCP监控连续3批无异常"}, "four_m1e": [{"dim": "法", "check": "贴装方向/版本核对与双人复核SOP", "relevance": "高", "basis": "曝反/贴反防错"}, {"dim": "法", "check": "菲林/干膜版本与方向标识管控", "relevance": "高", "basis": "防错"}, {"dim": "料", "check": "菲林/干膜版本/有效期与批次标识", "relevance": "中", "basis": "材料"}, {"dim": "机", "check": "贴装工位防错装置/标识", "relevance": "中", "basis": "防错"}], "why_seed": [{"why": "为什么在{process}工序出现曝反/贴反？（L1·【法】）", "answer": "待结合本批不良率分析菲林/干膜贴装方向或版本混淆的直接影响", "evidence": "[规则:曝反+{process}]"}, {"why": "为什么贴装方向/版本确认流程未能拦截？（L2·【法】）", "answer": "待现场确认：菲林/干膜版本核对记录、贴装方向防错标识、开班确认表", "evidence": "[待现场确认:版本/方向确认]"}], "kb_refs": ["不良#34"]}, {"id": "char_blur", "keywords": ["字符模糊", "字符不清", "字迹模糊", "丝印模糊", "文字模糊", "字符偏淡", "字符偏移", "蓝胶印反"], "processes": ["文字", "字符", "丝印", "喷印"], "defect_types": ["外观"], "domain_keywords": ["字符", "丝印", "油墨", "网版", "刮刀", "模糊", "可读性", "字符偏移", "蓝胶印反"], "forbidden_terms": ["钉床", "钻咀", "漏钻", "曝光对位", "PAD偏移", "蚀刻", "短路"], "l_m1e": ["机", "机", "法", "法"], "layer_semantics": {"l1": "{process}丝印/喷印参数不当或油墨流平性差导致字符边缘模糊、无法识别", "l2": "刮刀压力/速度、网版目数与油墨粘度匹配偏离工艺窗口，或网版局部堵塞导致印迹不实", "l3": "字符SOP/Control Plan缺乏油墨粘度、网版清洁周期与首件字符可读性量化判定标准", "l4": "PFMEA未将字符清晰度纳入CCP；AVI/目检复检项目与丝印参数变更未联动验证"}, "four_m1e": [{"dim": "机", "check": "丝印刮刀压力/速度、喷咀气压/干燥度", "relevance": "高", "basis": "品质分析-字符模糊TOP1"}, {"dim": "法", "check": "油墨粘度/批次、网版清洁与目数匹配", "relevance": "高", "basis": "常见原因-丝印参数/油墨/网版堵塞"}, {"dim": "料", "check": "字符油墨型号/有效期/搅拌脱泡", "relevance": "中", "basis": "油墨质量"}, {"dim": "法", "check": "AVI与人工复检项目一致性", "relevance": "中", "basis": "文字工序良率85.2%预警"}], "why_seed": [{"why": "为什么在{process}工序出现字符模糊？（L1·【机】）", "answer": "待结合本批不良率分析丝印/喷印导致字符不可读的机理", "evidence": "[规则:字符模糊+{process}]"}, {"why": "为什么刮刀/网版/油墨参数偏离窗口？（L2·【机】）", "answer": "待现场确认：刮刀压力速度记录、网版清洁与堵塞状态、油墨粘度测试", "evidence": "[待现场确认:丝印参数/网版/油墨粘度]"}], "d5_hints": {"l1": "校准{process}丝印刮刀压力/速度或喷印气压至工艺窗口，更换堵塞网版，首件字符100%可读性确认后再量产", "l2": "建立网版清洁/油墨粘度/气压开班点检表，每班首件字符清晰度确认并记录", "l3": "修订{process}字符SOP/WI，明确油墨粘度范围、网版清洁周期与首件可读性标准，完成培训考核", "l4": "更新Control Plan/PFMEA，字符清晰度纳入CCP；AVI程序与丝印参数变更联动验证并完成ECN"}, "d6_hints": {"l1": "连续3批次无字符模糊类不良，首件可读性记录完整，文字工序良率恢复≥90%", "l2": "点检表运行≥2周，网版清洁/粘度记录完整，超差停线处置率100%", "l3": "SOP/WI受控发放，AVI与目检项目对照表更新，培训考核100%", "l4": "Control Plan/PFMEA/ECN已生效，CCP监控连续3批无异常"}, "kb_refs": ["不良#91"]}, {"id": "etch_resist_missing", "keywords": ["蚀刻缺胶", "缺胶", "干膜缺胶", "残胶不足", "图形缺胶", "外层显影不净", "外层线路检测频度强化", "外层线路检测频度强化（4M）", "孔径与干膜厚度匹配", "外层干膜破孔", "残膜"], "processes": ["蚀刻", "线路", "外层线路", "AOI", "显影", "压合"], "defect_types": ["外观", "电性"], "domain_keywords": ["缺胶", "干膜", "显影", "蚀刻", "残胶", "图形", "外层显影不净", "蚀刻缺胶", "外层线路检测频度强化", "外层线路检测频度强化（4M）", "孔径与干膜厚度匹配", "外层干膜破孔"], "forbidden_terms": ["钉床", "钻咀", "树脂塞孔", "曝光曝反"], "l_m1e": ["法", "法", "法", "法"], "layer_semantics": {"l1": "{process}前序干膜/油墨图形覆盖不足（缺胶）导致蚀刻后线路图形不完整或异常", "l2": "曝光能量不足/对位偏差或显影过度/不足，导致图形区干膜局部缺失", "l3": "【执行层】曝光/显影SOP缺乏能量窗口、显影终点与首件图形/AOI确认量化标准", "l4": "【管理层】PFMEA/Control Plan未将图形完整性/显影质量纳入CCP及ECN验证"}, "d5_hints": {"l1": "立即隔离异常批次，100%图形/AOI复检；恢复曝光/显影参数至规范，首件图形/AOI确认后再量产", "l2": "建立曝光能量/显影参数/首件图形开班点检表，AOI程序覆盖缺胶特征", "l3": "修订曝光/显影SOP/WI，明确缺胶判定标准与首件确认，完成培训考核", "l4": "Control Plan/PFMEA图形完整性CCP更新并完成ECN横展"}, "d6_hints": {"l1": "连续3批次无缺胶类不良，首件/AOI记录完整", "l2": "点检表运行≥2周", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "法", "check": "曝光能量/对位/菲林状态", "relevance": "高", "basis": "蚀刻缺胶客诉"}, {"dim": "法", "check": "显影终点/显影液参数/侧蚀量", "relevance": "高", "basis": "图形缺胶"}, {"dim": "机", "check": "显影机/曝光机状态", "relevance": "高", "basis": "设备参数"}, {"dim": "法", "check": "AOI/首件图形确认", "relevance": "高", "basis": "流出拦截"}], "why_seed": [{"why": "为什么在{process}工序出现蚀刻缺胶/图形覆盖不足？（L1·【法】）", "answer": "待结合不良率分析曝光/显影异常导致干膜局部缺失的机理", "evidence": "[规则:蚀刻缺胶+{process}]"}, {"why": "为什么曝光/显影参数未能保证图形完整？（L2·【法】）", "answer": "待现场确认：曝光能量、显影参数、首件/AOI图形确认记录", "evidence": "[待现场确认:曝光/显影/首件记录]"}], "kb_refs": ["不良#35", "不良#49", "不良#80", "不良#83", "不良#85"]}, {"id": "etch_circuit_open", "keywords": ["开路", "线路开路", "蚀刻开路", "线路断", "蚀刻断线", "蚀刻过度"], "processes": ["蚀刻", "线路", "外层线路"], "defect_types": ["电性", "外观"], "domain_keywords": ["开路", "断线", "蚀刻", "线路", "导体"], "forbidden_terms": ["钉床", "钻咀", "短路", "曝光对位", "PAD偏移", "字符"], "l_m1e": ["机", "法", "法", "法"], "layer_semantics": {"l1": "蚀刻过度或线路受损导致导体间断形成开路", "l2": "{process}蚀刻时间/速度/药液浓度偏离控制窗口，或前序显影不充分导致局部过蚀", "l3": "蚀刻SOP/Control Plan缺乏蚀刻速率窗口、显影质量确认与首件线宽抽查量化标准", "l4": "PFMEA未将蚀刻速率/显影质量纳入CCP及工程资料（线宽线距）变更验证"}, "four_m1e": [{"dim": "法", "check": "蚀刻时间/速度/药液浓度与添加", "relevance": "高", "basis": "品质分析-开路TOP2蚀刻"}, {"dim": "法", "check": "前序显影质量/干膜完整性", "relevance": "高", "basis": "常见原因-显影不充分"}, {"dim": "法", "check": "线路设计/线宽线距可制造性评核", "relevance": "中", "basis": "常见原因-线路设计问题"}, {"dim": "机", "check": "喷淋压力/喷嘴/传送速度", "relevance": "高", "basis": "蚀刻设备状态"}], "why_seed": [{"why": "为什么在{process}工序出现线路开路？（L1·【机】）", "answer": "待结合不良率分析蚀刻过度或线路损伤导致断开的机理", "evidence": "[规则:开路+{process}]"}, {"why": "为什么蚀刻/显影参数偏离控制窗口？（L2·【法】）", "answer": "待现场确认：蚀刻线参数、药液分析、显影质量与首件线宽测量", "evidence": "[待现场确认:蚀刻参数/显影质量]"}], "d5_hints": {"l1": "恢复{process}蚀刻时间/速度/药液浓度至Control Plan窗口，隔离异常批次并首件线宽/导通确认", "l2": "建立蚀刻参数/药液分析/显影质量开班点检表，超差立即停线调整", "l3": "修订蚀刻SOP/WI，明确蚀刻速率窗口与显影确认项，工程资料线宽可制造性复核", "l4": "更新Control Plan/PFMEA，蚀刻速率纳入CCP并完成ECN横展"}, "d6_hints": {"l1": "连续3批次无开路类不良，首件线宽/导通记录完整", "l2": "点检表与药液分析记录≥2周完整，超差停线率100%", "l3": "SOP/WI受控发放，工程资料评核记录归档", "l4": "Control Plan/PFMEA/ECN已生效"}}, {"id": "pattern_circuit_short", "keywords": ["短路", "线路短路", "图电短路", "图形短路", "线路微短"], "processes": ["图电", "电镀", "外层线路", "线路", "显影", "干膜", "压合"], "defect_types": ["电性"], "domain_keywords": ["短路", "图电", "曝光", "菲林", "显影", "干膜", "图形"], "forbidden_terms": ["钉床", "钻咀", "毛刺", "字符模糊", "FPC开盖", "软硬结合"], "l_m1e": ["机", "机", "法", "法"], "layer_semantics": {"l1": "图形间绝缘间距不足或导体桥连导致线路短路", "l2": "{process}曝光能量不足/菲林对位偏差或显影残留导致图形未正确分离", "l3": "图电/曝光SOP缺乏能量窗口、菲林对位与显影终点量化判定及首件确认标准", "l4": "PFMEA未将曝光能量/显影质量纳入CCP，菲林版本变更未做首件图形确认"}, "four_m1e": [{"dim": "机", "check": "曝光能量/对位/CCD、显影机参数", "relevance": "高", "basis": "品质分析-短路TOP3图电"}, {"dim": "法", "check": "菲林质量/版本/对位Mark", "relevance": "高", "basis": "常见原因-菲林对位偏差"}, {"dim": "法", "check": "显影终点/显影残留检查", "relevance": "高", "basis": "常见原因-显影残留"}, {"dim": "法", "check": "图形间距/阻焊桥设计可制造性", "relevance": "中", "basis": "线路设计"}], "why_seed": [{"why": "为什么在{process}工序出现线路短路？（L1·【机】）", "answer": "待结合不良率分析曝光/显影异常导致图形桥连的机理", "evidence": "[规则:短路+{process}]"}, {"why": "为什么曝光/显影未能保证图形分离？（L2·【机】）", "answer": "待现场确认：曝光能量记录、菲林对位/版本、显影参数与首件检查", "evidence": "[待现场确认:曝光能量/菲林/显影]"}], "d5_hints": {"l1": "校准{process}曝光能量/对位至规范窗口，确认菲林版本正确，首件图形/AOI确认无桥连后再量产", "l2": "建立曝光能量/菲林/显影开班点检表，首件图形确认并记录", "l3": "修订图电/曝光SOP/WI，明确能量/显影终点标准，完成培训考核", "l4": "更新Control Plan/PFMEA，曝光/显影参数纳入CCP并完成ECN"}, "d6_hints": {"l1": "连续3批次无短路类不良，首件图形确认记录完整", "l2": "点检表运行≥2周，菲林版本核对100%", "l3": "SOP/WI受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已生效"}, "kb_refs": ["不良#84"]}, {"id": "drill_burr", "keywords": ["毛刺", "孔毛刺", "钻孔毛刺", "孔口毛刺", "孔披锋", "披锋", "孔口披锋", "锡吹孔", "孔粗不合格"], "processes": ["钻孔", "机械钻孔", "CNC", "FQC", "检验"], "defect_types": ["外观", "尺寸"], "domain_keywords": ["毛刺", "披锋", "钻咀", "钻头", "转速", "进刀", "孔加工", "孔口", "孔披锋", "锡吹孔", "孔粗不合格"], "forbidden_terms": ["钉床", "曝光", "PAD偏移", "字符", "蚀刻开路"], "l_m1e": ["机", "机", "法", "法"], "layer_semantics": {"l1": "钻孔出口/孔壁产生毛刺/孔口披锋，影响后续沉铜/贴装或在FQC检验流出", "l2": "钻咀磨损、主轴转速/进刀速度组合不当或叠板厚度未补偿，导致切削异常产生毛刺", "l3": "【执行层】钻孔SOP/刀具寿命标准缺乏钻咀磨损判定、转速进刀窗口与首件孔壁/孔口披锋检查量化要求", "l4": "【管理层】Control Plan/PFMEA未将钻咀寿命/钻孔参数/孔口质量纳入CCP及换刀验证"}, "four_m1e": [{"dim": "机", "check": "钻咀磨损/寿命、主轴转速/进刀速度", "relevance": "高", "basis": "品质分析-毛刺TOP5钻孔"}, {"dim": "机", "check": "主轴同心度/夹头压力/叠板厚度补偿", "relevance": "高", "basis": "改善建议-优化钻孔参数"}, {"dim": "法", "check": "换刀标准/MES刀具计数", "relevance": "高", "basis": "改善建议-及时更换钻头"}, {"dim": "法", "check": "首件孔壁/孔口毛刺检查", "relevance": "中", "basis": "钻孔良率88.5%预警"}], "why_seed": [{"why": "为什么在{process}工序出现孔毛刺？（L1·【机】）", "answer": "待结合不良率分析钻削参数/刀具状态导致毛刺的机理", "evidence": "[规则:毛刺+{process}]"}, {"why": "为什么钻咀/转速/进刀偏离工艺窗口？（L2·【机】）", "answer": "待现场确认：钻咀寿命记录、转速进刀设定、主轴点检与首件孔壁检查", "evidence": "[待现场确认:钻咀/转速/进刀]"}], "d5_hints": {"l1": "更换磨损钻咀，校准{process}转速/进刀/叠板补偿至工艺窗口，首件孔壁/孔口无披锋确认后再量产", "l2": "建立钻咀寿命/转速进刀开班点检表，FQC/AOI加检孔口披锋，超差立即换刀", "l3": "修订钻孔SOP/WI，明确钻咀更换标准与首件孔壁检查，完成培训考核", "l4": "更新Control Plan/PFMEA，钻咀寿命/钻孔参数纳入CCP并完成ECN"}, "d6_hints": {"l1": "连续3批次无毛刺类不良，钻孔工序良率恢复≥98%，首件孔壁记录完整", "l2": "点检表≥2周，换刀处置率100%", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "kb_refs": ["不良#43", "不良#62"]}, {"id": "drill_copper_slag", "keywords": ["铜渣", "孔内铜渣", "钻孔铜渣", "孔铜屑"], "processes": ["钻孔", "机械钻孔", "CNC"], "defect_types": ["外观", "电性"], "domain_keywords": ["铜渣", "铜屑", "钻孔", "孔内", "清洁"], "forbidden_terms": ["钉床", "曝光", "字符", "阻焊"], "l_m1e": ["机", "环", "法", "法"], "layer_semantics": {"l1": "钻孔过程产生铜屑/铜渣残留孔内或板面，影响沉铜/电镀质量", "l2": "吸尘/吹屑装置效能不足、钻咀异常或高叠板钻孔未及时清理导致铜渣累积", "l3": "钻孔SOP缺乏孔内清洁确认、吸尘保养周期与异常批次处置量化标准", "l4": "PFMEA未将孔内清洁/吸尘维护纳入CCP及沉铜前检验联动"}, "four_m1e": [{"dim": "机", "check": "吸尘/吹屑装置、钻咀状态", "relevance": "高", "basis": "品质分析-铜渣TOP6钻孔"}, {"dim": "环", "check": "钻孔区清洁/吸尘管道维护", "relevance": "高", "basis": "孔内异物"}, {"dim": "法", "check": "沉铜前孔内检验/刷板工艺", "relevance": "中", "basis": "后续工序影响"}, {"dim": "法", "check": "叠板数/进刀参数与排屑能力匹配", "relevance": "中", "basis": "钻孔工艺"}], "why_seed": [{"why": "为什么在{process}工序出现孔内铜渣？（L1·【机】）", "answer": "待结合不良率分析钻削排屑/清洁不足导致铜渣残留的机理", "evidence": "[规则:铜渣+{process}]"}, {"why": "为什么排屑/吸尘未能有效清除铜屑？（L2·【环】）", "answer": "待现场确认：吸尘装置点检、孔内清洁记录、钻咀与叠板参数", "evidence": "[待现场确认:吸尘/孔内清洁]"}], "d5_hints": {"l1": "清理/修复吸尘吹屑系统，更换异常钻咀，异常批次100%孔内检查/刷板后再送沉铜", "l2": "建立吸尘保养/孔内清洁开班点检表，沉铜前加严孔内抽检", "l3": "修订钻孔SOP，明确排屑能力与叠板数匹配及孔内清洁确认项", "l4": "Control Plan/PFMEA增加孔内清洁CCP并完成ECN"}, "d6_hints": {"l1": "连续3批次无铜渣类不良，沉铜前孔内抽检100%合格", "l2": "吸尘保养记录≥2周完整", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}}, {"id": "drill_hole_offset", "keywords": ["孔偏", "孔位偏", "钻孔偏位", "孔位超差", "孔位不准"], "processes": ["钻孔", "机械钻孔", "CNC"], "defect_types": ["尺寸"], "domain_keywords": ["孔偏", "孔位", "钻孔", "对位", "涨缩", "CCD"], "forbidden_terms": ["PAD偏移", "字符", "钉床", "曝光曝反"], "l_m1e": ["机", "机", "法", "法"], "layer_semantics": {"l1": "钻孔孔位相对设计坐标超差，影响层间对准与装配", "l2": "钻孔机CCD对位/涨缩补偿未校准或叠板涨缩批次异常，当班首件未拦截", "l3": "Control Plan缺乏孔位全尺寸/X-RAY测量标准及超限停线规则", "l4": "PFMEA未将孔位精度纳入CCP及涨缩数据变更验证"}, "four_m1e": [{"dim": "机", "check": "钻孔CCD对位/涨缩补偿/夹具", "relevance": "高", "basis": "品质分析-孔偏TOP8"}, {"dim": "料", "check": "基板涨缩批次/TG一致性", "relevance": "中", "basis": "孔位偏差"}, {"dim": "法", "check": "首件孔位/X-RAY全孔测量", "relevance": "高", "basis": "尺寸管控"}, {"dim": "法", "check": "工程资料孔位公差与可制造性", "relevance": "中", "basis": "设计"}], "why_seed": [{"why": "为什么在{process}工序出现孔位偏位？（L1·【机】）", "answer": "待结合不良率分析对位/涨缩导致孔位超差的机理", "evidence": "[规则:孔偏+{process}]"}, {"why": "为什么CCD/涨缩补偿未能拦截？（L2·【机】）", "answer": "待现场确认：CCD对位记录、涨缩数据、首件全孔测量结果", "evidence": "[待现场确认:CCD/涨缩/孔位测量]"}], "d5_hints": {"l1": "校准{process}钻孔CCD/涨缩补偿，首件全孔X-RAY/AOI测量合格后再量产", "l2": "建立孔位/涨缩开班点检与首件全孔确认表", "l3": "修订钻孔SOP，明确孔位测量标准与超限处置", "l4": "Control Plan/PFMEA孔位精度纳入CCP并完成ECN"}, "d6_hints": {"l1": "连续3批次无孔偏类不良，首件全孔记录完整", "l2": "点检表≥2周完整", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}}, {"id": "develop_residue", "keywords": ["显影不净", "显影不足", "显影残留", "残膜", "阻焊显影不净", "干膜残胶", "氧化显影", "焊盘氧化", "侧蚀过大", "返冲显影"], "processes": ["阻焊", "线路", "外层线路", "干膜", "显影"], "defect_types": ["外观"], "domain_keywords": ["显影", "残膜", "侧蚀", "氧化", "曝光能量", "黑油", "显影不净", "焊盘氧化"], "forbidden_terms": ["钉床", "钻咀", "字符模糊"], "l_m1e": ["法", "法", "法", "法"], "layer_semantics": {"l1": "{process}显影不彻底或侧蚀过大导致残膜/焊盘边缘油墨异常（阻焊/线路均适用，可致氧化、立碑或图形不良）", "l2": "曝光能量过高(如11格)漏虚光/薄板翘曲受光不均；显影液老化或私自返冲显影导致过度侧蚀/残膜", "l3": "【执行层】显影/曝光SOP缺能量窗口(如9-10格)、侧蚀切片标准(≤30μm)、显影液分析周期及禁止无记录返冲", "l4": "【管理层】PFMEA/Control Plan未将显影侧蚀、曝光能量与显影液分析纳入CCP及ECN横展"}, "four_m1e": [{"dim": "法", "check": "显影液浓度/温度/时间/侧蚀量", "relevance": "高", "basis": "A102氧化显影; PL0120291C侧蚀63μm"}, {"dim": "法", "check": "曝光能量/黑油吸光/薄板翘曲", "relevance": "高", "basis": "A102-651-03694W40"}, {"dim": "机", "check": "显影机喷嘴/过滤/循环", "relevance": "高", "basis": "显影设备"}, {"dim": "法", "check": "禁止私自返冲/首件切片", "relevance": "高", "basis": "PL0120291C"}], "why_seed": [{"why": "为什么在{process}工序出现显影不净/氧化/侧蚀异常？（L1·【法】）", "answer": "曝光能量/显影参数偏离工艺窗口，导致残膜未清除或侧蚀过大", "evidence": "[规则:显影不净+{process}]"}, {"why": "为什么显影/曝光参数偏离窗口？（L2·【法】）", "answer": "曝光能量过高、显影液超期未分析或私自返冲显影，当班未执行首件切片确认", "evidence": "[待现场确认:曝光/显影/侧蚀记录]"}], "d5_hints": {"l1": "降低曝光能量至规范窗口(如9-10格)；恢复显影参数并显影液分析；隔离异常批100%相关位复检，首件切片侧蚀≤30μm确认后再量产", "l2": "显影液分析/参数开班点检；AVI切屏1s；40倍CCD加检小焊盘/残膜位；禁止无记录返冲", "l3": "修订显影/曝光SOP，明确能量窗口、侧蚀标准与返冲禁令，完成培训考核", "l4": "Control Plan/PFMEA显影/曝光CCP及ECN横展至同工序"}, "d6_hints": {"l1": "连续3批次无显影/氧化/残膜类不良，侧蚀切片记录合格", "l2": "显影液分析记录≥2周按周期完成，超差停线处置率100%", "l3": "SOP/WI受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已生效，CCP监控连续3批无异常"}, "kb_refs": ["不良#7"]}, {"id": "plating_delamination", "keywords": ["分层", "板分层", "铜层分离", "沉铜分层", "层间分离", "分层起泡", "黑影后钻孔再板电需开微蚀缸", "黑影后钻孔再板电需开微蚀缸（4M）", "孔壁与内层分离"], "processes": ["沉铜", "电镀", "层压", "压合"], "defect_types": ["外观", "电性"], "domain_keywords": ["分层", "沉铜", "结合力", "层间", "电镀", "黑影后钻孔再板电需开微蚀缸", "黑影后钻孔再板电需开微蚀缸（4M）", "孔壁与内层分离"], "forbidden_terms": ["钉床", "字符", "阻焊起泡"], "l_m1e": ["机", "料", "法", "法"], "layer_semantics": {"l1": "层间或铜层与基材结合力不足导致分层/分离", "l2": "沉铜/电镀参数异常、孔壁清洁不足或压合热压窗口偏离导致结合力下降", "l3": "沉铜SOP缺乏孔壁微蚀/活化参数、结合力测试与首件切片量化标准", "l4": "PFMEA未将沉铜结合力/压合参数纳入CCP及材料变更验证"}, "four_m1e": [{"dim": "机", "check": "沉铜线参数/孔壁清洁/微蚀", "relevance": "高", "basis": "品质分析-分层TOP9沉铜"}, {"dim": "料", "check": "基板/PP批次/储存条件", "relevance": "高", "basis": "层间结合"}, {"dim": "法", "check": "压合温度/压力/时间窗口", "relevance": "中", "basis": "层压工序"}, {"dim": "法", "check": "沉铜前孔壁检验/刷板", "relevance": "高", "basis": "钻孔铜渣关联"}], "why_seed": [{"why": "为什么在{process}工序出现板分层/层间分离？（L1·【料】）", "answer": "待结合不良率分析沉铜/压合结合力不足的机理", "evidence": "[规则:分层+{process}]"}, {"why": "为什么沉铜/压合参数或孔壁状态异常？（L2·【机】）", "answer": "待现场确认：沉铜参数、孔壁清洁、压合曲线与首件切片", "evidence": "[待现场确认:沉铜/压合/切片]"}], "d5_hints": {"l1": "恢复沉铜/电镀参数至规范，加强孔壁清洁，异常批次切片/结合力测试后再流转", "l2": "建立沉铜参数/孔壁检查开班点检表", "l3": "修订沉铜SOP，明确微蚀/活化窗口与首件切片标准", "l4": "Control Plan/PFMEA结合力纳入CCP并完成ECN"}, "d6_hints": {"l1": "连续3批次无分层类不良，沉铜工序良率≥97%", "l2": "点检/切片记录≥2周完整", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "kb_refs": ["不良#82", "不良#102"]}, {"id": "etch_unclean", "keywords": ["蚀刻不净", "蚀刻不足", "残铜", "线路缺口", "欠蚀", "铜残留", "碱性蚀刻退膜不净"], "processes": ["蚀刻", "线路", "外层线路"], "defect_types": ["电性", "外观"], "domain_keywords": ["蚀刻", "残铜", "不净", "铜残留", "欠蚀", "碱性蚀刻退膜不净"], "forbidden_terms": ["开路", "断线", "钉床", "字符"], "l_m1e": ["机", "法", "法", "法"], "layer_semantics": {"l1": "蚀刻速率不足或喷淋覆盖不均导致铜残留（欠蚀），存在短路风险", "l2": "{process}蚀刻时间/速度/药液浓度偏低或喷嘴堵塞，当班未识别", "l3": "蚀刻SOP缺乏药液分析周期、蚀刻速率窗口与首件残铜检查标准", "l4": "PFMEA未将蚀刻速率/药液维护纳入CCP"}, "four_m1e": [{"dim": "法", "check": "蚀刻时间/速度/药液浓度", "relevance": "高", "basis": "蚀刻不净"}, {"dim": "机", "check": "喷淋压力、喷嘴状态、传送速度", "relevance": "高", "basis": "蚀刻设备"}, {"dim": "料", "check": "蚀刻液批次、添加量记录", "relevance": "中", "basis": "药液状态"}, {"dim": "环", "check": "温度/循环过滤系统", "relevance": "中", "basis": "工艺环境"}], "why_seed": [{"why": "为什么在{process}工序出现蚀刻不净/残铜？（L1·【机】）", "answer": "待结合不良率分析蚀刻不足导致铜残留的机理", "evidence": "[规则:蚀刻不净+{process}]"}, {"why": "为什么蚀刻速率/覆盖不足？（L2·【法】）", "answer": "待现场确认：蚀刻线参数、药液分析、喷嘴点检记录", "evidence": "[待现场确认:蚀刻参数与药液分析]"}], "d5_hints": {"l1": "恢复{process}蚀刻时间/速度/药液浓度至规范窗口，清理喷嘴，首件残铜检查合格后再量产", "l2": "建立蚀刻参数/药液分析开班点检表", "l3": "修订蚀刻SOP，明确蚀刻速率与残铜检查标准", "l4": "Control Plan/PFMEA蚀刻速率纳入CCP并完成ECN"}, "d6_hints": {"l1": "连续3批次无残铜类不良，蚀刻工序良率≥98%", "l2": "药液分析记录≥2周按周期完成", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "kb_refs": ["不良#88"]}, {"id": "solder_mask_defect", "keywords": ["阻焊不良", "油墨起泡", "油墨脱落", "阻焊杂质", "阻焊起泡", "绿油起泡", "气泡", "阻焊气泡", "绿油上 IC", "绿油上", "IC"], "processes": ["阻焊", "绿油"], "defect_types": ["外观"], "domain_keywords": ["阻焊", "油墨", "起泡", "气泡", "绿油", "绿油上 IC", "绿油上", "IC"], "forbidden_terms": ["钉床", "钻咀", "字符", "蚀刻"], "l_m1e": ["料", "法", "法", "法"], "layer_semantics": {"l1": "{process}阻焊油墨局部起泡/气泡导致附着力或绝缘性下降", "l2": "油墨粘度/批次异常、预烤/后烤曲线偏离或印刷厚度不均导致气体 trapped", "l3": "阻焊SOP缺乏油墨粘度、烤板曲线与首件切片/附着力量化标准", "l4": "PFMEA未将阻焊油墨/固化曲线纳入CCP"}, "four_m1e": [{"dim": "料", "check": "阻焊油墨粘度/批次、有效期", "relevance": "高", "basis": "油墨类异常"}, {"dim": "法", "check": "印刷参数、预烤/后烤曲线", "relevance": "高", "basis": "阻焊工艺"}, {"dim": "机", "check": "印刷机刮刀/网版状态", "relevance": "中", "basis": "印刷设备"}, {"dim": "人", "check": "油墨使用前搅拌/脱泡规范", "relevance": "中", "basis": "操作规范"}], "why_seed": [{"why": "为什么在{process}工序出现阻焊起泡/气泡？（L1·【料】）", "answer": "待结合不良率分析油墨/固化异常导致起泡的机理", "evidence": "[规则:阻焊起泡+{process}]"}, {"why": "为什么油墨/烤板参数偏离规范？（L2·【法】）", "answer": "待现场确认：油墨粘度测试、烤板曲线、网版与刮刀状态", "evidence": "[待现场确认:油墨与固化记录]"}], "d5_hints": {"l1": "更换异常油墨批次，恢复预烤/后烤曲线至规范，首件切片/附着力确认后再量产", "l2": "建立油墨粘度/烤板曲线开班点检表", "l3": "修订阻焊SOP/WI，明确油墨搅拌脱泡与烤板标准", "l4": "Control Plan/PFMEA阻焊油墨/固化纳入CCP并完成ECN"}, "d6_hints": {"l1": "连续3批次无起泡类不良，阻焊工序良率≥97%", "l2": "点检记录≥2周完整", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "kb_refs": ["不良#8"]}, {"id": "aoi_escape", "keywords": ["漏检", "流出", "AOI漏", "检验漏", "撞断线", "AOI撞断线", "断线流出", "批量撞断线", "检验漏失", "补油不良"], "processes": ["AOI", "检验", "出货检验", "FQC", "外层线路"], "defect_types": ["外观"], "domain_keywords": ["AOI", "漏检", "撞断", "断线", "检验", "流出", "检验漏失", "补油不良", "AOI撞断线"], "forbidden_terms": ["钉床", "树脂塞孔", "曝光曝反"], "l_m1e": ["机", "法", "法", "法"], "layer_semantics": {"l1": "{process}AOI/检验程序未覆盖撞断线/断线类缺陷特征或设备状态异常导致不良流出", "l2": "AOI程序缺陷库/阈值设置不当、设备校准偏差或当班未执行首件/换型确认", "l3": "【执行层】AOI程序变更/新缺陷SOP缺乏验证、阈值评审与目检复核量化要求", "l4": "【管理层】PFMEA/Control Plan未将AOI程序有效性/设备校准纳入CCP"}, "d5_hints": {"l1": "立即隔离异常批次，100%相关位复检；暂停出货直至复检合格", "l2": "更新AOI程序/缺陷库并验证检出率；设备校准与光源/镜头点检", "l3": "修订AOI程序变更SOP，明确验证样本与阈值评审，完成培训考核", "l4": "Control Plan/PFMEA增加AOI程序/CCP并完成ECN横展"}, "d6_hints": {"l1": "连续3批次无同类漏检/流出，复检记录完整", "l2": "AOI程序验证/设备校准记录≥2周", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "法", "check": "AOI程序/阈值、抽样方案", "relevance": "高", "basis": "检出/流出"}, {"dim": "机", "check": "AOI设备校准、光源/镜头", "relevance": "高", "basis": "检测设备"}, {"dim": "人", "check": "检验员目检复核频次", "relevance": "中", "basis": "人工复核"}], "why_seed": [{"why": "为什么不良品未被{process}工序拦截而流出？（L1·【机】）", "answer": "AOI/检验程序未覆盖该缺陷特征或阈值设置不当", "evidence": "[规则:漏检流出+{process}]"}, {"why": "为什么检验程序/阈值未覆盖？（L2·【法】）", "answer": "待现场确认：AOI程序版本、缺陷库、当班检验记录", "evidence": "[待现场确认:AOI程序与检验记录]"}], "kb_refs": ["不良#13", "不良#14", "不良#50"]}, {"id": "board_thickness_oversize", "keywords": ["板厚超差", "板厚偏大", "厚度超差", "板厚不合格", "厚度不合格", "板厚NG", "金手指板厚偏薄"], "processes": ["层压", "压合", "阻焊", "字符", "绿油", "测试"], "defect_types": ["尺寸"], "domain_keywords": ["板厚", "厚度", "超差", "测厚", "白油", "叠层", "板厚偏大", "金手指板厚偏薄"], "forbidden_terms": ["钉床", "钻孔", "曝光曝反"], "l_m1e": ["料", "法", "法", "法"], "layer_semantics": {"l1": "{process}后实测板厚超出图纸/EQ标准（须明确量测是否含白油/字符层；压合叠层与成品总厚度定义不一致时以EQ为准）", "l2": "叠层设计/EQ厚度定义与现场量测口径不一致，或压合热压/阻焊/字符工艺参数偏离窗口导致总厚度超差", "l3": "【执行层】板厚评估SOP缺乏叠层/白油/字符厚度计入规则、EQ优先级及测厚点位/量具/是否含油墨层量化标准", "l4": "【管理层】PFMEA/Control Plan未将板厚测控、EQ变更验证与产线测厚口径统一纳入CCP"}, "d5_hints": {"l1": "隔离异常批次，复核EQ/工艺单/客户图纸厚度定义与实测数据（含是否计油墨层），确认处置（返工/报废/特采）并通知客户", "l2": "统一测厚点位/量具/是否含油墨层口径，压合热压曲线恢复至规范窗口，首件复测3点以上板厚", "l3": "修订板厚评估与测厚SOP/WI，明确EQ优先级、白油/字符厚度计入规则与首件确认", "l4": "Control Plan/PFMEA板厚CCP更新并完成ECN横展至压合/阻焊/字符工序"}, "d6_hints": {"l1": "连续3批次板厚在规范窗口内，测厚记录含点位/量具/是否含油墨层口径完整", "l2": "测厚口径统一稽核≥2周，EQ与实测偏差处置率100%", "l3": "SOP/WI受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已生效，CCP监控连续3批无异常"}, "four_m1e": [{"dim": "法", "check": "叠层设计/EQ确认/工艺单厚度标准优先级（含白油层）", "relevance": "高", "basis": "LessonLearn-SPC133板厚超差"}, {"dim": "料", "check": "整版白油/字符油墨厚度对总板厚贡献", "relevance": "高", "basis": "白油全覆盖结构"}, {"dim": "机", "check": "卡尺/测厚仪量测方法是否含油墨层", "relevance": "高", "basis": "现场量测无法避开白油"}, {"dim": "环", "check": "阻焊油墨厚度与焊盘高低差对SMT刷锡影响", "relevance": "中", "basis": "连锡/虚焊风险"}], "why_seed": [{"why": "为什么{process}工序后板厚超出图纸/EQ标准？（L1·【料】）", "answer": "叠层/白油/字符厚度计入规则与EQ或客户图纸不一致，或压合后总厚度超差", "evidence": "[规则:板厚超差+{process}]"}, {"why": "为什么厚度评估与量测口径不一致？（L2·【法】）", "answer": "EQ/工艺单未明确是否含油墨层，或现场卡尺/测厚仪点位与客户验收口径不一致", "evidence": "[待现场确认:EQ工艺单与测厚记录]"}, {"why": "为什么板厚测控SOP/点检在该批次未能拦截？（L3·【法】）", "answer": "【执行层】板厚评估SOP缺乏叠层/白油/字符厚度计入规则、EQ优先级及测厚点位/量具/是否含油墨层量化标准", "evidence": "[待现场确认:测厚记录与SOP]"}, {"why": "为什么PFMEA/Control Plan未将板厚纳入CCP？（L4·【法】）", "answer": "【管理层】PFMEA/Control Plan未将板厚测控、EQ变更验证与产线测厚口径统一纳入CCP", "evidence": "[规则:board_thickness_oversize]"}], "kb_refs": ["不良#24", "不良#81"]}, {"id": "routing_oversize", "keywords": ["槽孔漏锣", "槽孔偏大", "漏锣", "多锣", "板边缺损", "外形多锣", "锣带重叠", "局部尺寸偏小", "缺口", "板边缺口", "外形缺口", "锣型尺寸偏小"], "processes": ["成型", "CNC", "锣板", "铣边", "工程"], "defect_types": ["尺寸"], "domain_keywords": ["槽孔漏锣", "槽孔偏大", "漏锣", "锣刀", "断刀", "补锣", "外形", "尺寸"], "forbidden_terms": ["涨缩", "MARK点", "压合"], "l_m1e": ["机", "法", "法", "法"], "layer_semantics": {"l1": "成型锣切未到位或重复多锣导致外形/槽位尺寸超差", "l2": "断刀后未按流程补锣、锣刀路径重叠或精修刀具遗漏，当班首件/底板测量未拦截", "l3": "【执行层】成型断刀处理SOP/IPQC测量SOP缺乏补锣确认与全尺寸（含凹槽/槽孔长度）量化要求", "l4": "【管理层】Control Plan/PFMEA未将断刀补锣与外形全尺寸纳入CCP及ECN横展"}, "d5_hints": {"l1": "隔离异常批次，按断刀/槽孔流程补锣或报废；首件/底板全尺寸（含槽孔长度/凹槽）复测合格后再流转", "l2": "梳理断刀处理流程并培训；底板抽检改为每轴1set全尺寸测量，槽孔位加测长度", "l3": "修订成型IPQC作业指导书（ZL-QD-IPQC-07），明确凹槽/全尺寸测量与断刀补锣", "l4": "Control Plan/PFMEA更新断刀与外形尺寸CCP并完成ECN"}, "d6_hints": {"l1": "连续3批次外形全尺寸合格，断刀批次100%补锣记录完整", "l2": "断刀流程稽核≥2周，补锣确认率100%", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "法", "check": "断刀补锣流程/锣带程式/粗精锣路径", "relevance": "高", "basis": "13692456断刀未补锣; VW316锣型尺寸偏小"}, {"dim": "机", "check": "锣刀寿命/自动检测/断刀报警", "relevance": "高", "basis": "品质分析-成型尺寸"}, {"dim": "法", "check": "首件/底板全尺寸与凹槽位置测量", "relevance": "高", "basis": "FQC未测凹槽流出"}, {"dim": "法", "check": "3D测量程式（三点拟合 vs 点到点）", "relevance": "中", "basis": "LessonLearn"}], "why_seed": [{"why": "为什么{process}后外形/槽位尺寸超差？（L1·【机】）", "answer": "待结合不良现象分析断刀/多锣/未锣到位机理", "evidence": "[规则:外形尺寸+{process}]"}, {"why": "为什么断刀/锣带控制失效？（L2·【法】）", "answer": "待现场确认：断刀记录、补锣确认、锣带版本、全尺寸测量", "evidence": "[待现场确认:断刀/锣带/测量记录]"}], "kb_refs": ["不良#19", "不良#20", "不良#25", "不良#44", "不良#45", "不良#59", "不良#92"]}, {"id": "laser_carbon_microshort", "keywords": ["激光碳化", "碳化", "覆盖膜激光", "CVL激光"], "processes": ["激光", "外形", "FPC", "覆盖膜"], "defect_types": ["外观", "电性"], "four_m1e": [{"dim": "机", "check": "激光切割机能力/能量/速度参数", "relevance": "高", "basis": "LessonLearn-FPC激光碳化"}, {"dim": "法", "check": "黑色覆盖膜激光后清洁时效与SOP", "relevance": "高", "basis": "碳化物质未及时清理"}, {"dim": "料", "check": "覆盖膜颜色（黑色）对碳化识别与清洁影响", "relevance": "中", "basis": "无法有效识别碳化程度"}, {"dim": "法", "check": "线宽线距较小时是否改一字模成型", "relevance": "中", "basis": "样品阶段评估"}], "why_seed": [{"why": "为什么在{process}工序出现激光碳化或微短？", "answer": "激光切割黑色覆盖膜/CVL产生碳化残留，清理不彻底或放置过久形成微短", "evidence": "[规则:激光碳化+{process}]"}, {"why": "为什么碳化残留未有效去除？", "answer": "待现场确认：激光参数、切割后清洁时效记录、电测/显微镜复测结果", "evidence": "[待现场确认:激光参数与清洁记录]"}]}, {"id": "stiffener_delamination", "keywords": ["加强板脱落", "钢片脱落", "补强脱落", "结合力下降", "钢片剥离"], "processes": ["贴合", "回流焊", "SMT", "FPC"], "defect_types": ["外观"], "four_m1e": [{"dim": "料", "check": "背胶胶系选型（丙烯酸 vs 索尼D3451-250等）", "relevance": "高", "basis": "LessonLearn-FPC加强板脱落"}, {"dim": "法", "check": "双85℃ 96H+静放2H剥离力测试要求", "relevance": "高", "basis": "样品评核标准"}, {"dim": "环", "check": "胶膜储存湿度/吸湿控制", "relevance": "中", "basis": "丙烯酸吸湿后粘性衰减"}, {"dim": "机", "check": "两次回流焊热历程对小面积钢片的影响", "relevance": "中", "basis": "电池板易聚热"}], "why_seed": [{"why": "为什么{process}后FPC加强板/钢片脱落或结合力下降？", "answer": "背胶胶系不耐湿热/多次回流，或吸湿后粘性衰减导致剥离", "evidence": "[规则:加强板脱落+{process}]"}, {"why": "为什么胶系或储存条件不满足要求？", "answer": "待现场确认：胶膜型号与批次、剥离力测试报告、回流焊曲线及储存记录", "evidence": "[待现场确认:胶膜与剥离力测试]"}]}, {"id": "qr_code_defect", "keywords": ["二维码", "重码", "错码", "扫码不过", "二维码偏位", "二维码漏铜", "二维码等级", "二维码缺损", "二维码类"], "processes": ["字符", "喷码", "镭雕", "丝印", "激光"], "defect_types": ["外观"], "four_m1e": [{"dim": "法", "check": "喷码防重码/联网防呆、程序变动首中末件检验", "relevance": "高", "basis": "LessonLearn-二维码异常"}, {"dim": "机", "check": "喷码延时/激光能量速度/标刻深度参数文件化", "relevance": "高", "basis": "漏铜与等级不足"}, {"dim": "法", "check": "二维码等级AB级要求、过炉2次(维修3次)后复测", "relevance": "高", "basis": "客户二维码标准"}, {"dim": "人", "check": "SET/PCS设定核对、空格大小写检测、全检SET二维码", "relevance": "高", "basis": "设定失误与漏检"}, {"dim": "法", "check": "二维码位置设计是否考虑丝印/制程偏差", "relevance": "中", "basis": "偏位案例"}], "why_seed": [{"why": "为什么在{process}工序出现二维码{abnormal}？", "answer": "喷码/激光参数或防呆设置不当，或二维码位置超出制程能力导致偏位/漏铜/等级不足", "evidence": "[规则:二维码异常+{process}]"}, {"why": "为什么参数/防呆/位置控制失效？", "answer": "待现场确认：喷码/激光参数文件、防重码设置、等级测试报告、首件全SET扫码记录", "evidence": "[待现场确认:二维码参数与等级测试]"}], "domain_keywords": ["二维码类"], "kb_refs": ["不良#27"], "d5_hints": {"l1": "依设备特性做防呆/密保；程序变动后首中末件检验", "l2": "参数文件化；二维码 100% 等级测试", "l3": "改每 PCS 设定；自动检查设备首检整个拼版", "l4": "设计时考虑制程能力，位置下移"}, "d6_hints": {"l1": "连续3批次无同类不良，围堵/首件记录完整", "l2": "点检表运行≥2周，超差停线处置率100%", "l3": "新版SOP/WI已受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已批准生效"}}, {"id": "film_imprint", "keywords": ["菲林印", "块状菲林印", "板面菲林印", "菲林擦花", "菲林擦伤", "菲林划伤", "定位菲林擦花"], "processes": ["阻焊", "曝光", "绿油", "线路", "外层线路", "干膜"], "defect_types": ["外观"], "domain_keywords": ["菲林", "擦花", "擦伤", "菲林印", "对位", "曝光", "菲林擦花"], "forbidden_terms": ["钉床", "钻咀", "钻孔", "漏钻", "树脂塞孔"], "l_m1e": ["法", "机", "法", "法"], "layer_semantics": {"l1": "{process}菲林/干膜在搬运、对位或周转过程中机械擦碰导致图形损伤、擦痕或异物转移", "l2": "【机】菲林台面/周转架防护设计存在缺陷（缺乏专用防护垫/存在毛刺风险点），且点检标准未明确针对物理损伤的检查要求", "l3": "【执行层】菲林搬运/对位SOP缺乏防护垫使用、清洁频次与双人复核量化标准，导致操作依据模糊", "l4": "【管理层】PFMEA/Control Plan未将菲林保护与版本/方向管控纳入关键过程控制（CCP/OPC）及变更验证"}, "d5_hints": {"l1": "菲林工位加装防擦碰保护条/专用周转架与机械限位，规范取放路径；换型首件图形确认后再量产（工程防错为主）", "l2": "菲林工位增加防护垫/周转架与取放规范培训，每班开班清洁台面/手套并记录", "l3": "修订{process}菲林搬运/对位SOP/WI，明确防护、清洁与首件确认标准，完成培训考核", "l4": "更新Control Plan/PFMEA，菲林保护纳入关键过程控制并完成ECN横展至同工序"}, "d6_hints": {"l1": "连续3批次无菲林擦花/损伤，首件图形确认记录完整", "l2": "菲林工位清洁/防护稽核≥2周，违规处置率100%", "l3": "SOP/WI受控发放，双人复核记录连续3批完整", "l4": "Control Plan/PFMEA/ECN已生效，关键过程控制监控连续3批无异常"}, "four_m1e": [{"dim": "法", "check": "菲林取放/搬运动作与防护SOP", "relevance": "高", "basis": "菲林擦花客诉"}, {"dim": "法", "check": "菲林周转防护/存放/对位SOP", "relevance": "高", "basis": "LessonLearn-菲林印"}, {"dim": "法", "check": "曝光方式（LDI vs 菲林）、预烤/静止时间", "relevance": "高", "basis": "LessonLearn-菲林印"}, {"dim": "机", "check": "菲林对位/安装工位防擦碰装置", "relevance": "中", "basis": "对位周转"}], "why_seed": [{"why": "为什么在{process}工序出现菲林擦花/菲林印？（L1·【法】）", "answer": "菲林/干膜搬运、对位或周转过程中防护不足导致机械擦碰或图形损伤", "evidence": "[规则:菲林擦花+{process}]"}, {"why": "为什么菲林保护/对位流程未能拦截？（L2·【机】）", "answer": "菲林台面/周转架防护设计存在缺陷，且点检标准未明确针对物理损伤的检查要求", "evidence": "[待现场确认:菲林搬运/对位/清洁记录]"}], "kb_refs": ["不良#51"]}, {"id": "solder_mask_step_height", "keywords": ["高低差", "焊盘高低", "SMT连锡", "拒焊", "上锡不良", "最小焊盘", "掉油上锡", "固定位掉油", "上锡", "最小焊盘油墨高低差", "固定位掉油上锡"], "processes": ["阻焊", "绿油", "SMT", "FQC"], "defect_types": ["外观", "尺寸"], "domain_keywords": ["高低差", "上锡", "掉油", "连锡", "拒焊", "阻焊", "最小焊盘油墨高低差", "固定位掉油上锡"], "forbidden_terms": ["钉床", "钻孔", "树脂塞孔"], "l_m1e": ["料", "法", "法", "法"], "layer_semantics": {"l1": "{process}阻焊油墨局部偏厚/高低差或掉油导致SMT上锡异常（连锡/虚焊/拒焊）", "l2": "厚铜两次印刷/网目选择不当、返工加印或最小焊盘位置油墨厚度超出工艺窗口", "l3": "【执行层】阻焊厚度SOP缺乏最小焊盘切片标准、网目/印刷次数与返工加印量化要求", "l4": "【管理层】PFMEA/Control Plan未将阻焊厚度/高低差纳入CCP"}, "d5_hints": {"l1": "隔离异常批次；最小焊盘位置切片确认厚度，调整网目/印刷参数或返工处置", "l2": "建立阻焊厚度/高低差开班点检与首件切片记录", "l3": "修订阻焊SOP/WI，明确最小焊盘厚度标准与返工加印规则", "l4": "Control Plan/PFMEA阻焊厚度CCP更新并完成ECN"}, "d6_hints": {"l1": "连续3批次最小焊盘高低差合格，SMT上锡无异常", "l2": "点检/切片记录≥2周完整", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "法", "check": "阻焊厚度管控标准（含最小焊盘位置）", "relevance": "高", "basis": "LessonLearn-最小焊盘高低差"}, {"dim": "法", "check": "厚铜两次印刷/网框网目与返工加印控制", "relevance": "高", "basis": "厚度超出管控"}, {"dim": "料", "check": "整版白油结构对总油墨厚度影响", "relevance": "中", "basis": "上海结构案例"}, {"dim": "机", "check": "阻焊首件及出货切片高低差监控", "relevance": "高", "basis": "知识沉淀"}], "why_seed": [{"why": "为什么在{process}工序最小焊盘出现高低差导致SMT连锡/拒焊？", "answer": "阻焊油墨局部偏厚形成台阶，影响刷锡量——过高连锡、过低虚焊", "evidence": "[规则:焊盘高低差+{process}]"}, {"why": "为什么阻焊厚度在最小焊盘超标？", "answer": "待现场确认：最小焊盘切片厚度、网目/印刷次数、厚铜工艺及返工加印记录", "evidence": "[待现场确认:阻焊切片与印刷参数]"}], "kb_refs": ["不良#26", "不良#46"]}, {"id": "drill_miss", "keywords": ["漏钻", "掉刀", "断刀", "钻孔不良", "孔位漏", "未钻孔", "少孔", "树脂塞孔漏钻", "塞孔漏钻", "钻孔漏钻", "钻孔钻反"], "processes": ["钻孔", "机械钻孔", "CNC", "电镀"], "defect_types": ["外观", "尺寸"], "domain_keywords": ["漏钻", "掉刀", "断刀", "钻咀", "主轴", "刀具寿命", "钻孔", "孔位", "钻孔漏钻", "树脂塞孔漏钻", "钻孔钻反"], "forbidden_terms": ["钉床", "PIN针", "曝光对位", "PAD偏移", "Mark对位", "菲林"], "l_m1e": ["机", "机", "法", "法"], "layer_semantics": {"l1": "{process}钻机掉刀/断刀或钻咀异常导致孔位漏加工或未完整钻孔", "l2": "钻咀寿命超限或主轴/夹头状态异常，当班点检与换刀流程未能识别并拦截", "l3": "【执行层】换刀/点检SOP及MES刀具计数、超限锁机规则未量化或未有效联动，导致超限仍继续加工", "l4": "【管理层】PFMEA/Control Plan未将钻咀寿命与MES防错纳入CCP管控、变更验证及ECN横展"}, "d5_hints": {"l1": "更换异常钻咀并校验{process}主轴同心度/夹头压力，首件100%AOI/X-RAY全孔确认合格后再量产", "l2": "建立钻咀寿命/主轴/夹头开班点检表，MES刀具计数按批次重置并核对逻辑，超差立即停机换刀并记录", "l3": "IT/设备/MES联合配置刀具寿命阈值与超限锁机/报警逻辑，完成参数文件化、权限管控与上线验证", "l4": "更新Control Plan/PFMEA，将钻咀寿命纳入CCP并规定MES防错功能验证要求，完成ECN横展至同工序"}, "d6_hints": {"l1": "连续3批次或累计≥500片无漏钻/掉刀，AOI/X-RAY全孔检出率100%，首件/换型记录完整", "l2": "点检表运行≥2周，MES计数与实物钻咀寿命偏差≤1孔，超差停机换刀处置率100%", "l3": "模拟刀具寿命超限输入，MES触发锁机/报警且设备无法继续钻孔，IT/MES联调测试记录归档", "l4": "Control Plan/PFMEA/ECN已批准生效，CCP监控记录连续3批无异常，横展确认记录齐全"}, "four_m1e": [{"dim": "机", "check": "钻咀磨损/寿命、主轴同心度、夹头压力", "relevance": "高", "basis": "钻孔掉刀/漏钻"}, {"dim": "法", "check": "刀具寿命计数/MES换刀标准、钻速进刀参数", "relevance": "高", "basis": "钻孔工艺"}, {"dim": "法", "check": "换刀/开班点检SOP与异常上报记录", "relevance": "中", "basis": "4M1E标准项"}, {"dim": "法", "check": "Control Plan/CCP防错联动与ECN验证", "relevance": "高", "basis": "体系防错"}], "why_seed": [{"why": "为什么在{process}工序出现漏钻/掉刀？", "answer": "钻机掉刀、断刀或钻咀异常导致孔位漏加工", "evidence": "[规则:漏钻+{process}]"}, {"why": "为什么掉刀/钻咀异常未被当班识别？", "answer": "待现场确认：钻咀寿命记录、主轴/夹头点检、换刀标准执行情况", "evidence": "[待现场确认:钻咀寿命与主轴点检]"}], "kb_refs": ["不良#33", "不良#41", "不良#58"]}, {"id": "resin_plug_defect", "keywords": ["树脂塞孔空洞", "漏树脂塞孔", "整板漏树脂塞孔", "树脂塞孔漏", "塞孔空洞", "塞孔不良", "树脂塞不满", "喷锡 VIA 卡锡珠", "喷锡", "VIA", "卡锡珠", "阻焊塞孔不满"], "processes": ["树脂塞孔", "电镀", "层压", "压合", "表面处理", "阻焊"], "defect_types": ["外观", "电性"], "domain_keywords": ["树脂", "塞孔", "空洞", "漏塞", "真空", "油墨", "树脂塞孔空洞", "漏树脂塞孔", "喷锡 VIA 卡锡珠", "喷锡", "VIA", "卡锡珠"], "forbidden_terms": ["钉床", "曝光曝反", "菲林擦花"], "l_m1e": ["机", "法", "法", "法"], "layer_semantics": {"l1": "{process}树脂塞孔填充不足/空洞或漏塞导致孔内树脂缺失（MES数量为空时仍须按在制/库存范围100%排查）", "l2": "塞孔设备真空/压力/油墨粘度偏离窗口，或网版/刮刀状态异常导致局部未塞满", "l3": "【执行层】树脂塞孔SOP缺乏真空度/压力/油墨粘度与首件切片/透光检查量化标准", "l4": "【管理层】PFMEA/Control Plan未将树脂塞孔参数与首件确认纳入CCP"}, "d5_hints": {"l1": "隔离异常批次，100%相关孔位检查/补塞（数量登记缺失时按在制/WIP范围全量排查）；恢复真空/压力/油墨参数至规范，首件确认后再量产", "l2": "建立树脂塞孔开班点检表（真空/压力/油墨粘度/网版状态）", "l3": "修订树脂塞孔SOP/WI，明确首件切片/透光确认标准，完成培训考核", "l4": "Control Plan/PFMEA树脂塞孔CCP更新并完成ECN横展"}, "d6_hints": {"l1": "连续3批次无树脂塞孔空洞/漏塞，首件确认记录完整", "l2": "点检表运行≥2周，参数超差处置率100%", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "机", "check": "真空度/压力/塞孔设备状态", "relevance": "高", "basis": "树脂塞孔空洞客诉"}, {"dim": "法", "check": "树脂油墨粘度/批次/搅拌脱泡", "relevance": "高", "basis": "塞孔工艺"}, {"dim": "机", "check": "网版/刮刀/塞孔对准", "relevance": "高", "basis": "局部漏塞"}, {"dim": "法", "check": "首件切片/透光/显微镜确认", "relevance": "高", "basis": "检验标准"}], "why_seed": [{"why": "为什么在{process}工序出现树脂塞孔空洞/漏塞？（L1·【机】）", "answer": "待结合不良率分析真空/压力/油墨参数导致填充不足的机理", "evidence": "[规则:树脂塞孔+{process}]"}, {"why": "为什么塞孔工艺参数/设备状态偏离窗口？（L2·【法】）", "answer": "待现场确认：真空/压力记录、油墨粘度、网版状态与首件确认", "evidence": "[待现场确认:树脂塞孔参数与首件]"}], "kb_refs": ["不良#40", "不良#42", "不良#63", "不良#89"]}, {"id": "via_plating_defect", "keywords": ["过孔不良", "导通NG", "孔铜不良", "万孔测试", "过孔导通", "孔无铜", "孔无铜（电测破孔）", "图电镀铜孔无铜", "铜厚异常", "VCP 电镀铜粒塞孔", "VCP", "电镀铜粒塞孔"], "processes": ["电镀", "钻孔", "层压", "压合", "沉铜", "测试"], "defect_types": ["电性"], "four_m1e": [{"dim": "法", "check": "镀铜工序参数与周期性万孔测试", "relevance": "高", "basis": "LessonLearn-过孔不良"}, {"dim": "机", "check": "钻孔孔径/孔壁质量、钻咀磨损", "relevance": "高", "basis": "钻孔工序管控"}, {"dim": "料", "check": "电镀药水咬蚀/添加量", "relevance": "中", "basis": "药水咬蚀"}, {"dim": "法", "check": "四线测试参数合理性（勿放松误判）", "relevance": "高", "basis": "开发标准要求"}, {"dim": "法", "check": "层压压实程度", "relevance": "中", "basis": "层压未压实"}], "why_seed": [{"why": "为什么在{process}工序出现过孔不良导致导通NG？", "answer": "孔铜不足、孔壁损伤或层压缺陷导致过孔电阻/导通异常", "evidence": "[规则:过孔不良+{process}]"}, {"why": "为什么镀铜/钻孔/层压控制失效？", "answer": "待现场确认：万孔测试报告、镀铜参数、钻孔记录、四线测试参数", "evidence": "[待现场确认:万孔与电镀记录]"}], "domain_keywords": ["孔无铜", "孔无铜（电测破孔）", "图电镀铜孔无铜", "铜厚异常", "VCP 电镀铜粒塞孔", "VCP", "电镀铜粒塞孔", "夹具擦花"], "kb_refs": ["不良#72", "不良#87", "不良#103"], "d5_hints": {"l1": "不良板报废；OK 板过 IR 炉两次后四线测试筛选", "l2": "曝光对位首件；盲孔下垫检查；不良板报废+OK 板 IR 续测", "l3": "改用流动性好 P 片/高树脂含量 PP；不良板报废+OK 板 IR 续测", "l4": "优化镭射孔型；沉铜首件切片；不良板报废+OK 板 IR 续测"}, "d6_hints": {"l1": "连续3批次无同类不良，围堵/首件记录完整", "l2": "点检表运行≥2周，超差停线处置率100%", "l3": "新版SOP/WI已受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已批准生效"}}, {"id": "release_liner_residue", "keywords": ["离型膜残留", "离型纸残留", "补强分离", "离型纸"], "processes": ["贴合", "SMT", "烘烤", "FPC"], "defect_types": ["外观"], "four_m1e": [{"dim": "人", "check": "离型纸撕取动作规范与全检确认", "relevance": "高", "basis": "LessonLearn-离型膜残留"}, {"dim": "法", "check": "FR4镂空支撑面积设计是否足够", "relevance": "高", "basis": "支撑力不足易残留"}, {"dim": "法", "check": "透明离型纸目视检出方案（垫片色差/假压后全检）", "relevance": "中", "basis": "无法目视检出"}], "why_seed": [{"why": "为什么{process}后FPC离型膜/离型纸残留导致补强分离？", "answer": "撕离型纸动作不规范或FR4镂空支撑不足，透明离型纸未能有效检出", "evidence": "[规则:离型膜残留+{process}]"}, {"why": "为什么装配或设计控制不足？", "answer": "待现场确认：离型纸撕取SOP、FR4镂空设计、假压后全检记录", "evidence": "[待现场确认:离型纸作业与全检]"}]}, {"id": "salt_spray_fail", "keywords": ["盐雾不过", "盐雾测试", "盐雾不合格"], "processes": ["电镀", "镍金", "表面处理"], "defect_types": ["外观", "电性"], "four_m1e": [{"dim": "法", "check": "镍厚/金厚工艺参数与检验", "relevance": "高", "basis": "LessonLearn-金手指盐雾"}, {"dim": "法", "check": "焊盘到边安全距离/四周包裹设计评核", "relevance": "高", "basis": "设计不合理"}, {"dim": "料", "check": "电镀药水批次与添加记录", "relevance": "中", "basis": "镍厚不合格"}], "why_seed": [{"why": "为什么{process}后金手指/厚金制品盐雾测试不合格？", "answer": "镍厚不足或焊盘到边距离过近未包裹，导致盐雾侵蚀", "evidence": "[规则:盐雾不过+{process}]"}, {"why": "为什么电镀或设计未满足盐雾要求？", "answer": "待现场确认：镍厚金厚测量、焊盘到边距离、盐雾测试条件与评核记录", "evidence": "[待现场确认:电镀厚度与设计评核]"}]}, {"id": "edge_exposed_copper", "keywords": ["侧边露铜", "板边露铜", "外形露铜", "板边铜皮", "V割定位压伤露铜", "V-CUT 余厚超差", "V-CUT", "余厚超差", "偏位伤铜"], "processes": ["成型", "CNC", "锣板"], "defect_types": ["外观"], "four_m1e": [{"dim": "法", "check": "铜皮与外形安全距离/EQ确认", "relevance": "高", "basis": "LessonLearn-pcb侧边露铜"}, {"dim": "料", "check": "产品涨缩与CNC锣带资料匹配", "relevance": "高", "basis": "涨缩管控"}, {"dim": "机", "check": "锣机刀径/设备状态、板翘影响", "relevance": "中", "basis": "锣机异常"}, {"dim": "法", "check": "工艺边到铜皮距离是否严于PCS内", "relevance": "中", "basis": "知识沉淀"}], "why_seed": [{"why": "为什么在{process}工序出现PCB侧边/板边露铜？", "answer": "外形锣切时铜皮与外形安全距离不足，或涨缩导致锣带与实物不匹配", "evidence": "[规则:侧边露铜+{process}]"}, {"why": "为什么设计或涨缩控制失效？", "answer": "待现场确认：EQ安全距离、涨缩数据、锣带版本及首件板边检查", "evidence": "[待现场确认:外形EQ与涨缩记录]"}], "domain_keywords": ["V割定位压伤露铜", "V-CUT 余厚超差", "V-CUT", "余厚超差", "偏位伤铜"], "kb_refs": ["不良#61", "不良#93"], "d5_hints": {"l1": "校准 V 割定位；首件确认压痕/露铜区域", "l2": "修订 V 割自检 SOP；定位区 100% 检验", "l3": "连续 3 批次跟进，不良率降至 0 后结案", "l4": "更新Control Plan/PFMEA，纳入CCP并完成ECN横展"}, "d6_hints": {"l1": "连续3批次无同类不良，围堵/首件记录完整", "l2": "点检表运行≥2周，超差停线处置率100%", "l3": "新版SOP/WI已受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已批准生效"}}, {"id": "osp_reflow_fail", "keywords": ["OSP拒焊", "OSP不耐", "二次SMT", "osp膜破坏", "OSP氧化", "OSP 膜厚异常", "OSP", "膜厚异常", "彩虹印虚焊"], "processes": ["OSP", "表面处理", "SMT"], "defect_types": ["外观"], "four_m1e": [{"dim": "料", "check": "OSP药水品牌/耐高温次数/储存时限", "relevance": "高", "basis": "LessonLearn-OSP拒焊"}, {"dim": "法", "check": "两面贴件/二次回流对OSP膜完整性影响", "relevance": "高", "basis": "膜被破坏"}, {"dim": "环", "check": "软板上线前烘烤除湿规范", "relevance": "中", "basis": "烘烤后打件"}], "why_seed": [{"why": "为什么{process}后OSP表面处理导致SMT拒焊？", "answer": "OSP药水选型不当或二次回流/储存超期导致保护膜破坏", "evidence": "[规则:OSP拒焊+{process}]"}, {"why": "为什么OSP膜未能承受制程要求？", "answer": "待现场确认：OSP品牌型号、储存时间、回流次数及上线烘烤记录", "evidence": "[待现场确认:OSP药水与储存记录]"}], "domain_keywords": ["OSP 膜厚异常", "OSP", "膜厚异常", "彩虹印虚焊"], "kb_refs": ["不良#101"], "d5_hints": {"l1": "按控制计划添加；每 2h 巡线查液位", "l2": "开线/新型号试板 2–4SET；每 6h 测膜厚", "l3": "微蚀后水洗彻底；禁止交叉污染", "l4": "确认微蚀速率后放首件；FQA 全检膜面"}, "d6_hints": {"l1": "连续3批次无同类不良，围堵/首件记录完整", "l2": "点检表运行≥2周，超差停线处置率100%", "l3": "新版SOP/WI已受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已批准生效"}}, {"id": "mask_exposed_copper", "keywords": ["板面露铜", "假性漏铜", "阻焊漏铜", "阻焊假性", "PAD露铜", "定位露铜", "掉油露铜", "VIA孔露铜", "过孔发红", "过孔掉油", "掉油", "露铜"], "processes": ["阻焊", "绿油", "曝光", "FQC", "外层线路", "字符", "表面处理"], "defect_types": ["外观"], "domain_keywords": ["露铜", "掉油", "曝光", "异物", "VIA", "结合力", "水气", "PAD 露铜", "PAD", "过孔掉油", "沉锡焊盘发白掉油", "沉金渗金"], "forbidden_terms": ["钉床", "钻孔毛刺", "字符模糊"], "l_m1e": ["机", "环", "法", "法"], "layer_semantics": {"l1": "阻焊油墨未覆盖或脱落导致铜面暴露（含VIA孔位过孔掉油、定位点状露铜）", "l2": "曝光台面异物遮挡未光聚合/磨板后>VIA吸水/丝印台面油渣静电反粘，或防焊前处理停放超时", "l3": "【执行层】曝光清洁频率、磨板后48H二次磨板标识、丝印/FQC台面检查及补油标准未量化", "l4": "【管理层】PFMEA/Control Plan未将曝光台面清洁/VIA孔水气/检验台5S纳入CCP及ECN横展"}, "d5_hints": {"l1": "提高曝光台面清洁频率（如60→50PNL/次），磨板超48H二次磨板；隔离在制WIP与异常批100%过孔/VIA/定位点掉油位检查；已登记出货按客户范围加严复检", "l2": "丝印机台每班清洁；检验台禁止混放修理油墨；AVI切屏0.5s→1s；FQC补油后100%二次AVI", "l3": "修订阻焊曝光/丝印SOP；FQC补油技能培训；返工板100%二次AVI", "l4": "Control Plan/PFMEA露铜相关CCP及ECN横展"}, "d6_hints": {"l1": "连续3批次无露铜/掉油，台面清洁记录完整", "l2": "磨板时间标识与48H管控记录≥2周", "l3": "SOP/WI受控，培训考核100%", "l4": "Control Plan/PFMEA/ECN已生效"}, "via_focus_keywords": ["过孔", "VIA", "Via", "via", "掉油"], "layer_semantics_via": {"l1": "阻焊油墨在VIA/过孔位未覆盖或结合力不足导致掉油露铜", "l2": "磨板后VIA孔残留水气/有机物未烘干即进入阻焊曝光，或超48H未二次磨板，VIA位油墨附着力不足", "l3": "【执行层】磨板后48H二次磨板标识、VIA孔烘干/抽检及前处理药水浓度/烘干窗口未量化", "l4": "【管理层】PFMEA/Control Plan未将VIA孔水气/48H磨板管控纳入CCP及ECN横展"}, "d5_hints_via": {"l1": "磨板超48H批次100%二次磨板；VIA孔烘干/抽检合格后再曝光；异常批100%过孔位显微或切片确认", "l2": "前处理药水浓度/烘干温度/时间恢复至工艺窗口；曝光台面清洁频率固化（如每50PNL/次）", "l3": "修订阻焊前处理/VIA管控SOP，明确48H标识、VIA抽检与药水窗口，完成培训考核", "l4": "Control Plan/PFMEA VIA孔水气/48H磨板CCP更新并ECN横展"}, "d6_hints_via": {"l1": "连续3批次过孔/VIA位无掉油，不良率较改善前下降≥50%，VIA烘干/二次磨板记录完整", "l2": "48H磨板管控与药水窗口稽核≥2周，VIA切片/显微确认记录完整", "l3": "SOP/WI受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已生效"}, "why_seed_via": [{"why": "为什么在{process}工序出现过孔/VIA掉油？（L1·【机】）", "answer": "VIA/过孔位阻焊油墨未覆盖或结合力不足导致掉油露铜", "evidence": "[规则:过孔掉油+{process}]"}, {"why": "为什么VIA孔水气/磨板时序管控失效？（L2·【环】）", "answer": "磨板后VIA孔残留水气/有机物未烘干即曝光，或超48H未二次磨板", "evidence": "[待现场确认:磨板时间/VIA烘干/药水窗口]"}, {"why": "为什么48H磨板/VIA管控SOP在该批次未生效？（L3·【法】）", "answer": "【执行层】磨板后48H标识、VIA孔烘干/抽检及前处理药水窗口未量化到SOP", "evidence": "[待现场确认:执行层点检记录]"}, {"why": "为什么PFMEA/Control Plan未将VIA风险纳入CCP？（L4·【法】）", "answer": "【管理层】PFMEA/Control Plan未将VIA孔水气/48H磨板管控纳入CCP", "evidence": "[规则:mask_exposed_copper]"}], "four_m1e": [{"dim": "机", "check": "曝光台面清洁频率/异物遮挡", "relevance": "高", "basis": "S734EZ079BB露铜-曝光台面异物"}, {"dim": "环", "check": "磨板后停放时间/VIA孔水气/48H二次磨板", "relevance": "高", "basis": "SPA579-1 VIA吸水掉油"}, {"dim": "机", "check": "丝印台面清洁/油渣静电反粘", "relevance": "高", "basis": "M47-409A/M59-677A"}, {"dim": "法", "check": "FQC补油/AVI复检/检验台5S", "relevance": "高", "basis": "多份8D流出原因"}], "why_seed": [{"why": "为什么在{process}工序出现露铜/过孔掉油？（L1·【机】）", "answer": "阻焊油墨未覆盖或脱落导致铜面暴露（含VIA孔位过孔掉油、定位点状露铜）", "evidence": "[规则:露铜+{process}]"}, {"why": "为什么曝光/前处理/台面控制失效？（L2·【环】）", "answer": "曝光台面异物遮挡未光聚合/磨板后VIA吸水/丝印台面油渣静电反粘，或防焊前处理停放超时", "evidence": "[待现场确认:曝光/磨板/台面/AVI]"}, {"why": "为什么曝光清洁/磨板/VIA水气管控在该批次出现偏差？（L3·【法】）", "answer": "【执行层】曝光清洁频率、磨板后48H二次磨板标识、丝印/FQC台面检查及补油标准未量化", "evidence": "[待现场确认:执行层点检记录]"}, {"why": "为什么PFMEA/Control Plan未能将风险纳入CCP？（L4·【法】）", "answer": "【管理层】PFMEA/Control Plan未将曝光台面清洁/VIA孔水气/检验台5S纳入CCP及ECN横展", "evidence": "[规则:mask_exposed_copper]"}], "kb_refs": ["不良#4", "不良#4a", "不良#5", "不良#17", "不良#36", "不良#54", "不良#98"]}, {"id": "gold_finger_appearance", "keywords": ["金手指", "金手指残胶", "金手指脏污", "金手指凹坑", "金手指擦花", "测试针印"], "processes": ["电镀", "贴胶", "SMT", "镍金"], "defect_types": ["外观"], "four_m1e": [{"dim": "人", "check": "搬运/周转防擦花规范", "relevance": "高", "basis": "LessonLearn-金手指外观"}, {"dim": "料", "check": "高温胶带选型（回流后残胶）", "relevance": "高", "basis": "SMT撕胶残胶"}, {"dim": "机", "check": "性能测试针压/针印控制", "relevance": "中", "basis": "测试针印"}, {"dim": "法", "check": "项目前期外观看板（0缺陷要求）", "relevance": "中", "basis": "知识沉淀"}], "why_seed": [{"why": "为什么在{process}工序出现金手指外观不良（脏污/残胶/针印）？", "answer": "搬运擦花、高温胶带残胶或测试针印超出外观标准", "evidence": "[规则:金手指外观+{process}]"}, {"why": "为什么防护或胶带/测试控制不足？", "answer": "待现场确认：高温胶带型号、跟线外观记录、测试针压设定", "evidence": "[待现场确认:金手指外观与贴胶记录]"}]}, {"id": "white_ink_missing", "keywords": ["白油缺失", "文字缺失", "字符缺失", "白油漏印", "字符漏印", "漏印"], "processes": ["字符", "丝印", "喷印"], "defect_types": ["外观"], "domain_keywords": ["白油", "字符", "漏印", "喷印", "网版", "字符漏印"], "forbidden_terms": ["钉床", "钻孔", "树脂塞孔"], "l_m1e": ["机", "机", "法", "法"], "layer_semantics": {"l1": "{process}字符/白油局部漏印导致标识缺失", "l2": "喷咀堵塞、气压不稳定/含水汽或网版脏污导致局部未印着", "l3": "【执行层】字符印刷SOP缺乏喷咀/气压/干燥机点检与网版清洁频次量化要求", "l4": "【管理层】PFMEA/Control Plan未将字符印刷设备状态与AVI复检纳入CCP"}, "d5_hints": {"l1": "清洁/更换喷咀与网版，确认气压/干燥机正常，首件100%字符完整性目检+AVI确认后再量产", "l2": "建立字符印刷开班点检表（喷咀/气压/网版/干燥机），AVI与目检项目对照一致", "l3": "修订字符SOP/WI，明确漏印判定标准、AVI与目检项目一致性，完成培训考核", "l4": "Control Plan/PFMEA字符印刷CCP更新并完成ECN"}, "d6_hints": {"l1": "连续3批次无字符漏印，首件确认记录完整", "l2": "点检表运行≥2周", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "机", "check": "喷咀堵塞/气压稳定性/空气干燥", "relevance": "高", "basis": "LessonLearn-PCB白油缺失"}, {"dim": "机", "check": "网版印刷脏污与清洁频率", "relevance": "高", "basis": "网版脏污"}, {"dim": "法", "check": "AVI与人工复检项目一致性", "relevance": "高", "basis": "AVI判NG未纳入复检"}], "why_seed": [{"why": "为什么在{process}工序出现白油/字符缺失？（L1·【机】）", "answer": "喷咀堵塞、气压含水汽或网版脏污导致局部漏印", "evidence": "[规则:白油缺失+{process}]"}, {"why": "为什么印刷/喷印设备状态异常？（L2·【机】）", "answer": "待现场确认：喷咀清洁记录、气压干燥机、AVI与目检项目对照", "evidence": "[待现场确认:字符印刷与AVI记录]"}], "kb_refs": ["不良#47"]}, {"id": "fpc_pilot_hole_block", "keywords": ["定位孔堵", "堵孔", "半孔", "定位孔偏小", "孔未冲透"], "processes": ["冲切", "外形", "FPC", "模具"], "defect_types": ["尺寸", "外观"], "four_m1e": [{"dim": "机", "check": "模具下压深度量化（白纸试冲/冲针深入下模）", "relevance": "高", "basis": "LessonLearn-FPC定位孔堵"}, {"dim": "法", "check": "AVI覆盖定位孔/颜色对比（白纸/异色垫片）", "relevance": "高", "basis": "黑色覆盖膜目视难检"}, {"dim": "法", "check": "测试架定位针尺寸拦截半孔", "relevance": "中", "basis": "成品测试拦截"}, {"dim": "机", "check": "1冲1set冲切深度与覆盖膜落料", "relevance": "高", "basis": "冲切临界点"}], "why_seed": [{"why": "为什么在{process}工序FPC定位孔堵孔或半孔？", "answer": "模具下压深度不足导致未完全冲透，或黑色覆盖膜与台面/AVI背景同色漏检", "evidence": "[规则:定位孔堵孔+{process}]"}, {"why": "为什么模具或检验未能拦截？", "answer": "待现场确认：模具试冲记录、AVI参数、测试架定位针全尺寸测量", "evidence": "[待现场确认:模具与AVI检验记录]"}]}, {"id": "copper_debris_contamination", "keywords": ["铜丝", "异物短路", "铜屑", "异物凸起", "反粘板面", "板面异物", "油墨渣", "异物", "客诉异物短路"], "processes": ["阻焊", "丝印", "线路", "成品", "FQC", "字符", "测试"], "defect_types": ["电性", "外观"], "domain_keywords": ["异物", "油墨渣", "刮刀", "网版", "AVI", "板面异物", "客诉异物短路"], "forbidden_terms": ["钉床", "钻孔"], "l_m1e": ["环", "机", "法", "法"], "layer_semantics": {"l1": "板面/PAD边缘附着异物（油墨渣、铜屑等）影响外观或焊接", "l2": "网版框/刮刀柄油墨渣长期未清洁掉落；AVI切屏0.5s过快；返修板未二次AVI", "l3": "每班7:40停机清洁刮刀/网框、AVI停留≥1s及返修二次AVI未写入SOP", "l4": "PFMEA未将机台清洁频率与AVI参数纳入CCP"}, "d5_hints": {"l1": "更换刮刀柄；每班固定时间清洁网版框/刮刀；返修板100%二次AVI", "l2": "AVI切屏0.5s→1s并密码锁定；VRS→修理→二次AVI→VRS流程固化", "l3": "修订ZL-PD-FQC-11成品外观检查机作业指导书", "l4": "Control Plan/PFMEA清洁/AVI CCP及ECN"}, "d6_hints": {"l1": "连续3批次无异物流出，二次AVI记录完整", "l2": "清洁点检表≥2周", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "环", "check": "网版框/刮刀柄油墨渣清洁(每班7:40)", "relevance": "高", "basis": "M59-677A-MP异物8D"}, {"dim": "法", "check": "AVI切屏时间/二次AVI/VRS流程", "relevance": "高", "basis": "M59-677A流出"}, {"dim": "环", "check": "阻焊无尘区粘尘纸/台面吸尘", "relevance": "高", "basis": "LessonLearn"}, {"dim": "法", "check": "检验台5S/不良板专区", "relevance": "中", "basis": "PL0155380B板面异物"}], "why_seed": [{"why": "为什么板面出现异物？（L1·【环】）", "answer": "待分析油墨渣/铜屑掉落或反粘机理", "evidence": "[规则:板面异物+{process}]"}, {"why": "为什么清洁/AVI未拦截？（L2·【法】）", "answer": "待现场确认：刮刀清洁记录、AVI参数、二次AVI记录", "evidence": "[待现场确认:清洁/AVI记录]"}], "kb_refs": ["不良#23", "不良#29"]}, {"id": "inner_layer_open_short", "keywords": ["内层开路", "干膜屑", "曝光框异物", "干膜尺寸不符", "玻璃框清洁", "短路", "内层短路", "内层短路（内短）", "内层曝光不良", "缺口", "内层拼接不良", "隔离圈凸起"], "processes": ["曝光", "线路", "内层", "干膜", "外层线路"], "defect_types": ["电性"], "four_m1e": [{"dim": "人", "check": "曝光前取放板是否剐伤内层油墨", "relevance": "高", "basis": "LessonLearn-内层开路"}, {"dim": "环", "check": "曝光框/玻璃框周边干膜碎屑清洁", "relevance": "高", "basis": "干膜屑飘落"}, {"dim": "法", "check": "工单干膜尺寸与样品一致、无尘室稽核", "relevance": "高", "basis": "干膜尺寸不符"}, {"dim": "机", "check": "全自动曝光机替代人工取放（MI指定）", "relevance": "中", "basis": "纠正措施"}], "why_seed": [{"why": "为什么在{process}工序出现内层开路或短路？", "answer": "曝光前板面油墨被剐伤，或曝光框干膜碎屑飘落粘附导致蚀刻异常", "evidence": "[规则:内层开短路+{process}]"}, {"why": "为什么曝光区清洁或作业控制失效？", "answer": "待现场确认：曝光框清洁记录、干膜规格、取放板方式及QE稽核", "evidence": "[待现场确认:曝光清洁与干膜记录]"}], "domain_keywords": ["内层开路", "短路", "内层短路", "内层短路（内短）", "内层曝光不良", "缺口", "内层拼接不良", "隔离圈凸起", "内层涂布不良", "掉油针孔", "内层残铜短路", "微短"], "kb_refs": ["不良#28", "不良#64", "不良#73", "不良#74", "不良#75", "不良#76", "不良#77", "不良#78", "不良#79"], "d5_hints": {"l1": "指定全自动曝光机；内层不良 PNL 直接报废补投", "l2": "曝光框区域无尘布擦拭；工单标注干膜尺寸", "l3": "取消尾数手工复测，全部自动测试；PASS 票核对", "l4": "更新Control Plan/PFMEA，纳入CCP并完成ECN横展"}, "d6_hints": {"l1": "连续3批次无同类不良，围堵/首件记录完整", "l2": "点检表运行≥2周，超差停线处置率100%", "l3": "新版SOP/WI已受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已批准生效"}}, {"id": "micro_open_crack", "keywords": ["微开路", "微开", "线路裂纹", "阻值不稳定", "时断时续"], "processes": ["层压", "外形", "包装", "返直"], "defect_types": ["电性"], "four_m1e": [{"dim": "机", "check": "板翘返直机使用规范（BYD产品禁用评估）", "relevance": "高", "basis": "LessonLearn-PCB线路微开路"}, {"dim": "法", "check": "文字/成品插架标准（板件平直不松动）", "relevance": "高", "basis": "插架不当致板翘"}, {"dim": "法", "check": "内层切片研磨裂纹定位", "relevance": "中", "basis": "L3层裂纹"}], "why_seed": [{"why": "为什么在{process}后出现线路微开路/阻值时断时续？", "answer": "板翘返直或插架不当使内层产生微裂纹，轻微形变即阻值异常", "evidence": "[规则:微开路+{process}]"}, {"why": "为什么板翘处理或插架控制不当？", "answer": "待现场确认：返直机使用记录、插架标准执行、切片裂纹位置", "evidence": "[待现场确认:板翘处理与切片分析]"}]}, {"id": "fpc_rigid_flex_laser_short", "keywords": ["软硬结合", "开盖线", "激光控深", "FPC微短", "软硬交接", "软硬结合区"], "processes": ["激光", "FPC", "沉金", "覆盖膜"], "defect_types": ["电性"], "four_m1e": [{"dim": "法", "check": "开盖线激光分层能量（废料区 vs 软硬交接区）", "relevance": "高", "basis": "LessonLearn-FPC线路微短"}, {"dim": "法", "check": "软硬结合区线段不得伸入废料区设计规则", "relevance": "高", "basis": "废料区功率误用"}, {"dim": "机", "check": "激光控深参数与黑色碳粉检出（沉金后显微镜）", "relevance": "高", "basis": "拐弯处切深"}, {"dim": "法", "check": "切片取样位置覆盖拐弯局部", "relevance": "中", "basis": "常规切片位置局限"}], "why_seed": [{"why": "为什么在{process}工序软硬结合区出现FPC微短？", "answer": "开盖激光能量过深击穿覆盖膜露铜，沉金后相邻走线短路", "evidence": "[规则:软硬结合微短+{process}]"}, {"why": "为什么激光分层或设计控制失效？", "answer": "待现场确认：激光分层参数、开盖线设计自检、沉金后显微镜检查", "evidence": "[待现场确认:激光控深与设计自检]"}]}, {"id": "connector_solder_bridge", "keywords": ["连接器连锡", "连接器位置连锡", "覆盖膜台阶", "开窗未开出", "焊盘台阶", "连接器"], "processes": ["FPC", "阻焊", "SMT", "覆盖膜"], "defect_types": ["外观"], "four_m1e": [{"dim": "法", "check": "连接器焊盘覆盖膜开大通窗/平整性评估", "relevance": "高", "basis": "LessonLearn-FPC连接器连锡"}, {"dim": "法", "check": "M1曝光层阻焊桥/工程资料自检表台阶点检", "relevance": "高", "basis": "阻焊桥间距"}, {"dim": "机", "check": "LDI/曝光机制程能力（0.1mm级）", "relevance": "中", "basis": "制程能力"}, {"dim": "法", "check": "产品设计阶段开窗对SMT平整性点检", "relevance": "中", "basis": "未点检台阶影响"}], "why_seed": [{"why": "为什么{process}工序连接器位置出现连锡？", "answer": "覆盖膜开窗不足形成台阶，刷锡量异常导致连锡", "evidence": "[规则:连接器连锡+{process}]"}, {"why": "为什么覆盖膜开窗或阻焊设计不当？", "answer": "待现场确认：连接器位置开窗设计、覆盖膜台阶测量、工程自检表", "evidence": "[待现场确认:连接器开窗与台阶测量]"}]}, {"id": "panel_shrinkage_mark", "keywords": ["涨缩超差", "MARK点", "涨缩偏小", "涨缩偏大", "拼板变形", "尺寸不合格", "孔到孔超差", "光学点超差", "涨缩尺寸不合格"], "processes": ["层压", "工程", "压合", "成型", "线路", "外层线路"], "defect_types": ["尺寸"], "domain_keywords": ["涨缩", "MARK", "预放系数", "压合", "测量", "涨缩尺寸不合格"], "forbidden_terms": ["断刀", "锣刀"], "l_m1e": ["法", "法", "法", "法"], "layer_semantics": {"l1": "PCB孔到孔/光学点尺寸超差，压合涨缩与线路预放系数不匹配", "l2": "压合打靶后未100%测涨缩/无标识，成型仅测锣板尺寸未测涨缩，外层预放系数缺参照", "l3": "压合后涨缩标识、成型全尺寸测量及IR炉流程在SOP中未量化界定", "l4": "Control Plan未将压合涨缩与线路预放联动验证纳入CCP"}, "d5_hints": {"l1": "压合后100%测涨缩并分堆标识；按MI全尺寸（含涨缩）复测异常批", "l2": "IPQC培训全尺寸测量；成型前100%过IR炉并记录", "l3": "修订SOP（ZL-QD-IPQC-07）增加全尺寸/涨缩测量要求", "l4": "Control Plan/PFMEA涨缩/CCP更新并完成ECN"}, "d6_hints": {"l1": "连续3批涨缩/全尺寸数据在公差内", "l2": "压合标识与测量记录≥2周完整", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "法", "check": "压合后涨缩测量与板边标识", "relevance": "高", "basis": "610C03377A0尺寸不合格"}, {"dim": "法", "check": "外层预放系数/X-Y方向系数合理性", "relevance": "高", "basis": "610C-预放无参照点"}, {"dim": "法", "check": "成型全尺寸 vs 仅锣板尺寸", "relevance": "高", "basis": "610C-成型未测涨缩"}, {"dim": "法", "check": "成型前IR炉与涨缩释放", "relevance": "中", "basis": "610C-未100%过炉"}], "why_seed": [{"why": "为什么{process}后尺寸/涨缩超差？（L1·【法】）", "answer": "待结合测量数据 analysis 压合与线路涨缩不匹配机理", "evidence": "[规则:涨缩超差+{process}]"}, {"why": "为什么压合/测量流程未能拦截？（L2·【法】）", "answer": "待现场确认：压合涨缩记录、板边标识、全尺寸测量、预放系数", "evidence": "[待现场确认:涨缩/全尺寸记录]"}], "kb_refs": ["不良#22"]}, {"id": "label_mix_up", "keywords": ["混货", "贴错标签", "标签错误", "型号混料", "混板", "相似料号", "包错板", "相似型号混货"], "processes": ["包装", "入库", "FQC", "测试"], "defect_types": [], "domain_keywords": ["混板", "相似", "料号", "标签", "尾数", "清尾", "相似型号混货"], "forbidden_terms": ["露铜", "钻孔"], "l_m1e": ["法", "法", "法", "法"], "layer_semantics": {"l1": "相似料号并行在制/包装导致实物与帐目料号混淆", "l2": "FQC清尾不及时、尾数板未专仓管理、包装未逐包核对客户料号", "l3": "相似料号差异点未公示、MES无相似料号防错、包装SOP缺逐片/逐包料号核对", "l4": "PFMEA未将相似料号混板风险纳入包装/FQC CCP"}, "d5_hints": {"l1": "立即隔离可疑批次，100%核对客户料号/文字差异点（如100LM vs 200LMH）", "l2": "FQC相似料号差异点培训并张贴；尾数板专仓+系统管控；清尾时限KPI", "l3": "MES增加相似料号防错；MI备注相似料号提醒；包装前分检机识别", "l4": "Control Plan/PFMEA混板防错CCP及ECN横展"}, "d6_hints": {"l1": "连续3批次包装/FQC料号核对记录100%正确", "l2": "尾数仓与清尾记录≥2周完整", "l3": "MES防错与SOP受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "法", "check": "相似料号并行/FQC清尾/尾数板管理", "relevance": "高", "basis": "PL0106642C混板8D"}, {"dim": "法", "check": "包装逐包核对/分检机/OQA监督", "relevance": "高", "basis": "PL0106642C流出改善"}, {"dim": "机", "check": "MES相似料号系统防错", "relevance": "高", "basis": "PL0106642C-MES防呆"}, {"dim": "人", "check": "每包核对实物与标签/称重±0.5Kg", "relevance": "中", "basis": "410E02448A0少板"}], "why_seed": [{"why": "为什么出现混板/混货？（L1·【法】）", "answer": "待结合帐目与实物差异 analysis 相似料号交集与清尾延迟机理", "evidence": "[规则:混板+{process}]"}, {"why": "为什么包装/FQC未能识别？（L2·【法】）", "answer": "待现场确认：FQC过数记录、尾数仓、包装核对表、MES防错", "evidence": "[待现场确认:清尾/核对/MES记录]"}], "kb_refs": ["不良#2", "不良#30"]}, {"id": "ink_on_pad", "keywords": ["油墨上PAD", "PAD上有油墨", "焊盘上有油墨", "油墨上IC", "绿油上IC", "字符上PAD", "黄油上PAD", "定位油墨上PAD", "菲林曝光导致油墨上 PAD", "菲林曝光导致油墨上", "字符油墨上 PAD"], "processes": ["阻焊", "字符", "曝光", "丝印", "FQC", "外层线路"], "defect_types": ["外观"], "domain_keywords": ["油墨", "IC", "曝光", "网版", "异物", "菲林曝光导致油墨上 PAD", "菲林曝光导致油墨上", "字符油墨上 PAD", "字符油墨上", "油墨上 PAD", "油墨上"], "forbidden_terms": ["钉床", "钻孔", "锡高", "压伤"], "l_m1e": ["机", "机", "法", "法"], "layer_semantics": {"l1": "阻焊/字符油墨印刷到PAD或IC固定位，影响焊接", "l2": "曝光台面异物阻碍网版光固化致网浆脱落；或QC修理油墨在检验台返粘板面", "l3": "曝光前台面清洁、检验台油墨专区与AVI参数（透明黄油需加绿油4报点）未标准化", "l4": "PFMEA未将PAD区油墨零容忍纳入CCP及AVI程序变更验证"}, "d5_hints": {"l1": "增加曝光台面吸尘清洁；检验台禁止放置修理油墨，每班酒精擦拭", "l2": "AVI参数优化（黄油字符增加绿油4层报点）；返工板100%AVI", "l3": "修订曝光/字符SOP；FQC检验区5S与不良板专区", "l4": "Control Plan/PFMEA PAD油墨CCP及ECN"}, "d6_hints": {"l1": "连续3批次无PAD/IC油墨，AVI报点率100%", "l2": "台面清洁与5S稽核≥2周", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "机", "check": "曝光台面异物/网版光固化", "relevance": "高", "basis": "PL0157268A/MIC-559Q/SV PDC"}, {"dim": "法", "check": "FQC检验台油墨返粘/5S", "relevance": "高", "basis": "MIC-559Q"}, {"dim": "法", "check": "AVI参数/透明字符识别", "relevance": "高", "basis": "PL0157268A"}, {"dim": "法", "check": "返工套印定位钉(3钉改4钉)", "relevance": "中", "basis": "1-4-7298A绿油上IC"}], "why_seed": [{"why": "为什么PAD/IC位置出现油墨？（L1·【机】）", "answer": "待分析曝光异物或检验台返粘导致油墨上焊盘的机理", "evidence": "[规则:油墨上PAD+{process}]"}, {"why": "为什么台面/AVI未能拦截？（L2·【机】）", "answer": "待现场确认：曝光台面清洁、检验台5S、AVI参数与复判记录", "evidence": "[待现场确认:台面/AVI记录]"}], "kb_refs": ["不良#10", "不良#11", "不良#15"]}, {"id": "mask_oil_accumulation", "keywords": ["积油", "孔口积油", "补油过多", "文字框缺", "框缺", "槽孔积油", "积墨", "油墨堆积"], "processes": ["阻焊", "绿油", "FQC", "字符"], "defect_types": ["外观"], "domain_keywords": ["积油", "补油", "移位", "网版", "槽孔", "文字框缺"], "forbidden_terms": ["钉床", "钻孔漏钻"], "l_m1e": ["机", "法", "法", "法"], "layer_semantics": {"l1": "阻焊油墨在孔口/槽位异常堆积，或FQC补油量过大形成积油", "l2": "丝印机未开「位移保持常开」、网版底部积油；FQC维修补油技能不足", "l3": "丝印设备点检SOP、积油检验标准及FQC补油量化标准缺失", "l4": "PFMEA未将积油/CCP及FQC补油培训纳入体系验证"}, "d5_hints": {"l1": "确认丝印位移常开并贴警示标；清理网版积油；补油培训并限制单次用量", "l2": "积油标准加入FQC检验规范；AVI重点检槽孔/积油位", "l3": "修订防焊丝印SOP与FQC补油WI", "l4": "Control Plan/PFMEA积油CCP及ECN"}, "d6_hints": {"l1": "连续3批次无积油/框缺类不良", "l2": "丝印点检与位移确认记录≥2周", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "机", "check": "丝印位移开关/网版底部积油", "relevance": "高", "basis": "4POG48K8128A/SV PDC积油"}, {"dim": "法", "check": "FQC补油技能/补油量", "relevance": "高", "basis": "S734EZ079BB积油补油"}, {"dim": "法", "check": "积油检验标准/IPQA判定", "relevance": "高", "basis": "多份8D-误判无影响"}, {"dim": "法", "check": "厚铜一次丝印/切片厚度", "relevance": "中", "basis": "SV PDC-VIA孔积油"}], "why_seed": [{"why": "为什么会出现积油/文字框缺？（L1·【机】）", "answer": "待分析丝印移位/网版积油或FQC补油过多机理", "evidence": "[规则:积油+{process}]"}, {"why": "为什么设备/补油控制失效？（L2·【法】）", "answer": "待现场确认：丝印位移点检、网版状态、FQC补油记录", "evidence": "[待现场确认:丝印/补油记录]"}], "kb_refs": ["不良#6", "不良#6a", "不良#12"]}, {"id": "routing_edge_burst", "keywords": ["锣型曝边", "曝边", "定位曝边", "板边曝边", "FR4曝边", "表皮曝边"], "processes": ["成型", "CNC", "锣板"], "defect_types": ["外观", "尺寸"], "domain_keywords": ["曝边", "锣型", "下刀", "FR4", "冲击", "锣型曝边"], "forbidden_terms": ["露铜", "曝光"], "l_m1e": ["机", "机", "法", "法"], "layer_semantics": {"l1": "锣型下刀位置FR4表皮机械撕裂形成曝边发白", "l2": "下刀速度过快(如0.8m/min)冲击过大，或主轴转速与进刀不匹配导致定位微滑", "l3": "锣型下刀速度/螺旋下刀标准及IPQC首件清洗后检验要求未量化", "l4": "Control Plan/PFMEA未将锣型下刀参数纳入CCP"}, "d5_hints": {"l1": "降低下刀速度(如0.8→0.7m/min)或改螺旋/斜线下刀；首件清洗后检下刀位", "l2": "IPQC培训重点检下刀位置，区分粉尘与曝边", "l3": "修订锣型SOP下刀参数窗口", "l4": "Control Plan/PFMEA锣型参数CCP及ECN"}, "d6_hints": {"l1": "连续3批次无曝边，切片深度稳定", "l2": "下刀参数点检≥2周", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "机", "check": "锣型下刀速度/螺旋下刀/主轴转速", "relevance": "高", "basis": "S734EZ079BB锣型曝边"}, {"dim": "法", "check": "IPQC首件清洗后检验/粉尘vs曝边识别", "relevance": "高", "basis": "S734流出原因"}, {"dim": "机", "check": "定位系统/板翘抑制", "relevance": "中", "basis": "曝边机理-定位微滑"}], "why_seed": [{"why": "为什么锣型边缘出现曝边？（L1·【机】）", "answer": "待分析下刀冲击与切削参数导致FR4表皮撕裂机理", "evidence": "[规则:锣型曝边+{process}]"}, {"why": "为什么下刀参数偏离窗口？（L2·【机】）", "answer": "待现场确认：锣型程式、下刀速度、首件切片", "evidence": "[待现场确认:锣型/下刀参数]"}], "kb_refs": ["不良#18"]}, {"id": "hasl_tin_height", "keywords": ["锡高", "焊盘锡高", "顶钢网", "热风整平锡渣", "喷锡过高", "HASL锡高", "喷锡锡塞孔", "锡粗", "线路上锡"], "processes": ["喷锡", "HASL", "表面处理", "FQC"], "defect_types": ["外观", "尺寸"], "domain_keywords": ["锡高", "风刀", "喷锡", "锡渣", "HASL", "喷锡锡塞孔", "锡粗", "线路上锡"], "forbidden_terms": ["露铜", "油墨"], "l_m1e": ["机", "机", "法", "法"], "layer_semantics": {"l1": "喷锡/HASL后单个焊盘锡厚异常偏高顶钢网", "l2": "风刀上焊料飞溅残留，清洁频率不足(如35→30PNL/次)，副槽挡板缺失", "l3": "风刀清洁提醒/停机报警及副槽防飞溅标准未文件化", "l4": "PFMEA未将风刀清洁与HASL参数纳入CCP"}, "d5_hints": {"l1": "风刀清洁频率30PNL/次并停机报警；锡炉增加副槽挡板", "l2": "定岗定人FQC复检，禁止过快过屏", "l3": "修订喷锡SOP风刀清洁与副槽要求", "l4": "Control Plan/PFMEA HASL CCP及ECN"}, "d6_hints": {"l1": "连续3批次无锡高，风刀清洁记录完整", "l2": "清洁提醒功能验证100%", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "机", "check": "风刀清洁频率/焊料残留/副槽挡板", "relevance": "高", "basis": "W186N04008B锡高8D"}, {"dim": "法", "check": "FQC AVI复检速度/定岗定人", "relevance": "高", "basis": "W186N04008B流出"}, {"dim": "机", "check": "风刀压力/角度(排除项)", "relevance": "中", "basis": "W186N04008B排查"}], "why_seed": [{"why": "为什么焊盘锡高？（L1·【机】）", "answer": "待分析风刀焊料飞溅粘附焊盘机理", "evidence": "[规则:锡高+{process}]"}, {"why": "为什么风刀清洁不足？（L2·【机】）", "answer": "待现场确认：风刀清洁记录、副槽安装、喷锡参数", "evidence": "[待现场确认:风刀/喷锡记录]"}], "kb_refs": ["不良#16", "不良#100"]}, {"id": "missing_board_shipment", "keywords": ["少板", "缺板", "missing board", "SET不足", "包内少板", "数量不足"], "processes": ["包装", "FQC", "OQA"], "defect_types": [], "domain_keywords": ["少板", "包装", "尾数", "称重", "标签"], "forbidden_terms": ["混板", "露铜"], "l_m1e": ["法", "法", "法", "法"], "layer_semantics": {"l1": "包装内实物SET/PCS数量少于标签/ERP要求", "l2": "装箱未逐包核对实物与标签；尾数板未称重/专仓，凑箱时取错型号或点数错误", "l3": "包装SOP缺每包核对、尾数标识(型号/周期/数量)及装箱后称重±0.5Kg标准", "l4": "PFMEA未将包装数量防错纳入CCP"}, "d5_hints": {"l1": "隔离异常批；逐包核对实物与标签；尾数板专仓专人管理", "l2": "装箱后每箱称重(同型号统一规格±0.5Kg)；OQA验箱增人", "l3": "修订包装SOP：贴标与装箱双核对、内部厂编与时间戳", "l4": "Control Plan/PFMEA包装防错CCP及ECN"}, "d6_hints": {"l1": "连续3批次包装数量核对100%正确", "l2": "尾数仓与称重记录≥2周", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "法", "check": "每包实物与标签核对", "relevance": "高", "basis": "410E02448A0少板8D"}, {"dim": "法", "check": "尾数板标识/专仓/称重", "relevance": "高", "basis": "410E02448A0"}, {"dim": "法", "check": "OQA验箱/出货追溯", "relevance": "中", "basis": "410E02448A0漏失"}], "why_seed": [{"why": "为什么包装少板？（L1·【法】）", "answer": "待结合ERP与实物数量 analysis 尾数凑箱/点数错误机理", "evidence": "[规则:少板+{process}]"}, {"why": "为什么核对/称重未拦截？（L2·【法】）", "answer": "待现场确认：包装核对表、尾数仓记录、称重数据", "evidence": "[待现场确认:包装/称重记录]"}], "kb_refs": ["不良#1"]}, {"id": "smt_tombstone", "keywords": ["立碑", "墓碑效应", "曼哈顿效应", "元件立起", "立碑不良"], "processes": ["阻焊", "SMT", "回流焊"], "defect_types": ["外观"], "domain_keywords": ["立碑", "侧蚀", "阻焊桥", "3M拉力", "显影"], "forbidden_terms": ["钉床", "钻孔"], "l_m1e": ["法", "法", "法", "法"], "layer_semantics": {"l1": "SMT回流焊时元件一端翘起（立碑），本质为焊盘两端受力失衡", "l2": "防焊显影侧蚀过大(如>30μm实测63μm)致PAD边缘油墨浮离/桥松脱，贴片时顶起元件", "l3": "禁止私自返冲显影；首件切片测侧蚀量、FQA 3M拉力测试及UV固化防返冲未标准化", "l4": "PFMEA未将显影侧蚀/CCP及FQA附着力测试纳入变更验证"}, "d5_hints": {"l1": "显影烘干后增加UV能量机固化；首件切片测侧蚀≤30μm", "l2": "显影速度锁定中值；禁止无记录返冲显影", "l3": "修订ZL-PD-SM-10显影SOP；FQA增加3M胶25SET拉力测试(ZL-PD-FQA-08)", "l4": "Control Plan/PFMEA侧蚀/拉力CCP及ECN"}, "d6_hints": {"l1": "连续3批次侧蚀/3M拉力合格，无立碑", "l2": "返冲显影零违规≥2周", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "法", "check": "显影侧蚀量/切片(≤30μm)", "relevance": "高", "basis": "PL0120291C立碑8D"}, {"dim": "法", "check": "3M拉力测试/FQA附着力", "relevance": "高", "basis": "PL0120291C流出"}, {"dim": "法", "check": "禁止私自返冲显影/UV固化", "relevance": "高", "basis": "PL0120291C发生"}, {"dim": "法", "check": "阻焊桥/PAD边缘油墨状态", "relevance": "中", "basis": "PL0120291C-3M拉扯"}], "why_seed": [{"why": "为什么SMT出现立碑？（L1·【法】）", "answer": "待分析PAD两端受力失衡与阻焊桥/侧蚀关联机理", "evidence": "[规则:立碑+{process}]"}, {"why": "为什么显影/侧蚀控制失效？（L2·【法】）", "answer": "待现场确认：侧蚀切片、显影参数、3M拉力、返冲记录", "evidence": "[待现场确认:侧蚀/拉力/显影记录]"}], "kb_refs": ["不良#3"]}, {"id": "routing_burn_open", "keywords": ["锣板烧板", "烧板", "锣槽开路", "成型开路", "锣断线", "开路"], "processes": ["成型", "CNC", "测试", "FQC"], "defect_types": ["电性"], "domain_keywords": ["烧板", "锣槽", "开路", "飞针", "标识"], "forbidden_terms": ["蚀刻", "曝光"], "l_m1e": ["机", "法", "法", "法"], "layer_semantics": {"l1": "成型锣切烧板导致锣槽角部线路被锣断形成开路", "l2": "样品/短刀径生产时刀径不足烧板；飞针不良板未画标识，成型后FQC无法检出", "l3": "烧板报废流程、飞针异常板标识及先测后成型顺序在SOP中未强制", "l4": "PFMEA未将烧板处置与测试标识纳入CCP"}, "d5_hints": {"l1": "发现烧板立即送报废；飞针NG板面画标识后再找点/成型", "l2": "大板飞针测试异常板划标识培训；成型主管传值机培训", "l3": "修订成型/测试SOP烧板与标识要求", "l4": "Control Plan/PFMEA测试-成型顺序CCP"}, "d6_hints": {"l1": "连续3批次无锣槽开路，标识记录完整", "l2": "烧板报废率监控", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "机", "check": "刀径/轴号/烧板风险", "relevance": "高", "basis": "户外透明屏开路8D"}, {"dim": "法", "check": "飞针异常板标识/先测后成型", "relevance": "高", "basis": "户外透明屏流出"}, {"dim": "法", "check": "烧板报废处置", "relevance": "高", "basis": "户外透明屏发生"}], "why_seed": [{"why": "为什么成型后出现开路？（L1·【机】）", "answer": "待分析锣槽烧板导致线路断开机理", "evidence": "[规则:成型开路+{process}]"}, {"why": "为什么测试/FQC未拦截？（L2·【法】）", "answer": "待现场确认：飞针记录、板面标识、成型参数", "evidence": "[待现场确认:飞针/标识/成型记录]"}], "kb_refs": ["不良#21"]}, {"id": "mask_handling_scratch", "keywords": ["擦花掉油", "擦花露铜", "掉油", "单手接板", "显影后擦花", "定位擦花"], "processes": ["阻焊", "显影", "成型"], "defect_types": ["外观"], "domain_keywords": ["擦花", "掉油", "接板", "显影", "未固化", "擦花掉油", "定位擦花"], "forbidden_terms": ["钉床", "钻孔"], "l_m1e": ["人", "法", "法", "法"], "layer_semantics": {"l1": "显影后油墨未完全固化时被机械擦碰导致掉油露铜", "l2": "收板动作不规范(单手接板)致板角碰撞；新员工技能不足", "l3": "显影后收板SOP缺双手接板强制要求及AVI复检标准", "l4": "PFMEA未将显影后搬运/AVI参数纳入CCP"}, "d5_hints": {"l1": "规范双手接板培训；AVI切屏0.5s→1s并密码锁定", "l2": "新员工一对一培训上岗；IPQA监督收板动作", "l3": "修订显影后收板SOP", "l4": "Control Plan/PFMEA搬运/AVI CCP"}, "d6_hints": {"l1": "连续3批次无擦花掉油", "l2": "收板动作稽核≥2周", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "人", "check": "显影后收板动作(双手接板)", "relevance": "高", "basis": "1-4-7298A擦花掉油"}, {"dim": "法", "check": "AVI切屏时间/新员工培训", "relevance": "高", "basis": "1-4-7298A流出"}, {"dim": "法", "check": "显影后油墨固化状态", "relevance": "中", "basis": "1-4-7298A-未烘烤"}], "why_seed": [{"why": "为什么出现擦花掉油？（L1·【人】）", "answer": "待分析显影后未固化油墨被碰撞机理", "evidence": "[规则:擦花掉油+{process}]"}, {"why": "为什么收板/检验未拦截？（L2·【法】）", "answer": "待现场确认：收板培训记录、AVI参数", "evidence": "[待现场确认:收板/AVI记录]"}], "kb_refs": ["不良#9", "不良#56"]}, {"id": "lamination_pp_error", "keywords": ["PP用错", "PP错", "用错PP", "PP混料", "PP混", "PP规格错误", "PP型号错误", "PP层用错", "叠层PP错误", "板厚不合格", "板厚不合格（PP混料）", "基材局部发黄"], "processes": ["压合", "层压", "开料"], "defect_types": ["尺寸", "外观"], "domain_keywords": ["PP", "用错", "叠层", "压合", "来料", "规格", "PP用错", "板厚不合格", "板厚不合格（PP混料）", "基材局部发黄"], "forbidden_terms": ["钉床", "钻孔", "曝光", "字符"], "l_m1e": ["料", "法", "法", "法"], "layer_semantics": {"l1": "压合使用PP规格/型号与MI/EQ要求不符导致叠层结构或板性异常", "l2": "领料/核料/上机缺乏条码扫码或MES工单互锁等物理防错，当班未按MI核对PP型号与厚度即投入压合", "l3": "【执行层】压合领料SOP缺乏PP型号/厚度与MI/EQ双人核对及首件叠层确认量化要求", "l4": "【管理层】PFMEA/Control Plan未将PP型号混淆风险列为高RPN CCP，物料防错验证频次不足"}, "d5_hints": {"l1": "立即隔离异常批次，按MI/EQ/客户图纸板厚窗口评估处置（超下限报废/窗口内特采需客户书面确认）；100%核对在制/库存PP型号与批次", "l2": "压合工位上线MES/条码扫码与工单PP型号互锁（不匹配锁机停线）；暂不具备条件的线体，增加PP防错标识+开班MI双人核对表并QA稽核", "l3": "修订压合领料/上机SOP/WI，明确扫码互锁或双人核对、首件叠层确认与培训考核100%", "l4": "Control Plan/PFMEA将PP物料防错CCP更新（含RPN/验证频次）并完成ECN全厂压合线横展"}, "d6_hints": {"l1": "连续3批次PP领料核对100%正确，首件叠层确认与板厚实测（≥3点/PCS）均在规范窗口内", "l2": "完成模拟错误PP投料防错拦截测试（扫码互锁或人工核对均能100%拦截），MI核对表运行≥2周", "l3": "SOP/WI受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已生效，CCP监控连续3批无PP混料/用错"}, "four_m1e": [{"dim": "料", "check": "PP型号/厚度/批次与MI/EQ一致性", "relevance": "高", "basis": "PP用错客诉"}, {"dim": "法", "check": "MES/条码扫码与工单PP型号互锁", "relevance": "高", "basis": "PP混料防错"}, {"dim": "人", "check": "双人核对/首件叠层确认", "relevance": "高", "basis": "人为防错"}, {"dim": "法", "check": "PFMEA/CP中PP混淆CCP与验证频次", "relevance": "高", "basis": "体系防错"}], "why_seed": [{"why": "为什么压合工序出现PP用错/混料？（L1·【料】）", "answer": "压合使用PP规格/型号与MI/EQ要求不符（如15184与15792混用），导致叠层结构或板厚/板性异常", "evidence": "[规则:PP用错+{process}]"}, {"why": "为什么领料/核料/上机防错未能拦截？（L2·【法】）", "answer": "领料/核料/上机缺乏条码扫码或MES工单互锁，仅依赖人工核对未能拦截PP型号混用", "evidence": "[待现场确认:PP领料/MI核对/扫码记录]"}, {"why": "为什么压合领料SOP/双人核对在该批次未生效？（L3·【法】）", "answer": "【执行层】压合领料SOP缺乏PP型号/厚度与MI/EQ双人核对及首件叠层确认量化要求", "evidence": "[待现场确认:执行层点检记录]"}, {"why": "为什么PFMEA/Control Plan未将PP防错纳入CCP？（L4·【法】）", "answer": "【管理层】PFMEA/Control Plan未将PP型号混淆风险列为高RPN CCP，物料防错验证频次不足", "evidence": "[规则:lamination_pp_error]"}], "kb_refs": ["不良#37", "不良#39", "不良#57"]}, {"id": "copper_foil_mismatch", "keywords": ["铜箔用错", "铜箔错", "用错铜箔", "铜箔规格错误", "铜箔厚度错误", "铜箔型号错误"], "processes": ["压合", "层压"], "defect_types": ["尺寸", "电性"], "domain_keywords": ["铜箔", "用错", "厚度", "压合", "MI", "来料", "铜箔用错"], "forbidden_terms": ["钉床", "钻孔", "曝光", "字符"], "l_m1e": ["料", "法", "法", "法"], "layer_semantics": {"l1": "压合使用铜箔厚度/型号与MI/EQ要求不符（如35μm误用18μm）导致电气/结构异常", "l2": "领料/核料/上机防错缺失，当班未按MI核对铜箔规格即投入压合", "l3": "【执行层】压合领料SOP缺乏铜箔厚度/型号与MI/EQ双人核对及首件确认量化要求", "l4": "【管理层】PFMEA/Control Plan未将铜箔物料防错与MI变更验证纳入CCP"}, "d5_hints": {"l1": "立即隔离异常批次，100%核对在制/库存铜箔厚度/型号与MI/EQ；异常批按MI评估处置并通知客户", "l2": "压合工位增加铜箔厚度/型号防错标识与开班MI双人核对表", "l3": "修订压合领料/上机SOP/WI，明确双人核对与首件确认，完成培训考核", "l4": "Control Plan/PFMEA铜箔防错CCP更新并完成ECN横展"}, "d6_hints": {"l1": "连续3批次铜箔领料核对100%正确", "l2": "MI核对表运行≥2周", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "料", "check": "铜箔厚度/型号/批次与MI/EQ一致性", "relevance": "高", "basis": "铜箔用错客诉"}, {"dim": "法", "check": "领料/核料/上机防错SOP", "relevance": "高", "basis": "来料防错"}, {"dim": "人", "check": "双人核对/首件确认", "relevance": "高", "basis": "人为防错"}, {"dim": "法", "check": "MI/EQ变更与在制切换", "relevance": "中", "basis": "工程变更"}], "why_seed": [{"why": "为什么压合工序出现铜箔用错？（L1·【料】）", "answer": "待结合MI/EQ与实物核对分析铜箔厚度/型号不符的直接影响", "evidence": "[规则:铜箔用错+{process}]"}, {"why": "为什么领料/核料防错未能拦截？（L2·【法】）", "answer": "待现场确认：领料单、MI/EQ版本、铜箔标识与上机核对记录", "evidence": "[待现场确认:铜箔领料/MI核对记录]"}], "kb_refs": ["不良#38"]}, {"id": "silkscreen_cycle_error", "keywords": ["周期错误", "周期不对", "周期错", "字符周期", "周期漏印", "周期印错", "周期不符", "DATE CODE错误"], "processes": ["字符", "丝印", "喷印"], "defect_types": ["外观"], "domain_keywords": ["周期", "字符", "DATE", "喷印", "标识", "周期错误"], "forbidden_terms": ["钉床", "钻孔", "树脂塞孔"], "l_m1e": ["法", "法", "法", "法"], "layer_semantics": {"l1": "{process}字符周期/DATE CODE与订单/MI/客户要求不符或漏印", "l2": "字符程序/周期设定错误或换线/换单后未按SOP核对周期即量产", "l3": "【执行层】字符SOP缺乏周期/DATE CODE与订单/MI双人核对及首件确认量化要求", "l4": "【管理层】PFMEA/Control Plan未将字符周期防错纳入CCP"}, "d5_hints": {"l1": "隔离异常批次，100%周期/DATE CODE复检；更正程序/设定后首件周期确认再量产", "l2": "字符工位增加周期/DATE CODE开班核对表与换单/换程序双人确认", "l3": "修订字符SOP/WI，明确周期核对、首件确认与OQA复核标准，完成培训考核", "l4": "Control Plan/PFMEA字符周期CCP更新并完成ECN"}, "d6_hints": {"l1": "连续3批次周期/DATE CODE 100%正确，首件/OQA复核记录完整", "l2": "周期核对表运行≥2周", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "人", "check": "周期/DATE CODE核对与换单确认", "relevance": "高", "basis": "周期错误客诉"}, {"dim": "法", "check": "字符程序/周期设定SOP", "relevance": "高", "basis": "字符工艺"}, {"dim": "机", "check": "喷印/丝印程序版本管控", "relevance": "高", "basis": "程序防错"}, {"dim": "法", "check": "首件周期确认与OQA复核", "relevance": "高", "basis": "流出拦截"}], "why_seed": [{"why": "为什么在{process}工序出现周期/DATE CODE错误？（L1·【法】）", "answer": "字符程序/周期设定与订单/MI不一致，或换单后未执行周期核对", "evidence": "[规则:周期错误+{process}]"}, {"why": "为什么周期核对/首件确认未能拦截？（L2·【法】）", "answer": "待现场确认：字符程序版本、周期设定记录、首件确认与换单核对", "evidence": "[待现场确认:字符周期/程序记录]"}], "kb_refs": ["不良#48"]}, {"id": "mi_spec_error", "keywords": ["MI做错", "MI错误", "阻焊颜色做错", "颜色做错", "工程资料错误", "MI与实物不符", "阻焊颜色错", "MI阻焊", "工程部做错", "MI阻焊颜色做错"], "processes": ["工程部", "工程", "MI", "阻焊", "绿油"], "defect_types": ["外观"], "domain_keywords": ["MI", "工程", "颜色", "阻焊", "资料", "EQ", "MI阻焊颜色做错"], "forbidden_terms": ["钉床", "钻孔", "树脂塞孔"], "l_m1e": ["法", "法", "法", "法"], "layer_semantics": {"l1": "MI/工程资料（如阻焊颜色/工艺参数）与订单/客户要求不符导致批量按错误资料生产", "l2": "MI制作/审核/下发流程缺失或ECN未有效传递，产线未收到正确MI即投产", "l3": "【执行层】MI制作/审核SOP缺乏订单/EQ/客户要求交叉核对及产线首件MI确认量化要求", "l4": "【管理层】PFMEA/Control Plan未将MI/EQ变更验证与产线防错纳入CCP"}, "d5_hints": {"l1": "立即隔离异常批次，按正确MI/EQ评估处置；暂停产线直至MI/EQ确认正确", "l2": "工程部与产线建立MI/EQ变更通知与开班MI核对表", "l3": "修订MI制作/审核/下发SOP，明确交叉核对与产线首件MI确认，完成培训考核", "l4": "Control Plan/PFMEA MI/EQ变更CCP更新并完成ECN横展"}, "d6_hints": {"l1": "连续3批次MI/EQ与实物一致，首件MI确认记录完整", "l2": "MI变更通知/核对表运行≥2周", "l3": "SOP/WI受控发放", "l4": "Control Plan/PFMEA/ECN已生效"}, "four_m1e": [{"dim": "法", "check": "MI/EQ制作/审核/下发流程", "relevance": "高", "basis": "MI错误客诉"}, {"dim": "法", "check": "订单/客户要求与MI交叉核对", "relevance": "高", "basis": "工程防错"}, {"dim": "法", "check": "ECN/变更通知与产线接收确认", "relevance": "高", "basis": "变更管理"}, {"dim": "人", "check": "产线首件MI/EQ确认", "relevance": "中", "basis": "产线防错"}], "why_seed": [{"why": "为什么出现MI/工程资料与要求不符？（L1·【法】）", "answer": "待结合订单/EQ核对分析MI制作或下发错误的直接影响", "evidence": "[规则:MI错误+{process}]"}, {"why": "为什么MI审核/产线确认未能拦截？（L2·【法】）", "answer": "待现场确认：MI版本、审核记录、ECN通知与产线首件MI确认", "evidence": "[待现场确认:MI/EQ/ECN记录]"}], "kb_refs": ["不良#53"]}, {"id": "laser_blind_drill_defect", "keywords": ["镭射盲孔钻穿", "盲孔钻穿", "盲孔未钻透", "镭射盲孔", "镭射钻孔", "盲孔残胶", "盲孔漏钻", "孔径比", "悬铜", "镭射盲孔未钻透", "镭射盲孔残胶", "镭射盲孔漏钻"], "processes": ["钻孔"], "defect_types": [], "domain_keywords": ["镭射盲孔钻穿", "盲孔钻穿", "盲孔未钻透", "镭射盲孔", "镭射钻孔", "盲孔残胶", "盲孔漏钻", "镭射盲孔未钻透"], "forbidden_terms": [], "l_m1e": ["机", "法", "法", "法"], "layer_semantics": {"l1": "镭射盲孔钻穿/未钻透/残胶/漏钻/孔偏/孔径比/悬铜/玻纤突出等（ZL-PD-DR-12）", "l2": "镭射能量过高或叠次过多", "l3": "【执行层】钻孔相关SOP/点检标准缺乏量化判定基准，当班难以拦截镭射盲孔不良", "l4": "【管理层】Control Plan/PFMEA未将关键工艺参数纳入CCP及ECN横展"}, "four_m1e": [{"dim": "机", "check": "钻孔关键设备参数与点检", "relevance": "高", "basis": "知识库-镭射盲孔不良"}, {"dim": "法", "check": "钻孔SOP/WI与首件确认", "relevance": "高", "basis": "知识库沉淀"}, {"dim": "人", "check": "当班培训与操作复核", "relevance": "中", "basis": "4M1E"}, {"dim": "料", "check": "辅料/油墨/钻咀批次与有效期", "relevance": "中", "basis": "4M1E"}], "why_seed": [{"why": "为什么在{process}工序出现镭射盲孔不良？（L1·【机】）", "answer": "镭射盲孔钻穿/未钻透/残胶/漏钻/孔偏/孔径比/悬铜/玻纤突出等（ZL-PD-DR-12）", "evidence": "[规则:镭射盲孔不良+{process}]"}, {"why": "为什么过程控制未能当班拦截？（L2·【法】）", "answer": "待现场确认：镭射能量过高或叠次过多", "evidence": "[待现场确认:镭射盲孔不良过程记录]"}, {"why": "为什么SOP/点检无法有效拦截？（L3·【法】）", "answer": "【执行层】钻孔相关SOP/点检标准缺乏量化判定基准，当班难以拦截镭射盲孔不良", "evidence": "[规则:镭射盲孔不良标准缺失]"}], "d5_hints": {"l1": "按 MI 孔型/介质厚度校能量；首件切片确认孔底铜面", "l2": "CCD 对位首件；焦深/光斑定期点检", "l3": "程序与 MI 核对；同型号首板全孔型确认", "l4": "调高能量/降速；首件切片确认孔底铜面完整"}, "d6_hints": {"l1": "连续3批次无同类不良，围堵/首件记录完整", "l2": "点检表运行≥2周，超差停线处置率100%", "l3": "新版SOP/WI已受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已批准生效"}, "kb_ref": "不良#65-71", "kb_refs": ["不良#65", "不良#66", "不良#67", "不良#68", "不良#69", "不良#70", "不良#71"]}, {"id": "immersion_tin_white_pad", "keywords": ["沉锡焊盘发白", "焊盘发白", "沉锡发白", "沉锡焊盘发白掉油"], "processes": ["表面处理"], "defect_types": [], "domain_keywords": ["沉锡焊盘发白", "焊盘发白", "沉锡发白", "沉锡焊盘发白掉油"], "forbidden_terms": [], "l_m1e": ["机", "法", "法", "法"], "layer_semantics": {"l1": "B79-1P04T15842A1 焊盘发白掉油 8.54%（473PCS，出货 5536PCS）；沉锡后焊盘异常发白/掉油，与沉锡滚轮异物导致点状露铜机理不同。", "l2": "沉锡前 PAD 氧化或前道阻焊结合力不足", "l3": "【执行层】表面处理相关SOP/点检标准缺乏量化判定基准，当班难以拦截沉锡焊盘发白掉油", "l4": "【管理层】Control Plan/PFMEA未将关键工艺参数纳入CCP及ECN横展"}, "four_m1e": [{"dim": "机", "check": "表面处理关键设备参数与点检", "relevance": "高", "basis": "知识库-沉锡焊盘发白掉油"}, {"dim": "法", "check": "表面处理SOP/WI与首件确认", "relevance": "高", "basis": "知识库沉淀"}, {"dim": "人", "check": "当班培训与操作复核", "relevance": "中", "basis": "4M1E"}, {"dim": "料", "check": "辅料/油墨/钻咀批次与有效期", "relevance": "中", "basis": "4M1E"}], "why_seed": [{"why": "为什么在{process}工序出现沉锡焊盘发白掉油？（L1·【机】）", "answer": "B79-1P04T15842A1 焊盘发白掉油 8.54%（473PCS，出货 5536PCS）；沉锡后焊盘异常发白/掉油，与沉锡滚轮异物导致点状露铜机理不同。", "evidence": "[规则:沉锡焊盘发白掉油+{process}]"}, {"why": "为什么过程控制未能当班拦截？（L2·【法】）", "answer": "待现场确认：沉锡前 PAD 氧化或前道阻焊结合力不足", "evidence": "[待现场确认:沉锡焊盘发白掉油过程记录]"}, {"why": "为什么SOP/点检无法有效拦截？（L3·【法】）", "answer": "【执行层】表面处理相关SOP/点检标准缺乏量化判定基准，当班难以拦截沉锡焊盘发白掉油", "evidence": "[规则:沉锡焊盘发白掉油标准缺失]"}], "d5_hints": {"l1": "沉锡前 PAD 清洁确认；阻焊曝光能量收严", "l2": "按 MI 管控沉锡参数；首件焊盘外观确认", "l3": "AVI 参数优化；新员工培训+切屏 1s", "l4": "更新Control Plan/PFMEA，纳入CCP并完成ECN横展"}, "d6_hints": {"l1": "连续3批次无同类不良，围堵/首件记录完整", "l2": "点检表运行≥2周，超差停线处置率100%", "l3": "新版SOP/WI已受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已批准生效"}, "kb_ref": "不良#54", "kb_refs": ["不良#54"]}, {"id": "sm_pretreat_volcano_ash", "keywords": ["火山灰", "火山灰前处理", "前处理做错", "前处理做错（火山灰）"], "processes": ["阻焊"], "defect_types": [], "domain_keywords": ["火山灰", "火山灰前处理", "前处理做错", "前处理做错（火山灰）"], "forbidden_terms": [], "l_m1e": ["机", "法", "法", "法"], "layer_semantics": {"l1": "A102P02L19061A0 前处理做错成火山灰 100%（264PNL）；阻焊前处理工艺选错（应为磨板/除尘却走火山灰），影响油墨附着力。", "l2": "MI 前处理要求与产线执行不一致", "l3": "【执行层】阻焊相关SOP/点检标准缺乏量化判定基准，当班难以拦截前处理做错（火山灰）", "l4": "【管理层】Control Plan/PFMEA未将关键工艺参数纳入CCP及ECN横展"}, "four_m1e": [{"dim": "机", "check": "阻焊关键设备参数与点检", "relevance": "高", "basis": "知识库-前处理做错（火山灰）"}, {"dim": "法", "check": "阻焊SOP/WI与首件确认", "relevance": "高", "basis": "知识库沉淀"}, {"dim": "人", "check": "当班培训与操作复核", "relevance": "中", "basis": "4M1E"}, {"dim": "料", "check": "辅料/油墨/钻咀批次与有效期", "relevance": "中", "basis": "4M1E"}], "why_seed": [{"why": "为什么在{process}工序出现前处理做错（火山灰）？（L1·【机】）", "answer": "A102P02L19061A0 前处理做错成火山灰 100%（264PNL）；阻焊前处理工艺选错（应为磨板/除尘却走火山灰），影响油墨附着力。", "evidence": "[规则:前处理做错（火山灰）+{process}]"}, {"why": "为什么过程控制未能当班拦截？（L2·【法】）", "answer": "待现场确认：MI 前处理要求与产线执行不一致", "evidence": "[待现场确认:前处理做错（火山灰）过程记录]"}, {"why": "为什么SOP/点检无法有效拦截？（L3·【法】）", "answer": "【执行层】阻焊相关SOP/点检标准缺乏量化判定基准，当班难以拦截前处理做错（火山灰）", "evidence": "[规则:前处理做错（火山灰）标准缺失]"}], "d5_hints": {"l1": "开班 MI 前处理工艺双人核对；首件确认", "l2": "前处理工位工艺标识；QA 稽核药水/程序", "l3": "前处理异常批隔离；评估退洗/报废", "l4": "更新Control Plan/PFMEA，纳入CCP并完成ECN横展"}, "d6_hints": {"l1": "连续3批次无同类不良，围堵/首件记录完整", "l2": "点检表运行≥2周，超差停线处置率100%", "l3": "新版SOP/WI已受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已批准生效"}, "kb_ref": "不良#55", "kb_refs": ["不良#55"]}, {"id": "punch_forming_defect", "keywords": ["冲压破孔", "冲反", "冲压爆边", "爆边"], "processes": ["成型"], "defect_types": [], "domain_keywords": ["冲压破孔", "冲反", "冲压爆边", "爆边"], "forbidden_terms": [], "l_m1e": ["机", "法", "法", "法"], "layer_semantics": {"l1": "PFMEA 冲压：管位针小/定位孔偏致破孔；冲板方向放反；上下模板屑压伤；剪口钝化爆边/外形尺寸超差。", "l2": "管位针偏移或定位孔偏", "l3": "【执行层】成型相关SOP/点检标准缺乏量化判定基准，当班难以拦截冲压破孔/冲反/爆边", "l4": "【管理层】Control Plan/PFMEA未将关键工艺参数纳入CCP及ECN横展"}, "four_m1e": [{"dim": "机", "check": "成型关键设备参数与点检", "relevance": "高", "basis": "知识库-冲压破孔/冲反/爆边"}, {"dim": "法", "check": "成型SOP/WI与首件确认", "relevance": "高", "basis": "知识库沉淀"}, {"dim": "人", "check": "当班培训与操作复核", "relevance": "中", "basis": "4M1E"}, {"dim": "料", "check": "辅料/油墨/钻咀批次与有效期", "relevance": "中", "basis": "4M1E"}], "why_seed": [{"why": "为什么在{process}工序出现冲压破孔/冲反/爆边？（L1·【机】）", "answer": "PFMEA 冲压：管位针小/定位孔偏致破孔；冲板方向放反；上下模板屑压伤；剪口钝化爆边/外形尺寸超差。", "evidence": "[规则:冲压破孔/冲反/爆边+{process}]"}, {"why": "为什么过程控制未能当班拦截？（L2·【法】）", "answer": "待现场确认：管位针偏移或定位孔偏", "evidence": "[待现场确认:冲压破孔/冲反/爆边过程记录]"}, {"why": "为什么SOP/点检无法有效拦截？（L3·【法】）", "answer": "【执行层】成型相关SOP/点检标准缺乏量化判定基准，当班难以拦截冲压破孔/冲反/爆边", "evidence": "[规则:冲压破孔/冲反/爆边标准缺失]"}], "d5_hints": {"l1": "冲板前确认管位针；标准件首件确认", "l2": "防呆孔/标记；首件外形核对", "l3": "模具寿命按文件更换；铲模/喇叭孔评估", "l4": "更新Control Plan/PFMEA，纳入CCP并完成ECN横展"}, "d6_hints": {"l1": "连续3批次无同类不良，围堵/首件记录完整", "l2": "点检表运行≥2周，超差停线处置率100%", "l3": "新版SOP/WI已受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已批准生效"}, "kb_ref": "不良#94", "kb_refs": ["不良#94"]}, {"id": "electrical_test_miss", "keywords": ["电测漏测", "治具漏针", "飞针漏测", "飞针低阻测不出", "飞针低阻测不出（孔铜偏薄）"], "processes": ["测试"], "defect_types": [], "domain_keywords": ["电测漏测", "治具漏针", "飞针漏测", "飞针低阻测不出", "飞针低阻测不出（孔铜偏薄）"], "forbidden_terms": [], "l_m1e": ["机", "法", "法", "法"], "layer_semantics": {"l1": "PFMEA 电测：叠板漏测导致好坏板混料；治具漏种测试针测不出；测试针变形无弹性；保护板硬质杂物。", "l2": "叠板漏测，待测/已测区未划分", "l3": "【执行层】测试相关SOP/点检标准缺乏量化判定基准，当班难以拦截电测漏测/治具漏针", "l4": "【管理层】Control Plan/PFMEA未将关键工艺参数纳入CCP及ECN横展"}, "four_m1e": [{"dim": "机", "check": "测试关键设备参数与点检", "relevance": "高", "basis": "知识库-电测漏测/治具漏针"}, {"dim": "法", "check": "测试SOP/WI与首件确认", "relevance": "高", "basis": "知识库沉淀"}, {"dim": "人", "check": "当班培训与操作复核", "relevance": "中", "basis": "4M1E"}, {"dim": "料", "check": "辅料/油墨/钻咀批次与有效期", "relevance": "中", "basis": "4M1E"}], "why_seed": [{"why": "为什么在{process}工序出现电测漏测/治具漏针？（L1·【机】）", "answer": "PFMEA 电测：叠板漏测导致好坏板混料；治具漏种测试针测不出；测试针变形无弹性；保护板硬质杂物。", "evidence": "[规则:电测漏测/治具漏针+{process}]"}, {"why": "为什么过程控制未能当班拦截？（L2·【法】）", "answer": "待现场确认：叠板漏测，待测/已测区未划分", "evidence": "[待现场确认:电测漏测/治具漏针过程记录]"}, {"why": "为什么SOP/点检无法有效拦截？（L3·【法】）", "answer": "【执行层】测试相关SOP/点检标准缺乏量化判定基准，当班难以拦截电测漏测/治具漏针", "evidence": "[规则:电测漏测/治具漏针标准缺失]"}], "d5_hints": {"l1": "划分待测板和已测板区域；过板点数核对", "l2": "测试前检查针型/弹性；新治具首板全网络", "l3": "装模清洁保护板；异常网络打印复核", "l4": "更新Control Plan/PFMEA，纳入CCP并完成ECN横展"}, "d6_hints": {"l1": "连续3批次无同类不良，围堵/首件记录完整", "l2": "点检表运行≥2周，超差停线处置率100%", "l3": "新版SOP/WI已受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已批准生效"}, "kb_ref": "不良#95", "kb_refs": ["不良#95", "不良#96"]}, {"id": "fqc_gold_surface_mix", "keywords": ["金面氧化", "相似板混放", "FQC混板", "FQC 金面氧化", "FQC"], "processes": ["FQC"], "defect_types": [], "domain_keywords": ["金面氧化", "相似板混放", "FQC混板", "FQC 金面氧化", "FQC"], "forbidden_terms": [], "l_m1e": ["机", "法", "法", "法"], "layer_semantics": {"l1": "PFMEA FQC：沉金板放板时间太久金面氧化；相似型号板区域混放；检板后氧化未再过清洗线；刮花露铜漏检。", "l2": "金面/沉金板周转超时", "l3": "【执行层】FQC相关SOP/点检标准缺乏量化判定基准，当班难以拦截FQC 金面氧化/相似板混放", "l4": "【管理层】Control Plan/PFMEA未将关键工艺参数纳入CCP及ECN横展"}, "four_m1e": [{"dim": "机", "check": "FQC关键设备参数与点检", "relevance": "高", "basis": "知识库-FQC 金面氧化/相似板混放"}, {"dim": "法", "check": "FQCSOP/WI与首件确认", "relevance": "高", "basis": "知识库沉淀"}, {"dim": "人", "check": "当班培训与操作复核", "relevance": "中", "basis": "4M1E"}, {"dim": "料", "check": "辅料/油墨/钻咀批次与有效期", "relevance": "中", "basis": "4M1E"}], "why_seed": [{"why": "为什么在{process}工序出现FQC 金面氧化/相似板混放？（L1·【机】）", "answer": "PFMEA FQC：沉金板放板时间太久金面氧化；相似型号板区域混放；检板后氧化未再过清洗线；刮花露铜漏检。", "evidence": "[规则:FQC 金面氧化/相似板混放+{process}]"}, {"why": "为什么过程控制未能当班拦截？（L2·【法】）", "answer": "待现场确认：金面/沉金板周转超时", "evidence": "[待现场确认:FQC 金面氧化/相似板混放过程记录]"}, {"why": "为什么SOP/点检无法有效拦截？（L3·【法】）", "answer": "【执行层】FQC相关SOP/点检标准缺乏量化判定基准，当班难以拦截FQC 金面氧化/相似板混放", "evidence": "[规则:FQC 金面氧化/相似板混放标准缺失]"}], "d5_hints": {"l1": "不同型号分区摆放；金板限时流转", "l2": "修理后再过清洗线；棉手套作业", "l3": "40 倍镜专项检查；漏工序核对清单", "l4": "更新Control Plan/PFMEA，纳入CCP并完成ECN横展"}, "d6_hints": {"l1": "连续3批次无同类不良，围堵/首件记录完整", "l2": "点检表运行≥2周，超差停线处置率100%", "l3": "新版SOP/WI已受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已批准生效"}, "kb_ref": "不良#97", "kb_refs": ["不良#97"]}, {"id": "lamination_stack_reversed", "keywords": ["叠反", "芯板叠反", "MES防叠反", "叠反短路"], "processes": ["压合"], "defect_types": [], "domain_keywords": ["叠反", "芯板叠反", "MES防叠反", "叠反短路"], "forbidden_terms": [], "l_m1e": ["机", "法", "法", "法"], "layer_semantics": {"l1": "PFMEA 压合工序：芯板叠层顺序错误（叠反），MES 防叠反失效导致内层图形错位短路，客户端信号不良。", "l2": "未开启 MES 防叠反系统", "l3": "【执行层】压合相关SOP/点检标准缺乏量化判定基准，当班难以拦截叠反短路", "l4": "【管理层】Control Plan/PFMEA未将关键工艺参数纳入CCP及ECN横展"}, "four_m1e": [{"dim": "机", "check": "压合关键设备参数与点检", "relevance": "高", "basis": "知识库-叠反短路"}, {"dim": "法", "check": "压合SOP/WI与首件确认", "relevance": "高", "basis": "知识库沉淀"}, {"dim": "人", "check": "当班培训与操作复核", "relevance": "中", "basis": "4M1E"}, {"dim": "料", "check": "辅料/油墨/钻咀批次与有效期", "relevance": "中", "basis": "4M1E"}], "why_seed": [{"why": "为什么在{process}工序出现叠反短路？（L1·【机】）", "answer": "PFMEA 压合工序：芯板叠层顺序错误（叠反），MES 防叠反失效导致内层图形错位短路，客户端信号不良。", "evidence": "[规则:叠反短路+{process}]"}, {"why": "为什么过程控制未能当班拦截？（L2·【法】）", "answer": "待现场确认：未开启 MES 防叠反系统", "evidence": "[待现场确认:叠反短路过程记录]"}, {"why": "为什么SOP/点检无法有效拦截？（L3·【法】）", "answer": "【执行层】压合相关SOP/点检标准缺乏量化判定基准，当班难以拦截叠反短路", "evidence": "[规则:叠反短路标准缺失]"}], "d5_hints": {"l1": "预叠/熔合强制开启 MES；叠反报警停机", "l2": "每班用标准板检测防叠反功能", "l3": "芯板层次色标/Mark 目视双检", "l4": "更新Control Plan/PFMEA，纳入CCP并完成ECN横展"}, "d6_hints": {"l1": "连续3批次无同类不良，围堵/首件记录完整", "l2": "点检表运行≥2周，超差停线处置率100%", "l3": "新版SOP/WI已受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已批准生效"}, "kb_ref": "不良#84", "kb_refs": ["不良#84"]}, {"id": "enig_surface_defect", "keywords": ["沉金发白", "金面发白", "沉金粗糙", "金面粗糙", "沉金渗金", "露铜", "金面发红", "沉金金面发白粗糙"], "processes": ["表面处理"], "defect_types": [], "domain_keywords": ["沉金发白", "金面发白", "沉金粗糙", "金面粗糙", "沉金渗金", "露铜", "金面发红", "沉金金面发白粗糙"], "forbidden_terms": [], "l_m1e": ["机", "法", "法", "法"], "layer_semantics": {"l1": "PFMEA 沉镍金：活化/后浸异常致渗金；化镍后露铜；化金后金面发红，功能/外观不良。", "l2": "活化药水污染或浓度异常", "l3": "【执行层】表面处理相关SOP/点检标准缺乏量化判定基准，当班难以拦截沉金渗金/露铜/金面发红", "l4": "【管理层】Control Plan/PFMEA未将关键工艺参数纳入CCP及ECN横展"}, "four_m1e": [{"dim": "机", "check": "表面处理关键设备参数与点检", "relevance": "高", "basis": "知识库-沉金渗金/露铜/金面发红"}, {"dim": "法", "check": "表面处理SOP/WI与首件确认", "relevance": "高", "basis": "知识库沉淀"}, {"dim": "人", "check": "当班培训与操作复核", "relevance": "中", "basis": "4M1E"}, {"dim": "料", "check": "辅料/油墨/钻咀批次与有效期", "relevance": "中", "basis": "4M1E"}], "why_seed": [{"why": "为什么在{process}工序出现沉金渗金/露铜/金面发红？（L1·【机】）", "answer": "PFMEA 沉镍金：活化/后浸异常致渗金；化镍后露铜；化金后金面发红，功能/外观不良。", "evidence": "[规则:沉金渗金/露铜/金面发红+{process}]"}, {"why": "为什么过程控制未能当班拦截？（L2·【法】）", "answer": "待现场确认：活化药水污染或浓度异常", "evidence": "[待现场确认:沉金渗金/露铜/金面发红过程记录]"}, {"why": "为什么SOP/点检无法有效拦截？（L3·【法】）", "answer": "【执行层】表面处理相关SOP/点检标准缺乏量化判定基准，当班难以拦截沉金渗金/露铜/金面发红", "evidence": "[规则:沉金渗金/露铜/金面发红标准缺失]"}], "d5_hints": {"l1": "活化槽定期分析；后浸去除残留活化液", "l2": "化镍参数控制计划；首件金厚/镍厚测", "l3": "化金槽浓度/温度点检；异常板隔离分析", "l4": "更新Control Plan/PFMEA，纳入CCP并完成ECN横展"}, "d6_hints": {"l1": "连续3批次无同类不良，围堵/首件记录完整", "l2": "点检表运行≥2周，超差停线处置率100%", "l3": "新版SOP/WI已受控发放，培训考核100%", "l4": "Control Plan/PFMEA/ECN已批准生效"}, "kb_ref": "不良#98", "kb_refs": ["不良#98", "不良#99"]}], "default_rule": {"four_m1e": [{"dim": "人", "check": "当班操作是否按SOP执行", "relevance": "中", "basis": "4M1E通用"}, {"dim": "机", "check": "关键设备参数与点检记录", "relevance": "中", "basis": "4M1E通用"}, {"dim": "料", "check": "原材料/辅料批次与来料检验", "relevance": "中", "basis": "4M1E通用"}, {"dim": "法", "check": "工艺参数、作业指导书", "relevance": "高", "basis": "4M1E通用"}, {"dim": "环", "check": "温湿度/洁净度等环境条件", "relevance": "低", "basis": "4M1E通用"}], "why_seed": [{"why": "为什么在{process}工序出现{abnormal}？", "answer": "待结合MES工序与现场确认，从4M1E维度排查最可能因素", "evidence": "[规则:默认+{process}]"}, {"why": "为什么该因素在该批次发生？", "answer": "待现场确认：当班参数记录、设备状态、来料批次", "evidence": "[待现场确认:生产记录]"}], "process_hints": {"开料": {"typical_defects": ["板料划伤", "尺寸偏差", "混料", "铜箔/板材领用错误"], "checks": ["领料未核对型号/规格，铜箔与 MI 叠构不一致流入压合", "板料搬运刮伤，后续工序放大为开路/缺口"], "countermeasures": ["开料/压合领料双人核对；铜箔、PP 与工单 MI 一致", "搬运规范；来料划伤板隔离，不流入内层"]}, "内层": {"typical_defects": ["内层开路", "内层短路（干膜碎屑）"], "checks": ["内层取放板剐伤油墨层，蚀刻时无法保护线路", "曝光仅清洁菲林，玻璃框周边干膜碎屑未清洁", "干膜尺寸与样品不符，板边产生干膜屑"], "countermeasures": ["指定全自动曝光机生产；内层不良 PNL 直接报废补投", "曝光框区域无尘布擦拭；工单标注干膜尺寸", "品管稽核无尘室环境，重点识别干膜残屑"]}, "压合": {"typical_defects": ["涨缩尺寸不合格（孔到孔 / 光学点超差）", "板厚超差"], "checks": ["压合打靶后未测涨缩，板边无标识，员工误认已测", "外层预放系数不合理（如 Y 向 3.6% vs 正常 1.5%）", "叠层设计忽略白油厚度，板厚超差", "PP 型号/规格用错，介电/厚度异常", "铜箔型号与 MI 不符"], "countermeasures": ["压合后 100% 测涨缩，做标识分堆开槽", "参照正常板数据修正预放系数；X/Y 分别评估", "项目评估与研发沟通；厚度管控含油墨层", "压合领料与 MI 叠构核对；PP 用错批次整批隔离", "开料铜箔标识与工单双人确认；压合前复核"]}, "钻孔": {"typical_defects": ["孔位偏差", "孔壁粗糙", "钉头", "断针", "漏钻", "孔披锋"], "checks": ["钻带/程序选错或漏孔，生产完成后才发现", "钻针寿命超限，孔壁粗糙、孔披锋", "铝片垫板磨损，孔位/孔径漂移", "树脂塞孔前钻孔漏钻，塞孔后无法补钻"], "countermeasures": ["钻孔首件确认孔数；同周期 WIP/成品追溯隔离（如 576PNL）", "钻针寿命管理；孔披锋纳入 IPQC/FQC 检验标准", "优化转速进给；铝片垫板定期更换", "树脂塞孔前 100% 核对钻孔；漏钻按 drill_miss 规则围堵"]}, "沉铜": {"typical_defects": ["孔无铜", "孔铜薄弱", "沉铜后起泡", "通孔开路（后段检出）"], "checks": ["除胶渣/微蚀不彻底，沉铜附着力差", "沉铜—板电孔铜不完整，后段飞针/测试开路"], "countermeasures": ["按 MI 管控药水浓度与工艺时间；周期性切片测孔铜", "过孔不良追溯沉铜/钻孔/层压；四线测试不可减配"]}, "电镀": {"typical_defects": ["铜厚超差", "孔铜/面铜不均", "蚀刻后线宽不符", "阻焊段油墨堆高", "树脂空洞", "漏塞孔", "塞孔前漏钻"], "checks": ["图电铜厚 ≥86.7μm，阻焊一次丝印油墨堆高、文字框缺", "孔铜厚度不足，测试开路", "蚀刻缺胶/侧蚀过大，线路缺口或 AOI 撞断线", "图电参数下发错误或未按配方执行", "塞孔油墨真空度/压力不足，孔内形成空洞"], "countermeasures": ["厚铜评估分次丝印或减铜；MI 备注铜厚与阻焊工艺匹配", "IPQC 孔铜/面铜测量记录；孔铜对比片周期性验证", "蚀刻首件切片；显影后 AOI 拦截缺胶", "EAP 参数下发记录；变更日志核对", "按 MI 管控塞孔参数；首件切片确认孔内填充"]}, "外层线路": {"typical_defects": ["MARK点涨缩", "锣带多锣尺寸偏小", "侧边露铜", "曝光曝反", "菲林擦花", "显影不净", "蚀刻缺胶", "PAD/BGA偏位", "开路", "短路", "线宽不足", "残铜"], "checks": ["菲林贴反/曝反，线路极性错误", "菲林/干膜擦花，蚀刻后开路或残铜", "大批量曝光能量或对位异常", "外层显影不净，残胶或缺口", "蚀刻前干膜缺胶（蚀刻缺胶）"], "countermeasures": ["曝光首件确认；菲林方向标识与工单核对", "指定全自动曝光机；菲林挂钩垂直放置，旧菲林报废", "批次首末件加严；异常批次冻结 WIP", "显影首件切片；侧蚀量纳入 IPQC 监控", "显影后 AOI；蚀刻首件显微镜检"]}, "阻焊": {"typical_defects": ["露铜", "积油", "显影不净", "立碑", "板面异物", "返工不良", "VIA掉油", "磨板超时", "前处理做错", "孔口/VIA积油", "最小焊盘油墨偏厚", "假性漏铜"], "checks": ["磨板进无尘房超时（>48H），VIA 吸水汽，高温冲开孔边油墨", "尾数板无时间标识，无法识别磨板后停放时间", "塞孔后未粘尘/除尘，烤板静电吸附异物", "丝印前未检查/清洁台面油渣、干油渣，静电吸附异物落入油墨", "油墨添加不当，网版底部积油"], "countermeasures": ["超 48H 须二次磨板，返磨≤2 次，纳入 SOP（ZL-PD-SM-07）", "磨板后做时间标识，分堆管理", "丝印前增加板面清洁/除尘；三级标准板 MI 要求除尘后再丝印", "修订《阻焊丝印操作指引》；丝印前检查台面；每班清洁机身/台面/周边", "规范油墨添加；生产前点检设备"]}, "字符": {"typical_defects": ["字符油墨上 PAD", "文字框缺", "二维码类"], "checks": ["字符曝光台面异物阻碍网版曝光，网浆未固化脱落", "黄油字符透明度高，AVI 常规参数无法识别", "阻焊丝印孔口/槽孔积油，油墨堆高，字符网版无法下油", "积油未在阻焊段拦截，传导至字符表现为文字框缺", "喷码防重码未开、多台未联网、按 SET 误加空格"], "countermeasures": ["增加吸尘器清洁台面", "AVI 参数优化（如增加绿油 4 后报点）", "规范油墨添加、位移常开；阻焊段消除积油后再流转字符", "积油标准加入成品检验规范；AVI 重点检验槽孔及文字框位置；FQC 主管培训", "设备防呆/密保；改每 PCS 设定；首中末件检验"]}, "表面处理": {"typical_defects": ["锡高 / 焊盘锡渣", "PAD 点状露铜", "金面氧化", "焊盘污染（与阻焊/字符段油墨残留区分）"], "checks": ["风刀清洁频率低（35pnl/次），锡渣残留，出锡炉焊料飞溅", "热风整平飞溅焊料无遮挡", "AVI 可检出但复检速度太快漏检", "沉锡传送滚轮异物反粘 PAD，络合剂无法沉锡，搬动时脱落露铜", "新员工 + AVI 0.5s 过快，露铜位置小易漏"], "countermeasures": ["改为 30pnl/次，达次数停机报警提醒清洁", "锡炉增加副槽挡板", "定岗定人检验；客诉告知单培训", "更换沉锡线滚轮，旧滚轮报废", "一对一培训；AVI 停顿 1s 并设密码"]}, "成型": {"typical_defects": ["锣型曝边", "尺寸偏小", "断刀漏补锣", "开路烧板"], "checks": ["锣型下刀速 0.8m/min 过快，1.6mm 刀冲击力大导致 FR4 表皮曝边", "成型后边缘粉尘与曝边目视相近，IPQC 漏检", "SET 中间漏空位太长，定位钉少导致浪刀、尺寸偏小", "1.5mm 精修刀断刀，员工未按流程补锣", "样品 2 轴锣机刀径短，锣板烧板导致线路开路"], "countermeasures": ["下刀速降为 0.7m/min；或螺旋/斜线下刀", "首件清洗后再检验；重点检下刀位置", "SET 中间新增定位钉（如 +5 个）；FQA 抽测加量", "梳理断刀处理流程；每个轴底板抽检 1set 全尺寸", "发现烧板立即报废；飞针异常板面画标识"]}, "测试": {"typical_defects": ["开路漏流出", "微短/异物短路"], "checks": ["大板飞针在成型前，不良板无标识，FQC 无法检开路", "维修品手动复测误放 PASS 区", "零星失效未及时标识", "过孔不良（镀铜/钻孔/层压）", "阻焊丝印台面铜丝残留反粘网板，造成微短"], "countermeasures": ["飞针异常板面画标识；找点人员划板标识", "取消尾数手工复测，全部自动测试；PASS 票核对", "导入自动四线测试 + 自动打标报废", "四线测试不可减配；周期性万孔测试", "每班吸尘器清洁地面/台面；丝印区铺粘尘纸"]}, "FQC": {"typical_defects": ["检验漏失", "补油不良", "积油", "误判放行"], "checks": ["AVI 画面停顿 0.3~0.5s，VRS 复判太快", "返修品仅检返修点，未全检整板", "Repair 补油后未二次 AVI", "FQC 补油技能低，补油量大导致积油", "补油机预烤 8s 不足，油墨返粘相邻板"], "countermeasures": ["统一 0.6~1s，设密码，纳入 SOP（ZL-PD-FQC-11）", "改为整板检验", "AVI → VRS → 修理 → 二次 AVI → VRS → 转板", "SOP + 现场培训；维修品改 AVI 机检", "预烤改为 10s；单 PCS 平放千层架"]}, "FQA": {"typical_defects": ["出货检验漏失", "可靠性测试缺失"], "checks": ["FQA 3M 拉力测试缺失（立碑/掉油）", "检验台面 OK/NG 混放，FQA 监督不到位", "包装/FQC 未逐片核对客户料号"], "countermeasures": ["FQA 检验 3M 胶 25SET 拉力测试", "不良板放规定区域，FQA 监督；台面每班清洁", "相似料号 MI 备注；FQC/包装过数 QA 确认"]}, "包装": {"typical_defects": ["少板", "混板", "相似型号混货"], "checks": ["装箱时未每包核对实物与标签", "尾数板管理不规范，凑整箱取错型号", "尾数板点数后未称重", "OQA 验箱只能看标签，无法确认少板", "相似型号同时包装，标签未核对总数"], "countermeasures": ["修订 SOP，贴内标与装箱每包核对；标签加厂编/包装时间", "尾数板标注型号/周期/数量入尾数仓，专人管理", "装箱后每箱称重，同型号统一规格，公差 ±0.5Kg", "专人验箱；增补人员；定期抽样检验", "隔离或分时/分台作业；识别产品后再打印标签"]}}}}

_RULES_YAML_PATH = Path(__file__).resolve().parent.parent / "rules" / "d4_defect_rules.yaml"


def _parse_rules_yaml(text: str) -> dict[str, Any]:
    text = (text or "").strip()
    if not text:
        return {}
    try:
        import yaml

        data = yaml.safe_load(text)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _coerce_rules_pack(raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    if isinstance(raw, dict):
        if "rules" in raw or "default_rule" in raw:
            return raw
        return None
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
        return _parse_rules_yaml(text) or None
    return None


def _load_rules_from_file(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        return _parse_rules_yaml(path.read_text(encoding="utf-8")) or None
    except OSError:
        return None


def _minimal_rules_pack() -> dict[str, Any]:
    return {
        "version": "fallback",
        "rules": [],
        "default_rule": {
            "four_m1e": [
                {"dim": "法", "check": "工艺参数、作业指导书", "relevance": "高", "basis": "4M1E通用"},
                {"dim": "机", "check": "关键设备参数与点检记录", "relevance": "中", "basis": "4M1E通用"},
            ],
            "why_seed": [
                {
                    "why": "为什么在{process}工序出现{abnormal}？",
                    "answer": "待结合MES工序与现场确认排查",
                    "evidence": "[规则:默认+{process}]",
                },
            ],
        },
    }


def _embedded_rules_pack() -> dict[str, Any] | None:
    """Dify 沙箱内嵌规则（build 脚本注入）；本地源文件默认为 None。"""
    if isinstance(_EMBEDDED_RULES_PACK, dict) and (
        _EMBEDDED_RULES_PACK.get("rules") or _EMBEDDED_RULES_PACK.get("default_rule")
    ):
        return _EMBEDDED_RULES_PACK
    return None


def load_rules_pack(*, payload: Any = None) -> dict[str, Any]:
    """加载顺序：内嵌(Dify) → 入参覆盖(FastAPI) → 本地 YAML 文件 → 最小兜底。"""
    for candidate in (
        _embedded_rules_pack(),
        _coerce_rules_pack(payload),
        _load_rules_from_file(_RULES_YAML_PATH),
    ):
        if candidate and (candidate.get("rules") or candidate.get("default_rule")):
            return candidate
    return _minimal_rules_pack()


def load_rules_and_default(*, payload: Any = None) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    pack = load_rules_pack(payload=payload)
    rules = pack.get("rules") if isinstance(pack.get("rules"), list) else []
    default = pack.get("default_rule") if isinstance(pack.get("default_rule"), dict) else _minimal_rules_pack()["default_rule"]
    return rules, default, pack


def _g(val: Any, default: str = "") -> str:
    if val is None:
        return default
    s = str(val).strip()
    return s if s and s.lower() != "null" else default


def _parse_mes_context(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    if isinstance(raw, dict):
        return raw
    return {}


def _primary_process(ctx: dict) -> str:
    return (
        _g(ctx.get("excep_process"))
        or _g(ctx.get("occurrence_process"))
        or _g(ctx.get("duty_process"))
        or "待确认"
    )


def _build_process_chain(ctx: dict) -> dict[str, str]:
    occurrence = _g(ctx.get("excep_process")) or _g(ctx.get("occurrence_process")) or "待确认"
    duty = _g(ctx.get("duty_process")) or occurrence
    outflow = _g(ctx.get("outflow_process")) or "待确认"

    escape_hint = ""
    if occurrence != "待确认" and outflow != "待确认" and occurrence != outflow:
        escape_hint = f"不良在{occurrence}产生，{outflow}为流出/检出工序，需分析为何未被拦截"
    elif occurrence != "待确认":
        escape_hint = f"主责分析工序：{duty or occurrence}"

    return {
        "occurrence": occurrence,
        "duty": duty,
        "outflow": outflow,
        "escape_hint": escape_hint,
    }


def _keyword_in_text(keyword: str, text: str) -> bool:
    return keyword.upper() in text.upper()


def _build_search_text(ctx: dict, abnormal: str) -> str:
    """规则关键词匹配用：合并用户异常说明与 MES/ D2 现象描述。"""
    d2 = ctx.get("d2_problem") if isinstance(ctx.get("d2_problem"), dict) else {}
    parts = [
        abnormal,
        _g(ctx.get("problem_desc")),
        _g(d2.get("phenomenon")),
    ]
    return " ".join(p for p in parts if p)


def _extend_why_seed(seeds: list[dict], process: str, four_m1e: list[dict]) -> list[dict]:
    """默认规则 why 层数不足时，按 4M1E 高相关项补全至 4 层。"""
    out = list(seeds)
    high_checks = [
        _g(x.get("check"))
        for x in four_m1e
        if _g(x.get("relevance")) == "高" and _g(x.get("check"))
    ]
    check_hint = high_checks[0] if high_checks else "关键工艺参数"
    proc = process if process and process != "待确认" else "该"

    extras = [
        {
            "why": f"为什么{check_hint}在该批次出现偏差？",
            "answer": f"待现场确认：{proc}工序当班参数设定、设备点检及首件检验记录",
            "evidence": "[待现场确认:参数与点检记录]",
        },
        {
            "why": "为什么现有标准或点检未能提前识别风险？",
            "answer": f"相关SOP/Control Plan可能对{check_hint}的控制要求不充分",
            "evidence": "[规则库:4M1E]",
        },
    ]
    seen = {(_g(s.get("why")), _g(s.get("answer"))) for s in out}
    for item in extras:
        key = (_g(item.get("why")), _g(item.get("answer")))
        if key not in seen and len(out) < 4:
            out.append(item)
            seen.add(key)
    return out[:5]


def _match_rules(
    defect_rules: list[dict[str, Any]],
    search_text: str,
    defect_type: str,
    process: str,
) -> list[dict]:
    """匹配规则：必须命中 keywords，工序/不良类型仅加分（禁止仅因工序命中）。"""
    text = search_text or ""
    dtype = defect_type or ""
    proc = process or ""
    matched: list[tuple[int, dict]] = []

    for rule in defect_rules:
        keyword_hit = False
        score = 0
        for kw in rule.get("keywords") or []:
            if _keyword_in_text(str(kw), text):
                keyword_hit = True
                score += 10
                break
        if not keyword_hit:
            continue
        for p in rule.get("processes") or []:
            if p and p in proc:
                score += 5
                break
        for dt in rule.get("defect_types") or []:
            if dt and dt in dtype:
                score += 3
                break
        score += _material_cause_boost(str(rule.get("id") or ""), text)
        matched.append((score, rule))

    matched.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in matched]


# MES 客诉已写明物料根因时，优先于用户输入的现象关键词（如「板厚不合格」）
_MATERIAL_CAUSE_RULES: dict[str, tuple[str, ...]] = {
    "lamination_pp_error": (
        "PP混料",
        "PP混",
        "PP用错",
        "用错PP",
        "PP错",
        "PP规格错误",
        "PP型号错误",
        "PP层用错",
        "叠层PP错误",
    ),
    "copper_foil_mismatch": (
        "铜箔用错",
        "用错铜箔",
        "铜箔错",
        "铜箔规格错误",
        "铜箔厚度错误",
    ),
}


def _material_cause_boost(rule_id: str, search_text: str) -> int:
    markers = _MATERIAL_CAUSE_RULES.get(rule_id)
    if not markers:
        return 0
    text = search_text or ""
    return 25 if any(m in text for m in markers) else 0


def _pick_primary_rule(rules: list[dict], search_text: str) -> dict | None:
    """MES 已暴露物料根因（PP混料/铜箔用错等）时，优先物料规则而非伴生现象规则（板厚）。"""
    if not rules:
        return None
    text = search_text or ""
    for rule_id in _MATERIAL_CAUSE_RULES:
        if any(m in text for m in _MATERIAL_CAUSE_RULES[rule_id]):
            for rule in rules:
                if rule.get("id") == rule_id:
                    return rule
    return rules[0]


def _order_rules_with_primary(rules: list[dict], primary: dict | None) -> list[dict]:
    if not primary or not rules:
        return rules
    pid = primary.get("id")
    rest = [r for r in rules if r.get("id") != pid]
    return [primary] + rest


def _format_template(text: str, process: str, abnormal: str) -> str:
    return (
        text.replace("{process}", process or "待确认")
        .replace("{abnormal}", abnormal or "品质异常")
    )


def _rule_focus_variant(rule: dict[str, Any] | None, abnormal: str) -> str:
    """规则内分场景变体（如过孔掉油 vs 板面露铜）。"""
    if not rule:
        return "default"
    text = abnormal or ""
    via_kws = rule.get("via_focus_keywords") or ["过孔", "VIA", "Via", "via"]
    if any(k in text for k in via_kws) and (
        rule.get("layer_semantics_via") or rule.get("d5_hints_via")
    ):
        return "via"
    return "default"


def _rule_dict_layer(rule: dict[str, Any], base_key: str, variant: str) -> dict[str, Any]:
    if variant == "via":
        via_key = f"{base_key}_via"
        alt = rule.get(via_key)
        if isinstance(alt, dict):
            return alt
    raw = rule.get(base_key)
    return raw if isinstance(raw, dict) else {}


def _build_matched_rule_pack(
    primary_rule: dict[str, Any] | None,
    process: str,
    abnormal: str,
) -> dict[str, Any]:
    """将主匹配规则的 layer_semantics 等元数据注入 brief，供 parse 一致性修补。"""
    if not primary_rule or not primary_rule.get("id"):
        return {}
    variant = _rule_focus_variant(primary_rule, abnormal)
    layer_raw = _rule_dict_layer(primary_rule, "layer_semantics", variant)
    layer_semantics: dict[str, str] = {}
    for key, val in layer_raw.items():
        text = _format_template(_g(val), process, abnormal)
        if text:
            layer_semantics[_g(key)] = text
    l_m1e = [
        _g(x)
        for x in (primary_rule.get("l_m1e") or [])
        if _g(x) in ("人", "机", "料", "法", "环")
    ]
    domain_keywords = [_g(x) for x in (primary_rule.get("domain_keywords") or []) if _g(x)]
    forbidden_terms = [_g(x) for x in (primary_rule.get("forbidden_terms") or []) if _g(x)]
    d5_hints: dict[str, str] = {}
    d6_hints: dict[str, str] = {}
    for hint_key in ("d5_hints", "d6_hints"):
        raw_hints = _rule_dict_layer(primary_rule, hint_key, variant)
        target = d5_hints if hint_key == "d5_hints" else d6_hints
        for key, val in raw_hints.items():
            text = _format_template(_g(val), process, abnormal)
            if text:
                target[_g(key)] = text
    pack: dict[str, Any] = {
        "id": _g(primary_rule.get("id")),
        "layer_semantics": layer_semantics,
        "l_m1e": l_m1e,
        "domain_keywords": domain_keywords,
        "forbidden_terms": forbidden_terms,
        "d5_hints": d5_hints,
        "d6_hints": d6_hints,
    }
    if variant != "default":
        pack["focus_variant"] = variant
    return pack


def _build_four_m1e(rules: list[dict], default_rule: dict) -> list[dict]:
    if not rules:
        return list(default_rule.get("four_m1e") or [])
    # 仅合并主规则（得分最高的一条），避免多规则 4M1E 杂糅
    primary = rules[0]
    seen: set[str] = set()
    items: list[dict] = []
    for item in primary.get("four_m1e") or []:
        key = f"{item.get('dim')}:{item.get('check')}"
        if key in seen:
            continue
        seen.add(key)
        items.append(dict(item))
    fallback = default_rule.get("four_m1e") or []
    return items[:8] or list(fallback)


def _build_why_seed(
    rules: list[dict],
    default_rule: dict,
    process: str,
    abnormal: str,
) -> list[dict]:
    seeds: list[dict] = []
    source_rules = rules if rules else [{"why_seed": default_rule.get("why_seed") or []}]
    for rule in source_rules:
        for step in rule.get("why_seed") or []:
            seeds.append(
                {
                    "why": _format_template(_g(step.get("why")), process, abnormal),
                    "answer": _format_template(_g(step.get("answer")), process, abnormal),
                    "evidence": _format_template(_g(step.get("evidence")), process, abnormal),
                }
            )
        if seeds:
            break
    return seeds[:5]


def _similar_keyword(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    tokens = re.split(r"[\s,，、/]+", a)
    return any(len(t) >= 2 and t in b for t in tokens)


def _build_historical_hint(ctx: dict, abnormal: str) -> str:
    """兼容旧字段：优先用 structured similar_cases 生成摘要。"""
    hint = _build_case_reference_hint(ctx.get("similar_cases"), abnormal)
    if hint:
        return hint

    hist = ctx.get("historical_cases")
    if not isinstance(hist, list) or not hist:
        return ""

    process = _primary_process(ctx)
    hits: list[str] = []
    for case in hist[:10]:
        if not isinstance(case, dict):
            continue
        desc = _g(case.get("problem_desc"))
        proc = _g(case.get("occurrence_process"))
        c8d = _g(case.get("c8d_number"))
        if not desc and not proc:
            continue
        same_proc = process != "待确认" and proc and process in proc
        same_kw = _similar_keyword(abnormal, desc)
        if same_proc or same_kw:
            label = c8d or "历史客诉"
            hits.append(f"{label}（{proc or '工序待确认'}：{desc[:40]}）")

    if not hits:
        count = len(hist)
        if count >= 2:
            return f"同料号近{count}条历史客诉，建议核对是否重复发生"
        return ""

    return "同料号历史相关客诉：" + "；".join(hits[:3])


def _normalize_similar_cases(raw: Any) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out: list[dict] = []
    for item in raw[:8]:
        if isinstance(item, dict):
            out.append(item)
    return out


def _build_case_reference_hint(similar_cases: Any, abnormal: str) -> str:
    cases = _normalize_similar_cases(similar_cases)
    if not cases:
        return ""

    lines: list[str] = []
    for case in cases[:3]:
        source = _g(case.get("source"))
        ref = _g(case.get("ref_id")) or "案例"
        proc = _g(case.get("occurrence_process"))
        phen = _g(case.get("phenomenon"))[:50]
        root = _g(case.get("root_cause_summary"))
        fix = _g(case.get("corrective_summary"))
        tag = "MES客诉" if source == "mes" else "历史8D"
        chunk = f"[{tag}]{ref}（{proc or '工序待确认'}：{phen}）"
        if root:
            chunk += f" 根因参考：{root[:60]}"
        if fix:
            chunk += f" 对策参考：{fix[:60]}"
        lines.append(chunk)

    return "相似案例（结构化检索，可引用不可编造）：" + "；".join(lines)


def _merge_case_into_why_seed(why_seed: list[dict], similar_cases: list[dict]) -> list[dict]:
    """若历史 8D 含 D4 摘要，追加一条带 evidence 的 Why 参考。"""
    for case in similar_cases:
        if _g(case.get("source")) != "report":
            continue
        root = _g(case.get("root_cause_summary"))
        if not root:
            continue
        ref = _g(case.get("ref_id")) or "历史8D"
        why_seed.append(
            {
                "why": f"历史上类似问题（{ref}）的根因是什么？",
                "answer": root,
                "evidence": f"[案例:{ref}]",
            }
        )
        break
    return why_seed[:5]


def _pending_item_key(text: str) -> str:
    t = _g(text)
    for prefix in ("待现场确认：", "待现场确认:", "现场确认：", "现场确认:", "调取"):
        if t.startswith(prefix):
            t = t[len(prefix) :]
    return re.sub(r"[\s,，、/]+", "", t)


def _pending_item_similar(a: str, b: str) -> bool:
    ka = _pending_item_key(a)
    kb = _pending_item_key(b)
    if not ka or not kb:
        return False
    if ka == kb or ka in kb or kb in ka:
        return True
    overlap = ("参数", "点检", "记录", "工艺", "设备", "首件", "保养", "当班")
    hits_a = {k for k in overlap if k in a}
    hits_b = {k for k in overlap if k in b}
    return len(hits_a) >= 2 and hits_a == hits_b


def _build_pending_verification(ctx: dict, process: str, four_m1e: list[dict]) -> list[str]:
    """待核实项：优先 MES 批次证据，再补 four_m1e 核查点，最后泛化 WIP/记录。"""
    items: list[str] = []

    batch_trace = ctx.get("batch_trace") if isinstance(ctx.get("batch_trace"), dict) else {}
    abnormal = _g(ctx.get("abnormal_reason")) or _g(ctx.get("problem_desc"))
    for fact in pending_items_from_batch_trace(batch_trace, abnormal_reason=abnormal):
        if fact and not any(_pending_item_similar(fact, x) for x in items):
            items.append(fact)

    high_checks = [x.get("check") for x in four_m1e if x.get("relevance") == "高" and x.get("check")]
    for check in high_checks[:3]:
        text = f"现场确认：{check}"
        if not any(_pending_item_similar(text, x) for x in items):
            items.append(text)

    if process and process != "待确认":
        generic = f"调取{process}工序当班工艺参数与设备点检记录"
        if not batch_trace.get("has_data") and not any(_pending_item_similar(generic, x) for x in items):
            items.append(generic)

    wip = ctx.get("wip_status")
    if isinstance(wip, dict) and wip.get("has_wip"):
        lines = wip.get("lines") if isinstance(wip.get("lines"), list) else []
        procs = [_g(ln.get("process")) for ln in lines if isinstance(ln, dict)]
        procs = [p for p in procs if p]
        if procs:
            wip_item = f"追溯在制品 WIP 工序：{'、'.join(dict.fromkeys(procs))}"
            if not any(_pending_item_similar(wip_item, x) for x in items):
                items.append(wip_item)

    c8d = _g(ctx.get("c8d_number"))
    if c8d:
        mes_item = f"核对 MES 异常单 {c8d} 关联生产记录"
        if not any(_pending_item_similar(mes_item, x) for x in items):
            items.append(mes_item)

    return items[:6]


def _build_defect_phenomenon(part_no: str, abnormal: str, process: str, ctx: dict) -> str:
    """D4 现象：简短摘要，不整段复制 D2 客诉原文。"""
    d2 = ctx.get("d2_problem") if isinstance(ctx.get("d2_problem"), dict) else {}
    rate = _g(ctx.get("defect_rate"))
    qty = _g(d2.get("affected_qty"))

    chunks: list[str] = []
    if part_no:
        chunks.append(f"料号{part_no}")
    if process and process != "待确认":
        chunks.append(f"在{process}工序")
    focus = abnormal or _g(d2.get("phenomenon"))[:80] or "品质异常"
    if abnormal:
        chunks.append(f"发生{abnormal}")
    elif focus != "品质异常":
        chunks.append(f"发生{focus}")
    else:
        chunks.append("发生品质异常")
    if rate:
        chunks.append(f"不良率{rate}")
    if qty:
        chunks.append(f"影响{qty}PNL")
    summary = "，".join(chunks)
    if _is_substantive_summary(summary):
        return summary

    full = _g(d2.get("phenomenon"))
    return full[:200] if full else summary


def _is_substantive_summary(text: str) -> bool:
    return len(text.strip()) >= 8


def _build_analysis_anchors(
    four_m1e: list[dict],
    abnormal: str,
    process: str,
    why_seed: list[dict],
) -> list[str]:
    """供 LLM / parse 校验：D4 分析须覆盖的关键术语。"""
    import re

    anchors: list[str] = []
    seen: set[str] = set()

    def add(text: str) -> None:
        t = text.strip()
        if len(t) >= 2 and t not in seen:
            seen.add(t)
            anchors.append(t)

    if abnormal:
        add(abnormal)
        for part in re.split(r"[/、，,\s]+", abnormal):
            if len(part.strip()) >= 2:
                add(part.strip())
    if process and process != "待确认":
        add(process)
    for item in four_m1e or []:
        if _g(item.get("relevance")) != "高":
            continue
        for part in re.split(r"[/、，,]", _g(item.get("check"))):
            if len(part.strip()) >= 2:
                add(part.strip())
    seed_text = " ".join(
        _g(s.get("why")) + _g(s.get("answer")) for s in (why_seed or []) if isinstance(s, dict)
    )
    for kw in ("钉床", "压伤", "PIN", "首件", "SOP", "点检", "对位", "压力"):
        if kw in seed_text or kw in abnormal:
            add(kw)
    return anchors[:12]


def build_d4_brief(mes_context: dict[str, Any], rules_payload: Any = None) -> dict[str, Any]:
    """从 mes_context 构建 D4 brief（FastAPI / 单测可调用）。"""
    ctx = dict(mes_context or {})
    apply_process_resolution(
        ctx,
        _g(ctx.get("abnormal_reason")) or _g(ctx.get("problem_desc")),
    )

    part_no = _g(ctx.get("part_no"))
    abnormal = _g(ctx.get("abnormal_reason")) or _g(ctx.get("problem_desc"))
    defect_type = _g(ctx.get("defect_type"))
    process = _primary_process(ctx)
    chain = _build_process_chain(ctx)

    defect_rules, default_rule, pack = load_rules_and_default(payload=rules_payload)
    rules_version = _g(pack.get("version"), default="unknown")

    search_text = _build_search_text(ctx, abnormal)
    rules = _match_rules(defect_rules, search_text, defect_type, process)
    primary_rule = _pick_primary_rule(rules, search_text)
    rules = _order_rules_with_primary(rules, primary_rule)
    rule_ids = [str(r.get("id")) for r in rules if r.get("id")]
    four_m1e = _build_four_m1e(rules, default_rule)
    seed_rules = list(rules)
    if primary_rule:
        variant = _rule_focus_variant(primary_rule, abnormal)
        via_seed = primary_rule.get("why_seed_via") if variant == "via" else None
        if isinstance(via_seed, list) and via_seed:
            patched = dict(primary_rule)
            patched["why_seed"] = via_seed
            seed_rules = [patched] + [r for r in rules if r.get("id") != primary_rule.get("id")]
    why_seed = _build_why_seed(seed_rules, default_rule, process, abnormal)
    why_seed = _extend_why_seed(why_seed, process, four_m1e)
    similar_cases = _normalize_similar_cases(ctx.get("similar_cases"))
    why_seed = _merge_case_into_why_seed(why_seed, similar_cases)
    case_reference_hint = _build_case_reference_hint(similar_cases, abnormal)
    historical_hint = case_reference_hint or _build_historical_hint(ctx, abnormal)
    pending = _build_pending_verification(ctx, process, four_m1e)
    matched_rule = _build_matched_rule_pack(primary_rule or (rules[0] if rules else None), process, abnormal)
    mes_batch_evidence = summarize_batch_trace(
        ctx.get("batch_trace") if isinstance(ctx.get("batch_trace"), dict) else {},
        abnormal,
    )

    sources = list(ctx.get("data_sources") or [])
    if isinstance(sources, list):
        sources = [str(s) for s in sources if s]
    sources.append(f"build_d4_context.rules:{rules_version}")
    if similar_cases:
        sources.append("case_library:structured")

    phenomenon = _build_defect_phenomenon(part_no, abnormal, process, ctx)
    return {
        "defect_phenomenon": phenomenon,
        "process_chain": chain,
        "defect_type": defect_type or "待确认",
        "product_stage": _g(ctx.get("product_stage")) or "待确认",
        "historical_hint": historical_hint,
        "similar_cases": similar_cases,
        "case_reference_hint": case_reference_hint,
        "four_m1e": four_m1e,
        "why_chain_seed": why_seed,
        "analysis_anchors": _build_analysis_anchors(four_m1e, abnormal, process, why_seed),
        "pending_verification": pending,
        "mes_batch_evidence": mes_batch_evidence,
        "matched_rule_ids": rule_ids,
        "matched_rule": matched_rule,
        "rules_version": rules_version,
        "data_sources": sources,
    }


def _default_why_questions(process: str, abnormal: str) -> list[str]:
    proc = process or "相关"
    abn = abnormal or "该不良"
    return [
        f"为什么在{proc}工序出现{abn}？",
        "为什么过程参数/点检未能当班拦截？",
        "为什么相关 SOP/Control Plan 未能预防？",
        "为什么体系管控未能识别并消除风险？",
    ]


def _pending_tag_detail(item: str) -> str:
    t = _g(item)
    for prefix in ("现场确认：", "现场确认:", "待现场确认：", "待现场确认:"):
        if t.startswith(prefix):
            t = t[len(prefix) :]
    return t[:40] or "关键工艺参数/点检记录"


def build_report_skeleton(mes_context: dict[str, Any], brief: dict[str, Any]) -> dict[str, Any]:
    """由规则库 + MES 生成完整 8D 骨架（模板层）；LLM 仅润色，parse 以骨架为基准合并。"""
    ctx = mes_context or {}
    brief = brief or {}
    process = _g((brief.get("process_chain") or {}).get("occurrence")) or _primary_process(ctx)
    abnormal = _g(ctx.get("abnormal_reason")) or _g(ctx.get("problem_desc"))
    part_no = _g(ctx.get("part_no"))
    rate = _g(ctx.get("defect_rate"))
    matched = brief.get("matched_rule") if isinstance(brief.get("matched_rule"), dict) else {}
    semantics = matched.get("layer_semantics") if isinstance(matched.get("layer_semantics"), dict) else {}
    l_m1e = [
        x
        for x in (matched.get("l_m1e") or ["机", "机", "法", "法"])
        if x in ("人", "机", "料", "法", "环")
    ]
    pending = brief.get("pending_verification") if isinstance(brief.get("pending_verification"), list) else []
    why_seed = brief.get("why_chain_seed") if isinstance(brief.get("why_chain_seed"), list) else []
    d5_hints = matched.get("d5_hints") if isinstance(matched.get("d5_hints"), dict) else {}
    d6_hints = matched.get("d6_hints") if isinstance(matched.get("d6_hints"), dict) else {}
    mes_label = (abnormal or "品质异常")[:16]
    rule_label = f"{mes_label[:8]}+{process or '相关'}"
    default_whys = _default_why_questions(process, abnormal)
    batch_trace = ctx.get("batch_trace") if isinstance(ctx.get("batch_trace"), dict) else {}
    mes_l2_tag = mes_l2_evidence_tag(batch_trace, abnormal)
    mes_evidence = brief.get("mes_batch_evidence")
    if not isinstance(mes_evidence, dict) or not mes_evidence.get("has_data"):
        mes_evidence = summarize_batch_trace(batch_trace, abnormal)
    ipqc_l3_tag = mes_ipqc_l3_tag(batch_trace, abnormal)

    why_chain: list[dict[str, str]] = []
    for i in range(4):
        lk = f"l{i + 1}"
        body = _g(semantics.get(lk))
        if not body and i < len(why_seed) and isinstance(why_seed[i], dict):
            body = _g(why_seed[i].get("answer"))
        if not body:
            body = f"待结合{process or '该'}工序与 MES 数据进一步分析根因机理"
        if i == 2 and mes_evidence.get("ipqc_summary"):
            ipqc_note = _g(mes_evidence.get("ipqc_summary"))
            if ipqc_note and ipqc_note not in body:
                body = f"{body}（MES记录：{ipqc_note[:56]}）"
        dim = l_m1e[i] if i < len(l_m1e) else ("法" if i >= 2 else "机")
        if i == 0:
            tag = f"[MES:{mes_label}]"
        elif i == 1 and mes_l2_tag:
            tag = mes_l2_tag
        elif i == 2 and ipqc_l3_tag:
            tag = ipqc_l3_tag
        elif i == 3:
            tag = f"[规则:{rule_label}]"
        else:
            tag = f"[待现场确认:{_pending_tag_detail(pending[i - 1] if i - 1 < len(pending) else '')}]"
        why_q = ""
        if i < len(why_seed) and isinstance(why_seed[i], dict):
            why_q = _g(why_seed[i].get("why"))
        if not why_q:
            why_q = default_whys[i] if i < len(default_whys) else f"为什么（第{i + 1}层）?"
        why_chain.append(
            {"why": why_q[:200], "answer": f"【{dim}】{body} {tag}".strip()[:500]}
        )

    d5_items = [
        f"【D4-L{i + 1}】{_g(d5_hints.get(f'l{i + 1}'))}"
        for i in range(4)
        if _g(d5_hints.get(f"l{i + 1}"))
    ]
    d6_criteria = [
        f"【验D5-L{i + 1}】{_g(d6_hints.get(f'l{i + 1}'))}"
        for i in range(4)
        if _g(d6_hints.get(f"l{i + 1}"))
    ]
    if not d6_criteria and d5_items:
        d6_criteria = [
            f"【验D5-L{i + 1}】连续3批次验证对策有效，相关记录完整"
            for i in range(min(4, len(d5_items)))
        ]
    if len(d5_items) < 1:
        proc = process or "相关"
        d5_items = [
            f"【D4-L1】针对{proc}工序根因制定设备/工艺参数纠正措施并完成首件确认",
            f"【D4-L2】修订{proc}相关SOP/WI与点检标准，班组长复核并培训考核",
            f"【D4-L3】完善{proc}工序Control Plan/CCP控制要求并纳入LPA审核",
            f"【D4-L4】将{proc}根因纳入PFMEA/ECN横展，品质经理批准发布",
        ]
    if not d6_criteria:
        d6_criteria = [
            f"【验D5-L{i + 1}】连续3批次验证对策有效，相关记录完整"
            for i in range(min(4, len(d5_items)))
        ]
    mes_d6 = d6_criteria_from_batch_trace(batch_trace, process)
    if mes_d6:
        d6_criteria = mes_d6 + [c for c in d6_criteria if c not in mes_d6][:5 - len(mes_d6)]
        d6_criteria = d6_criteria[:5]

    proc_label = process or "相关"
    d7_items = [
        f"【防D5-L4】将{proc_label}工序根因纳入 PFMEA/Control Plan 季度评审及 ECN 横展确认",
        f"【防D5-L2/L3】{proc_label}点检/SOP 纳入 LPA 分层审核，班组长抽检+品质稽核",
        f"【横展】同{proc_label}线体/同结构料号对照 D5 清单开展风险排查",
        f"【沉淀】将「{abnormal}+{proc_label}」纳入 Lesson Learn 与岗前培训",
    ]
    rate_note = f"，改善前不良率{rate}" if rate else ""
    d8_confirmations = [
        f"【结案】确认 D6 验证指标达标（连续3批次无同类不良{rate_note}），异常批次已隔离处置，批准关闭本 8D",
        "【表彰】对 D1 改善小组及各工序工程师在根因分析、对策落实与验证中的贡献予以表彰",
        f"【沉淀】将「{abnormal}+{proc_label}」经验纳入品质知识库，供后续类似问题参考",
    ]

    return {
        "d1_team": ctx.get("d1_team"),
        "d2_problem": ctx.get("d2_problem"),
        "d3_containment": ctx.get("d3_containment"),
        "d4_root_cause": {
            "defect_phenomenon": brief.get("defect_phenomenon")
            or _build_defect_phenomenon(part_no, abnormal, process, ctx),
            "why_chain": why_chain,
        },
        "d5_corrective": {"items": d5_items[:5]},
        "d6_verification": {"criteria": d6_criteria[:5]},
        "d7_prevention": {"items": d7_items[:4]},
        "d8_closure": {"confirmations": d8_confirmations[:3]},
    }


def _json_str(obj: Any) -> str:
    if not obj:
        return "{}"
    return json.dumps(obj, ensure_ascii=False, indent=2)


def _fail(message: str) -> dict[str, Any]:
    return {
        "d4_context": {},
        "d4_context_json": "{}",
        "report_skeleton_json": "{}",
        "message": message,
    }



import re
from typing import Any, Callable

D3_TITLE = "紧急遏制措施（24h内执行）"
LOW_DEFECT_RATE_PCT = 10.0
LARGE_SHIPMENT_QTY = 5000.0
MAX_D3_ITEMS = 8
_D3_ITEM_NUM_PREFIX = re.compile(r"^\d+\.\s*")

_PROCESS_PLACEHOLDERS = frozenset({"", "待确认", "相关", "未知", "N/A", "无"})


def _ctx_g(row: dict | None, *keys: str, default: str = "") -> str:
    if not row:
        return default
    for key in keys:
        if key in row and row[key] is not None:
            s = str(row[key]).strip()
            if s and s.lower() != "null":
                return s
    return default


def _parse_qty(val: Any) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(val)
    except (TypeError, ValueError):
        s = str(val).strip().replace(",", "")
        try:
            return float(s)
        except ValueError:
            return 0.0


def _package_shipment_context(ctx: dict) -> dict[str, Any]:
    fn = globals().get("package_shipment_context")
    if callable(fn):
        return fn(ctx)
    try:
        from mes_batch_trace import package_shipment_context as _psc

        return _psc(ctx)
    except ImportError:
        return {"has_packages": False}


def _format_rate(val: Any) -> str:
    if val is None or val == "":
        return ""
    try:
        f = float(val)
        return f"{f:.2f}%"
    except (TypeError, ValueError):
        s = str(val).strip()
        return s if "%" in s else f"{s}%"


def _format_qty(val: Any) -> str:
    if val is None or val == "":
        return ""
    try:
        f = float(val)
        if f == int(f):
            return str(int(f))
        return str(f)
    except (TypeError, ValueError):
        return str(val).strip()


def _parse_defect_rate_pct(ctx: dict) -> float | None:
    raw = _ctx_g(ctx, "defect_rate")
    if not raw:
        return None
    text = str(raw).strip().replace("%", "").replace(" ", "")
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _is_low_defect_rate(ctx: dict) -> bool:
    rate = _parse_defect_rate_pct(ctx)
    return rate is not None and rate < LOW_DEFECT_RATE_PCT


def _is_valid_process_label(proc: str) -> bool:
    p = (proc or "").strip().replace("工序", "")
    return bool(p) and p not in _PROCESS_PLACEHOLDERS


def _normalize_process_label(text: str) -> str:
    return (text or "").strip().replace("工序", "")


def _process_name_matches(focus: str, process_name: str) -> bool:
    f = _normalize_process_label(focus)
    p = _normalize_process_label(process_name)
    if not f or not p:
        return False
    return f in p or p in f


def _is_real_mes_desc(mes_desc: str, user_reason: str) -> bool:
    mes = (mes_desc or "").strip()
    user = (user_reason or "").strip()
    if not mes or mes == user:
        return False
    if user and user in mes and len(mes) > len(user) + 8:
        return True
    return len(mes) > max(len(user) + 10, 20)


def _sanitize_problem_desc(text: str) -> str:
    t = (text or "").strip()
    if not t:
        return t
    for phrase in (
        "请知悉",
        "请知悉查找原因",
        "查找原因，并提供有效的改善措施",
        "查找原因并提供有效的改善措施",
        "并提供有效的改善措施",
        "并提供有效改进措施",
        "查找原因",
    ):
        t = t.replace(phrase, "")
    t = re.sub(r"[，,。\s]+$", "", t)
    t = re.sub(r"^[，,。\s]+", "", t)
    return t.strip()


def _build_problem_summary(part_no: str, abnormal_reason: str, ctx: dict) -> str:
    hist = ctx.get("historical_cases") or []
    first_case = hist[0] if isinstance(hist, list) and hist and isinstance(hist[0], dict) else {}

    mes_desc = _ctx_g(ctx, "problem_desc") or _ctx_g(first_case, "problem_desc")
    process = _ctx_g(ctx, "occurrence_process") or _ctx_g(first_case, "occurrence_process")
    rate_raw = _ctx_g(ctx, "defect_rate") or _ctx_g(first_case, "defect_rate")
    rate = _format_rate(rate_raw)
    qty = _ctx_g(ctx, "defect_quantity") or _format_qty(first_case.get("defect_quantity"))
    user = abnormal_reason or "品质异常"
    use_mes_desc = mes_desc if _is_real_mes_desc(mes_desc, abnormal_reason) else ""

    chunks: list[str] = [f"料号{part_no}"]
    if process:
        chunks.append(f"在{process}工序")
    chunks.append(f"发生{user}")

    stats: list[str] = []
    rate_pct = _parse_defect_rate_pct({**ctx, "defect_rate": rate_raw})
    if rate and rate_pct is not None and rate_pct > 0.01:
        stats.append(f"不良率{rate}")
    if qty:
        stats.append(f"影响{qty}PNL" if qty.isdigit() else f"影响数量{qty}")
    if stats:
        chunks.append("，" + "、".join(stats))

    sentence = "".join(chunks)
    if use_mes_desc:
        cleaned = _sanitize_problem_desc(use_mes_desc)
        if cleaned:
            sentence += f"：{cleaned.rstrip('。')}"
    return sentence + "。"


def _wip_processes(ctx: dict) -> list[str]:
    wip = ctx.get("wip_status") if isinstance(ctx.get("wip_status"), dict) else {}
    lines = wip.get("lines") if isinstance(wip.get("lines"), list) else []
    processes: list[str] = []
    for line in lines:
        if not isinstance(line, dict):
            continue
        process = _ctx_g(line, "process")
        if process and process not in processes:
            processes.append(process)
    return processes


def _join_processes(procs: list[str]) -> str:
    return "、".join(procs) if procs else ""


_DEFAULT_PROCESS_ROUTE: tuple[str, ...] = (
    "开料",
    "内层",
    "压合",
    "层压",
    "钻孔",
    "机械钻孔",
    "沉铜",
    "电镀",
    "图电",
    "线路",
    "外层线路",
    "蚀刻",
    "阻焊",
    "绿油",
    "一次阻焊",
    "曝光",
    "字符",
    "文字",
    "丝印",
    "成型",
    "锣板",
    "CNC",
    "FQC",
    "AOI",
    "测试",
    "OSP",
    "包装",
)


def _route_index(process: str) -> int | None:
    norm = _normalize_process_label(process)
    if not norm:
        return None
    best: int | None = None
    for i, step in enumerate(_DEFAULT_PROCESS_ROUTE):
        step_norm = _normalize_process_label(step)
        if norm == step_norm or norm in step_norm or step_norm in norm:
            best = i
    return best


def _resolve_occurrence_index(occurrence: str) -> int | None:
    if not occurrence:
        return None
    idx = _route_index(occurrence)
    if idx is not None:
        return idx
    for step in _DEFAULT_PROCESS_ROUTE:
        if _process_name_matches(occurrence, step):
            return _route_index(step)
    return None


def _resolve_occurrence_lot(ctx: dict, occurrence: str) -> str:
    """异常发生工序批次：WS_LOG 关联客诉（occurrence_lot），否则取同工序 WIP 批次号。"""
    lot = _ctx_g(ctx, "occurrence_lot") or _ctx_g(ctx, "occurrence_batch")
    if lot:
        return lot
    if not occurrence:
        return ""
    wip = ctx.get("wip_status") if isinstance(ctx.get("wip_status"), dict) else {}
    lines = wip.get("lines") if isinstance(wip.get("lines"), list) else []
    for line in lines:
        if not isinstance(line, dict):
            continue
        proc = _ctx_g(line, "process")
        wip_no = _ctx_g(line, "wip_no")
        if wip_no and proc and _process_name_matches(occurrence, proc):
            return wip_no
    return ""


def _format_isolate_batch_clause(ctx: dict, occurrence: str) -> str:
    lot = _resolve_occurrence_lot(ctx, occurrence)
    if not lot:
        return "立即隔离异常批次，"
    qty = _format_qty(_ctx_g(ctx, "defect_quantity"))
    if qty:
        return f"立即隔离批次 {lot}（{qty}PNL），"
    return f"立即隔离批次 {lot}，"


def _split_wip_by_occurrence(
    ctx: dict, occurrence: str
) -> tuple[list[str], list[str], list[str]]:
    """将在制工序分为：主责工序 / 已流转后道 / 仍停在前道。"""
    wip_procs = _wip_processes(ctx)
    if not wip_procs:
        return [], [], []

    occ_idx = _resolve_occurrence_index(occurrence) if occurrence else None
    at_occ: list[str] = []
    downstream: list[str] = []
    upstream: list[str] = []

    for proc in wip_procs:
        if occurrence and _process_name_matches(occurrence, proc):
            at_occ.append(proc)
            continue
        proc_idx = _route_index(proc)
        if occ_idx is not None and proc_idx is not None:
            if proc_idx > occ_idx:
                downstream.append(proc)
            elif proc_idx < occ_idx:
                upstream.append(proc)
            else:
                at_occ.append(proc)
        elif occurrence and proc_idx is not None:
            upstream.append(proc)
        elif occurrence:
            at_occ.append(proc)
        else:
            at_occ.append(proc)

    return at_occ, downstream, upstream


def _d3_execution_roles(ctx: dict) -> dict[str, str]:
    d1 = ctx.get("d1_team") if isinstance(ctx.get("d1_team"), dict) else {}
    leader = _ctx_g(d1.get("leader") if isinstance(d1.get("leader"), dict) else None, "name")
    members = d1.get("members") if isinstance(d1.get("members"), list) else []
    occurrence = _ctx_g(ctx, "occurrence_process")

    process_owner = ""
    for m in members:
        if not isinstance(m, dict):
            continue
        name = _ctx_g(m, "name")
        if not name or name in ("待确认", "待现场确认"):
            continue
        proc = _ctx_g(m, "process")
        role = _ctx_g(m, "role") or (f"{proc}负责人" if proc else "工序负责人")
        if occurrence and proc and (occurrence in proc or proc in occurrence):
            process_owner = f"{name}（{role}）"
            break
    if not process_owner:
        for m in members:
            if not isinstance(m, dict):
                continue
            name = _ctx_g(m, "name")
            role = _ctx_g(m, "role")
            if name and name not in ("待确认", "待现场确认"):
                process_owner = f"{name}（{role or '工序负责人'}）"
                break

    leader_label = f"{leader}（品质经理）" if leader and leader not in ("待确认",) else ""
    return {
        "stop": process_owner or leader_label,
        "inspect": process_owner or leader_label,
        "trace": leader_label or process_owner,
        "customer": leader_label or process_owner,
    }


def _attach_d3_accountability(item: str, owner: str, *, hours: int = 24) -> str:
    text = item.strip().rstrip("。")
    if "责任人" in text:
        return text if text.endswith("。") else f"{text}。"
    if owner:
        if f"{hours}h" in text or f"{hours}小时" in text or "24h" in text or "24小时" in text:
            return f"{text}，责任人：{owner}。"
        return f"{text}（{hours}h内完成，责任人：{owner}）。"
    if "24h" in text or "24小时" in text:
        return f"{text}。" if text.endswith("。") else f"{text}。"
    return f"{text}（24h内完成）。"


def _enrich_d3_items(items: list[str], ctx: dict) -> list[str]:
    roles = _d3_execution_roles(ctx)
    out: list[str] = []
    for item in items:
        t = item.strip() if isinstance(item, str) else ""
        if not t:
            continue
        if any(k in t for k in ("暂停", "停产", "停止生产", "立即隔离")):
            out.append(_attach_d3_accountability(t, roles["stop"], hours=4))
        elif any(k in t for k in ("全检", "复检", "IPQC", "100%")):
            out.append(_attach_d3_accountability(t, roles["inspect"], hours=24))
        elif any(k in t for k in ("追溯", "召回", "出货", "在途", "拦截", "核查MES")):
            out.append(_attach_d3_accountability(t, roles["trace"], hours=48))
        elif any(k in t for k in ("通知", "客户")):
            out.append(_attach_d3_accountability(t, roles["customer"], hours=4))
        else:
            out.append(_attach_d3_accountability(t, roles["inspect"], hours=24))
    return out


def strip_d3_item_number(text: str) -> str:
    return _D3_ITEM_NUM_PREFIX.sub("", str(text).strip())


def format_d3_items_numbered(items: list[str]) -> list[str]:
    """最终输出前为 D3 条目加序号，便于阅读核对。"""
    out: list[str] = []
    n = 0
    for raw in items:
        t = strip_d3_item_number(raw)
        if not t:
            continue
        n += 1
        out.append(f"{n}. {t}")
    return out


def _d3_stop_items(ctx: dict) -> list[str]:
    occurrence = _ctx_g(ctx, "occurrence_process")
    at_occ, downstream, upstream = _split_wip_by_occurrence(ctx, occurrence)
    wip_procs = _wip_processes(ctx)
    occ = occurrence or "主责"
    items: list[str] = []

    if occurrence and (at_occ or downstream or upstream):
        items.append(
            f"【说明】本次不良发生在{occurrence}工序；同料号其它板可能停在不同工序，须分位置处理——"
            f"停在前道的只做预防性冻结，不代表前道也发生了本项目不良"
        )

    if occurrence:
        isolate = _format_isolate_batch_clause(ctx, occurrence)
        items.append(f"【{occurrence}·主责】{isolate}暂停该料号{occurrence}工序生产")

    if at_occ:
        ao = _join_processes(at_occ)
        items.append(
            f"【{ao}·主责在制】对该批次在{ao}在制 100% 按异常特征全检并标识；"
            f"合格加贴放行标签，不合格禁止流入下道工序"
        )

    if downstream:
        ds = _join_processes(downstream)
        items.append(
            f"【{ds}·后道】该批已过{occurrence}，不良可能带到后道；"
            f"暂停{ds}生产，100% 按异常特征全检并标识，合格放行、不合格禁止往下流转"
        )

    if upstream:
        us = _join_processes(upstream)
        items.append(
            f"【{us}·前道】问题未处理好前，冻结该批次在{us}在制，禁止继续流入{occ}及后道工序"
            f"（此批尚未在{occ}发生本项目不良，不是{us}工序的品质问题）"
        )

    if not items:
        isolate = _format_isolate_batch_clause(ctx, occurrence)
        if wip_procs:
            items.append(f"{isolate}暂停该料号{_join_processes(wip_procs)}工序生产")
        else:
            items.append(f"{isolate}暂停该料号{occurrence or '相关'}工序生产")
    return items


def _d3_post_route_hold_line(ctx: dict, occurrence: str) -> str | None:
    wip = ctx.get("wip_status") if isinstance(ctx.get("wip_status"), dict) else {}
    if wip.get("has_wip"):
        return None
    if not _is_valid_process_label(occurrence):
        return None
    return (
        f"若线边仍有该料号已通过{occurrence}工序并流转至后道工序的同批次在制品，"
        f"须同步暂停该工序生产，按异常特征100%全检并标识隔离，"
        f"不合格禁止流入下道工序"
    )


def _d3_full_inspect_line(ctx: dict, *, has_wip: bool, occurrence: str) -> str:
    if has_wip:
        at_occ, downstream, upstream = _split_wip_by_occurrence(ctx, occurrence)
        inspect_procs = at_occ + downstream
        occ = occurrence or "主责"
        if inspect_procs:
            scope = _join_processes(inspect_procs)
            line = (
                f"对在{scope}工序（已通过或正在{occ}工序）的同批次在制品100%按异常特征全检，"
                f"IPQC复核记录并确认围堵完成"
            )
        elif upstream:
            scope = _join_processes(upstream)
            line = (
                f"IPQC核对{scope}工序在制品批次标识与流转冻结记录，"
                f"确认尚未进入{occ}工序的产品未向{occ}及后道工序流转"
            )
        else:
            line = "对在制品及已产出产品100%全检，IPQC复核记录并确认围堵完成"
    else:
        lot = _resolve_occurrence_lot(ctx, occurrence)
        if lot:
            prefix = f"立即隔离批次 {lot}，"
        else:
            prefix = "立即隔离"
        line = (
            f"{prefix}该料号{occurrence}相关成品/线边库存，"
            f"按异常特征100%复检并标识，合格加贴放行标签、不合格禁止出货"
        )
    if _is_low_defect_rate(ctx):
        ship = _parse_qty(ctx.get("shipment_quantity"))
        if has_wip or ship > 0:
            line += "；低不良率场景仍须按登记出货/在制范围加严全检，不得因不良率低而放宽"
    return line


def _d3_shipment_trace_line(
    ctx: dict,
    *,
    has_wip: bool,
    ship_qty: float,
    defect_qty: float,
) -> str | None:
    pkg_ctx = _package_shipment_context(ctx)
    pkg_detail = str(pkg_ctx.get("detail_d3") or "").strip() if pkg_ctx.get("has_packages") else ""
    pkg_qty = float(pkg_ctx.get("pkg_qty") or 0) if pkg_ctx.get("has_packages") else 0.0
    effective_qty = ship_qty
    if pkg_qty > 0:
        effective_qty = max(ship_qty, pkg_qty)

    if effective_qty <= 0 and not pkg_detail:
        return None

    qty_text = _format_qty(effective_qty) if effective_qty > 0 else str(pkg_ctx.get("qty_text") or "")
    large = effective_qty >= LARGE_SHIPMENT_QTY

    if pkg_detail:
        if has_wip and defect_qty > 0 and ship_qty > 0 and abs(ship_qty - defect_qty) < 0.01:
            return (
                f"核查MES{pkg_detail}：本批异常品均为在制品已隔离加严，"
                f"经比对上述包装/出货登记非本异常批次/暂无关联出货需拦截"
            )

        outbound = int(pkg_ctx.get("outbound_count") or 0)
        if has_wip:
            if outbound > 0:
                return (
                    f"对在制/WIP与已出库包装分开处置：已通过主责工序的在制按异常特征100%全检隔离；"
                    f"MES{pkg_detail}含已出库{outbound}箱，启动批次追溯/在途拦截及客户端风险通报"
                )
            if large:
                return (
                    f"对在制/WIP与已登记包装分开处置："
                    f"已通过主责工序的在制按异常特征100%全检隔离；"
                    f"核查MES{pkg_detail}，启动批次追溯/在途拦截及客户端风险通报"
                )
            return (
                f"对在制/WIP与已登记包装分开处置："
                f"已通过主责工序的在制按异常特征全检隔离；"
                f"核查MES{pkg_detail}，评估关联出货并记录比对结果"
            )

        if outbound > 0:
            return (
                f"追溯MES{pkg_detail}，启动批次追溯/在途拦截/客户端风险通报，"
                f"按异常特征100%复检"
            )
        lot = str(pkg_ctx.get("occurrence_lot") or "").strip()
        statuses = pkg_ctx.get("statuses") if isinstance(pkg_ctx.get("statuses"), list) else []
        if lot and any("已入库" in str(s) for s in statuses):
            return (
                f"核查MES{pkg_detail}：异常批次{lot}已入库待发运，"
                f"加贴隔离标识并禁止出库直至复检合格"
            )
        low_prefix = "虽不良率较低，仍" if _is_low_defect_rate(ctx) else ""
        return (
            f"{low_prefix}追溯MES{pkg_detail}，确认包装/出库状态并启动拦截或召回评估"
        )

    qty_text = _format_qty(ship_qty)
    large = ship_qty >= LARGE_SHIPMENT_QTY

    if has_wip and defect_qty > 0 and abs(ship_qty - defect_qty) < 0.01:
        return (
            f"核查MES登记出货约{qty_text}PNL：本批异常品均为在制品已隔离加严，"
            f"经比对上述出货登记非本异常批次/暂无关联出货需拦截"
        )

    if has_wip:
        if large:
            return (
                f"对在制/WIP与已登记出货约{qty_text}PNL分开处置："
                f"已通过主责工序的在制按异常特征100%全检隔离；"
                f"已出货批次启动批次追溯、在途拦截及客户端风险通报"
            )
        return (
            f"对在制/WIP与已登记出货约{qty_text}PNL分开处置："
            f"已通过主责工序的在制按异常特征全检隔离；"
            f"评估关联出货批次，启动追溯/拦截并记录比对结果"
        )

    if large:
        return (
            f"追溯出货记录（登记约{qty_text}PNL，大批量），"
            f"启动批次追溯/在途拦截/客户端风险通报，按异常特征100%复检"
        )
    low_prefix = "虽不良率较低，仍" if _is_low_defect_rate(ctx) else ""
    return (
        f"{low_prefix}追溯出货记录（登记出货数量约{qty_text}PNL），"
        f"评估并启动召回/拦截在途货物"
    )


def _d3_empty_shipment_line(*, has_wip: bool) -> str:
    scope = "在制/WIP" if has_wip else "在制/WIP/线边库存"
    return (
        f"MES出货数量登记为空/缺失，按{scope}范围100%排查相关批次，"
        f"数量登记缺失不豁免围堵；确认后再评估出货关联风险"
    )


def _d3_film_scratch_inspect_line(abnormal: str) -> str | None:
    text = abnormal or ""
    if any(k in text for k in ("菲林擦花", "菲林擦伤", "菲林印", "菲林划伤", "定位菲林")):
        return (
            "建立临时检验标准：5倍放大镜全检线路图形，可见擦花/压痕/脏污判NG，"
            "工位保留OK/NG限度样本；100%复检在制/库存品并标识隔离"
        )
    return None


def _d3_should_skip_pad_offset_line(items: list[str], has_wip: bool) -> bool:
    if any(k in i for k in ("X-RAY", "AOI") for i in items):
        return True
    if not has_wip and items:
        head = items[0]
        if any(k in head for k in ("100%复检", "100%全检", "按异常特征")):
            return True
    return False


def _d3_pad_offset_inspect_line(abnormal: str) -> str | None:
    text = abnormal or ""
    if any(k in text for k in ("PAD", "偏位", "BGA", "图形偏移", "对位", "Mark")):
        return (
            "对库存品、在制品及线边半成品按PAD/图形偏位特征100% X-RAY或AOI全尺寸复测，"
            "超差品标识隔离，合格品加贴放行标签，不合格品禁止出货或流转"
        )
    return None


def _d3_via_mask_inspect_line(abnormal: str) -> str | None:
    text = abnormal or ""
    if any(k in text for k in ("过孔", "VIA", "Via", "via", "掉油", "露铜")):
        return (
            "对异常批次100%过孔/VIA/定位点掉油位显微或AVI加严复检并标识隔离，"
            "不合格品禁止流入下道工序"
        )
    return None


def _d3_board_thickness_line(abnormal: str) -> str | None:
    text = abnormal or ""
    if any(k in text for k in ("板厚", "厚度不合格", "厚度超差")):
        return (
            "对异常批次按EQ/客户图纸复测板厚（≥3点/PCS，记录量具/点位/是否含白油字符层）并隔离超差品"
        )
    return None


def _has_wip_split_tags(items: list[str]) -> bool:
    text = "\n".join(items)
    if re.search(r"【[^】]*、[^】]*·前道】", text):
        return False
    if re.search(r"【[^】]*、[^】]*·后道】", text):
        return False
    return "·前道】" in text and "·后道】" in text


def _has_merged_wip_inspect(items: list[str]) -> bool:
    for item in items:
        if "·前道】" in item or "·后道】" in item or "·主责】" in item[:20]:
            continue
        if re.search(r"对在[^（]+、[^（]+工序", item) and "100%" in item:
            return True
    return False


def _has_shipment_trace_line(items: list[str]) -> bool:
    blob = "\n".join(str(i) for i in items)
    return any(
        k in blob
        for k in (
            "出货",
            "MES登记",
            "追溯出货",
            "已登记出货",
            "核查MES",
            "MES包装",
            "包装追溯",
            "追溯MES",
        )
    )


def _has_customer_notify_line(items: list[str]) -> bool:
    return any("通知" in i and ("客户" in i or "品质异常" in i) for i in items)


def append_d3_shipment_and_notify(items: list[str], ctx: dict) -> list[str]:
    """WIP 分条已正确但缺出货追溯/客户通知时，补末尾条目（不重建前段）。"""
    out = list(items)
    wip = ctx.get("wip_status") if isinstance(ctx.get("wip_status"), dict) else {}
    has_wip = bool(wip.get("has_wip"))
    ship_qty = _parse_qty(ctx.get("shipment_quantity"))
    defect_qty = _parse_qty(ctx.get("defect_quantity"))
    pkg_ctx = _package_shipment_context(ctx)
    has_ship_trace = ship_qty > 0 or bool(pkg_ctx.get("has_packages"))

    to_add: list[str] = []
    if has_ship_trace and not _has_shipment_trace_line(out):
        trace = _d3_shipment_trace_line(
            ctx, has_wip=has_wip, ship_qty=ship_qty, defect_qty=defect_qty
        )
        if trace:
            to_add.append(trace)
    customer = _ctx_g(ctx, "customer_name")
    if customer and not _has_customer_notify_line(out):
        to_add.append(f"立即通知{customer}品质异常情况")
    elif ship_qty > 0 and not customer and not _has_customer_notify_line(out):
        to_add.append("通知客户品质异常情况")

    if to_add:
        out.extend(_enrich_d3_items(to_add, ctx))

    cap = MAX_D3_ITEMS if has_wip else 6
    return out[:cap]


def d3_needs_rebuild(items: list[str], ctx: dict) -> bool:
    wip = ctx.get("wip_status") if isinstance(ctx.get("wip_status"), dict) else {}
    if not wip.get("has_wip"):
        return False
    procs = _wip_processes(ctx)
    if len(procs) < 2:
        return False
    if not _is_valid_process_label(_ctx_g(ctx, "occurrence_process")):
        return True
    if not items:
        return True
    blob = "\n".join(str(i) for i in items)
    if "待确认" in blob:
        return True
    if re.search(r"【[^】]*、[^】]*·前道】", blob):
        return True
    if re.search(r"【[^】]*、[^】]*·后道】", blob):
        return True
    if _has_merged_wip_inspect(items):
        return True
    if not _has_wip_split_tags(items):
        return True
    return False


def build_d3_containment(ctx: dict, part_no: str = "") -> dict:
    items: list[str] = []
    occurrence = _ctx_g(ctx, "occurrence_process") or "相关"
    customer = _ctx_g(ctx, "customer_name")

    wip = ctx.get("wip_status") if isinstance(ctx.get("wip_status"), dict) else {}
    has_wip = bool(wip.get("has_wip"))
    ship_qty = _parse_qty(ctx.get("shipment_quantity"))
    defect_qty = _parse_qty(ctx.get("defect_quantity"))
    pkg_ctx = _package_shipment_context(ctx)

    if has_wip:
        stop = _d3_stop_items(ctx)
        items.extend(stop)
        items.append(_d3_full_inspect_line(ctx, has_wip=True, occurrence=occurrence))
    elif ship_qty > 0 or defect_qty > 0 or pkg_ctx.get("has_packages"):
        items.append(_d3_full_inspect_line(ctx, has_wip=False, occurrence=occurrence))
        post_hold = _d3_post_route_hold_line(ctx, occurrence)
        if post_hold:
            items.append(post_hold)

    abnormal_blob = _ctx_g(ctx, "abnormal_reason") or _ctx_g(ctx, "problem_desc")
    film_line = _d3_film_scratch_inspect_line(abnormal_blob)
    if film_line and not any(k in i for k in ("放大镜", "限度样本", "擦花") for i in items):
        items.append(film_line)
    pad_line = _d3_pad_offset_inspect_line(abnormal_blob)
    if pad_line and not _d3_should_skip_pad_offset_line(items, has_wip):
        if not any(k in i for k in ("X-RAY", "AOI", "PAD", "偏位") for i in items):
            items.append(pad_line)
    via_line = _d3_via_mask_inspect_line(abnormal_blob)
    if via_line and not any("过孔" in i or "VIA" in i for i in items):
        items.append(via_line)
    thick_line = _d3_board_thickness_line(abnormal_blob)
    if thick_line and not any("板厚" in i or "测厚" in i for i in items):
        items.append(thick_line)

    trace = _d3_shipment_trace_line(
        ctx, has_wip=has_wip, ship_qty=ship_qty, defect_qty=defect_qty
    )
    if trace:
        items.append(trace)
    elif ship_qty <= 0 and not pkg_ctx.get("has_packages"):
        items.append(_d3_empty_shipment_line(has_wip=has_wip))

    if customer:
        items.append(f"立即通知{customer}品质异常情况")
    elif items:
        items.append("通知客户品质异常情况")

    if not items:
        isolate = _format_isolate_batch_clause(ctx, occurrence)
        items = [
            f"{isolate}暂停该料号{occurrence}工序生产",
            "对在制品及已产出产品进行100%全检",
            _d3_empty_shipment_line(has_wip=False),
            "通知客户品质异常情况",
        ]

    cap = MAX_D3_ITEMS if has_wip else 6
    return {"title": D3_TITLE, "items": _enrich_d3_items(items[:cap], ctx)}


def rebuild_d2_d3_sections(
    ctx: dict,
    part_no: str,
    abnormal_reason: str,
    *,
    apply_process_resolution: Callable[[dict, str], Any] | None = None,
    patch_d2_d3_with_process: Callable[..., Any] | None = None,
) -> dict:
    """工序解析后完整重建 D2/D3。"""
    if apply_process_resolution:
        apply_process_resolution(ctx, abnormal_reason)
    problem_summary = _build_problem_summary(part_no, abnormal_reason, ctx)
    ctx["d2_problem"] = {
        "product": f"料号：{part_no}",
        "phenomenon": problem_summary,
        "discovery_process": _ctx_g(ctx, "occurrence_process") or "待确认",
        "affected_qty": _ctx_g(ctx, "defect_quantity") or "见追溯报告",
    }
    ctx["d3_containment"] = build_d3_containment(ctx, part_no)
    if patch_d2_d3_with_process:
        patch_d2_d3_with_process(ctx, part_no, abnormal_reason)
    return ctx


def _refresh_mes_d2_d3(ctx: dict[str, Any], part_no: str, abnormal: str) -> None:
    """parse 节点 D2/D3 与 build_d4 工序解析不一致时，以规则结果为准重建或修正。"""
    rebuild_fn = globals().get("rebuild_d2_d3_sections")
    if rebuild_fn is None:
        patch_d2_d3_with_process(ctx, part_no, abnormal)
        return
    rebuild_fn(
        ctx,
        part_no,
        abnormal,
        apply_process_resolution=apply_process_resolution,
        patch_d2_d3_with_process=patch_d2_d3_with_process,
    )


def main(
    mes_context: Any = None,
    part_no: str = "",
    abnormal_reason: str = "",
) -> dict[str, Any]:
    ctx = _parse_mes_context(mes_context)
    if not ctx:
        return _fail("mes_context 为空")

    if part_no.strip():
        ctx.setdefault("part_no", part_no.strip())
    if abnormal_reason.strip():
        ctx.setdefault("abnormal_reason", abnormal_reason.strip())

    if not _g(ctx.get("part_no")):
        return _fail("缺少料号 part_no")
    if not _g(ctx.get("abnormal_reason")) and not _g(ctx.get("problem_desc")):
        return _fail("缺少异常说明 abnormal_reason")

    part = _g(ctx.get("part_no"))
    abnormal = _g(ctx.get("abnormal_reason")) or _g(ctx.get("problem_desc"))
    brief = build_d4_brief(ctx)
    _refresh_mes_d2_d3(ctx, part, abnormal)
    skeleton = build_report_skeleton(ctx, brief)
    d4_context = {**brief, "report_skeleton": skeleton}
    warnings: list[str] = []
    if not brief.get("matched_rule_ids"):
        if brief.get("rules_version") == "fallback":
            warnings.append(
                "规则库未加载：请重新导入 8d_report_generator.yml，"
                "或粘贴 dify/code_nodes/build_d4_context.dify.py（勿粘贴未注入的源文件）"
            )
        else:
            warnings.append("未命中专用不良规则，已使用默认4M1E模板")
    if _g(brief.get("process_chain", {}).get("occurrence")) == "待确认":
        warnings.append("MES 未提供发生工序，Why 分析需人工补充")

    message = "成功" if not warnings else "；".join(warnings)
    return {
        "d4_context": d4_context,
        "d4_context_json": _json_str(brief),
        "report_skeleton_json": _json_str(skeleton),
        "message": message,
    }
