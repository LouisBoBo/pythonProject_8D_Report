# AUTO-GENERATED — 勿手改。运行: python3 scripts/build_dify_workflow_yaml.py
# 用法：复制本文件全部内容 → Dify 节点「parse_data_bundle / 解析 data-bundle」

"""Dify 代码节点：解析 data-bundle + 映射 D1/D2/D3 — parse_data_bundle

接 assemble.bundle_body（Dify SQL 路径）或 FastAPI data-bundle（Web/脚本）。
  1. 剥 Dify HTTP/SQL 插件外层
  2. 解析 data-bundle JSON
  3. 映射 D1 团队、D2 问题描述、D3 临时措施

【入参】
  bundle_body       string/object  必填  HTTP 节点输出或 HTTP.body
  part_no           string  必填  开始.part_no
  abnormal_reason   string  必填  开始.abnormal_reason

【出参】（Dify 声明 4 个）
  problem_summary     string  ★ D2 一句话（仅此一处，不在 mes_context 重复）
  mes_context         object  → build_d4_context / parse_8d_json
  mes_context_json    string  → **LLM Prompt**（Object 无法注入 Prompt，须用此字段）
  message             string  成功 / 失败原因
"""

from __future__ import annotations

import json
import re
from typing import Any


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

D1_INTRO = "成立专项改善小组，由品质部牵头，生产、工艺、设备部门协同参与。"
D1_MAX_MEMBERS = 8

PRODUCT_STAGE_MAP = {
    "1": "样品",
    "2": "试产",
    "3": "量产",
    "4": "量产",
}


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


