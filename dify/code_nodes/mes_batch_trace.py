"""批次追溯：按 occurrence_lot + occurrence_process 从 MES 原始行筛出结构化证据。"""

from __future__ import annotations

from typing import Any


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
    "CCD",
    "传送速度",
    "喷淋",
    "减铜",
    "PH",
    "主轴",
    "涨缩",
    "夹具",
    "钻咀",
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
