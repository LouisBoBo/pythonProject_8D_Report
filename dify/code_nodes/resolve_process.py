"""根据 MES + 用户输入尽可能解析问题发生/责任工序。

优先级（高→低）：
  1. MES 主客诉 excep / duty / occurrence
  2. 历史客诉（异常说明与 problem_desc 匹配度最高）
  3. MES 问题描述中的「在XX工序」
  4. 异常说明 + 缺陷类型关键词表
  5. d4_defect_rules.yaml 规则 processes
  6. D1 团队主责工序成员
"""

from __future__ import annotations

import re
from pathlib import Path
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


def _g(val: Any, default: str = "") -> str:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return str(val)
    return str(val).strip() if val else default


def is_valid_process(proc: str) -> bool:
    text = _g(proc)
    return bool(text) and text not in _PROCESS_PLACEHOLDERS


def normalize_process_label(text: str) -> str:
    return _g(text).replace("工序", "")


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
        proc = _g(proc)
        if is_valid_process(proc) and "料号" not in proc:
            return proc
    m = re.search(r"([^，,。；;\s]{2,16}?)工序(?:发生|出现|检验发现|生产)", text)
    if m:
        proc = _g(m.group(1))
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
        processes = [_g(p) for p in (rule.get("processes") or []) if _g(p)]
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
        val = _g(ctx.get(key))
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
        desc = _g(case.get("problem_desc"))
        score = score_text_match(desc, abnormal)
        proc = _g(case.get("occurrence_process")) or _g(case.get("duty_process"))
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
        proc = _g(item.get("process"))
        role = _g(item.get("role"))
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
    abnormal = _g(abnormal_reason) or _g(ctx.get("abnormal_reason"))
    problem_desc = _g(ctx.get("problem_desc"))
    defect_type = _g(ctx.get("defect_type"))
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
        mes_hint = _g(ctx.get("excep_process")) or _g(ctx.get("duty_process"))
        proc = infer_from_defect_rules(combined, mes_hint)
        if proc:
            source = "defect_rule"
    if not proc:
        proc, source = _d1_focus_process(ctx, abnormal)

    outflow = _g(ctx.get("outflow_process"))
    if not is_valid_process(outflow):
        outflow = ""

    if not proc:
        return {
            "occurrence_process": _g(ctx.get("occurrence_process")) or "待确认",
            "duty_process": _g(ctx.get("duty_process")) or "待确认",
            "excep_process": _g(ctx.get("excep_process")) or "待确认",
            "outflow_process": outflow,
            "process_resolution_source": "unresolved",
        }

    return {
        "occurrence_process": proc,
        "duty_process": _g(ctx.get("duty_process")) if is_valid_process(_g(ctx.get("duty_process"))) else proc,
        "excep_process": _g(ctx.get("excep_process")) if is_valid_process(_g(ctx.get("excep_process"))) else proc,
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
    abnormal = _g(abnormal_reason) or _g(ctx.get("abnormal_reason"))
    apply_process_resolution(ctx, abnormal)
    proc = _g(ctx.get("occurrence_process"))
    if not is_valid_process(proc):
        return ctx

    pn = _g(part_no) or _g(ctx.get("part_no"))
    d2 = ctx.get("d2_problem")
    if isinstance(d2, dict):
        d2 = dict(d2)
        if not is_valid_process(_g(d2.get("discovery_process"))):
            d2["discovery_process"] = proc
        phen = _g(d2.get("phenomenon"))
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
