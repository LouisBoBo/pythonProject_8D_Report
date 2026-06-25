"""Dify 代码节点：解析 MES 物料 — parse_mes_item

MES 结构：body.data.Datas[]，字段 CITEM_NO、CCUSTOMER_NO 等。
原则：part_no、abnormal_reason 始终来自用户输入，MES 仅补充字段。

【入参】
  mes_body          string  必填  MES 物料信息.body    HTTP 响应 body
  part_no           string  必填  开始.part_no         用户料号（不覆盖）
  abnormal_reason   string  必填  开始.abnormal_reason 用户异常说明（不覆盖）

【出参】
  mes_context       string  合并后的 JSON 字符串 → LLM Prompt
  message           string  成功返回「成功」，失败返回原因
"""

from __future__ import annotations

import json
from typing import Any

PRODUCT_STAGE_MAP = {
    "1": "样品",
    "2": "试产",
    "3": "量产",
    "4": "量产",
}


def _parse_body(raw: Any) -> dict:
    if raw is None:
        return {}
    if isinstance(raw, dict):
        if "body" in raw and isinstance(raw["body"], (str, dict)):
            return _parse_body(raw["body"])
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        try:
            val = json.loads(text)
            return val if isinstance(val, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _extract_rows(data: dict) -> list:
    inner = data.get("data") or data.get("Data")
    if isinstance(inner, dict):
        rows = inner.get("Datas") or inner.get("datas") or inner.get("Data")
        if isinstance(rows, list):
            return rows
    for key in ("Datas", "datas", "rows", "Rows", "list", "List", "items", "Items"):
        val = data.get(key)
        if isinstance(val, list):
            return val
    return []


def _pick_record(rows: list, part_no: str) -> dict | None:
    if not rows:
        return None
    key = (part_no or "").strip().upper()
    if key:
        for row in rows:
            if not isinstance(row, dict):
                continue
            item = str(row.get("CITEM_NO") or row.get("citem_no") or "").strip().upper()
            if item == key:
                return row
    first = rows[0]
    return first if isinstance(first, dict) else None


def _g(row: dict, *keys: str, default: str = "") -> str:
    for k in keys:
        if k in row and row[k] is not None:
            s = str(row[k]).strip()
            if s and s.lower() != "null":
                return s
    return default


def _date_only(text: str) -> str:
    if not text:
        return ""
    return text.split(" ")[0].split("T")[0]


def _product_stage(val: str) -> str:
    if not val:
        return ""
    if val in PRODUCT_STAGE_MAP:
        return PRODUCT_STAGE_MAP[val]
    return val


def _num(val: str) -> str:
    if not val:
        return ""
    try:
        f = float(val)
        if f == int(f):
            return str(int(f))
        return str(f)
    except ValueError:
        return val


def _base_context(part_no: str, abnormal_reason: str) -> dict:
    return {
        "part_no": part_no,
        "abnormal_reason": abnormal_reason,
        "problem_desc": abnormal_reason or "待确认",
        "data_sources": ["user_input"],
    }


def _merge_mes(base: dict, row: dict) -> dict:
    ctx = dict(base)
    ctx["data_sources"] = ["user_input", "MES.GetPageData"]
    ctx["excep_code"] = _g(row, "CEXCEP_CODE")
    ctx["customer_code"] = _g(row, "CCUSTOMER_NO")
    ctx["customer_model"] = _g(row, "CCUSTOMER_MODEL")
    ctx["fabric_model"] = base["part_no"]
    ctx["occurrence_date"] = _date_only(_g(row, "COCCUR_DATE"))
    ctx["occurrence_location"] = _g(row, "COCCUR_PLACE")
    ctx["occurrence_process"] = _g(row, "COCCUR_PLACE", "CEXCEP_PROCESS_NAME")
    ctx["anomaly_process"] = _g(row, "CEXCEP_PROCESS_NAME")
    ctx["responsible_process"] = _g(row, "CDUTY_PROCESS_NAME")
    ctx["responsible_person"] = _g(row, "CDUTY_PROCESS_USER_NAME", "CRECEIVE_USER_NAME")
    ctx["defect_type"] = _g(row, "CBAD_TYPE")
    ctx["defect_rate"] = _g(row, "CBAD_RATIO")
    ctx["shipped_qty"] = _num(_g(row, "CSHIPMENT_QTY"))
    ctx["defect_qty"] = _num(_g(row, "CBAD_QTY"))
    ctx["report_due_date"] = _date_only(_g(row, "CNEED_DATE"))
    ctx["product_stage"] = _product_stage(_g(row, "CPRODUCT_STAGE"))
    ctx["initiator"] = _g(row, "CPROMOTER_USER")
    ctx["mes_record_id"] = _g(row, "CID")
    ctx["mes_item_remark"] = _g(row, "CEXCEP_DESC")
    ctx["current_8d_step"] = _g(row, "CCUR_PROCESS_NAME")
    ctx["_raw_mes_record"] = row
    return ctx


def main(mes_body: str, part_no: str = "", abnormal_reason: str = "") -> dict:
    part_no = (part_no or "").strip()
    abnormal_reason = (abnormal_reason or "").strip()

    if not part_no:
        return {"mes_context": "{}", "message": "请填写料号（用户输入）"}
    if not abnormal_reason:
        return {"mes_context": "{}", "message": "请填写异常说明（用户输入）"}

    base = _base_context(part_no, abnormal_reason)
    data = _parse_body(mes_body)
    rows = _extract_rows(data)
    record = _pick_record(rows, part_no)

    if not record:
        base["_warning"] = f"MES Datas 中未找到料号 {part_no}，D1/D2 以用户输入为准"
        return {
            "mes_context": json.dumps(base, ensure_ascii=False, indent=2),
            "message": "成功",
        }

    ctx = _merge_mes(base, record)
    return {
        "mes_context": json.dumps(ctx, ensure_ascii=False, indent=2),
        "message": "成功",
    }