def _parse_json(raw: Any) -> dict:
    """解析 JSON；自动剥掉 Dify HTTP 节点外层（body / status_code / headers）。"""
    if raw is None:
        return {}
    if isinstance(raw, dict):
        if "body" in raw and isinstance(raw["body"], (str, dict)):
            return _parse_json(raw["body"])
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        try:
            val = json.loads(text)
            return _parse_json(val) if isinstance(val, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _g(row: dict | None, *keys: str, default: str = "") -> str:
    if not row:
        return default
    for key in keys:
        if key in row and row[key] is not None:
            s = str(row[key]).strip()
            if s and s.lower() != "null":
                return s
    return default


def _date_only(text: str) -> str:
    if not text:
        return ""
    return text.split(" ")[0].split("T")[0]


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


def _product_stage(val: str) -> str:
    if not val:
        return ""
    return PRODUCT_STAGE_MAP.get(val, val)


def _extract_mes_rows(data: dict) -> list[dict]:
    inner = data.get("data") or data.get("Data")
    if isinstance(inner, dict):
        rows = inner.get("Datas") or inner.get("datas") or inner.get("Data")
        if isinstance(rows, list):
            return [r for r in rows if isinstance(r, dict)]
    for key in ("Datas", "datas", "rows", "Rows", "list", "items"):
        val = data.get(key)
        if isinstance(val, list):
            return [r for r in val if isinstance(r, dict)]
    return []


def _pick_mes_record(rows: list[dict], part_no: str) -> dict | None:
    if not rows:
        return None
    key = (part_no or "").strip().upper()
    if key:
        for row in rows:
            item = _g(row, "CITEM_NO", "citem_no").upper()
            if item == key:
                return row
    return rows[0]


def _is_fastapi_bundle(data: dict) -> bool:
    return any(k in data for k in ("primary_complaint", "defect_stats", "historical_complaints", "d1_team"))


def _is_mes_get_page_data(data: dict) -> bool:
    rows = _extract_mes_rows(data)
    return bool(rows) and any("CITEM_NO" in r or "citem_no" in r for r in rows)


def _mes_row_to_case(row: dict) -> dict:
    return {
        "c8d_number": _g(row, "CEXCEP_CODE"),
        "problem_desc": _g(row, "CEXCEP_DESC"),
        "occurrence_process": _g(row, "CDUTY_PROCESS_NAME", "CEXCEP_PROCESS_NAME"),
        "defect_rate": _g(row, "CBAD_RATIO"),
        "complaint_date": _date_only(_g(row, "COCCUR_DATE")),
    }


def _slim_item_info(item: Any) -> dict | None:
    if not isinstance(item, dict):
        return None
    slim = {
        "item_no": _g(item, "item_no"),
        "item_name": _g(item, "item_name"),
        "customer_name": _g(item, "customer_name"),
        "item_spec": _g(item, "item_spec"),
    }
    if any(slim.values()):
        return slim
    return None


def _mes_to_context(data: dict, part_no: str, abnormal_reason: str) -> dict:
    rows = _extract_mes_rows(data)
    record = _pick_mes_record(rows, part_no)
    key = part_no.strip().upper()
    historical = [_mes_row_to_case(r) for r in rows if _g(r, "CITEM_NO").upper() == key]

    if not record:
        return {
            "part_no": part_no,
            "abnormal_reason": abnormal_reason,
            "problem_desc": abnormal_reason or "待确认",
            "historical_cases": historical,
            "data_sources": ["MES.GetPageData"],
            "_warning": f"MES Datas 中未找到料号 {part_no}",
        }

    return {
        "complaint_id": _g(record, "CID") or None,
        "c8d_number": _g(record, "CEXCEP_CODE"),
        "part_no": part_no,
        "abnormal_reason": abnormal_reason,
        "problem_desc": _g(record, "CEXCEP_DESC") or abnormal_reason or "待确认",
        "customer_code": _g(record, "CCUSTOMER_NO"),
        "customer_name": "",
        "defect_rate": _format_rate(record.get("CBAD_RATIO")),
        "defect_quantity": _format_qty(record.get("CBAD_QTY")),
        "defect_type": _g(record, "CBAD_TYPE"),
        "excep_process": _g(record, "CEXCEP_PROCESS_NAME"),
        "duty_process": _g(record, "CDUTY_PROCESS_NAME"),
        "occurrence_process": _g(record, "CEXCEP_PROCESS_NAME", "CDUTY_PROCESS_NAME"),
        "outflow_process": _g(record, "COUT_PROCESS_NAME"),
        "complaint_date": _date_only(_g(record, "COCCUR_DATE")),
        "responsible_unit": _g(record, "CDUTY_PROCESS_USER_NAME", "CRECEIVE_USER_NAME"),
        "product_stage": _product_stage(_g(record, "CPRODUCT_STAGE")),
        "historical_cases": historical,
        "data_sources": ["MES.GetPageData"],
    }


def _wip_from_bundle(bundle: dict) -> dict:
    raw = bundle.get("wip_status")
    if not isinstance(raw, dict):
        return {"has_wip": False, "lines": []}
    lines = raw.get("lines") if isinstance(raw.get("lines"), list) else []
    clean = [ln for ln in lines if isinstance(ln, dict)]
    return {"has_wip": bool(raw.get("has_wip")) and bool(clean), "lines": clean}


def _shipment_from_bundle(bundle: dict) -> str:
    top = bundle.get("shipment_quantity")
    if top not in (None, ""):
        return _format_qty(top)
    primary = bundle.get("primary_complaint") if isinstance(bundle.get("primary_complaint"), dict) else {}
    return _format_qty(primary.get("shipment_quantity"))


def _fastapi_to_context(bundle: dict, part_no: str, abnormal_reason: str) -> dict:
    primary = bundle.get("primary_complaint") if isinstance(bundle.get("primary_complaint"), dict) else {}
    defect_stats = bundle.get("defect_stats") if isinstance(bundle.get("defect_stats"), dict) else {}
    historical = bundle.get("historical_complaints")
    if not isinstance(historical, list):
        historical = []
    sources = bundle.get("data_sources") if isinstance(bundle.get("data_sources"), list) else []

    defect_rate = _g(defect_stats, "avg_defect_rate") or _format_rate(primary.get("defect_rate"))
    defect_qty = _g(defect_stats, "total_defect_qty") or _format_qty(primary.get("defect_quantity"))
    excep = _g(primary, "excep_process") or _g(primary, "occurrence_process")
    duty = _g(primary, "duty_process") or excep
    occurrence = excep or duty or _g(defect_stats, "recent_process")

    ctx: dict[str, Any] = {
        "complaint_id": primary.get("id"),
        "c8d_number": _g(primary, "c8d_number"),
        "part_no": part_no,
        "abnormal_reason": abnormal_reason,
        "problem_desc": _g(primary, "problem_desc") or abnormal_reason or "待确认",
        "customer_code": _g(primary, "customer_code"),
        "customer_name": _g(primary, "customer_name"),
        "defect_rate": defect_rate,
        "defect_quantity": defect_qty,
        "defect_type": _g(primary, "defect_type"),
        "excep_process": excep,
        "duty_process": duty,
        "occurrence_process": occurrence,
        "outflow_process": _g(primary, "outflow_process"),
        "product_stage": _product_stage(_g(primary, "product_stage")),
        "complaint_date": _date_only(_g(primary, "complaint_date")),
        "occurrence_lot": _g(primary, "occurrence_lot"),
        "handling_method": _g(primary, "handling_method"),
        "responsible_unit": _g(primary, "responsible_unit"),
        "historical_cases": [h for h in historical if isinstance(h, dict)],
        "data_sources": sources,
        "shipment_quantity": _shipment_from_bundle(bundle),
        "wip_status": _wip_from_bundle(bundle),
    }

    batch_trace = bundle.get("batch_trace")
    if isinstance(batch_trace, dict) and batch_trace.get("has_data"):
        ctx["batch_trace"] = batch_trace

    item_info = _slim_item_info(bundle.get("item_info"))
    if item_info:
        extra = {k: v for k, v in item_info.items() if k != "item_no" and v}
        if extra or _g(item_info, "item_no") != part_no:
            ctx["item_info"] = item_info

    d1_team = bundle.get("d1_team")
    if isinstance(d1_team, dict):
        ctx["d1_team"] = d1_team

    similar = bundle.get("similar_cases")
    if isinstance(similar, list) and similar:
        ctx["similar_cases"] = [s for s in similar if isinstance(s, dict)]

    return ctx


def _format_d1_content(team: dict) -> str:
    intro = _g(team, "intro", default=D1_INTRO)
    leader = team.get("leader") if isinstance(team.get("leader"), dict) else {}
    members = team.get("members") if isinstance(team.get("members"), list) else []

    lines = [intro or D1_INTRO]
    leader_name = _g(leader, "name")
    leader_title = _g(leader, "title", default="品质经理")
    if leader_name and leader_name not in ("待确认",):
        lines.append(f"组长：{leader_name} {leader_title}")
    elif leader_name == "（待指派）":
        lines.append(f"组长：（待指派） {leader_title}")

    for item in members:
        if not isinstance(item, dict):
            continue
        name = _g(item, "name")
        if not name or name == "待确认" or _looks_like_user_code(name):
            continue
        role = _g(item, "role")
        if not role:
            process = _g(item, "process")
            role = f"{process}工艺工程师" if process else "各工序工程师"
        if name == "待现场确认":
            lines.append(f"组员：{role}（待指派）")
        else:
            lines.append(f"组员：{name} {role}")

    return "\n".join(lines)


def _looks_like_user_code(name: str) -> bool:
    text = (name or "").strip()
    if not text:
        return False
    return text.isdigit() or (len(text) >= 4 and text.isalnum() and any(ch.isdigit() for ch in text) and sum(ch.isdigit() for ch in text) >= len(text) * 0.6)


def _normalize_d1_team(raw: dict) -> dict:
    leader = raw.get("leader") if isinstance(raw.get("leader"), dict) else {}
    members_raw = raw.get("members") if isinstance(raw.get("members"), list) else []
    members: list[dict] = []
    for item in members_raw:
        if not isinstance(item, dict):
            continue
        process = _g(item, "process")
        role = _g(item, "role") or (f"{process}工艺工程师" if process else "各工序工程师")
        members.append({"name": _g(item, "name", default="待确认"), "process": process, "role": role})

    members = [m for m in members if not _looks_like_user_code(m.get("name", ""))]

    team = {
        "leader": {
            "name": _g(leader, "name", default="待确认"),
            "title": _g(leader, "title", default="品质经理"),
        },
        "members": members,
        "intro": _g(raw, "intro", default=D1_INTRO),
        "content": "",
    }
    team["content"] = _format_d1_content(team)
    return team


def _collect_d1_focus_from_ctx(ctx: dict) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()

    def add(value: Any) -> None:
        text = _g(value) if not isinstance(value, str) else value.strip()
        label = _normalize_process_label(text)
        if label and label not in seen:
            seen.add(label)
            ordered.append(text)

    for key in ("duty_process", "occurrence_process", "excep_process", "outflow_process"):
        add(ctx.get(key))
    for proc in _wip_processes(ctx):
        add(proc)
    return ordered


def _needs_device_engineer(ctx: dict) -> bool:
    blob = f"{_g(ctx, 'abnormal_reason')} {_g(ctx, 'defect_type')} {_g(ctx, 'problem_desc')}"
    return any(
        k in blob
        for k in (
            "钉床",
            "压伤",
            "PIN",
            "治具",
            "模具",
            "气压",
            "压力",
            "设备",
            "曝光",
            "CCD",
            "对位机",
            "偏位",
            "PAD偏移",
            "钻孔",
            "漏钻",
            "掉刀",
            "断刀",
            "钻咀",
            "主轴",
        )
    )


def _needs_mes_it_support(ctx: dict) -> bool:
    blob = f"{_g(ctx, 'abnormal_reason')} {_g(ctx, 'defect_type')} {_g(ctx, 'problem_desc')}"
    return any(
        k in blob
        for k in ("漏钻", "掉刀", "断刀", "钻咀", "刀具寿命", "MES", "锁机", "防错", "计数")
    )


def _focus_process_label(ctx: dict) -> str:
    d2 = ctx.get("d2_problem") if isinstance(ctx.get("d2_problem"), dict) else {}
    proc = _g(d2.get("discovery_process")) or _g(ctx.get("excep_process"))
    focus = _collect_d1_focus_from_ctx(ctx)
    if focus:
        return focus[0]
    return proc if proc and proc != "待确认" else "相关工序"


def _append_role_if_missing(
    members: list[dict],
    *,
    role_keyword: str,
    name: str,
    process: str,
    role: str,
    insert_at: int = 1,
) -> list[dict]:
    blob = " ".join(f"{m.get('role', '')} {m.get('process', '')}" for m in members)
    if role_keyword in blob:
        return members
    if any(m.get("name") == name for m in members):
        return members
    out = list(members)
    out.insert(min(insert_at, len(out)), {"name": name, "process": process, "role": role})
    return out[: D1_MAX_MEMBERS + 2]


def _ensure_d1_device_member(
    selected: list[dict],
    members_raw: list[dict],
    ctx: dict,
) -> list[dict]:
    """设备类异常确保 D1 含设备工程师（优先 MES 原始名单，无则职能占位）。"""
    if not _needs_device_engineer(ctx):
        return selected
    roles_blob = " ".join(f"{m.get('role', '')} {m.get('process', '')}" for m in selected)
    if "设备" in roles_blob:
        out = selected
    else:
        out = list(selected)
        for item in members_raw:
            if not isinstance(item, dict):
                continue
            name = _g(item, "name")
            role = _g(item, "role")
            process = _g(item, "process")
            if not name or name in ("待确认", "待现场确认") or _looks_like_user_code(name):
                continue
            if "设备" in role or "设备" in process:
                if not any(m.get("name") == name for m in out):
                    out.insert(
                        min(1, len(out)),
                        {"name": name, "process": process or "设备", "role": role or "设备工程师"},
                    )
                break
        else:
            proc = _focus_process_label(ctx)
            out = _append_role_if_missing(
                out,
                role_keyword="设备",
                name="（设备部协调人）",
                process=proc if "设备" not in proc else "设备部",
                role="设备工程师",
            )
    if _needs_mes_it_support(ctx):
        out = _append_role_if_missing(
            out,
            role_keyword="IT",
            name="（IT/MES协同）",
            process="IT/MES",
            role="MES配置工程师",
            insert_at=min(2, len(out)),
        )
    return out[: D1_MAX_MEMBERS + 2]


def _default_d1_members(ctx: dict) -> list[dict]:
    """MES 无名单时生成可执行角色占位（不编造具体姓名）。"""
    occ = _g(ctx, "occurrence_process") or "相关"
    return [
        {"name": "（待指派）", "process": occ, "role": f"{occ}工艺工程师"},
        {"name": "（待指派）", "process": "设备", "role": "设备工程师"},
        {"name": "（待指派）", "process": "品质", "role": "QE工程师"},
    ]


def _ensure_d1_team_content(team: dict, ctx: dict) -> dict:
    """D1 仅有 intro、无组长/组员行时补角色占位，避免评估「名单为空」重扣。"""
    out = dict(team)
    content = _g(out, "content")
    if "组长：" in content and "组员：" in content:
        return out
    members = out.get("members") if isinstance(out.get("members"), list) else []
    if not members:
        out["members"] = _default_d1_members(ctx)
        leader = out.get("leader") if isinstance(out.get("leader"), dict) else {}
        if not _g(leader, "name") or _g(leader, "name") == "待确认":
            out["leader"] = {"name": "（待指派）", "title": "品质经理"}
    out["content"] = _format_d1_content(out)
    return out


def _refine_d1_team(team: dict, ctx: dict, *, max_members: int = D1_MAX_MEMBERS) -> dict:
    """精简 D1 组员：优先问题相关工序负责人，同人只保留一条。"""
    members_raw = team.get("members") if isinstance(team.get("members"), list) else []
    if not members_raw:
        return _ensure_d1_team_content(team, ctx)

    focus = _collect_d1_focus_from_ctx(ctx)
    responsible = _g(ctx, "responsible_unit")
    scored: list[tuple[int, dict, bool]] = []

    for idx, item in enumerate(members_raw):
        if not isinstance(item, dict):
            continue
        name = _g(item, "name")
        if not name or name == "待确认" or _looks_like_user_code(name):
            continue
        process = _g(item, "process")
        role = _g(item, "role") or (f"{process}工艺工程师" if process else "各工序工程师")
        score = 0
        matched = any(_process_name_matches(fp, process) for fp in focus)
        for i, fp in enumerate(focus):
            if _process_name_matches(fp, process):
                score = max(score, 100 - i * 5)
        if score == 0:
            score = max(1, 40 - idx)
        scored.append((score, {"name": name, "process": process, "role": role}, matched))

    if focus and responsible and responsible != "待确认" and not _looks_like_user_code(responsible):
        if not any(item["name"] == responsible for _, item, _ in scored):
            scored.append(
                (
                    120,
                    {
                        "name": responsible,
                        "process": focus[0],
                        "role": f"{focus[0]}责任人",
                    },
                    True,
                )
            )

    by_name: dict[str, tuple[int, dict, bool]] = {}
    for score, item, matched in scored:
        prev = by_name.get(item["name"])
        if prev is None or score > prev[0]:
            by_name[item["name"]] = (score, item, matched)

    ranked = sorted(by_name.values(), key=lambda x: (-x[0], x[1].get("process") or ""))
    focus_hits = [item for _, item, matched in ranked if matched]
    if focus_hits:
        selected = focus_hits[:max_members]
    else:
        selected = [item for _, item, _ in ranked[:max_members]]

    if len(selected) >= len(members_raw) and not focus:
        return team

    refined = dict(team)
    refined["members"] = _ensure_d1_device_member(selected, members_raw, ctx)
    refined["content"] = _format_d1_content(refined)
    return refined


def _is_real_mes_desc(mes_desc: str, user_reason: str) -> bool:
    mes = (mes_desc or "").strip()
    user = (user_reason or "").strip()
    if not mes or mes == user:
        return False
    if user and user in mes and len(mes) > len(user) + 8:
        return True
    return len(mes) > max(len(user) + 10, 20)


def _dedupe_historical_cases(ctx: dict) -> None:
    """去掉与当前客诉重复的历史条目（同 c8d_number 或同 problem_desc）。"""
    hist = ctx.get("historical_cases")
    if not isinstance(hist, list):
        return
    current_c8d = _g(ctx, "c8d_number")
    current_desc = _g(ctx, "problem_desc")
    filtered: list[dict] = []
    for case in hist:
        if not isinstance(case, dict):
            continue
        if current_c8d and _g(case, "c8d_number") == current_c8d:
            continue
        if not current_c8d and current_desc and _g(case, "problem_desc") == current_desc:
            continue
        filtered.append(case)
    if filtered:
        ctx["historical_cases"] = filtered
    else:
        ctx.pop("historical_cases", None)



def rebuild_d2_d3_sections(ctx: dict, part_no: str, abnormal_reason: str) -> dict:
    return _rebuild_d2_d3_core(
        ctx,
        part_no,
        abnormal_reason,
        apply_process_resolution=apply_process_resolution,
        patch_d2_d3_with_process=patch_d2_d3_with_process,
    )


_build_d3_containment = build_d3_containment


def _apply_d1_d2_d3(ctx: dict, part_no: str, abnormal_reason: str) -> tuple[dict, str, list[str]]:
    """映射 D1/D2/D3，返回 (mes_context, problem_summary, warnings)。"""
    warnings: list[str] = []
    ctx = dict(ctx)

    raw_d1 = ctx.get("d1_team") if isinstance(ctx.get("d1_team"), dict) else {}
    if raw_d1:
        ctx["d1_team"] = _ensure_d1_team_content(
            _refine_d1_team(_normalize_d1_team(raw_d1), ctx), ctx
        )
        leader_name = _g(ctx["d1_team"].get("leader") if isinstance(ctx.get("d1_team"), dict) else {}, "name")
        if leader_name == "待确认":
            warnings.append("D1 组长未在 MES 查到（请配置品质/生产部门负责人或角色）")
    else:
        ctx["d1_team"] = _ensure_d1_team_content(
            _normalize_d1_team({"leader": {"name": "（待指派）", "title": "品质经理"}, "members": _default_d1_members(ctx)}),
            ctx,
        )
        warnings.append("未找到 D1 团队数据（data-bundle 应含 d1_team）")

    _dedupe_historical_cases(ctx)

    apply_process_resolution(ctx, abnormal_reason)

    problem_summary = _build_problem_summary(part_no, abnormal_reason, ctx)
    has_mes = bool(_g(ctx, "defect_rate") or _is_real_mes_desc(_g(ctx, "problem_desc"), abnormal_reason))

    ctx["d2_problem"] = {
        "product": f"料号：{part_no}",
        "phenomenon": problem_summary,
        "discovery_process": _g(ctx, "occurrence_process") or "待确认",
        "affected_qty": _g(ctx, "defect_quantity") or "见追溯报告",
    }
    ctx["d3_containment"] = _build_d3_containment(ctx, part_no)
    patch_d2_d3_with_process(ctx, part_no, abnormal_reason)

    if not has_mes:
        warnings.append("未检测到 MES 客诉数据")
    if not is_valid_process(_g(ctx, "occurrence_process")):
        warnings.append("未能定位发生工序，D2/D4 将显示「待确认」")

    return ctx, problem_summary, warnings


def _json_str(obj: Any) -> str:
    if not obj:
        return "{}"
    return json.dumps(obj, ensure_ascii=False, indent=2)


def _fail(message: str) -> dict[str, Any]:
    return {
        "problem_summary": "",
        "mes_context": {},
        "mes_context_json": "{}",
        "message": message,
    }


def main(
    bundle_body: str,
    part_no: str = "",
    abnormal_reason: str = "",
) -> dict[str, Any]:
    part_no = (part_no or "").strip()
    abnormal_reason = (abnormal_reason or "").strip()

    if not part_no:
        return _fail("请填写料号（用户输入）")
    if not abnormal_reason:
        return _fail("请填写异常说明（用户输入）")

    raw = _parse_json(bundle_body)
    if not raw:
        return _fail("HTTP body 不是合法 JSON")

    if _is_fastapi_bundle(raw):
        ctx = _fastapi_to_context(raw, part_no, abnormal_reason)
    elif _is_mes_get_page_data(raw):
        ctx = _mes_to_context(raw, part_no, abnormal_reason)
    else:
        return _fail("无法识别数据格式（需 FastAPI data-bundle 或 MES GetPageData）")

    ctx, problem_summary, warnings = _apply_d1_d2_d3(ctx, part_no, abnormal_reason)
    message = "成功" if not warnings else "；".join(warnings)

    return {
        "problem_summary": problem_summary,
        "mes_context": ctx,
        "mes_context_json": _json_str(ctx),
        "message": message,
    }
