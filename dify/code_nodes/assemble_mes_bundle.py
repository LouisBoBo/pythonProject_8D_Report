"""Dify 代码节点：组装 SQL 查询结果为 data-bundle — assemble_mes_bundle

【入参】

  sql_one_shot_result  ← 1 个 SQL 插件执行 compose.sql_one_shot 的整段输出（推荐）

  part_no / abnormal_reason 必填

【出参】
  bundle_body   string  → parse_data_bundle.bundle_body
  message       string
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

D1_INTRO = "成立专项改善小组，由品质部牵头，生产、工艺、设备部门协同参与。"
D1_MAX_MEMBERS = 8


def _parse_json(raw: Any) -> Any:
    if raw is None:
        return None
    if isinstance(raw, (list, dict)):
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return None
    return None


def _unwrap_sql_plugin_payload(raw: Any) -> Any:
    """剥掉 rookie_text2data 等插件外层，直到拿到行列表或单行 dict。

    支持格式：
      - [{\"result\": [...], \"status\": \"success\"}]
      - {\"json\": [{\"result\": [...]}]}
      - {\"text\": \"\", \"files\": [], \"json\": [...]}  ← rookie_text2data 完整输出
      - {\"result\": [...]} / {\"rows\": [...]} / [{...}, {...}]
    """
    data = _parse_json(raw)
    if data is None:
        return None

    if isinstance(data, dict):
        if isinstance(data.get("json"), list):
            return _unwrap_sql_plugin_payload(data["json"])
        for key in ("result", "rows", "data", "records", "items", "Datas", "datas"):
            val = data.get(key)
            if isinstance(val, list):
                return val
        return data

    if isinstance(data, list):
        if not data:
            return []
        first = data[0]
        if isinstance(first, dict) and isinstance(first.get("result"), list):
            merged: list[Any] = []
            for block in data:
                if isinstance(block, dict) and isinstance(block.get("result"), list):
                    merged.extend(block["result"])
            return merged
        return data

    return data


def _extract_rows(raw: Any) -> list[dict]:
    """兼容 rookie_text2data / 常见 SQL 插件返回格式。"""
    payload = _unwrap_sql_plugin_payload(raw)
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    if isinstance(payload, dict):
        if isinstance(payload.get("result"), list):
            return [r for r in payload["result"] if isinstance(r, dict)]
        return [payload]
    return []


def _col(row: dict, name: str) -> Any:
    for key in (name, name.upper(), name.lower()):
        if key in row:
            return row[key]
    return None


def _parse_json_column(val: Any) -> list[dict]:
    if val is None:
        return []
    if isinstance(val, list):
        return [r for r in val if isinstance(r, dict)]
    text = str(val).strip()
    if not text or text.lower() == "null":
        return []
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return []
    if isinstance(parsed, list):
        return [r for r in parsed if isinstance(r, dict)]
    if isinstance(parsed, dict):
        return [parsed]
    return []


def _from_one_shot(raw: Any) -> tuple[list, list, list, list, list, list]:
    rows = _extract_rows(raw)
    if not rows:
        return [], [], [], [], [], []
    row = rows[0]
    return (
        _parse_json_column(_col(row, "complaints")),
        _parse_json_column(_col(row, "item_info")),
        _parse_json_column(_col(row, "wip")),
        _parse_json_column(_col(row, "d1_leader")),
        _parse_json_column(_col(row, "d1_process")),
        _parse_json_column(_col(row, "d1_device")),
    )


def _norm_val(val: Any) -> Any:
    if isinstance(val, (datetime, date)):
        return val.isoformat(sep=" ", timespec="seconds") if isinstance(val, datetime) else val.isoformat()
    if isinstance(val, Decimal):
        return float(val)
    return val


def _norm_row(row: dict) -> dict:
    return {str(k): _norm_val(v) for k, v in row.items() if v is not None}


def _g(row: dict | None, *keys: str, default: str = "") -> str:
    if not row:
        return default
    for key in keys:
        for variant in (key, key.lower(), key.upper()):
            if variant in row and row[variant] is not None:
                s = str(row[variant]).strip()
                if s and s.lower() != "null":
                    return s
    return default


def _parse_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(str(val).replace("%", "").strip())
    except (TypeError, ValueError):
        return None


def _format_rate(val: Any) -> str:
    f = _parse_float(val)
    if f is None:
        s = str(val or "").strip()
        return s if s else ""
    return f"{f:.2f}%"


def _format_qty(val: Any) -> str:
    f = _parse_float(val)
    if f is None:
        return str(val or "").strip()
    if f == int(f):
        return str(int(f))
    return str(f)


def _is_real_name(name: str) -> bool:
    if not name or name in ("待确认", "待现场确认", "（待指派）"):
        return False
    if len(name) <= 2 and name.isascii() and name.isupper():
        return False
    return True


def _pick_primary(complaints: list[dict], abnormal_reason: str) -> dict | None:
    if not complaints:
        return None
    reason_lower = (abnormal_reason or "").lower()
    scored: list[tuple[int, dict]] = []
    for c in complaints:
        score = 0
        desc = _g(c, "problem_desc").lower()
        if reason_lower and reason_lower in desc:
            score += 12
        for token in re.split(r"[/、，,\s]+", reason_lower):
            if len(token) >= 2 and token in desc:
                score += 3
        proc = _g(c, "occurrence_process") or _g(c, "excep_process") or _g(c, "duty_process")
        if proc and proc in (abnormal_reason or ""):
            score += 8
        if _g(c, "complaint_date"):
            score += 1
        scored.append((score, c))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[0][1]


def _to_primary_complaint(row: dict) -> dict:
    return {
        "id": row.get("id"),
        "c8d_number": _g(row, "c8d_number"),
        "part_no": _g(row, "part_no"),
        "customer_code": _g(row, "customer_code"),
        "customer_name": _g(row, "customer_name"),
        "defect_rate": _parse_float(row.get("defect_rate")),
        "defect_quantity": _parse_float(row.get("defect_quantity")),
        "defect_type": _g(row, "defect_type"),
        "shipment_quantity": _parse_float(row.get("shipment_quantity")),
        "excep_process": _g(row, "excep_process"),
        "duty_process": _g(row, "duty_process"),
        "occurrence_process": _g(row, "occurrence_process") or _g(row, "excep_process") or _g(row, "duty_process"),
        "outflow_process": _g(row, "outflow_process"),
        "problem_desc": _g(row, "problem_desc"),
        "complaint_date": _g(row, "complaint_date"),
        "occurrence_lot": _g(row, "occurrence_lot"),
        "responsible_unit": _g(row, "responsible_person"),
        "product_stage": _g(row, "product_stage"),
    }


def _historical_cases(complaints: list[dict], limit: int = 10) -> list[dict]:
    out: list[dict] = []
    for row in complaints[:limit]:
        out.append({
            "c8d_number": _g(row, "c8d_number"),
            "problem_desc": _g(row, "problem_desc"),
            "occurrence_process": _g(row, "occurrence_process") or _g(row, "duty_process"),
            "defect_rate": _format_rate(row.get("defect_rate")),
            "complaint_date": _g(row, "complaint_date").split("T")[0].split(" ")[0],
        })
    return out


def _defect_stats(complaints: list[dict], primary: dict | None) -> dict:
    if not complaints:
        rate = primary.get("defect_rate") if primary else None
        return {
            "avg_defect_rate": _format_rate(rate) if rate is not None else "0.00%",
            "total_defect_qty": _format_qty(primary.get("defect_quantity")) if primary else "",
            "recent_process": _g(primary, "occurrence_process") if primary else "",
            "complaint_count": 1 if primary else 0,
        }
    rates = [_parse_float(c.get("defect_rate")) for c in complaints]
    rates = [r for r in rates if r is not None]
    qtys = [_parse_float(c.get("defect_quantity")) for c in complaints]
    qtys = [q for q in qtys if q is not None]
    avg = sum(rates) / len(rates) if rates else 0.0
    total = sum(qtys) if qtys else 0
    return {
        "avg_defect_rate": f"{avg:.2f}%",
        "total_defect_qty": str(int(total)) if total else "",
        "recent_process": _g(primary, "occurrence_process") or _g(primary, "excep_process") or _g(primary, "duty_process")
        if primary
        else (_g(complaints[0], "occurrence_process") or _g(complaints[0], "duty_process")),
        "complaint_count": len(complaints),
    }


def _wip_status(rows: list[dict]) -> dict:
    lines: list[dict] = []
    for row in rows:
        process = _g(row, "process_name")
        if not process:
            continue
        lines.append({
            "wip_no": _g(row, "wip_no"),
            "process": process,
            "qty": _format_qty(row.get("qty")),
        })
    return {"has_wip": bool(lines), "lines": lines[:10]}


def _focus_processes(primary: dict | None, wip_rows: list[dict]) -> list[str]:
    focus: list[str] = []
    if primary:
        for key in ("duty_process", "occurrence_process", "excep_process", "outflow_process"):
            val = _g(primary, key)
            if val and val not in focus:
                focus.append(val)
        resp = _g(primary, "responsible_unit")
        if resp and _is_real_name(resp):
            pass
    for row in wip_rows:
        proc = _g(row, "process_name")
        if proc and proc not in focus:
            focus.append(proc)
    return focus


def _score_member(process_name: str, focus: list[str], idx: int) -> int:
    score = max(0, 50 - idx)
    for i, fp in enumerate(focus):
        if not fp:
            continue
        if fp in process_name or process_name in fp:
            score += 100 - i * 5
            break
    return score


def _build_d1_team(
    leader_rows: list[dict],
    process_rows: list[dict],
    device_rows: list[dict],
    *,
    focus: list[str],
    responsible: str,
    part_no: str,
) -> dict:
    leader_name = _g(leader_rows[0], "leader_name") if leader_rows else ""
    leader_title = _g(leader_rows[0], "leader_title", default="品质经理") if leader_rows else "品质经理"
    if not _is_real_name(leader_name):
        leader_name = "待确认"

    seen: set[tuple[str, str]] = set()
    scored: list[tuple[int, dict]] = []
    for idx, row in enumerate(process_rows):
        process = _g(row, "process_name")
        owner = _g(row, "owner_name")
        if not process or not _is_real_name(owner):
            continue
        key = (process, owner)
        if key in seen:
            continue
        seen.add(key)
        bonus = 30 if responsible and responsible in owner else 0
        score = _score_member(process, focus, idx) + bonus
        scored.append((
            score,
            {"name": owner, "process": process, "role": f"{process}工艺工程师"},
        ))

    scored.sort(key=lambda x: x[0], reverse=True)
    members = [m for _, m in scored[:D1_MAX_MEMBERS]]

    if device_rows:
        dev = _g(device_rows[0], "owner_name")
        if _is_real_name(dev) and not any(m["name"] == dev for m in members):
            members.insert(min(1, len(members)), {
                "name": dev,
                "process": "设备",
                "role": "设备工程师",
            })
            members = members[:D1_MAX_MEMBERS]

    content_lines = [D1_INTRO]
    if leader_name and leader_name != "待确认":
        content_lines.append(f"组长：{leader_name} {leader_title}")
    for m in members:
        content_lines.append(f"组员：{m['name']} {m['role']}")

    return {
        "part_no": part_no,
        "intro": D1_INTRO,
        "leader": {"name": leader_name, "title": leader_title},
        "members": members,
        "content": "\n".join(content_lines),
        "data_sources": ["TBL_QM_CC_EXCEPTION", "TBL_SFC_WIP", "VW_MI_PROCESS_GENERAL"],
        "is_mock": False,
    }


def _fail(message: str) -> dict[str, Any]:
    return {"bundle_body": "{}", "message": message}


def main(
    part_no: str = "",
    abnormal_reason: str = "",
    sql_one_shot_result: Any = None,
) -> dict[str, Any]:
    part_no = (part_no or "").strip()
    abnormal_reason = (abnormal_reason or "").strip()

    if not part_no:
        return _fail("请填写料号")
    if not abnormal_reason:
        return _fail("请填写异常说明")
    if sql_one_shot_result is None or sql_one_shot_result == "":
        return _fail("请绑定 SQL 插件输出到 sql_one_shot_result")

    c_raw, i_raw, w_raw, l_raw, p_raw, d_raw = _from_one_shot(sql_one_shot_result)

    complaints = [_norm_row(r) for r in c_raw]
    if not complaints:
        return _fail("客诉 SQL 无结果（请检查料号与 TBL_QM_CC_EXCEPTION）")

    items = [_norm_row(r) for r in i_raw]
    wip_rows = [_norm_row(r) for r in w_raw]
    leader_rows = [_norm_row(r) for r in l_raw]
    process_rows = [_norm_row(r) for r in p_raw]
    device_rows = [_norm_row(r) for r in d_raw]

    primary_row = _pick_primary(complaints, abnormal_reason)
    primary = _to_primary_complaint(primary_row) if primary_row else None

    item_info: dict | None = None
    if items:
        row = items[0]
        item_info = {
            "item_no": _g(row, "item_no") or part_no,
            "item_name": _g(row, "item_name"),
            "item_spec": _g(row, "item_spec"),
            "customer_name": _g(row, "customer_name"),
        }
        if not primary.get("customer_name") and item_info["customer_name"]:
            primary["customer_name"] = item_info["customer_name"]

    wip = _wip_status(wip_rows)
    focus = _focus_processes(primary_row, wip_rows)
    d1_team = _build_d1_team(
        leader_rows,
        process_rows,
        device_rows,
        focus=focus,
        responsible=_g(primary, "responsible_unit") if primary else "",
        part_no=part_no,
    )

    ship_qty = primary.get("shipment_quantity") if primary else None
    shipment_text = _format_qty(ship_qty) if ship_qty else ""

    bundle = {
        "part_no": part_no,
        "abnormal_reason": abnormal_reason,
        "primary_complaint": primary,
        "historical_complaints": _historical_cases(complaints),
        "item_info": item_info,
        "defect_stats": _defect_stats(complaints, primary),
        "d1_team": d1_team,
        "wip_status": wip,
        "shipment_quantity": shipment_text,
        "similar_cases": [],
        "data_sources": [
            "TBL_QM_CC_EXCEPTION",
            "TBL_BD_ITEM",
            "TBL_SFC_WIP",
            "TBL_SFC_WS_LOG",
            "TBL_SYS_USER",
            "VW_MI_PROCESS_GENERAL",
            "Dify-SQL",
        ],
    }

    return {
        "bundle_body": json.dumps(bundle, ensure_ascii=False, default=str),
        "message": "成功",
    }
