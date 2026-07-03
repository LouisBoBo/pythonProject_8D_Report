"""Dify 代码节点：生成批次追溯 SQL（第 2 条）— compose_batch_trace_sql

接在 SQL 插件 #1 之后：从 one_shot 结果里取主客诉 occurrence_lot，生成单批次明细 SQL。

【入参】
  abnormal_reason       开始.abnormal_reason
  sql_one_shot_result   SQL 插件 #1 整段输出

【出参 — Dify 类型】
  sql_batch_trace       String   → SQL 插件 #2（无批次时为空串）
  needs_batch_trace     String   "true" / "false"，供 IF 节点判断
  empty_batch_trace     String   恒为 "[]"；IF 的 ELSE → 变量聚合器 false 路
  message               String
"""

from __future__ import annotations

import json
import re
from typing import Any


def _fail(message: str) -> dict[str, str]:
    return {
        "sql_batch_trace": "",
        "needs_batch_trace": "false",
        "empty_batch_trace": "[]",
        "message": message,
    }


def _ok(sql: str, message: str = "成功") -> dict[str, str]:
    return {
        "sql_batch_trace": sql,
        "needs_batch_trace": "true",
        "empty_batch_trace": "[]",
        "message": message,
    }


def _skip(message: str) -> dict[str, str]:
    return _fail(message)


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
    data = _parse_json(raw)
    if data is None:
        return None
    if isinstance(data, dict):
        if isinstance(data.get("json"), list):
            return _unwrap_sql_plugin_payload(data["json"])
        for key in ("result", "rows", "data", "records", "items"):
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


def _sql_n_literal(text: str) -> str:
    s = (text or "").strip()
    if not s:
        raise ValueError("批次号或工序名为空")
    if "\x00" in s:
        raise ValueError("含非法字符")
    return "N'" + s.replace("'", "''") + "'"


def _sql_process_match_to(focus_expr: str, process_alias: str) -> str:
    return f"""(
         {process_alias}.CPROCESS_NAME = {focus_expr}
         OR CHARINDEX({process_alias}.CPROCESS_NAME, {focus_expr}) > 0
         OR CHARINDEX({focus_expr}, {process_alias}.CPROCESS_NAME) > 0
       )"""


