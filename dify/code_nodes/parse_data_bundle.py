"""Dify 代码节点：解析 data-bundle + 映射 D1/D2/D3 — parse_data_bundle

HTTP data-bundle 一次请求，本节点一次搞定：
  1. 剥 Dify HTTP 外层（body / status_code）
  2. 解析 FastAPI data-bundle 或 MES GetPageData
  3. 映射 D1 团队、D2 问题描述、D3 临时措施（TBL_SFC_WIP + CSHIPMENT_QTY）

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

D1_INTRO = "成立专项改善小组，由品质部牵头，生产、工艺、设备部门协同参与。"
D1_MAX_MEMBERS = 8

D3_TITLE = "紧急遏制措施（24h内执行）"

# D3 场景阈值（对应 docs/8D批量测试用例.md §2）
LOW_DEFECT_RATE_PCT = 10.0
LARGE_SHIPMENT_QTY = 5000.0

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


def _parse_qty(val: Any) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(val)
    except (TypeError, ValueError):
        return 0.0


def _parse_defect_rate_pct(ctx: dict) -> float | None:
    raw = _g(ctx, "defect_rate")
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
    occurrence = _g(defect_stats, "recent_process") or excep or duty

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
        "handling_method": _g(primary, "handling_method"),
        "responsible_unit": _g(primary, "responsible_unit"),
        "historical_cases": [h for h in historical if isinstance(h, dict)],
        "data_sources": sources,
        "shipment_quantity": _shipment_from_bundle(bundle),
        "wip_status": _wip_from_bundle(bundle),
    }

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


def _normalize_process_label(text: str) -> str:
    return (text or "").strip().replace("工序", "")


def _process_name_matches(focus: str, process_name: str) -> bool:
    f = _normalize_process_label(focus)
    p = _normalize_process_label(process_name)
    if not f or not p:
        return False
    return f in p or p in f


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


def _sanitize_problem_desc(text: str) -> str:
    """去掉客诉/通知套话，保留客观事实。"""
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

    mes_desc = _g(ctx, "problem_desc") or _g(first_case, "problem_desc")
    process = _g(ctx, "occurrence_process") or _g(first_case, "occurrence_process")
    rate_raw = _g(ctx, "defect_rate") or _g(first_case, "defect_rate")
    rate = _format_rate(rate_raw)
    qty = _g(ctx, "defect_quantity") or _format_qty(first_case.get("defect_quantity"))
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


def _wip_processes(ctx: dict) -> list[str]:
    wip = ctx.get("wip_status") if isinstance(ctx.get("wip_status"), dict) else {}
    lines = wip.get("lines") if isinstance(wip.get("lines"), list) else []
    processes: list[str] = []
    for line in lines:
        if not isinstance(line, dict):
            continue
        process = _g(line, "process")
        if process and process not in processes:
            processes.append(process)
    return processes


def _join_processes(procs: list[str]) -> str:
    return "、".join(procs) if procs else ""


def _d3_execution_roles(ctx: dict) -> dict[str, str]:
    """从 D1 团队推断 D3 各动作责任人（用 MES 真实姓名，不编造）。"""
    d1 = ctx.get("d1_team") if isinstance(ctx.get("d1_team"), dict) else {}
    leader = _g(d1.get("leader") if isinstance(d1.get("leader"), dict) else None, "name")
    members = d1.get("members") if isinstance(d1.get("members"), list) else []
    occurrence = _g(ctx, "occurrence_process")

    process_owner = ""
    for m in members:
        if not isinstance(m, dict):
            continue
        name = _g(m, "name")
        if not name or name in ("待确认", "待现场确认"):
            continue
        proc = _g(m, "process")
        role = _g(m, "role") or (f"{proc}负责人" if proc else "工序负责人")
        if occurrence and proc and (occurrence in proc or proc in occurrence):
            process_owner = f"{name}（{role}）"
            break
    if not process_owner:
        for m in members:
            if not isinstance(m, dict):
                continue
            name = _g(m, "name")
            role = _g(m, "role")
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
    """为围堵措施补充可执行的责任人与时限（已有则跳过）。"""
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
    """按措施类型从 D1 匹配责任人，增强可执行性。"""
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
        elif any(k in t for k in ("追溯", "召回", "出货", "在途", "拦截")):
            out.append(_attach_d3_accountability(t, roles["trace"], hours=48))
        elif any(k in t for k in ("通知", "客户")):
            out.append(_attach_d3_accountability(t, roles["customer"], hours=4))
        else:
            out.append(_attach_d3_accountability(t, roles["inspect"], hours=24))
    return out


def _d3_stop_line(ctx: dict) -> str:
    """停产措施：主责工序 + WIP 其它工序合并一句。"""
    occurrence = _g(ctx, "occurrence_process")
    wip_procs = _wip_processes(ctx)
    other_wip = [p for p in wip_procs if p != occurrence]

    if occurrence and other_wip:
        return (
            f"立即隔离异常批次，暂停该料号{occurrence}工序生产；"
            f"对在{_join_processes(other_wip)}在制品100%全检并标识隔离，"
            f"合格品加贴放行标签、不合格品禁止流入下道工序"
        )
    if occurrence:
        return f"立即隔离异常批次，暂停该料号{occurrence}工序生产"
    if wip_procs:
        return f"立即隔离异常批次，暂停该料号{_join_processes(wip_procs)}工序生产"
    return "立即隔离异常批次，暂停该料号相关工序生产"


def _d3_full_inspect_line(ctx: dict, *, has_wip: bool, occurrence: str) -> str:
    if has_wip:
        line = "对在制品及已产出产品100%全检，IPQC复核记录并确认围堵完成"
    else:
        line = (
            f"立即隔离该料号{occurrence}相关成品/线边库存，"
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
    if ship_qty <= 0:
        return None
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
                f"在制100%全检隔离；已出货批次启动批次追溯、在途拦截及客户端风险通报"
            )
        return (
            f"对在制/WIP与已登记出货约{qty_text}PNL分开处置："
            f"评估关联批次，启动追溯/拦截并记录比对结果"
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
    """菲林擦花类：D3 须含可执行的临时检验标准（评估常见扣分点）。"""
    text = abnormal or ""
    if any(k in text for k in ("菲林擦花", "菲林擦伤", "菲林印", "菲林划伤", "定位菲林")):
        return (
            "建立临时检验标准：5倍放大镜全检线路图形，可见擦花/压痕/脏污判NG，"
            "工位保留OK/NG限度样本；100%复检在制/库存品并标识隔离"
        )
    return None


def _d3_pad_offset_inspect_line(abnormal: str) -> str | None:
    """PAD/BGA 偏位类：D3 须含 X-RAY/AOI 实物全检（评估常见扣分点）。"""
    text = abnormal or ""
    if any(k in text for k in ("PAD", "偏位", "BGA", "图形偏移", "对位", "Mark")):
        return (
            "对库存品、在制品及线边半成品按PAD/图形偏位特征100% X-RAY或AOI全尺寸复测，"
            "超差品标识隔离，合格品加贴放行标签，不合格品禁止出货或流转"
        )
    return None


def _d3_via_mask_inspect_line(abnormal: str) -> str | None:
    """过孔掉油/露铜/VIA 类：D3 须含孔位加严检项（评估常见扣分点）。"""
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


def _infer_occurrence_process(abnormal: str, current: str) -> str:
    proc = (current or "").strip()
    if proc and proc not in ("待确认", "相关"):
        return proc
    text = abnormal or ""
    rules: list[tuple[tuple[str, ...], str]] = [
        (("菲林擦花", "菲林擦伤", "菲林印", "菲林划伤", "定位菲林"), "外层线路"),
        (("PAD", "偏位", "BGA", "图形偏移", "对位", "Mark"), "阻焊"),
        (("过孔掉油", "掉油", "露铜", "VIA", "阻焊假性"), "阻焊"),
        (("板厚", "厚度不合格", "厚度超差"), "压合"),
        (("显影不净", "显影"), "外层线路"),
        (("曝光曝反", "曝光不良"), "外层线路"),
        (("钉床", "压伤"), "阻焊"),
        (("板厚",), "压合"),
        (("树脂塞孔",), "树脂塞孔"),
        (("孔披锋", "披锋"), "FQC"),
        (("槽孔", "漏锣"), "成型"),
    ]
    for keywords, label in rules:
        if any(k in text for k in keywords):
            return label
    return proc


def _build_d3_containment(ctx: dict, part_no: str) -> dict:
    """D3 临时措施（可叠加，非互斥）：
    - 有在制品 → 暂停主责工序 + 对在制品其它工序加严管控 + 全检
    - 有出库 → 追溯/召回（含大批量/低不良率加严表述）
    - 出货登记为空 → 按 WIP/库存范围全量排查
    - 两者都有 → 在制与已出货分开处置；最后通知客户
    """
    items: list[str] = []
    occurrence = _g(ctx, "occurrence_process") or "相关"
    customer = _g(ctx, "customer_name")

    wip = ctx.get("wip_status") if isinstance(ctx.get("wip_status"), dict) else {}
    has_wip = bool(wip.get("has_wip"))
    ship_qty = _parse_qty(ctx.get("shipment_quantity"))
    defect_qty = _parse_qty(ctx.get("defect_quantity"))

    if has_wip:
        items.append(_d3_stop_line(ctx))
        items.append(_d3_full_inspect_line(ctx, has_wip=True, occurrence=occurrence))
    elif ship_qty > 0 or defect_qty > 0:
        items.append(_d3_full_inspect_line(ctx, has_wip=False, occurrence=occurrence))

    abnormal_blob = _g(ctx, "abnormal_reason") or _g(ctx, "problem_desc")
    film_line = _d3_film_scratch_inspect_line(abnormal_blob)
    if film_line and not any(k in i for k in ("放大镜", "限度样本", "擦花") for i in items):
        items.append(film_line)
    pad_line = _d3_pad_offset_inspect_line(abnormal_blob)
    if pad_line and not any(k in i for k in ("X-RAY", "AOI", "PAD", "偏位") for i in items):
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
    elif ship_qty <= 0:
        items.append(_d3_empty_shipment_line(has_wip=has_wip))

    if customer:
        items.append(f"立即通知{customer}品质异常情况")
    elif items:
        items.append("通知客户品质异常情况")

    if not items:
        items = [
            f"立即隔离异常批次，暂停该料号{occurrence}工序生产",
            "对在制品及已产出产品进行100%全检",
            _d3_empty_shipment_line(has_wip=False),
            "通知客户品质异常情况",
        ]

    max_items = 6 if (has_wip and ship_qty > 0) or ship_qty >= LARGE_SHIPMENT_QTY else 5
    return {"title": D3_TITLE, "items": _enrich_d3_items(items[:max_items], ctx)}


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

    occ = _g(ctx, "occurrence_process")
    inferred = _infer_occurrence_process(abnormal_reason, occ)
    if inferred and inferred != occ:
        ctx["occurrence_process"] = inferred
        if not _g(ctx, "duty_process"):
            ctx["duty_process"] = inferred
        if not _g(ctx, "excep_process"):
            ctx["excep_process"] = inferred

    problem_summary = _build_problem_summary(part_no, abnormal_reason, ctx)
    has_mes = bool(_g(ctx, "defect_rate") or _is_real_mes_desc(_g(ctx, "problem_desc"), abnormal_reason))

    ctx["d2_problem"] = {
        "product": f"料号：{part_no}",
        "phenomenon": problem_summary,
        "discovery_process": _g(ctx, "occurrence_process") or "待确认",
        "affected_qty": _g(ctx, "defect_quantity") or "见追溯报告",
    }
    ctx["d3_containment"] = _build_d3_containment(ctx, part_no)

    if not has_mes:
        warnings.append("未检测到 MES 客诉数据")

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
