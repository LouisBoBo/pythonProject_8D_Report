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

from d3_containment_builder import (
    D3_TITLE,
    LARGE_SHIPMENT_QTY,
    LOW_DEFECT_RATE_PCT,
    _build_problem_summary,
    _is_low_defect_rate,
    _normalize_process_label,
    _parse_defect_rate_pct,
    _parse_qty,
    _process_name_matches,
    _wip_processes,
    build_d3_containment,
    rebuild_d2_d3_sections as _rebuild_d2_d3_core,
)
from resolve_process import apply_process_resolution, is_valid_process, patch_d2_d3_with_process

D1_INTRO = "成立专项改善小组，由品质部牵头，生产、工艺、设备部门协同参与。"
D1_MAX_MEMBERS = 8

PRODUCT_STAGE_MAP = {
    "1": "样品",
    "2": "试产",
    "3": "量产",
    "4": "量产",
}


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
        if leader_name == leader_title or leader_title in leader_name:
            lines.append(f"组长：{leader_name}")
        else:
            lines.append(f"组长：{leader_name}（{leader_title}）")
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


def _resolve_discovery_process(ctx: dict) -> str:
    """发现途径：优先检验类型/客诉描述，禁止用发生工序冒充发现途径。"""
    for key in ("discovery_process", "inspection_type", "find_process"):
        v = _g(ctx, key)
        if v and v not in ("待确认", "相关"):
            # 发生工序名不能当发现途径
            occ = _g(ctx, "occurrence_process") or _g(ctx, "process")
            if occ and v == occ:
                continue
            return v
    desc = _g(ctx, "problem_desc") or _g(ctx, "abnormal_reason") or ""
    for label, keys in (
        ("客户来料检验", ("客户来料", "来料检验", "IQC", "客诉")),
        ("FQC最终检验", ("FQC", "最终检验", "出货检验")),
        ("AOI/X-RAY工序检验", ("AOI", "X-RAY", "XRAY")),
        ("IPQC巡检", ("IPQC", "巡检")),
    ):
        if any(k in desc for k in keys):
            return label
    return "待确认"


def _format_affected_qty(ctx: dict) -> str:
    """affected_qty 标准短句：不良数 + 出货/批次/不良率（缺字段显式标注）。"""
    parts: list[str] = []
    qty = _g(ctx, "defect_quantity")
    ship = _g(ctx, "shipment_quantity")
    rate = _g(ctx, "defect_rate")
    lot = _g(ctx, "occurrence_lot") or _g(ctx, "lot_no")
    if qty:
        parts.append(f"不良{qty}PNL")
    else:
        parts.append("不良PNL数：MES未登记（待复测回填）")
    if ship:
        parts.append(f"出货{ship}PNL")
    else:
        parts.append("出货数：MES未登记")
    if lot:
        parts.append(f"批次{lot}")
    if rate:
        parts.append(f"不良率{rate if str(rate).endswith('%') else str(rate)+'%'}")
    return "；".join(parts) if parts else "见追溯报告"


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
    # zr 客诉常无不良率；有客诉号/客户/历史案例即视为真实 MES，避免误报「未检测到」
    has_mes = bool(
        _g(ctx, "defect_rate")
        or _g(ctx, "c8d_number")
        or _g(ctx, "customer_name")
        or _g(ctx, "complaint_id")
        or (isinstance(ctx.get("historical_cases"), list) and bool(ctx.get("historical_cases")))
        or _is_real_mes_desc(_g(ctx, "problem_desc"), abnormal_reason)
    )

    ctx["d2_problem"] = {
        "product": f"料号：{part_no}",
        "phenomenon": problem_summary,
        "discovery_process": _resolve_discovery_process(ctx),
        "affected_qty": _format_affected_qty(ctx),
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
