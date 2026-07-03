"""Dify 代码节点：按料号生成 MES 主查询 SQL — compose_mes_sql

【入参】
  part_no           开始.part_no
  abnormal_reason   开始.abnormal_reason（用于判断是否查设备工程师）
  complaint_limit   可选，默认 5
  wip_limit         可选，默认 10

【出参 — Dify 类型】
  sql_one_shot      String        → SQL 插件 #1
  sql_list          Array[String] 备用
  sql_list_json     String
  message           String

批次明细见独立节点 compose_batch_trace_sql.py（第 2 条 SQL）。
"""

from __future__ import annotations

import json
import re
from typing import Any

_EQUIPMENT_KEYWORDS = (
    "钉床", "压伤", "PIN", "治具", "模具", "机台", "气压", "压力", "设备",
    "曝光", "CCD", "对位机", "偏位", "PAD偏移", "PAD位偏移", "BGA偏",
    "图形偏移", "钻孔", "漏钻", "掉刀", "断刀", "钻咀", "主轴",
)

_PART_NO_RE = re.compile(r"^[A-Za-z0-9._\-/]+$")


def _int_param(val: Any, default: int) -> int:
    if val is None or val == "":
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _fail(message: str) -> dict[str, Any]:
    return {
        "sql_one_shot": "",
        "sql_list": [],
        "sql_list_json": "[]",
        "message": message,
    }


def _sql_literal(part_no: str) -> str:
    if not _PART_NO_RE.match(part_no):
        raise ValueError(f"料号含非法字符: {part_no}")
    return "N'" + part_no.replace("'", "''") + "'"


def _needs_device_sql(abnormal_reason: str) -> bool:
    return any(k in (abnormal_reason or "") for k in _EQUIPMENT_KEYWORDS)


def _sql_occurrence_process_match(process_alias: str) -> str:
    return f"""(
         {process_alias}.CPROCESS_NAME = p_excep.CPROCESS_NAME
         OR CHARINDEX({process_alias}.CPROCESS_NAME, p_excep.CPROCESS_NAME) > 0
         OR CHARINDEX(p_excep.CPROCESS_NAME, {process_alias}.CPROCESS_NAME) > 0
       )"""


def _sql_occurrence_lot_scalar() -> str:
    pm = _sql_occurrence_process_match("p_ws")
    return f"""
SELECT TOP 1 ws.CMO_LOT AS occurrence_lot
FROM TBL_SFC_WS_LOG ws
INNER JOIN TBL_BD_ITEM i_ws ON i_ws.CID = ws.CITEM_ID AND i_ws.CSTATE = 'A'
LEFT JOIN TBL_BD_PROCESS p_ws ON p_ws.CID = ws.CPROCESS_ID
WHERE i_ws.CITEM_NO = e.CITEM_NO
  AND p_excep.CPROCESS_NAME IS NOT NULL
  AND {pm}
  AND e.COCCUR_DATE IS NOT NULL
  AND ws.CSTART_TIME >= DATEADD(day, -7, CAST(e.COCCUR_DATE AS DATE))
  AND ws.CSTART_TIME < DATEADD(day, 8, CAST(e.COCCUR_DATE AS DATE))
ORDER BY
  CASE WHEN e.CBAD_QTY IS NOT NULL AND ws.CWORK_NUMBER = e.CBAD_QTY THEN 0 ELSE 1 END,
  ABS(DATEDIFF(minute, ws.CSTART_TIME, e.COCCUR_DATE))
""".strip()


def _sql_complaints(part_no: str, limit: int) -> str:
    p = _sql_literal(part_no)
    n = max(1, min(int(limit), 50))
    lot_sql = _sql_occurrence_lot_scalar()
    return f"""
SELECT TOP {n}
    e.CID AS id,
    e.CEXCEP_CODE AS c8d_number,
    e.CITEM_NO AS part_no,
    e.CCUSTOMER_NO AS customer_code,
    cust.CUSTOMER_NAME AS customer_name,
    e.CBAD_RATIO AS defect_rate,
    e.CBAD_QTY AS defect_quantity,
    e.CBAD_TYPE AS defect_type,
    e.CSHIPMENT_QTY AS shipment_quantity,
    p_excep.CPROCESS_NAME AS excep_process,
    p_duty.CPROCESS_NAME AS duty_process,
    p_excep.CPROCESS_NAME AS occurrence_process,
    p_out.CPROCESS_NAME AS outflow_process,
    e.CEXCEP_DESC AS problem_desc,
    e.COCCUR_DATE AS complaint_date,
    ({lot_sql}) AS occurrence_lot,
    COALESCE(
        NULLIF(u_duty.CDISPLAY_NAME, ''),
        NULLIF(u_recv.CDISPLAY_NAME, ''),
        e.CDUTY_PROCESS_USER
    ) AS responsible_person,
    e.COUT_PROCESS_USER AS outflow_responsible,
    e.CPRODUCT_STAGE AS product_stage
FROM TBL_QM_CC_EXCEPTION e
LEFT JOIN TBL_BD_CUSTOMER cust ON cust.CUSTOMER_NO = e.CCUSTOMER_NO
LEFT JOIN TBL_BD_PROCESS p_excep ON p_excep.CID = e.CEXCEP_PROCESS_ID
LEFT JOIN TBL_BD_PROCESS p_duty ON p_duty.CID = e.CDUTY_PROCESS_ID
LEFT JOIN TBL_BD_PROCESS p_out ON p_out.CID = e.COUT_PROCESS_ID
LEFT JOIN TBL_SYS_USER u_duty
    ON u_duty.CUSER_NAME = e.CDUTY_PROCESS_USER AND u_duty.CSTATE = 'A'
LEFT JOIN TBL_SYS_USER u_recv
    ON u_recv.CUSER_NAME = e.CRECEIVE_USER AND u_recv.CSTATE = 'A'
WHERE e.CSTATE = 'A' AND e.CITEM_NO = {p}
ORDER BY e.COCCUR_DATE DESC, e.CID DESC
""".strip()


