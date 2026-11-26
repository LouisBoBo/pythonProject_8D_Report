"""D3 围堵措施构建（parse_data_bundle / build_d4_context / parse_8d_json 共用）。"""

from __future__ import annotations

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
    # 无 WIP 时禁止「若线边仍有…」假想句；改为基于 MES 事实的后道清点确认
    return (
        f"【后道】MES 显示该料号当前无在制 WIP；完成线边及后道工序清点确认。"
        f"若清点发现已过{occurrence}的同批流转件，立即暂停该工序并按异常特征100%全检隔离，"
        f"不合格禁止流入下道工序"
    )


def _d3_upstream_hold_line(occurrence: str) -> str | None:
    """无 WIP 时的标准【前道】条：与具体缺陷类型无关。"""
    if not _is_valid_process_label(occurrence):
        return None
    return (
        f"【前道】冻结尚未进入{occurrence}的待投料及在制，"
        f"问题关闭前禁止向{occurrence}工序放行；开班核对前道点检与物料/参数窗口记录"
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
        occ = occurrence if _is_valid_process_label(occurrence) else "主责"
        line = (
            f"【{occ}·主责】{prefix}该料号{occurrence}相关成品/线边库存，"
            f"按异常特征100%复检并标识，合格加贴放行标签、不合格禁止出货；"
            f"同步暂停{occurrence}工序生产"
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
            f"启动批次追溯/在途拦截/客户端风险通报，按异常特征100%复检；"
            f"判定：复检合格加贴放行标识，不合格禁止出货并启动召回评估"
        )
    low_prefix = "虽不良率较低，仍" if _is_low_defect_rate(ctx) else ""
    return (
        f"{low_prefix}追溯出货记录（登记出货数量约{qty_text}PNL），"
        f"评估并启动召回/拦截在途货物；"
        f"判定：复检合格放行，不合格隔离并通报客户"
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


def _d3_pad_offset_inspect_line(abnormal: str, process: str = "") -> str | None:
    text = abnormal or ""
    proc = process or ""
    # 钻孔孔位类：禁止套用阻焊 PAD/图形偏位话术
    if any(k in f"{proc} {text}" for k in ("钻孔", "孔位", "孔偏", "孔到孔")) and any(
        k in text for k in ("偏位", "超差", "孔位", "孔偏", "间距")
    ):
        return (
            "对库存品、在制品及线边半成品按钻孔孔位/孔到孔间距100% X-RAY或AOI全尺寸复测，"
            "超差品标识隔离，合格品加贴放行标签，不合格品禁止出货或流转"
        )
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
        # 无 WIP 时仍按标准三分条补【前道】（通用：冻结未进入主责工序的物料/在制）
        upstream_hold = _d3_upstream_hold_line(occurrence)
        if upstream_hold:
            items.append(upstream_hold)

    abnormal_blob = _ctx_g(ctx, "abnormal_reason") or _ctx_g(ctx, "problem_desc")
    film_line = _d3_film_scratch_inspect_line(abnormal_blob)
    if film_line and not any(k in i for k in ("放大镜", "限度样本", "擦花") for i in items):
        items.append(film_line)
    pad_line = _d3_pad_offset_inspect_line(abnormal_blob, process=occurrence)
    if pad_line and not _d3_should_skip_pad_offset_line(items, has_wip):
        if not any(k in i for k in ("X-RAY", "AOI", "PAD", "偏位", "孔位", "孔到孔") for i in items):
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
        if not str(trace).startswith("【"):
            trace = f"【出货追溯】{trace}"
        items.append(trace)
    elif ship_qty <= 0 and not pkg_ctx.get("has_packages"):
        items.append(_d3_empty_shipment_line(has_wip=has_wip))

    if customer:
        items.append(f"【客户通知】立即通知{customer}品质异常情况")
    elif items:
        items.append("【客户通知】通知客户品质异常情况")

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