def _sql_batch_trace_for_lot(occurrence_lot: str, occurrence_process: str) -> str:
    lot = _sql_n_literal(occurrence_lot)
    proc = _sql_n_literal(occurrence_process)
    pm_ws = _sql_process_match_to(proc, "p_ws")
    pm_ipqc = _sql_process_match_to(proc, "p_ipqc")
    return f"""
SELECT
    {lot} AS occurrence_lot,
    {proc} AS occurrence_process,
    (SELECT TOP 8
        ws.CMO_LOT AS mo_lot,
        ws.CID AS ws_log_id,
        p_ws.CPROCESS_NAME AS process_name,
        ws.CSTART_TIME AS start_time,
        ws.CEND_TIME AS end_time,
        ws.CSTART_USER_NAME AS operator_id,
        wc.CWC_NAME AS equipment_name,
        ws.CSHIFT AS shift,
        ws.CWORK_NUMBER AS work_qty,
        ws.CNG_NUMBER AS ng_qty
     FROM TBL_SFC_WS_LOG ws
     INNER JOIN TBL_BD_ITEM i_ws ON i_ws.CID = ws.CITEM_ID AND i_ws.CSTATE = 'A'
     LEFT JOIN TBL_BD_PROCESS p_ws ON p_ws.CID = ws.CPROCESS_ID
     LEFT JOIN TBL_BD_WC wc ON wc.CID = ws.CWC_ID
     WHERE ws.CMO_LOT = {lot}
       AND {pm_ws}
       AND ws.CSTATE = 'A'
     ORDER BY ws.CSTART_TIME DESC
     FOR JSON PATH) AS occurrence_ws_log,
    (SELECT TOP 20
        ws.CMO_LOT AS mo_lot,
        ws.CID AS ws_log_id,
        p_ws.CPROCESS_NAME AS process_name,
        item.CTEMPLATE_ITEM_NAME AS param_name,
        item.CINPUT_VALUE AS param_value,
        item.CSTANDARD_VALUE AS standard_value,
        item.CRESULT AS result
     FROM TBL_SFC_WS_LOG ws
     INNER JOIN TBL_BD_ITEM i_ws ON i_ws.CID = ws.CITEM_ID AND i_ws.CSTATE = 'A'
     INNER JOIN TBL_SFC_WS_LOG_ITEM item ON item.CWS_LOG_ID = ws.CID AND item.CSTATE = 'A'
     LEFT JOIN TBL_BD_PROCESS p_ws ON p_ws.CID = ws.CPROCESS_ID
     WHERE ws.CMO_LOT = {lot}
       AND {pm_ws}
       AND ws.CSTATE = 'A'
       AND item.CTEMPLATE_ITEM_NAME IS NOT NULL
       AND LTRIM(RTRIM(item.CTEMPLATE_ITEM_NAME)) <> N''
       AND item.CTEMPLATE_ITEM_NAME <> N'备注'
     ORDER BY ws.CSTART_TIME DESC, item.CSEQ
     FOR JSON PATH) AS occurrence_ws_params,
    (SELECT TOP 6
        r.CMO_LOT AS mo_lot,
        p_ipqc.CPROCESS_NAME AS process_name,
        r.CINSPECT_TYPE AS inspect_type,
        CASE r.CINSPECT_TYPE WHEN 1 THEN N'首件' WHEN 2 THEN N'巡检' ELSE N'其他' END AS inspect_type_label,
        r.CRESULT AS result_code,
        CASE r.CRESULT WHEN 1 THEN N'合格' WHEN 2 THEN N'不合格' ELSE N'未知' END AS result_label,
        r.CINSPECT_TIME AS inspect_time,
        r.CINSPECT_USER_NAME AS inspector_id,
        r.CSUBMIT_QTY AS submit_qty
     FROM TBL_QM_INSPECT_RECORD r
     INNER JOIN TBL_BD_ITEM i_ipqc ON i_ipqc.CID = r.CITEM_ID AND i_ipqc.CSTATE = 'A'
     LEFT JOIN TBL_BD_PROCESS p_ipqc ON p_ipqc.CID = r.CPROCESS_ID
     WHERE r.CMO_LOT = {lot}
       AND {pm_ipqc}
       AND r.CSTATE = 'A'
     ORDER BY r.CINSPECT_TIME DESC
     FOR JSON PATH) AS occurrence_ipqc,
    (SELECT TOP 10
        pkg.CMO_LOT AS mo_lot,
        pkg.CBARCODE AS barcode,
        pkg.CBATCH_NUMBER AS batch_number,
        pkg.CQTY AS qty,
        pkg.CINVENTORY_STATUS AS inventory_status,
        CASE pkg.CINVENTORY_STATUS
            WHEN 0 THEN N'待提交'
            WHEN 1 THEN N'待入库'
            WHEN 2 THEN N'已入库'
            WHEN 3 THEN N'已出库'
            ELSE N'未知'
        END AS inventory_status_label,
        pkg.CPACKING_TIME AS packing_time,
        pkg.CSALES_ORDER AS sales_order
     FROM TBL_SFC_PACKAGE pkg
     INNER JOIN TBL_BD_ITEM i_pkg ON i_pkg.CID = pkg.CITEM_ID AND i_pkg.CSTATE = 'A'
     WHERE pkg.CMO_LOT = {lot}
       AND pkg.CSTATE = 'A'
     ORDER BY pkg.CPACKING_TIME DESC
     FOR JSON PATH) AS occurrence_packages
""".strip()


def main(
    abnormal_reason: str = "",
    sql_one_shot_result: Any = None,
) -> dict[str, str]:
    abnormal_reason = (abnormal_reason or "").strip()

    if not abnormal_reason:
        return _skip("请填写异常说明")
    if sql_one_shot_result is None or sql_one_shot_result == "":
        return _skip("请绑定 SQL 插件 #1 输出到 sql_one_shot_result")

    rows = _extract_rows(sql_one_shot_result)
    if not rows:
        return _skip("SQL 结果为空，跳过批次追溯")

    complaints = _parse_json_column(_col(rows[0], "complaints"))
    if not complaints:
        return _skip("客诉无结果，跳过批次追溯")

    primary = _pick_primary(complaints, abnormal_reason)
    if not primary:
        return _skip("无法选定主客诉，跳过批次追溯")

    lot = _g(primary, "occurrence_lot")
    proc = (
        _g(primary, "occurrence_process")
        or _g(primary, "excep_process")
        or _g(primary, "duty_process")
    )
    if not lot:
        return _skip("主客诉无 occurrence_lot，跳过批次追溯")
    if not proc:
        return _skip("主客诉无异常工序，跳过批次追溯")

    try:
        sql = _sql_batch_trace_for_lot(lot, proc)
    except ValueError as exc:
        return _skip(str(exc))

    return _ok(sql)