def _sql_item_info(part_no: str) -> str:
    p = _sql_literal(part_no)
    return f"""
SELECT TOP 1
    i.CITEM_NO AS item_no,
    i.CITEM_NAME AS item_name,
    i.CITEM_SPEC AS item_spec,
    c.CUSTOMER_NAME AS customer_name
FROM TBL_BD_ITEM i
LEFT JOIN TBL_BD_CUSTOMER c ON c.CUSTOMER_NO = i.CUSTOMER_CODE
WHERE i.CITEM_NO = {p}
  AND i.CSTATE = 'A'
""".strip()


def _sql_wip(part_no: str, limit: int) -> str:
    p = _sql_literal(part_no)
    n = max(1, min(int(limit), 20))
    return f"""
SELECT TOP {n}
    w.CWIP_NO AS wip_no,
    w.CQTY AS qty,
    p.CPROCESS_NAME AS process_name
FROM TBL_SFC_WIP w
INNER JOIN TBL_BD_ITEM i ON i.CID = w.CITEM_ID AND i.CSTATE = 'A'
LEFT JOIN TBL_BD_PROCESS p ON p.CID = w.CPROCESS_ID
WHERE i.CITEM_NO = {p}
  AND w.CSTATE = 'A'
  AND w.CQTY > 0
ORDER BY w.CDATETIME_MODIFIED DESC
""".strip()


def _sql_d1_leader() -> str:
    return """
SELECT TOP 1
    leader_name,
    leader_title
FROM (
    SELECT
        COALESCE(NULLIF(u.CDISPLAY_NAME, ''), u.CUSER_NAME) AS leader_name,
        N'品质经理' AS leader_title,
        1 AS priority,
        o.CORG_NO AS sort_key,
        u.CID AS user_id
    FROM TBL_SYS_USER u
    INNER JOIN TBL_SYS_USER_ORG_MAP m ON m.CUSER_ID = u.CID
    INNER JOIN TBL_SYS_ORGANIZATION o ON o.CID = m.CORG_ID
    WHERE u.CSTATE = 'A'
      AND o.CSTATE = 'A'
      AND UPPER(LTRIM(RTRIM(ISNULL(m.CIS_DEPT_MANAGER, '')))) IN ('Y', '1', 'TRUE')
      AND (
          o.CORG_NAME LIKE N'%品质%'
          OR o.CORG_NAME LIKE N'%品保%'
          OR o.CORG_NAME LIKE N'%质量%'
          OR o.CORG_NO LIKE '%QM%'
          OR o.CORG_NO LIKE '%QA%'
      )
    UNION ALL
    SELECT
        COALESCE(NULLIF(u.CDISPLAY_NAME, ''), u.CUSER_NAME),
        N'生产经理',
        2,
        o.CORG_NO,
        u.CID
    FROM TBL_SYS_USER u
    INNER JOIN TBL_SYS_USER_ORG_MAP m ON m.CUSER_ID = u.CID
    INNER JOIN TBL_SYS_ORGANIZATION o ON o.CID = m.CORG_ID
    WHERE u.CSTATE = 'A'
      AND o.CSTATE = 'A'
      AND UPPER(LTRIM(RTRIM(ISNULL(m.CIS_DEPT_MANAGER, '')))) IN ('Y', '1', 'TRUE')
      AND (
          o.CORG_NAME LIKE N'%生产%'
          OR o.CORG_NAME LIKE N'%制造%'
          OR o.CORG_NO LIKE '%PD%'
          OR o.CORG_NO LIKE '%PRD%'
          OR o.CORG_NO LIKE '%MFG%'
      )
    UNION ALL
    SELECT
        COALESCE(NULLIF(u.CDISPLAY_NAME, ''), u.CUSER_NAME),
        N'品质经理',
        3,
        N'ZZZ',
        u.CID
    FROM TBL_SYS_USER u
    INNER JOIN TBL_SYS_USER_ROLE_MAP m ON m.CUSER_ID = u.CID
    INNER JOIN TBL_SYS_ROLE r ON r.CID = m.CROLE_ID AND r.CSTATE = 'A'
    WHERE u.CSTATE = 'A'
      AND (
          r.CROLE_NAME LIKE N'%品质经理%'
          OR r.CROLE_NAME LIKE N'%品质%经理%'
          OR r.CROLE_NAME LIKE N'%品保%经理%'
      )
) t
WHERE leader_name IS NOT NULL AND LTRIM(RTRIM(leader_name)) <> ''
ORDER BY priority, sort_key, user_id
""".strip()


def _sql_d1_process(part_no: str) -> str:
    p = _sql_literal(part_no)
    return f"""
SELECT
    process_id,
    process_name,
    owner_name
FROM (
    SELECT
        p.CID AS process_id,
        p.CPROCESS_NAME AS process_name,
        COALESCE(NULLIF(u.CDISPLAY_NAME, ''), u.CUSER_NAME) AS owner_name,
        ROW_NUMBER() OVER (
            PARTITION BY p.CID
            ORDER BY ose.ID
        ) AS rn
    FROM VW_MI_PROCESS_GENERAL mi
    INNER JOIN TBL_BD_PROCESS p
        ON p.CPROCESS_NO = mi.CPROCESS_NO AND p.CSTATE = 'A'
    LEFT JOIN TBL_BD_WC_PROCESS_LINK wpl ON wpl.CPROCESS_ID = p.CID
    LEFT JOIN TBL_OUTSOURCE_SHIFT_EMPLOYEE ose ON ose.CWC_ID = wpl.CWC_ID
    LEFT JOIN TBL_SYS_USER u ON u.CID = ose.USER_ID AND u.CSTATE = 'A'
    WHERE mi.CITEM_NO = {p}
) x
WHERE rn = 1
  AND owner_name IS NOT NULL
  AND LTRIM(RTRIM(owner_name)) <> ''
ORDER BY process_name
""".strip()


def _sql_d1_device() -> str:
    return """
SELECT TOP 1
    COALESCE(NULLIF(u.CDISPLAY_NAME, ''), u.CUSER_NAME) AS owner_name
FROM TBL_SYS_USER u
INNER JOIN TBL_SYS_USER_ROLE_MAP m ON m.CUSER_ID = u.CID
INNER JOIN TBL_SYS_ROLE r ON r.CID = m.CROLE_ID AND r.CSTATE = 'A'
WHERE u.CSTATE = 'A'
  AND (
      r.CROLE_NAME LIKE N'%设备工程师%'
      OR r.CROLE_NAME LIKE N'%设备%工程师%'
      OR r.CROLE_NAME LIKE N'%ME工程师%'
      OR r.CROLE_NAME LIKE N'%机台%维修%'
      OR r.CROLE_NAME LIKE N'%设备%经理%'
  )
ORDER BY u.CID
""".strip()


def _sql_one_shot(
    part_no: str,
    *,
    complaint_limit: int,
    wip_limit: int,
    include_device: bool,
) -> str:
    device_col = (
        f"({_sql_d1_device()} FOR JSON PATH) AS d1_device"
        if include_device
        else "CAST(NULL AS NVARCHAR(MAX)) AS d1_device"
    )
    return f"""
SELECT
  ({_sql_complaints(part_no, complaint_limit)} FOR JSON PATH) AS complaints,
  ({_sql_item_info(part_no)} FOR JSON PATH) AS item_info,
  ({_sql_wip(part_no, wip_limit)} FOR JSON PATH) AS wip,
  ({_sql_d1_leader()} FOR JSON PATH) AS d1_leader,
  ({_sql_d1_process(part_no)} FOR JSON PATH) AS d1_process,
  {device_col}
""".strip()


def main(
    part_no: str = "",
    abnormal_reason: str = "",
    complaint_limit: Any = 5,
    wip_limit: Any = 10,
) -> dict[str, Any]:
    part_no = (part_no or "").strip()
    abnormal_reason = (abnormal_reason or "").strip()
    complaint_limit = _int_param(complaint_limit, 5)
    wip_limit = _int_param(wip_limit, 10)

    if not part_no:
        return _fail("请填写料号（用户输入）")

    try:
        sql_list = [
            _sql_complaints(part_no, complaint_limit),
            _sql_item_info(part_no),
            _sql_wip(part_no, wip_limit),
            _sql_d1_leader(),
            _sql_d1_process(part_no),
        ]
        if _needs_device_sql(abnormal_reason):
            sql_list.append(_sql_d1_device())
        one_shot = _sql_one_shot(
            part_no,
            complaint_limit=complaint_limit,
            wip_limit=wip_limit,
            include_device=_needs_device_sql(abnormal_reason),
        )
    except ValueError as exc:
        return _fail(str(exc))

    return {
        "sql_one_shot": one_shot,
        "sql_list": sql_list,
        "sql_list_json": json.dumps(sql_list, ensure_ascii=False),
        "message": "成功",
    }
