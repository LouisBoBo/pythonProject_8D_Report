# AUTO-GENERATED — 勿手改。运行: python3 scripts/build_dify_workflow_yaml.py
# 用法：复制本文件全部内容 → Dify 节点「parse_8d_json / 解析 8D JSON」

"""Dify 代码节点：解析 JSON — parse_8d_json

解析、校验 LLM 输出的 D1-D8 JSON，输出格式化字符串。
**模板+润色模式**：d4_context.report_skeleton 为代码生成的 8D 骨架；LLM 仅润色 D4 现象/why 正文，D5–D8 以骨架为准；parse 合并定稿。
D1/D2/D3 始终来自 mes_context。

【入参】
  llm_output   string  必填  生成全部 D1-D8.text  LLM 原始文本
  mes_context  object  可选  parse_data_bundle.mes_context  D1/D2/D3 权威来源
  d4_context   object  可选  build_d4_context.d4_context  D4 brief（供 LLM 参考）；LLM 失败时兜底
  action       string  可选  准备输入.action      默认 generate_all
  section      string  可选  准备输入.section     单节重生成 d1-d8

【出参】
  report_json string  格式化 8D JSON（Dify 须声明 String 类型）
  message     string  成功返回「成功」，失败返回原因
"""

from __future__ import annotations

import json
import re
from typing import Any
from pathlib import Path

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

MAX_ITEMS = 5
MAX_D3_ITEMS = 8
MAX_TEXT = 2000
MIN_WHY_STEPS = 3
MIN_D5_ITEMS = 3
MIN_LIST_ITEMS = 2

_EVIDENCE_TAG_RE = re.compile(r"\s*(?:\[[^\]]+\]\s*)+$")
_EVIDENCE_TAG_ANY_RE = re.compile(r"\[(MES|规则|规则库|待现场确认):[^\]]*\]")
_M1E_DIMS = frozenset({"人", "机", "料", "法", "环"})
_M1E_PREFIX_RE = re.compile(r"^【([人机料法环])】\s*")

SECTION_KEYS = {
    "d1": "d1_team",
    "d2": "d2_problem",
    "d3": "d3_containment",
    "d4": "d4_root_cause",
    "d5": "d5_corrective",
    "d6": "d6_verification",
    "d7": "d7_prevention",
    "d8": "d8_closure",
}

ALL_KEYS = list(SECTION_KEYS.values())
CODE_SECTION_KEYS = ("d1_team", "d2_problem", "d3_containment")
D4_SECTION_KEY = "d4_root_cause"

_PLACEHOLDER_RE = re.compile(r"\{\{[^}]+\}\}")
_LOW_QUALITY_TEXT = frozenset(
    {
        "待确认",
        "待进一步分析",
        "待现场确认",
        "需进一步分析原因",
        "待补充",
        "暂无",
        "未知",
        "n/a",
        "na",
    }
)
_WHY_TEMPLATE_RE = re.compile(r"^为什么（第\d+层）\?$")
# brief/MES 未出现时，常见「通用设备故障」编造信号
_FANTASY_TERMS = (
    "传感器校准",
    "控制回路",
    "CPK",
    "报警阈值",
    "响应滞后",
    "系统性偏差",
    "PM计划",
    "强制校准清单",
    "自动反馈",
    "设备日志显示",
)


def _as_str(val: Any, default: str = "", limit: int | None = None) -> str:
    if val is None:
        s = default
    else:
        s = str(val).strip() or default
    return s[:limit] if limit else s


def _has_placeholder(text: str) -> bool:
    return bool(_PLACEHOLDER_RE.search(text))


def _is_valid_why(text: str) -> bool:
    t = _as_str(text)
    if not t or _has_placeholder(t) or t in _LOW_QUALITY_TEXT:
        return False
    if _WHY_TEMPLATE_RE.match(t):
        return False
    return True


def _is_substantive(text: str, min_len: int = 6) -> bool:
    t = _as_str(text)
    if not t or _has_placeholder(t):
        return False
    if t.lower() in _LOW_QUALITY_TEXT or t in _LOW_QUALITY_TEXT:
        return False
    if _WHY_TEMPLATE_RE.match(t):
        return False
    return len(t) >= min_len


def _is_substantive_answer(text: str) -> bool:
    return _is_substantive(text, min_len=6)


def _append_evidence(answer: str, evidence: str) -> str:
    answer = _as_str(answer)
    evidence = _as_str(evidence)
    if not evidence or evidence in answer:
        return answer
    if evidence.startswith("["):
        return f"{answer} {evidence}".strip()
    if evidence in ("规则库", "待现场确认", "用户异常说明"):
        tag = evidence
        return f"{answer} [{tag}]".strip()
    if "待确认" in evidence or "待现场" in evidence:
        tag = "待现场确认"
    elif evidence.upper().startswith("MES") or "MES" in evidence:
        tag = "MES"
    else:
        tag = "规则库"
    return f"{answer} [{tag}: {evidence}]".strip()


def _why_seed_to_chain(seed: Any) -> list[dict[str, str]]:
    if not isinstance(seed, list):
        return []
    chain: list[dict[str, str]] = []
    for i, step in enumerate(seed[:5]):
        if not isinstance(step, dict):
            continue
        why = _as_str(step.get("why"), limit=200)
        answer = _append_evidence(_as_str(step.get("answer")), _as_str(step.get("evidence")))
        if why or answer:
            chain.append(
                {
                    "why": why or f"为什么（第{i + 1}层）?",
                    "answer": (answer or "待进一步分析")[:500],
                }
            )
    while len(chain) < MIN_WHY_STEPS:
        n = len(chain) + 1
        chain.append({"why": f"为什么（第{n}层）?", "answer": "待进一步分析"})
    return chain


def _why_chain_usable(raw: Any) -> bool:
    if not isinstance(raw, list) or len(raw) < MIN_WHY_STEPS:
        return False
    substantive = 0
    for step in raw[:5]:
        if not isinstance(step, dict):
            return False
        why = _as_str(step.get("why"))
        answer = _as_str(step.get("answer"))
        if _has_placeholder(why) or _has_placeholder(answer):
            return False
        if _is_valid_why(why) and _is_substantive_answer(answer):
            substantive += 1
    return substantive >= 2


def _fallback_d4_from_mes(mes_ctx: dict[str, Any]) -> dict[str, Any]:
    """d4_context 未接入时，用 mes_context 构造最小可用 D4。"""
    d2 = mes_ctx.get("d2_problem") if isinstance(mes_ctx.get("d2_problem"), dict) else {}
    phenomenon = _as_str(d2.get("phenomenon"))
    if not _is_substantive(phenomenon):
        part_no = _as_str(mes_ctx.get("part_no"))
        process = _as_str(d2.get("discovery_process") or mes_ctx.get("occurrence_process"))
        abnormal = _as_str(mes_ctx.get("abnormal_reason") or mes_ctx.get("problem_desc"))
        chunks: list[str] = []
        if part_no:
            chunks.append(f"料号{part_no}")
        if process and process not in _LOW_QUALITY_TEXT:
            chunks.append(f"在{process}工序")
        if abnormal:
            chunks.append(f"发生{abnormal}")
        rate = _as_str(mes_ctx.get("defect_rate"))
        if rate:
            chunks.append(f"不良率{rate}")
        phenomenon = "，".join(chunks) if chunks else phenomenon

    abnormal = _as_str(mes_ctx.get("abnormal_reason") or mes_ctx.get("problem_desc"))
    process = _as_str(d2.get("discovery_process") or mes_ctx.get("occurrence_process"))
    seed = [
        {
            "why": "为什么会出现该不良现象？",
            "answer": abnormal or "过程参数或操作偏离标准",
            "evidence": "用户异常说明",
        },
        {
            "why": f"为什么{process or '该'}工序未能拦截或控制？",
            "answer": "首件确认/巡检可能未覆盖该风险点",
            "evidence": "待现场确认",
        },
        {
            "why": "为什么标准、点检或培训存在漏洞？",
            "answer": "相关SOP/点检项可能未明确关键控制要求",
            "evidence": "规则库",
        },
    ]
    return {
        "defect_phenomenon": phenomenon or "待确认",
        "why_chain": _why_seed_to_chain(seed),
    }


def _strip_evidence_for_compare(text: str) -> str:
    t = _strip_evidence_tags(_as_str(text))
    return re.sub(r"\s+", "", t)


def _why_chain_copies_seed(why_chain: Any, seed: Any) -> bool:
    """检测 LLM 是否照抄 why_chain_seed（未做根因分析）。"""
    if not isinstance(why_chain, list) or not isinstance(seed, list):
        return False
    hits = 0
    checks = 0
    for step, s in zip(why_chain[:5], seed[:5]):
        if not isinstance(step, dict) or not isinstance(s, dict):
            continue
        checks += 1
        la = _strip_evidence_for_compare(step.get("answer"))
        sa = _strip_evidence_for_compare(s.get("answer"))
        if la and sa and la == sa:
            hits += 1
        elif la and sa and len(la) >= 48 and (la in sa or sa in la):
            hits += 1
    return checks >= 2 and hits >= 2


def _d4_text_blob(d4: dict[str, Any]) -> str:
    parts = [_as_str(d4.get("defect_phenomenon"))]
    why = d4.get("why_chain")
    if isinstance(why, list):
        for step in why:
            if isinstance(step, dict):
                parts.append(_as_str(step.get("why")))
                parts.append(_as_str(step.get("answer")))
    return " ".join(parts)


def _brief_vocabulary(d4_ctx: dict[str, Any], mes_ctx: dict[str, Any]) -> str:
    return json.dumps({"d4": d4_ctx, "mes": mes_ctx}, ensure_ascii=False)


def _brief_anchors(d4_ctx: dict[str, Any], mes_ctx: dict[str, Any]) -> list[str]:
    explicit = d4_ctx.get("analysis_anchors")
    if isinstance(explicit, list) and explicit:
        return [str(x).strip() for x in explicit if str(x).strip()]

    anchors: list[str] = []
    seen: set[str] = set()
    abnormal = _as_str(mes_ctx.get("abnormal_reason") or mes_ctx.get("problem_desc"))
    if abnormal and abnormal not in seen:
        seen.add(abnormal)
        anchors.append(abnormal)
    proc = _as_str((d4_ctx.get("process_chain") or {}).get("occurrence"))
    if proc and proc not in seen and proc not in _LOW_QUALITY_TEXT:
        seen.add(proc)
        anchors.append(proc)
    for item in d4_ctx.get("four_m1e") or []:
        if not isinstance(item, dict) or _as_str(item.get("relevance")) != "高":
            continue
        for part in re.split(r"[/、，,]", _as_str(item.get("check"))):
            p = part.strip()
            if len(p) >= 2 and p not in seen:
                seen.add(p)
                anchors.append(p)
    return anchors[:12]


def _anchor_hits(blob: str, anchors: list[str]) -> int:
    hits = 0
    for a in anchors:
        if a and a in blob:
            hits += 1
    return hits


def _fantasy_terms_in_d4(blob: str, d4_ctx: dict[str, Any], mes_ctx: dict[str, Any]) -> list[str]:
    vocab = _brief_vocabulary(d4_ctx, mes_ctx)
    found: list[str] = []
    for term in _FANTASY_TERMS:
        if term in blob and term not in vocab:
            found.append(term)
    return found


def _assess_d4_llm(
    llm_d4: Any,
    d4_ctx: dict[str, Any] | None,
    mes_ctx: dict[str, Any] | None,
) -> tuple[bool, list[str]]:
    """评估 LLM D4：结构有效 + 对齐 brief + 无常见编造。"""
    d4_ctx = d4_ctx or {}
    mes_ctx = mes_ctx or {}
    warnings: list[str] = []

    if not isinstance(llm_d4, dict):
        return False, ["D4 结构无效"]

    why = llm_d4.get("why_chain")
    if not _why_chain_usable(why):
        return False, ["D4 5Why 不完整或含占位/敷衍内容"]
    if not _is_substantive(_as_str(llm_d4.get("defect_phenomenon"))):
        return False, ["D4 defect_phenomenon 无效"]

    seed = d4_ctx.get("why_chain_seed")
    if seed and _why_chain_copies_seed(why, seed):
        return False, ["D4 照抄 why_chain_seed，须基于 brief 独立分析"]

    blob = _d4_text_blob(llm_d4)
    anchors = _brief_anchors(d4_ctx, mes_ctx)
    hits = _anchor_hits(blob, anchors)
    need = min(2, max(1, len(anchors))) if anchors else 1
    if anchors and hits < need:
        sample = "、".join(anchors[:4])
        warnings.append(f"D4 未覆盖 brief 关键项（命中 {hits}/{len(anchors)}，须体现：{sample}）")

    fantasy = _fantasy_terms_in_d4(blob, d4_ctx, mes_ctx)
    if fantasy:
        warnings.append(f"D4 含 brief/MES 未支持表述：{'、'.join(fantasy[:4])}")

    if warnings:
        return False, warnings
    return True, []


def _llm_d4_usable(
    llm_d4: Any,
    d4_ctx: dict[str, Any] | None = None,
    mes_ctx: dict[str, Any] | None = None,
) -> bool:
    usable, _ = _assess_d4_llm(llm_d4, d4_ctx, mes_ctx)
    return usable


def _d4_emergency_fallback(
    llm_d4: Any,
    d4_ctx: dict[str, Any],
    mes_ctx: dict[str, Any],
) -> tuple[dict[str, Any], bool]:
    """LLM 未通过质量检查时，用 brief 骨架兜底（不保留幻觉内容）。"""
    ctx_phenomenon = _as_str(d4_ctx.get("defect_phenomenon"))
    seed_chain = _why_seed_to_chain(d4_ctx.get("why_chain_seed"))
    if _why_chain_usable(seed_chain):
        merged_why = seed_chain
    else:
        merged_why = _fallback_d4_from_mes(mes_ctx).get("why_chain", [])

    phenomenon = ctx_phenomenon
    if not _is_substantive(phenomenon):
        phenomenon = _as_str(_fallback_d4_from_mes(mes_ctx).get("defect_phenomenon")) or phenomenon

    return (
        {"defect_phenomenon": phenomenon or "待确认", "why_chain": merged_why or []},
        True,
    )


def _clean_placeholder_list(items: list[str]) -> list[str]:
    return [item for item in items if item and not _has_placeholder(item)]


def _seed_has_content(seed: Any) -> bool:
    if not isinstance(seed, list):
        return False
    for step in seed:
        if not isinstance(step, dict):
            continue
        if _is_valid_why(_as_str(step.get("why"))):
            ans = _as_str(step.get("answer"))
            if ans and not _has_placeholder(ans):
                return True
    return False


def _strip_evidence_tags(text: str) -> str:
    t = _as_str(text)
    while True:
        cleaned = _EVIDENCE_TAG_RE.sub("", t).strip()
        if cleaned == t:
            return cleaned
        t = cleaned


def _clean_pending_detail(detail: str) -> str:
    d = _as_str(detail).strip()
    for prefix in ("待现场确认：", "待现场确认:", "现场确认：", "现场确认:"):
        if d.startswith(prefix):
            d = d[len(prefix) :].strip()
    return (d[:40] if d else "工艺核查")


def _canonical_evidence_tag(kind: str, detail: str) -> str:
    kind = _as_str(kind).replace("规则库", "规则")
    detail = _as_str(detail).strip(" ：:")
    if kind == "待现场确认":
        detail = _clean_pending_detail(detail)
    if not detail:
        detail = "工艺推断"
    if kind == "规则库":
        kind = "规则"
    return f"[{kind}:{detail}]"


def _evidence_tag_detail(tag: str) -> str:
    inner = _as_str(tag).strip()
    if inner.startswith("[") and inner.endswith("]"):
        inner = inner[1:-1]
    if ":" in inner:
        return inner.split(":", 1)[1].strip()
    return inner


def _pending_detail_key(text: str) -> str:
    """归一化待核实项文本，用于相似度比较。"""
    t = _as_str(text)
    for prefix in ("待现场确认：", "待现场确认:", "现场确认：", "现场确认:", "调取"):
        if t.startswith(prefix):
            t = t[len(prefix) :]
    t = re.sub(r"[\s,，、/]+", "", t)
    return t


def _pending_text_similar(a: str, b: str) -> bool:
    ka = _pending_detail_key(a)
    kb = _pending_detail_key(b)
    if not ka or not kb:
        return False
    if ka == kb or ka in kb or kb in ka:
        return True
    overlap = ("参数", "点检", "记录", "工艺", "设备", "首件", "保养", "当班")
    hits_a = {k for k in overlap if k in a}
    hits_b = {k for k in overlap if k in b}
    if len(hits_a) >= 2 and hits_a == hits_b:
        return True
    return False


def _pending_tag_similar(tag_a: str, tag_b: str) -> bool:
    if not tag_a or not tag_b:
        return False
    if tag_a == tag_b:
        return True
    da = _evidence_tag_detail(tag_a)
    db = _evidence_tag_detail(tag_b)
    if not da.startswith("待现场确认") and not db.startswith("待现场确认"):
        return da == db
    return _pending_text_similar(da, db)


def _distinct_pending_list(pending: list[str], d4_ctx: dict[str, Any]) -> list[str]:
    """去重并补全 pending_verification，保证中间层可分配不同核查项。"""
    out: list[str] = []
    for item in pending:
        text = _as_str(item).strip()
        if not text or any(_pending_text_similar(text, x) for x in out):
            continue
        out.append(text)

    for row in d4_ctx.get("four_m1e") or []:
        if not isinstance(row, dict) or _as_str(row.get("relevance")) != "高":
            continue
        check = _as_str(row.get("check"))
        if not check:
            continue
        candidate = check if check.startswith(("现场确认", "待现场确认", "调取")) else f"现场确认：{check}"
        if not any(_pending_text_similar(candidate, x) for x in out):
            out.append(candidate)

    process = _as_str((d4_ctx.get("process_chain") or {}).get("occurrence"))
    if process and process not in _LOW_QUALITY_TEXT:
        generic = f"调取{process}工序当班工艺参数与设备点检记录"
        if not any(_pending_text_similar(generic, x) for x in out):
            out.append(generic)

    return out[:6]


def _is_mes_verified_pending(text: str) -> bool:
    return _as_str(text).startswith("已核对MES")


def _pending_for_field_tags(pending: list[str]) -> list[str]:
    """已核对 MES 事实只进正文/pending 列表，不再包进 [待现场确认:…]。"""
    return [p for p in pending if not _is_mes_verified_pending(p)]


def _compact_param_value_l2(val: str, max_len: int = 18) -> str:
    s = (val or "").strip()
    if len(s) <= max_len:
        return s
    return s[: max_len - 1] + "…"


def _compact_ws_params_for_l2(params: list[dict], abnormal_reason: str = "") -> str:
    priority = ("上压力", "下压力", "压力", "PIN", "钉床", "对位", "平整", "治具", "显影")
    skip = ("油墨", "批号", "颜色", "备注")
    scored: list[tuple[int, str]] = []
    for p in params:
        if not isinstance(p, dict):
            continue
        name = _as_str(p.get("param_name"))
        val = _as_str(p.get("param_value"))
        if not name or not val:
            continue
        score = 0
        for i, kw in enumerate(priority):
            if kw in name:
                score += 200 - i * 10
        for kw in ("钉床", "压伤", "压力", "PIN"):
            if kw in abnormal_reason and kw in name:
                score += 40
        if any(s in name for s in skip):
            score -= 80
        scored.append((score, f"{name}={_compact_param_value_l2(val)}"))
    if not scored:
        return ""
    scored.sort(key=lambda x: x[0], reverse=True)
    picked: list[str] = []
    seen: set[str] = set()
    for score, part in scored:
        if score < 0:
            continue
        name = part.split("=", 1)[0]
        if name in seen:
            continue
        seen.add(name)
        picked.append(part)
        if len(picked) >= 4:
            break
    if not picked:
        picked = [p for _, p in scored[:4]]
    text = "，".join(picked)
    return text[:68] + "…" if len(text) > 68 else text


def _mes_batch_l2_tag(d4_ctx: dict[str, Any], mes_ctx: dict[str, Any]) -> str:
    """L2 用精简版报工参数（优先 ws_params_text_l2）。"""
    abnormal = _as_str(mes_ctx.get("abnormal_reason") or mes_ctx.get("problem_desc"))
    ev = d4_ctx.get("mes_batch_evidence")
    if isinstance(ev, dict) and ev.get("has_data"):
        params = _as_str(ev.get("ws_params_text_l2") or ev.get("ws_params_text"))
        eq = _as_str(ev.get("equipment_l2"))
        if params:
            if eq and len(params) + len(eq) + 1 <= 68:
                return _canonical_evidence_tag("MES", f"{params}@{eq}"[:72])
            return _canonical_evidence_tag("MES", params[:72])
        ws = _as_str(ev.get("ws_log_summary_l2") or ev.get("ws_log_summary"))
        if ws:
            return _canonical_evidence_tag("MES", ws[:48])
    batch = mes_ctx.get("batch_trace") if isinstance(mes_ctx.get("batch_trace"), dict) else {}
    if batch.get("has_data"):
        compact = _compact_ws_params_for_l2(
            [p for p in (batch.get("ws_params_at_occurrence") or []) if isinstance(p, dict)],
            abnormal,
        )
        if compact:
            return _canonical_evidence_tag("MES", compact[:72])
    return ""


def _mes_batch_ipqc_l3_tag(d4_ctx: dict[str, Any], mes_ctx: dict[str, Any]) -> str:
    ev = d4_ctx.get("mes_batch_evidence")
    if isinstance(ev, dict) and ev.get("ipqc_l3_tag"):
        raw = _as_str(ev.get("ipqc_l3_tag"))
        if raw.startswith("[") and raw.endswith("]"):
            inner = raw[1:-1]
            if ":" in inner:
                kind, detail = inner.split(":", 1)
                return _canonical_evidence_tag(kind, detail)
        return raw
    fn = globals().get("mes_ipqc_l3_tag")
    batch = mes_ctx.get("batch_trace") if isinstance(mes_ctx.get("batch_trace"), dict) else {}
    if callable(fn) and batch.get("has_data"):
        raw = _as_str(fn(batch))
        if raw.startswith("[") and raw.endswith("]"):
            inner = raw[1:-1]
            if ":" in inner:
                kind, detail = inner.split(":", 1)
                return _canonical_evidence_tag(kind, detail)
        return raw
    return ""


def _assign_middle_evidence_tags(
    middle_count: int,
    pending: list[str],
) -> list[str]:
    """为 L2…L(n-1) 分配互不相似的 [待现场确认:…] 标注。"""
    tags: list[str] = []
    cursor = 0
    for _ in range(middle_count):
        tag = ""
        while cursor < len(pending):
            pick = pending[cursor]
            cursor += 1
            candidate = _canonical_evidence_tag("待现场确认", pick[:40])
            if not any(_pending_tag_similar(candidate, prev) for prev in tags):
                tag = candidate
                break
        if not tag:
            tag = _canonical_evidence_tag("待现场确认", f"第{len(tags) + 1}项工艺核查")
        tags.append(tag)
    return tags


def _extract_trailing_evidence_tag(text: str) -> str:
    matches = list(_EVIDENCE_TAG_ANY_RE.finditer(_as_str(text)))
    if not matches:
        return ""
    inner = matches[-1].group(0)[1:-1]
    if ":" not in inner:
        return ""
    kind, detail = inner.split(":", 1)
    return _canonical_evidence_tag(kind, detail)


def _mes_evidence_label(mes_ctx: dict[str, Any]) -> str:
    """L1 标注：优先用用户异常说明短词，如「钉床压伤」。"""
    abnormal = _as_str(mes_ctx.get("abnormal_reason") or mes_ctx.get("problem_desc"))
    if not abnormal:
        proc = _as_str(
            (mes_ctx.get("d2_problem") or {}).get("discovery_process")
            if isinstance(mes_ctx.get("d2_problem"), dict)
            else mes_ctx.get("occurrence_process")
        )
        return f"{proc}工序异常" if proc and proc not in _LOW_QUALITY_TEXT else "客诉描述"
    if len(abnormal) <= 16:
        return abnormal
    for kw in ("钉床压伤", "PAD偏移", "阻焊不良", "压伤", "钉床", "偏移"):
        if kw in abnormal:
            return kw
    return abnormal[:16] + ("…" if len(abnormal) > 16 else "")


def _rule_evidence_label(d4_ctx: dict[str, Any], mes_ctx: dict[str, Any]) -> str:
    """最后一层标注：如「钉床压伤+阻焊」，与规则库 why_seed 写法一致。"""
    abnormal = _mes_evidence_label(mes_ctx)
    process = _as_str(
        (mes_ctx.get("d2_problem") or {}).get("discovery_process")
        if isinstance(mes_ctx.get("d2_problem"), dict)
        else ""
    )
    if not process or process in _LOW_QUALITY_TEXT:
        process = _as_str((d4_ctx.get("process_chain") or {}).get("occurrence"))
    if abnormal and process and process not in _LOW_QUALITY_TEXT:
        if process in abnormal:
            return abnormal
        return f"{abnormal}+{process}"
    if abnormal:
        return abnormal
    rules = d4_ctx.get("matched_rule_ids")
    if isinstance(rules, list) and rules:
        return _as_str(rules[0])
    return "Control Plan/SOP"


def _infer_d4_evidence_tag(
    idx: int,
    total: int,
    answer: str,
    d4_ctx: dict[str, Any],
    mes_ctx: dict[str, Any],
    pending: list[str],
    *,
    middle_tags: list[str] | None = None,
) -> str:
    if idx == total - 1:
        return _canonical_evidence_tag("规则", _rule_evidence_label(d4_ctx, mes_ctx))

    if idx == 0:
        return _canonical_evidence_tag("MES", _mes_evidence_label(mes_ctx))

    if middle_tags is not None:
        mid_idx = idx - 1
        if 0 <= mid_idx < len(middle_tags):
            return middle_tags[mid_idx]

    if pending and idx - 1 < len(pending):
        pick = pending[idx - 1]
    elif pending:
        pick = pending[-1]
    else:
        pick = "工艺参数与点检记录"
    return _canonical_evidence_tag("待现场确认", pick[:40])


def _strip_m1e_prefix(text: str) -> str:
    return _M1E_PREFIX_RE.sub("", _as_str(text)).lstrip()


def _high_four_m1e_dims(d4_ctx: dict[str, Any]) -> list[str]:
    dims: list[str] = []
    for row in d4_ctx.get("four_m1e") or []:
        if not isinstance(row, dict) or _as_str(row.get("relevance")) != "高":
            continue
        dim = _as_str(row.get("dim"))
        if dim in _M1E_DIMS and dim not in dims:
            dims.append(dim)
    return dims


def _infer_m1e_dim(
    idx: int,
    total: int,
    body: str,
    d4_ctx: dict[str, Any],
    why: str = "",
    mes_ctx: dict[str, Any] | None = None,
) -> str:
    """【人机料法环】：正文语义优先，规则 l_m1e 为 hint，末层固定【法】。"""
    high = _high_four_m1e_dims(d4_ctx)
    high_set = set(high)
    q = _as_str(why)
    text = f"{q} {body}"

    rule_hint = ""
    rule_pack = d4_ctx.get("matched_rule")
    if isinstance(rule_pack, dict):
        raw = rule_pack.get("l_m1e")
        if isinstance(raw, list) and idx < len(raw):
            hint = _as_str(raw[idx])
            if hint in _M1E_DIMS:
                rule_hint = hint

    def allow(dim: str) -> str:
        if not high or dim in high_set or dim in ("机", "法"):
            return dim
        return dim if dim in _M1E_DIMS else high[idx % len(high)]

    def from_content() -> str | None:
        if idx == total - 1:
            return "法"
        if idx == 0:
            if any(k in text for k in ("板翘", "板厚", "辅料", "来料", "油墨批次", "涨缩批次")):
                return "料"
            if any(k in text for k in ("掉刀", "断刀", "压伤", "钉床", "磨损", "主轴", "PIN", "设备", "钻咀")):
                return "机"
            return None
        if idx == total - 2 and total >= 3:
            if any(
                k in text
                for k in (
                    "SOP",
                    "WI",
                    "Control Plan",
                    "PFMEA",
                    "标准",
                    "MES",
                    "锁机",
                    "防错",
                    "CCP",
                    "未定义",
                    "缺乏",
                )
            ):
                return "法"
        if idx == 1 and total >= 3:
            process_control = any(
                k in text
                for k in (
                    "点检",
                    "换刀流程",
                    "流程未能",
                    "未能识别",
                    "未能拦截",
                    "未严格执行",
                    "SOP",
                    "WI",
                    "标准",
                    "MES",
                    "计数",
                )
            )
            physical = any(
                k in text
                for k in (
                    "掉刀",
                    "断刀",
                    "钻咀",
                    "主轴",
                    "夹头",
                    "PIN",
                    "压力",
                    "钉床",
                    "磨损",
                    "寿命超限",
                )
            )
            if process_control and not any(k in text for k in ("操作员疏忽", "人员未", "培训不足")):
                return "法"
            if physical and not process_control:
                return "机"
        if any(k in text for k in ("温湿度", "洁净", "环境")):
            return "环"
        if any(
            k in text
            for k in ("SOP", "Control Plan", "作业指导", "WI", "点检标准", "PFMEA", "标准缺失", "未定义")
        ):
            return "法"
        if any(k in text for k in ("操作员", "培训记录", "人员未", "未执行", "人为")):
            return "人"
        if any(k in text for k in ("设备", "机台", "磨损", "保养")):
            return "机"
        if any(k in text for k in ("点检", "首件", "换刀")) and idx >= 1:
            return "法"
        return None

    content_dim = from_content()
    if content_dim:
        return allow(content_dim)
    if rule_hint:
        return allow(rule_hint)

    if idx == 0:
        return allow("机")
    if idx == total - 1:
        return allow("法")
    return allow("法") if idx >= total - 2 else allow("机")


def _redistribute_m1e_dims(dims: list[str], d4_ctx: dict[str, Any]) -> list[str]:
    """若各层维度完全相同，强制拉开：首层【机】、末层【法】。"""
    if len(dims) < 2 or len(set(dims)) > 1:
        return dims
    high = _high_four_m1e_dims(d4_ctx)
    high_set = set(high)
    out = list(dims)
    if not high or "机" in high_set:
        out[0] = "机"
    if not high or "法" in high_set:
        out[-1] = "法"
    if len(out) >= 4:
        mid = "法" if "法" in high_set or not high else (high[0] if high else "法")
        alt = "机" if mid == "法" and ("机" in high_set or not high) else mid
        for i in range(1, len(out) - 1):
            out[i] = alt if i % 2 else mid
    return out


def _parse_d4_answer_parts(answer: str) -> tuple[str, str, str | None]:
    """返回 (m1e_dim|'', body无标注, evidence_tag|None)。"""
    raw = _as_str(answer)
    dim = ""
    m = _M1E_PREFIX_RE.match(raw)
    if m and m.group(1) in _M1E_DIMS:
        dim = m.group(1)
        raw = raw[m.end() :]
    tag = _extract_trailing_evidence_tag(raw)
    body = _strip_evidence_tags(raw)
    return dim, body, tag or None


_MECHANICAL_KW = (
    "掉刀",
    "断刀",
    "钻咀",
    "主轴",
    "夹头",
    "PIN",
    "钉床",
    "压伤",
    "压力",
    "磨损",
    "钻孔",
    "漏钻",
)
_MANAGEMENT_KW = (
    "SOP",
    "Control Plan",
    "标准缺失",
    "量化基准",
    "缺乏针对",
    "未定义",
    "WI",
    "点检标准",
    "PFMEA",
)
_OPERATOR_BLAME_KW = ("未严格执行", "未按", "操作员", "人员未", "人为", "未执行", "未巡检", "疏忽")
_L2_PROCESS_KW = (
    "点检", "参数", "精度", "CCD", "对位", "工艺窗口", "校准", "设定", "磨损", "PIN", "压力",
    "能量", "菲林", "曝光", "钻咀", "主轴", "夹头", "识别", "拦截", "偏差",
)


def _primary_d4_rule_id(d4_ctx: dict[str, Any], mes_ctx: dict[str, Any]) -> str:
    """D4 主匹配规则 ID（优先 d4_context，其次关键词推断）。"""
    pack = d4_ctx.get("matched_rule")
    if isinstance(pack, dict):
        rid = _as_str(pack.get("id"))
        if rid:
            return rid
    rules = d4_ctx.get("matched_rule_ids")
    if isinstance(rules, list) and rules:
        rid = _as_str(rules[0])
        if rid:
            return rid
    blob = f"{_mes_evidence_label(mes_ctx)} {_as_str(mes_ctx.get('problem_desc'))}"
    if any(k in blob for k in ("漏钻", "掉刀", "断刀", "钻孔不良", "孔位漏", "未钻孔", "少孔")):
        return "drill_miss"
    if any(k in blob for k in ("钉床", "钉床压伤")) or ("压伤" in blob and "偏移" not in blob):
        return "nail_bed_crush"
    if any(k in blob for k in ("PAD偏移", "PAD位偏移", "BGA偏", "偏位", "对位偏", "曝光偏", "图形偏移", "偏移")):
        return "pad_offset"
    if any(k in blob for k in ("蚀刻不净", "残铜", "线路缺口")):
        return "etch_unclean"
    if any(k in blob for k in ("显影不净", "阻焊不良", "油墨起泡")):
        return "solder_mask_defect"
    return "default"


def _get_rule_pack(d4_ctx: dict[str, Any], mes_ctx: dict[str, Any]) -> dict[str, Any]:
    """从 brief 读取 matched_rule；无则从 why_chain_seed 推导 layer_semantics。"""
    pack = d4_ctx.get("matched_rule")
    if isinstance(pack, dict) and _as_str(pack.get("id")):
        return pack
    rid = _primary_d4_rule_id(d4_ctx, mes_ctx)
    semantics: dict[str, str] = {}
    seed = d4_ctx.get("why_chain_seed")
    if isinstance(seed, list):
        for i, step in enumerate(seed[:4]):
            if isinstance(step, dict):
                ans = _as_str(step.get("answer"))
                if ans and not _has_placeholder(ans):
                    semantics[f"l{i + 1}"] = ans
    return {"id": rid, "layer_semantics": semantics, "l_m1e": [], "domain_keywords": [], "forbidden_terms": []}


def _why_chain_layer_body(why_chain: list[dict[str, str]], idx: int) -> str:
    if idx < 0 or idx >= len(why_chain):
        return ""
    _, body, _ = _parse_d4_answer_parts(_as_str(why_chain[idx].get("answer")))
    return body


def _text_has_any(text: str, keywords: tuple[str, ...] | list[str]) -> bool:
    return any(k in text for k in keywords)


def _list_has_forbidden_terms(items: list[str], d4_ctx: dict[str, Any]) -> bool:
    """检测列表项是否含 matched_rule.forbidden_terms（跨域污染兜底）。"""
    pack = d4_ctx.get("matched_rule") if isinstance(d4_ctx.get("matched_rule"), dict) else {}
    forbidden = pack.get("forbidden_terms") or []
    if not isinstance(forbidden, list) or not forbidden:
        return False
    blob = " ".join(_as_str(i) for i in items).lower()
    return any(_as_str(t) and _as_str(t).lower() in blob for t in forbidden)


def _d4_coherence_issues(
    why_chain: list[dict[str, str]],
    rule_pack: dict[str, Any],
    mes_ctx: dict[str, Any],
) -> list[str]:
    """检测 5Why 逻辑断裂、跨域污染、L1 偏离规则域等；通过则保留 LLM 原文。"""
    issues: list[str] = []
    total = len(why_chain)
    if total < 3:
        return issues

    l1 = _why_chain_layer_body(why_chain, 0)
    l2 = _why_chain_layer_body(why_chain, 1)
    l3 = _why_chain_layer_body(why_chain, total - 2)
    blob = " ".join(_why_chain_layer_body(why_chain, i) for i in range(total))

    l1_mech = _text_has_any(l1, _MECHANICAL_KW)
    l3_mgmt = _text_has_any(l3, _MANAGEMENT_KW) and not _text_has_any(l3, _MECHANICAL_KW)
    l2_mgmt = _text_has_any(l2, _MANAGEMENT_KW) and not _text_has_any(l2, _MECHANICAL_KW)
    l2_operator = _text_has_any(l2, _OPERATOR_BLAME_KW)
    l2_process = _text_has_any(l2, _L2_PROCESS_KW) and not l2_operator

    if l1_mech and l3_mgmt and (l2_mgmt or l2_operator) and not l2_process:
        issues.append("logic_break_mechanical_to_sop")
    elif l2_operator and _text_has_any(l3, ("标准缺失", "缺乏", "未定义", "量化")):
        issues.append("operator_vs_standard_conflict")

    forbidden = rule_pack.get("forbidden_terms") or []
    if isinstance(forbidden, list):
        if any(_as_str(t) and _as_str(t) in blob for t in forbidden):
            issues.append("cross_domain_pollution")

    domain_kw = rule_pack.get("domain_keywords") or []
    semantics = rule_pack.get("layer_semantics") or {}
    if (
        isinstance(domain_kw, list)
        and domain_kw
        and isinstance(semantics, dict)
        and semantics.get("l1")
        and not _text_has_any(l1, domain_kw)
    ):
        issues.append("l1_off_domain")

    return issues


def _semantics_from_seed(d4_ctx: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    seed = d4_ctx.get("why_chain_seed")
    if not isinstance(seed, list):
        return out
    for i, step in enumerate(seed[:4]):
        if isinstance(step, dict):
            ans = _as_str(step.get("answer"))
            if ans and not _has_placeholder(ans):
                out[f"l{i + 1}"] = ans
    return out


def _layers_to_patch(issues: list[str], total: int) -> set[int]:
    """按问题类型决定需用规则骨架替换的层（0-based）。"""
    layers: set[int] = set()
    if "cross_domain_pollution" in issues:
        layers.update(range(total))
    if "logic_break_mechanical_to_sop" in issues:
        if total > 1:
            layers.add(1)
        if total >= 3:
            layers.add(total - 2)
    if "operator_vs_standard_conflict" in issues and total >= 2:
        layers.add(1)
    if "l1_off_domain" in issues:
        layers.add(0)
    return layers


def _apply_rule_semantics_patch(
    why_chain: list[dict[str, str]],
    rule_pack: dict[str, Any],
    d4_ctx: dict[str, Any],
    mes_ctx: dict[str, Any],
    issues: list[str],
) -> list[dict[str, str]]:
    """仅替换不一致层，其余保留 LLM 推理。"""
    semantics = dict(rule_pack.get("layer_semantics") or {})
    if not semantics:
        semantics = _semantics_from_seed(d4_ctx)
    if not semantics:
        return why_chain

    total = len(why_chain)
    patch_layers = _layers_to_patch(issues, total)
    if not patch_layers:
        return why_chain

    process = _process_label(d4_ctx, mes_ctx)
    pending = _pending_list(d4_ctx)
    equip_check = pending[0] if pending else "关键设备参数/点检记录"
    sop_check = pending[1] if len(pending) > 1 else "相关SOP与首件确认"

    out: list[dict[str, str]] = []
    for idx, step in enumerate(why_chain):
        why = _as_str(step.get("why"), limit=200)
        _, body, tag = _parse_d4_answer_parts(_as_str(step.get("answer")))
        layer_key = f"l{idx + 1}"
        if idx in patch_layers and semantics.get(layer_key):
            body = semantics[layer_key].replace("{process}", process)
            if idx == 1:
                tag = f"[待现场确认:{equip_check}]"
            elif idx == total - 2:
                tag = f"[待现场确认:{sop_check}]"
            elif idx == total - 1:
                tag = None
        parts = [body]
        if tag:
            parts.append(tag)
        out.append({"why": why or f"为什么（第{idx + 1}层）?", "answer": " ".join(parts).strip()[:500]})
    return out


def _refine_d4_why_semantics(
    why_chain: list[dict[str, str]],
    d4_ctx: dict[str, Any],
    mes_ctx: dict[str, Any],
) -> tuple[list[dict[str, str]], list[str]]:
    """尊重 LLM 输出；仅在不一致时用规则 layer_semantics 按层修补。"""
    if not why_chain or len(why_chain) < 3:
        return why_chain, []
    rule_pack = _get_rule_pack(d4_ctx, mes_ctx)
    issues = _d4_coherence_issues(why_chain, rule_pack, mes_ctx)
    if not issues:
        return why_chain, []
    patched = _apply_rule_semantics_patch(why_chain, rule_pack, d4_ctx, mes_ctx, issues)
    return patched, issues


def _rule_l_m1e_dims(d4_ctx: dict[str, Any], total: int) -> list[str] | None:
    """matched_rule.l_m1e 为权威维度序列（YAML 维护，非 rule_id 硬编码）。"""
    pack = d4_ctx.get("matched_rule")
    if not isinstance(pack, dict):
        return None
    raw = pack.get("l_m1e")
    if not isinstance(raw, list) or not raw:
        return None
    dims: list[str] = []
    for i in range(total):
        if i < len(raw):
            d = _as_str(raw[i])
            dims.append(d if d in _M1E_DIMS else "法")
        elif dims:
            dims.append(dims[-1])
        else:
            dims.append("法")
    return dims


def _ensure_d4_m1e_prefix(
    why_chain: list[dict[str, str]],
    d4_ctx: dict[str, Any],
    mes_ctx: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """answer 开头统一为【人/机/料/法/环】；有 matched_rule.l_m1e 时以规则为准。"""
    if not why_chain:
        return why_chain
    total = len(why_chain)
    bodies: list[str] = []
    tags: list[str | None] = []
    whys: list[str] = []
    for idx, step in enumerate(why_chain):
        whys.append(_as_str(step.get("why"), limit=200) or f"为什么（第{idx + 1}层）?")
        _, body, tag = _parse_d4_answer_parts(_as_str(step.get("answer")))
        bodies.append(body)
        tags.append(tag)

    rule_dims = _rule_l_m1e_dims(d4_ctx, total)
    if rule_dims:
        dims = rule_dims
    else:
        dims = [
            _infer_m1e_dim(i, total, bodies[i], d4_ctx, whys[i], mes_ctx)
            for i in range(total)
        ]
        dims = _redistribute_m1e_dims(dims, d4_ctx)

    out: list[dict[str, str]] = []
    for idx in range(total):
        parts = [f"【{dims[idx]}】{bodies[idx]}"]
        if tags[idx]:
            parts.append(tags[idx])
        out.append({"why": whys[idx], "answer": " ".join(parts).strip()[:500]})
    return out


def _ensure_d4_evidence_tags(
    why_chain: list[dict[str, str]],
    d4_ctx: dict[str, Any],
    mes_ctx: dict[str, Any],
) -> list[dict[str, str]]:
    """统一 D4 answer 末尾证据标注；中间层强制按 pending 分配，避免同义重复。"""
    if not why_chain:
        return why_chain
    pending = _distinct_pending_list(_pending_list(d4_ctx), d4_ctx)
    pending_for_tags = _pending_for_field_tags(pending)
    total = len(why_chain)
    middle_count = max(0, total - 2)
    middle_tags = _assign_middle_evidence_tags(middle_count, pending_for_tags)
    mes_l2 = _mes_batch_l2_tag(d4_ctx, mes_ctx)
    mes_ipqc_l3 = _mes_batch_ipqc_l3_tag(d4_ctx, mes_ctx)
    if mes_l2 and middle_count >= 1:
        middle_tags[0] = mes_l2
    if mes_ipqc_l3 and middle_count >= 2:
        middle_tags[1] = mes_ipqc_l3
    out: list[dict[str, str]] = []
    mid_ptr = 0
    for idx, step in enumerate(why_chain):
        why = _as_str(step.get("why"), limit=200)
        answer = _as_str(step.get("answer"), limit=500)
        _, body, _ = _parse_d4_answer_parts(answer)
        if idx == 0:
            tag = _infer_d4_evidence_tag(idx, total, body, d4_ctx, mes_ctx, pending)
        elif idx == total - 1:
            tag = _infer_d4_evidence_tag(idx, total, body, d4_ctx, mes_ctx, pending)
        else:
            tag = middle_tags[mid_ptr]
            mid_ptr += 1
        out.append({"why": why or f"为什么（第{idx + 1}层）?", "answer": f"{body} {tag}".strip()[:500]})
    return out


def _usable_list_items(items: list[str], min_len: int = 8) -> list[str]:
    return [i for i in _clean_placeholder_list(items) if _is_substantive(i, min_len=min_len)]


def _list_needs_fallback(items: list[str], min_count: int = MIN_LIST_ITEMS, min_len: int = 8) -> bool:
    good = _usable_list_items(items, min_len=min_len)
    return len(good) < min_count


def _dedupe_preserve(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        key = item.strip()
        if key and key not in seen:
            seen.add(key)
            out.append(key)
    return out


def _root_causes_from_why(why_chain: Any) -> list[str]:
    causes: list[str] = []
    if not isinstance(why_chain, list):
        return causes
    for step in reversed(why_chain):
        if not isinstance(step, dict):
            continue
        ans = _strip_m1e_prefix(_strip_evidence_tags(_as_str(step.get("answer"))))
        if _is_substantive(ans, min_len=10):
            causes.append(ans[:120])
    return _dedupe_preserve(causes)[:3]


def _pending_list(d4_ctx: dict[str, Any]) -> list[str]:
    pending = d4_ctx.get("pending_verification")
    return [
        str(x).strip()
        for x in (pending if isinstance(pending, list) else [])
        if str(x).strip() and _is_substantive(str(x).strip(), min_len=4)
    ]


def _process_label(d4_ctx: dict[str, Any], mes_ctx: dict[str, Any]) -> str:
    d2 = mes_ctx.get("d2_problem") if isinstance(mes_ctx.get("d2_problem"), dict) else {}
    process = _as_str(d2.get("discovery_process"))
    if not process or process in _LOW_QUALITY_TEXT:
        process = _as_str((d4_ctx.get("process_chain") or {}).get("occurrence"))
    if not process or process in _LOW_QUALITY_TEXT:
        process = _as_str(mes_ctx.get("excep_process"))
    return process if process and process not in _LOW_QUALITY_TEXT else "相关"


def _d5_high_m1e_checks(d4_ctx: dict[str, Any]) -> list[str]:
    checks: list[str] = []
    for row in d4_ctx.get("four_m1e") or []:
        if not isinstance(row, dict) or _as_str(row.get("relevance")) != "高":
            continue
        check = _as_str(row.get("check"))
        if check:
            checks.append(check)
    return checks


def _d5_systemic_subject(d4_ctx: dict[str, Any], mes_ctx: dict[str, Any], body: str) -> str:
    checks = _d5_high_m1e_checks(d4_ctx)
    if checks:
        return checks[0][:36]
    abnormal = _mes_evidence_label(mes_ctx)
    if abnormal:
        return abnormal
    return (body[:24] + "…") if len(body) > 24 else (body or "关键工艺参数")


_GENERIC_D5_PATTERNS = (
    r"针对根因「",
    r"制定并落实永久纠正措施",
    r"对应D4根因",
    r"^更新 PFMEA / Control Plan",
    r"^对同料号、同工序在制品加严检验",
    r"^在.+工序开展换型首件确认与关键参数加严巡检$",
    r"修订「.+」相关SOP/点检标准并落实培训",
)


def _is_generic_d5_item(text: str) -> bool:
    if not _is_usable_d5_item(text):
        return True
    t = _as_str(text)
    if not t.startswith("【D4-L"):
        for pat in _GENERIC_D5_PATTERNS:
            if re.search(pat, t):
                return True
    return False


def _rule_layer_hint(
    rule_pack: dict[str, Any],
    layer_idx: int,
    hint_key: str,
    process: str,
) -> str:
    """从 matched_rule 的 d5_hints/d6_hints 读取按层模板（0-based layer_idx）。"""
    hints = rule_pack.get(hint_key) or {}
    if not isinstance(hints, dict):
        return ""
    text = _as_str(hints.get(f"l{layer_idx + 1}"))
    return text.replace("{process}", process) if text else ""


def _d5_action_for_why_step(
    idx: int,
    total: int,
    step: dict[str, Any],
    d4_ctx: dict[str, Any],
    mes_ctx: dict[str, Any],
) -> str:
    """按 D4 why 单层生成一条可执行的永久纠正措施（含【D4-Ln】追溯）。"""
    dim, body, tag = _parse_d4_answer_parts(_as_str(step.get("answer")))
    process = _process_label(d4_ctx, mes_ctx)
    layer = idx + 1
    prefix = f"【D4-L{layer}】"
    rule_pack = _get_rule_pack(d4_ctx, mes_ctx)
    hint = _rule_layer_hint(rule_pack, idx, "d5_hints", process)
    if hint:
        return f"{prefix}{hint}"
    blob = f"{body} {_evidence_tag_detail(tag or '')}"
    checks = _d5_high_m1e_checks(d4_ctx)
    check_hint = checks[0] if checks else ""

    if idx == 0:
        if any(k in blob for k in ("钉床", "PIN", "压伤")):
            return (
                f"{prefix}校准{process}钉床压力至工艺标准窗口，更换变形/磨损PIN并整平对位，"
                f"换型首件确认板面无机械压伤后再量产"
            )
        if any(k in blob for k in ("菲林", "擦花", "擦伤", "菲林印")):
            return (
                f"{prefix}菲林工位加装防擦碰保护条/专用周转架，规范取放路径；"
                f"换型首件5倍放大镜全检图形无擦花/损伤后再量产"
            )
        if any(k in blob for k in ("偏移", "PAD", "BGA", "对位", "CCD", "曝光", "涨缩", "Mark")):
            return (
                f"{prefix}校准{process}曝光/对位系统至标准窗口，锁定对位参数，"
                f"换型首件X-RAY/AOI全尺寸测量确认PAD位置合格后再量产"
            )
        if any(k in blob for k in ("高低差", "连锡", "拒焊", "上锡")):
            return (
                f"{prefix}调整{process}阻焊印刷参数/网目使最小焊盘油墨厚度符合标准，"
                f"超差批次隔离返工并复测切片"
            )
        if any(k in blob for k in ("露铜", "假性")):
            return (
                f"{prefix}按铜厚评估{process}阻焊印刷次数与网目，线角/线面厚度不足批次补印并切片确认"
            )
        if any(k in blob for k in ("二维码", "扫码", "重码")):
            return (
                f"{prefix}复位{process}喷码/激光参数并启用防重码联网防呆，异常批次全检等级后放行"
            )
        if any(k in blob for k in ("掉刀", "断刀", "漏钻", "钻咀", "钻孔")):
            return (
                f"{prefix}更换异常钻咀并校验{process}主轴同心度/夹头压力，"
                f"首件100%AOI/X-RAY全孔确认合格后再量产"
            )
        if dim == "料":
            return f"{prefix}锁定并追溯异常批次原辅材料，更换合格批次并更新来料检验标准"
        return (
            f"{prefix}恢复{process}工序关键设备/工艺参数至标准窗口，"
            f"完成首件确认与记录归档后再恢复量产"
        )

    if idx == total - 1:
        subject = _d5_systemic_subject(d4_ctx, mes_ctx, body)
        return (
            f"{prefix}更新Control Plan/PFMEA，将「{subject}」纳入CCP管控并完成ECN，"
            f"横展至同工序同结构产品并培训考核"
        )

    # 倒数第 2 层（通常 L3）→ 文件/首件/SOP
    if idx == total - 2 and total >= 3:
        if any(k in blob for k in ("钉床", "PIN", "压力")) and "偏移" not in blob:
            return (
                f"{prefix}修订《{process}钉床操作SOP/WI》，首件强制检查压力/PIN对位/板面压痕，"
                f"完成班组培训与考核，不合格不得流转"
            )
        if any(k in blob for k in ("偏移", "PAD", "对位", "CCD", "曝光", "Mark", "涨缩")):
            return (
                f"{prefix}修订《{process}对位/曝光操作SOP/WI》，首件强制Mark对位与X-RAY/AOI全尺寸测量，"
                f"完成班组培训与考核，不合格不得流转"
            )
        if any(k in blob for k in ("MES", "锁机", "刀具寿命", "换刀", "防错", "计数")):
            return (
                f"{prefix}IT/设备/MES联合配置{process}刀具寿命阈值与超限锁机/报警逻辑，"
                f"完成参数文件化、权限管控与上线验证"
            )
        if check_hint:
            return (
                f"{prefix}修订{process}相关SOP/WI，将「{check_hint[:28]}」写入首件确认与点检标准，"
                f"完成班组培训与考核"
            )
        return (
            f"{prefix}修订{process}相关SOP/WI，补充首件确认与点检标准，"
            f"完成班组培训与考核后上岗"
        )

    # 中间层（通常 L2）→ 设备参数/点检/过程控制（禁止以再培训替代过程管控）
    if idx >= 1 and idx < total - 1:
        if dim == "料":
            return (
                f"{prefix}锁定并追溯异常批次原辅材料，更新来料检验标准并通知供应商整改"
            )

        if any(k in blob for k in ("钉床", "PIN", "压力", "压伤")):
            focus = check_hint[:28] if check_hint else "钉床压力/PIN对位"
            return (
                f"{prefix}建立{process}「{focus}」点检表，每班开班前检测并记录，"
                f"超差停机调整后再开线"
            )
        if any(k in blob for k in ("偏移", "PAD", "CCD", "曝光", "Mark", "涨缩")):
            focus = check_hint[:28] if check_hint else "曝光对位/CCD精度"
            return (
                f"{prefix}建立{process}「{focus}」点检表，每班开班前检测并记录，"
                f"超差停机调整后再开线"
            )
        if any(k in blob for k in ("掉刀", "断刀", "漏钻", "钻咀", "主轴", "夹头", "刀具寿命")):
            focus = check_hint[:28] if check_hint else "钻咀寿命/主轴/夹头"
            return (
                f"{prefix}建立{process}「{focus}」开班点检表，MES刀具计数清零并校准，"
                f"超差立即停机换刀并记录"
            )
        if any(k in blob for k in ("平整度", "点检")):
            focus = check_hint[:28] if check_hint else "关键设备参数"
            return (
                f"{prefix}建立{process}「{focus}」点检表，每班开班前检测并记录，"
                f"超差停机调整后再开线"
            )

        if check_hint:
            return (
                f"{prefix}锁定{process}当班工艺参数，按「{check_hint[:28]}」补全点检与首件检验并归档"
            )
        return (
            f"{prefix}锁定{process}当班关键工艺参数，补齐设备点检与首件检验记录归档"
        )

    return f"{prefix}落实{process}工序纠正措施并留存记录"


def _build_d5_from_why_chain(
    why_chain: Any,
    d4_ctx: dict[str, Any],
    mes_ctx: dict[str, Any],
) -> list[str]:
    """D5 与 D4 why_chain 逐层一一对应，生成可执行永久纠正措施。"""
    if not isinstance(why_chain, list):
        return []
    items: list[str] = []
    total = len(why_chain)
    for idx, step in enumerate(why_chain):
        if not isinstance(step, dict):
            continue
        action = _d5_action_for_why_step(idx, total, step, d4_ctx, mes_ctx)
        if _is_substantive(action, min_len=12):
            items.append(action[:500])
    return _dedupe_preserve(items)


def _build_d6_from_d5(
    d5_items: list[str],
    mes_ctx: dict[str, Any],
    d4_ctx: dict[str, Any] | None = None,
) -> list[str]:
    """D6 验证标准与 D5 对策逐条对应，按层级给出可量化验收。"""
    d4_ctx = d4_ctx or {}
    rule_pack = _get_rule_pack(d4_ctx, mes_ctx)
    process = _process_label(d4_ctx, mes_ctx)
    criteria: list[str] = []
    rate = _as_str(mes_ctx.get("defect_rate"))
    rate_note = f"（改善前{rate}）" if rate and rate not in _LOW_QUALITY_TEXT else ""
    for item in d5_items:
        if not _is_substantive(item, min_len=12):
            continue
        m = re.match(r"【D4-L(\d+)】(.+)", item)
        layer = m.group(1) if m else "?"
        body = (m.group(2) if m else item).lower()
        layer_idx = int(layer) - 1 if layer.isdigit() else -1
        hint = _rule_layer_hint(rule_pack, layer_idx, "d6_hints", process) if layer_idx >= 0 else ""
        if hint:
            criteria.append(f"【验D5-L{layer}】{hint}")
            continue
        if layer == "1" or any(k in body for k in ("校准", "更换", "恢复", "复位", "钻咀", "主轴")):
            crit = (
                f"连续3批次或累计≥500片无同类不良{rate_note}，"
                f"100%全检或加严AQL抽样，首件/换型确认记录完整"
            )
        elif "mes" in body or "锁机" in body or "防错" in body or "刀具寿命" in body:
            crit = (
                "模拟刀具寿命超限输入，MES触发锁机/报警且设备无法继续加工，"
                "IT/MES联调测试记录归档"
            )
        elif "点检表" in body or "点检" in body:
            crit = f"点检表运行≥2周，开班前记录完整，超差停机处置率100%"
        elif "sop" in body or "wi" in body or "首件" in body:
            crit = f"新版SOP/WI已受控发放，首件确认记录连续3批合格，培训考核100%"
        elif "control plan" in body or "pfmea" in body or "ecn" in body:
            crit = f"Control Plan/PFMEA/ECN已批准生效，CCP监控记录连续3批无异常"
        elif "培训" in body:
            crit = f"相关岗位培训与考核记录100%完成，未合格人员不得上岗"
        else:
            crit = f"连续3批次无同类不良{rate_note}，记录/培训/ECN证据齐全"
        criteria.append(f"【验D5-L{layer}】{crit}")
    return _dedupe_preserve(criteria)


def _build_d5_items(d4_ctx: dict[str, Any], why_chain: Any, mes_ctx: dict[str, Any] | None = None) -> list[str]:
    mes_ctx = mes_ctx or {}
    items = _build_d5_from_why_chain(why_chain, d4_ctx, mes_ctx)
    if len(items) >= MIN_D5_ITEMS:
        return items[:MAX_ITEMS]

    similar = d4_ctx.get("similar_cases")
    if isinstance(similar, list):
        for case in similar:
            if isinstance(case, dict):
                text = _as_str(case.get("corrective_summary"))
                if _is_substantive(text, min_len=10) and not _is_generic_d5_item(text):
                    items.append(text[:500])

    items = _dedupe_preserve(items)
    if len(items) < MIN_D5_ITEMS:
        process = _process_label(d4_ctx, mes_ctx)
        items.extend(
            [
                f"【D4-L末】更新Control Plan/PFMEA，将{process}工序关键参数纳入CCP并完成ECN",
                f"【D4-L2】修订{process}相关SOP/WI，补充首件确认与点检标准并培训考核",
                f"【D4-L1】恢复{process}关键设备/工艺参数至标准并完成首件确认",
            ]
        )
    return _dedupe_preserve(items)[:MAX_ITEMS]


def _g_relevance(row: dict) -> str:
    return _as_str(row.get("relevance"))


def _d5_by_layer(d5_items: list[str]) -> dict[int, str]:
    out: dict[int, str] = {}
    for item in d5_items:
        m = re.match(r"【D4-L(\d+)】(.+)", _as_str(item))
        if m:
            out[int(m.group(1))] = m.group(2)
    return out


_GENERIC_D7_PATTERNS = (
    r"^更新 PFMEA / Control Plan",
    r"^同类料号/工序开展水平展开排查",
    r"^在.+工序开展同类风险点复盘与标准化培训$",
    r"^定期开展设备精度与操作员技能",
    r"^建立试产料号特殊管控清单，对易发生机械损伤",
    r"^将.+横展至所有.+生产线[。.]?$",
    r"^定期开展.+(审核|审查)[。.]?$",
)


def _is_generic_d7_item(text: str) -> bool:
    if not _is_substantive(text, min_len=12):
        return True
    t = _as_str(text)
    if t.startswith("【防") or t.startswith("【横展") or t.startswith("【沉淀"):
        return False
    for pat in _GENERIC_D7_PATTERNS:
        if re.search(pat, t):
            return True
    return False


def _why_text_blob(why_chain: Any) -> str:
    parts: list[str] = []
    if isinstance(why_chain, list):
        for step in why_chain:
            if isinstance(step, dict):
                parts.append(_as_str(step.get("why")))
                parts.append(_as_str(step.get("answer")))
    return " ".join(parts)


def _build_d7_from_d5_d4(
    d5_items: list[str],
    why_chain: Any,
    d4_ctx: dict[str, Any],
    mes_ctx: dict[str, Any],
) -> list[str]:
    """D7 预防再发：基于 D5 制度化、横展、沉淀，避免 D5 重复套话。"""
    process = _process_label(d4_ctx, mes_ctx)
    abnormal = _mes_evidence_label(mes_ctx)
    part_no = _as_str(mes_ctx.get("part_no"))
    subject = _d5_systemic_subject(d4_ctx, mes_ctx, "")
    by_layer = _d5_by_layer(d5_items)
    blob = _why_text_blob(why_chain).lower()
    items: list[str] = []
    d1 = mes_ctx.get("d1_team") if isinstance(mes_ctx.get("d1_team"), dict) else {}
    leader = d1.get("leader") if isinstance(d1.get("leader"), dict) else {}
    leader_name = _as_str(leader.get("name"))
    organizer = leader_name if leader_name and leader_name not in _LOW_QUALITY_TEXT else "品质经理"

    l4 = by_layer.get(max(by_layer) if by_layer else 4, "").lower()
    if l4 or by_layer:
        if any(k in l4 for k in ("control plan", "pfmea", "ecn", "ccp")):
            items.append(
                f"【防D5-L4】建立「{subject}」CCP季度有效性评审机制，"
                f"Control Plan/PFMEA/ECN变更后30天内完成同{process}线体横展确认，"
                f"纳入管理评审"
            )
        else:
            items.append(
                f"【防D5-L4】将「{subject}」纳入{process}工序PFMEA/Control Plan定期评审，"
                f"每季度复盘并更新CCP监控项"
            )

    l2 = by_layer.get(2, "").lower()
    l3 = by_layer.get(3, "").lower()
    ops: list[str] = []
    if "点检" in l2:
        ops.append("点检表执行")
    if "sop" in l3 or "wi" in l3 or "首件" in l3:
        ops.append("SOP/首件合规")
    if not ops and subject:
        ops.append(subject[:20])
    focus = "、".join(ops) if ops else "关键过程控制"
    items.append(
        f"【防D5-L2/L3】将{process}「{focus}」纳入LPA分层审核，"
        f"班组长每周抽检、品质每月稽核，不合格触发再培训"
    )

    scope = f"同{process}全部线体"
    if part_no:
        scope += f"及与{part_no}同结构料号"
    if any(k in blob for k in ("钉床", "压伤", "pin")):
        items.append(
            f"【横展】{scope}及全厂使用钉床/治具压合的{process}相关工序，"
            f"由{organizer}组织30天内完成对照D5措施清单的「{abnormal}」风险排查，"
            f"确认PIN/压力/首件点检落地，更新PFMEA并记录RPN/AP值变化"
        )
    elif _text_has_any(blob, ("钻咀", "掉刀", "漏钻", "断刀", "刀具寿命", "mes锁机", "mes刀具")):
        items.append(
            f"【横展】{scope}及全厂钻孔机台，"
            f"由{organizer}组织30天内对照D5清单排查MES刀具寿命计数/锁机防错落地情况，"
            f"确认参数一致并更新PFMEA"
        )
    else:
        items.append(
            f"【横展】{scope}对照D5措施清单开展「{abnormal}」风险排查，"
            f"确认改善落地并更新PFMEA"
        )

    if any(k in blob for k in ("试产", "control plan", "新料", "料号")):
        items.append(
            f"【沉淀】{process}试产/新料号清单增加「{abnormal}」风险项与「{subject}」首件加严检验；"
            f"本案纳入Lesson Learn与岗前培训考核"
        )
    else:
        items.append(
            f"【沉淀】「{abnormal}」案例纳入品质案例库与{process}岗前培训，"
            f"换线/设备保养/参数变更后强制首三件加严检验并留存记录"
        )

    return _dedupe_preserve(items)[:MAX_ITEMS]


def _d6_closure_summary(criteria: list[str], abnormal: str, rate: str) -> str:
    """从 D6 标准提炼结案摘要。"""
    bits: list[str] = []
    for c in criteria[:2]:
        text = re.sub(r"^【验D5-L\d+】", "", _as_str(c))
        if not text:
            continue
        if "连续3批次" in text:
            bits.append(text.split("，")[0])
        elif len(text) <= 36:
            bits.append(text)
        else:
            bits.append(text[:33] + "…")
    if bits:
        return "；".join(bits)
    if rate and rate not in _LOW_QUALITY_TEXT:
        return f"连续3批次无{abnormal}（改善前{rate}）"
    return f"连续3批次无{abnormal}，验证记录齐全"


def _d8_team_recognition(report: dict[str, Any], mes_ctx: dict[str, Any], process: str) -> str:
    d1 = report.get("d1_team") if isinstance(report.get("d1_team"), dict) else {}
    if not d1:
        d1 = mes_ctx.get("d1_team") if isinstance(mes_ctx.get("d1_team"), dict) else {}
    content = _as_str(d1.get("content"))
    if "品质" in content and "牵头" in content:
        team = "品质部牵头的D1改善小组"
    elif content.count("组员：") >= 3:
        team = "D1跨工序改善小组"
    else:
        team = "D1改善小组（品质/工艺/设备）"
    return (
        f"【表彰】对{team}及各工序工程师予以表彰，"
        f"肯定其在{process}工序根因分析、纠正措施落地与验证推进中的贡献"
    )


_GENERIC_D8_PATTERNS = (
    r"^确认D6验证标准已达成，批准关闭8D报告$",
    r"^改善经验纳入案例库/培训材料$",
    r"^异常批次.+已隔离并全检，无不良品流出$",
    r"^设备参数已校准，SOP已更新并培训到位$",
    r"^预防措施已纳入Control Plan，经品质经理审核结案$",
)


def _is_generic_d8_item(text: str) -> bool:
    if not _is_substantive(text, min_len=10):
        return True
    t = _as_str(text)
    if t.startswith("【结案】") or t.startswith("【表彰】") or t.startswith("【沉淀】"):
        return False
    for pat in _GENERIC_D8_PATTERNS:
        if re.search(pat, t):
            return True
    return False


def _build_d8_closure(
    report: dict[str, Any],
    d4_ctx: dict[str, Any],
    mes_ctx: dict[str, Any],
) -> list[str]:
    """D8 团队表彰与关闭：固定 3 条，与 D6 及本案信息呼应。"""
    process = _process_label(d4_ctx, mes_ctx)
    abnormal = _mes_evidence_label(mes_ctx)
    part_no = _as_str(mes_ctx.get("part_no"))
    qty = ""
    d2 = mes_ctx.get("d2_problem") if isinstance(mes_ctx.get("d2_problem"), dict) else {}
    if isinstance(d2, dict):
        qty = _as_str(d2.get("affected_qty"))
    rate = _as_str(mes_ctx.get("defect_rate"))
    c8d = _as_str(mes_ctx.get("c8d_number"))

    d6 = report.get("d6_verification") if isinstance(report.get("d6_verification"), dict) else {}
    d6_criteria = [str(x) for x in (d6.get("criteria") or []) if str(x).strip()]
    d6_summary = _d6_closure_summary(d6_criteria, abnormal, rate)

    lead_parts: list[str] = []
    if part_no:
        lead_parts.append(f"料号{part_no}")
    if c8d:
        lead_parts.append(f"异常单{c8d}")
    if qty:
        lead_parts.append(f"异常批次{qty}PNL已处置")
    prefix = "，".join(lead_parts) + "，" if lead_parts else ""

    item1 = f"【结案】{prefix}确认D6各项指标达标（{d6_summary}），批准关闭本8D报告"
    item2 = _d8_team_recognition(report, mes_ctx, process)
    item3 = (
        f"【沉淀】将「{abnormal}+{process}」改善经验纳入品质知识库/Lesson Learn，"
        f"供后续类似问题参考与岗前培训"
    )
    items = [item1[:500], item2[:500], item3[:500]]
    customer = _as_str(mes_ctx.get("customer_name"))
    if customer and customer not in _LOW_QUALITY_TEXT:
        items.append(
            f"【客户确认】{customer}知悉围堵与验证结果，确认无不良流出且改善措施有效，无异议后正式结案"
        )
    return items[:MAX_ITEMS]


def _default_d7_items(d4_ctx: dict[str, Any], mes_ctx: dict[str, Any] | None = None) -> list[str]:
    mes_ctx = mes_ctx or {}
    process = _process_label(d4_ctx, mes_ctx)
    abnormal = _mes_evidence_label(mes_ctx)
    return [
        f"【防D5-L4】将{process}工序根因纳入PFMEA/Control Plan季度评审",
        f"【横展】同{process}线体开展「{abnormal}」风险排查并更新PFMEA",
        f"【沉淀】本案纳入Lesson Learn与{process}岗前培训考核",
    ][:MAX_ITEMS]


def _report_skeleton(d4_ctx: dict[str, Any]) -> dict[str, Any]:
    sk = d4_ctx.get("report_skeleton")
    return sk if isinstance(sk, dict) else {}


def _in_polish_mode(d4_ctx: dict[str, Any]) -> bool:
    return bool(_report_skeleton(d4_ctx))


def _skeleton_list_items(sk: dict[str, Any], key: str) -> list[str]:
    sec = sk.get(key)
    if not isinstance(sec, dict):
        return []
    if key == "d6_verification":
        list_key = "criteria"
    elif key == "d8_closure":
        list_key = "confirmations"
    else:
        list_key = "items"
    return _usable_list_items(sec.get(list_key) or [], min_len=8)


def _d5_items_have_layer_markers(items: list[str]) -> bool:
    if not items:
        return False
    marked = sum(1 for i in items if re.search(r"【D4-L\d+】", i))
    return marked >= min(len(items), MIN_D5_ITEMS)


def _normalize_d6_phrasing(criteria: list[str]) -> list[str]:
    """修正评估常见措辞扣分（如「检出率100%」）。"""
    out: list[str] = []
    for c in criteria:
        t = c.replace("AOI/X-RAY检出率100%", "AOI/X-RAY不良拦截无漏失")
        t = t.replace("检出率100%", "不良拦截无漏失")
        out.append(t)
    return out


def _d3_item_bucket(item: str) -> str:
    """D3 条目语义分桶；WIP 分条（【前道】【后道】【主责】【说明】）永不合并。"""
    strip_fn = globals().get("strip_d3_item_number")
    t = strip_fn(item) if strip_fn else item.strip()
    if strip_fn is None:
        t = re.sub(r"^\d+\.\s*", "", t)
    tag_m = re.match(r"【([^】]+)】", t)
    if tag_m:
        tag = tag_m.group(1)
        if any(k in tag for k in ("前道", "后道", "主责", "说明", "主责在制")):
            return f"wip:{tag}"
    if "通知客户" in t or "客户品质" in t or "立即通知" in t:
        return "notify_customer"
    if "MES" in t or "出货数量" in t or "出货登记" in t or "IT协助" in t:
        return "mes_trace"
    if "隔离品" in t or "报废" in t or "返工" in t:
        return "disposition"
    if "全检" in t or "复检" in t or "检验标准" in t or "放大镜" in t:
        compact = re.sub(r"\s+", "", t)[:48]
        return f"inspect:{compact}"
    return re.sub(r"\s+", "", t)[:48]


def _dedupe_d3_items(items: list[str]) -> list[str]:
    """去掉语义重复的 D3 条目（同桶保留更长的一条）；WIP 分条桶互不合并。"""
    if len(items) <= 1:
        return items
    buckets: dict[str, str] = {}
    order: list[str] = []
    for item in items:
        item = item.strip()
        if not item:
            continue
        bucket = _d3_item_bucket(item)
        prev = buckets.get(bucket)
        if prev is None:
            buckets[bucket] = item
            order.append(bucket)
        elif len(item) > len(prev):
            buckets[bucket] = item
    cap = 8 if any(b.startswith("wip:") for b in order) else 6
    return [buckets[b] for b in order][:cap]


def _sanitize_d3_items(items: list[str], proc: str) -> list[str]:
    """修正 D3 占位工序、错误标签，禁止前道/后道混写。"""
    if not items:
        return items
    proc = _as_str(proc)
    out: list[str] = []
    strip_fn = globals().get("strip_d3_item_number")
    for raw in items:
        s = strip_fn(str(raw)) if strip_fn else re.sub(r"^\d+\.\s*", "", str(raw).strip())
        if not s:
            continue
        if proc and _valid_process_label(proc):
            s = re.sub(r"【待确认·([^】]+)】", rf"【{proc}·\1】", s)
            s = s.replace("已过待确认", f"已过{proc}")
            s = s.replace("暂停待确认生产", f"暂停{proc}生产")
            s = s.replace("待确认工序", f"{proc}工序")
        # 拒绝 LLM 将前道+后道揉进一条且标「后道」
        if "·后道】" in s and "·前道】" in s:
            continue
        if re.search(r"【[^】]*、[^】]*·后道】", s):
            continue
        if re.search(r"【[^】]*、[^】]*·前道】", s):
            continue
        # 拒绝无前道/后道标签的多工序合并全检（压合+AOI 揉一条）
        if re.search(r"对在[^（]+、[^（]+工序", s) and "100%" in s:
            if "·前道】" not in s and "·后道】" not in s:
                continue
        out.append(s)
    return out


def _mes_defect_rate_high(mes_ctx: dict[str, Any], *, threshold: float = 50.0) -> bool:
    raw = _as_str(mes_ctx.get("defect_rate"))
    if not raw:
        return False
    m = re.search(r"([\d.]+)", raw.replace("%", ""))
    if not m:
        return False
    try:
        return float(m.group(1)) >= threshold
    except ValueError:
        return False


def _scrub_low_defect_rate_text(text: str, *, high_rate: bool) -> str:
    if not high_rate or not text:
        return text
    t = text
    for phrase in (
        "（低不良率时仍可能因大出货量存在客户端风险）",
        "低不良率时仍可能因大出货量存在客户端风险",
        "低不良率场景仍须按MES登记出货/在制范围加严外观全检并通知客户",
        "低不良率或大出货量场景须加严出货全检/AQL，",
        "低不良率或大出货量场景须加严出货全检/AQL",
    ):
        t = t.replace(phrase, "")
    t = re.sub(r"[；;，,]{2,}", "，", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    return t


def _scrub_high_defect_rate_wording(report: dict[str, Any], mes_ctx: dict[str, Any]) -> None:
    if not _mes_defect_rate_high(mes_ctx):
        return
    d4 = report.get("d4_root_cause")
    if isinstance(d4, dict):
        phen = _as_str(d4.get("defect_phenomenon"))
        if phen:
            d4["defect_phenomenon"] = _scrub_low_defect_rate_text(phen, high_rate=True)[:500]
        chain = d4.get("why_chain")
        if isinstance(chain, list):
            for step in chain:
                if isinstance(step, dict) and step.get("answer"):
                    step["answer"] = _scrub_low_defect_rate_text(_as_str(step["answer"]), high_rate=True)[:500]
    d5 = report.get("d5_corrective")
    if isinstance(d5, dict) and isinstance(d5.get("items"), list):
        d5["items"] = [_scrub_low_defect_rate_text(_as_str(i), high_rate=True)[:500] for i in d5["items"]]
    d6 = report.get("d6_verification")
    if isinstance(d6, dict) and isinstance(d6.get("criteria"), list):
        d6["criteria"] = [_scrub_low_defect_rate_text(_as_str(c), high_rate=True)[:500] for c in d6["criteria"]]


def _resolve_apply_patch_fns() -> tuple[Any, Any]:
    apply_fn = globals().get("apply_process_resolution")
    patch_fn = globals().get("patch_d2_d3_with_process")
    if apply_fn is None or patch_fn is None:
        try:
            from resolve_process import apply_process_resolution, patch_d2_d3_with_process

            apply_fn = apply_fn or apply_process_resolution
            patch_fn = patch_fn or patch_d2_d3_with_process
        except ImportError:
            pass
    return apply_fn, patch_fn


def _occurrence_from_d4_ctx(d4_ctx: dict[str, Any]) -> str:
    if not d4_ctx:
        return ""
    pc = d4_ctx.get("process_chain") if isinstance(d4_ctx.get("process_chain"), dict) else {}
    occ = _as_str(pc.get("occurrence"))
    if _valid_process_label(occ):
        return occ
    matched = d4_ctx.get("matched_rule") if isinstance(d4_ctx.get("matched_rule"), dict) else {}
    procs = matched.get("processes") if isinstance(matched.get("processes"), list) else []
    for p in procs:
        if _valid_process_label(_as_str(p)):
            return _as_str(p)
    return _process_from_d4_context(d4_ctx)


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


def _ensure_mes_d3_complete(ctx: dict[str, Any], d4_ctx: dict[str, Any]) -> dict[str, Any]:
    """D3 WIP 分条缺失或合并全检时，以工序+WIP 数据重建（Dify 末道兜底）。"""
    if not ctx:
        return ctx
    out = dict(ctx)
    part = _as_str(out.get("part_no"))
    abnormal = _as_str(out.get("abnormal_reason")) or _as_str(out.get("problem_desc"))

    apply_fn, patch_fn = _resolve_apply_patch_fns()
    if apply_fn and abnormal:
        apply_fn(out, abnormal)

    proc = _as_str(out.get("occurrence_process")) or _occurrence_from_d4_ctx(d4_ctx)
    if proc and _valid_process_label(proc):
        out["occurrence_process"] = proc

    d3 = out.get("d3_containment")
    items = d3.get("items") if isinstance(d3, dict) and isinstance(d3.get("items"), list) else []

    d3_needs_rebuild_fn = globals().get("d3_needs_rebuild")
    rebuild_fn = globals().get("rebuild_d2_d3_sections")
    if d3_needs_rebuild_fn and rebuild_fn and part and abnormal:
        if d3_needs_rebuild_fn([str(i) for i in items], out):
            rebuild_fn(
                out,
                part,
                abnormal,
                apply_process_resolution=apply_fn,
                patch_d2_d3_with_process=patch_fn,
            )

    append_fn = globals().get("append_d3_shipment_and_notify")
    d3 = out.get("d3_containment")
    if append_fn and isinstance(d3, dict) and isinstance(d3.get("items"), list):
        patched = append_fn([str(i) for i in d3["items"]], out)
        out["d3_containment"] = {**d3, "items": patched}
    return out


def _enrich_ctx_from_skeleton(ctx: dict[str, Any], d4_ctx: dict[str, Any]) -> dict[str, Any]:
    """build_d4 骨架若比 mes 更完整（尤其 D3 WIP 分条），补全 ctx。"""
    if not ctx or not d4_ctx:
        return ctx
    sk = d4_ctx.get("report_skeleton")
    if not isinstance(sk, dict):
        return ctx
    out = dict(ctx)
    for key in ("d2_problem", "d3_containment"):
        mes_sec = out.get(key) if isinstance(out.get(key), dict) else {}
        sk_sec = sk.get(key) if isinstance(sk.get(key), dict) else {}
        mes_items = mes_sec.get("items") if key == "d3_containment" else None
        sk_items = sk_sec.get("items") if key == "d3_containment" else None
        if key == "d3_containment":
            mes_n = len(mes_items) if isinstance(mes_items, list) else 0
            sk_n = len(sk_items) if isinstance(sk_items, list) else 0
            sk_blob = "\n".join(str(i) for i in sk_items) if isinstance(sk_items, list) else ""
            if sk_n > mes_n and sk_sec and "待确认" not in sk_blob:
                out[key] = sk_sec
        elif key == "d2_problem" and sk_sec:
            mes_disc = _as_str(mes_sec.get("discovery_process"))
            sk_disc = _as_str(sk_sec.get("discovery_process"))
            if not _valid_process_label(mes_disc) and _valid_process_label(sk_disc):
                out[key] = sk_sec
    return out


def _best_d3_section(ctx: dict[str, Any], d4_ctx: dict[str, Any]) -> dict[str, Any] | None:
    """首轮 D3 权威：mes_context 优先，骨架条数更多时取骨架；禁止 LLM 改写。"""
    mes_sec = _mes_code_section("d3_containment", ctx)
    sk = d4_ctx.get("report_skeleton") if isinstance(d4_ctx.get("report_skeleton"), dict) else {}
    sk_sec = sk.get("d3_containment") if isinstance(sk.get("d3_containment"), dict) else None
    mes_n = len(_d3_items_from_section(mes_sec)) if mes_sec else 0
    sk_n = len(_d3_items_from_section(sk_sec)) if sk_sec else 0
    if sk_n > mes_n and sk_sec:
        sec = dict(sk_sec)
    elif mes_sec:
        sec = dict(mes_sec)
    else:
        return sk_sec if sk_sec else mes_sec
    proc = _as_str(ctx.get("occurrence_process")) or _process_from_d4_context(d4_ctx)
    items = _sanitize_d3_items(_d3_items_from_section(sec), proc)
    append_fn = globals().get("append_d3_shipment_and_notify")
    if append_fn:
        items = append_fn(items, ctx)
    if not items:
        return None
    return {
        "title": _as_str(sec.get("title"), default="紧急遏制措施（24h内执行）", limit=100),
        "items": _number_d3_items(items),
    }


def _number_d3_items(items: list[str]) -> list[str]:
    fn = globals().get("format_d3_items_numbered")
    if fn:
        return fn(items)
    out: list[str] = []
    n = 0
    for raw in items:
        t = re.sub(r"^\d+\.\s*", "", str(raw).strip())
        if not t:
            continue
        n += 1
        out.append(f"{n}. {t}")
    return out


def _proc_from_d3_items(items: list[str]) -> str:
    for it in items:
        m = re.match(r"【([^·】]+)·主责】", it)
        if m and _valid_process_label(m.group(1)):
            return m.group(1)
    return ""


def _apply_d3_and_rate_cleanup(
    report: dict[str, Any],
    mes_ctx: dict[str, Any],
    d4_ctx: dict[str, Any],
) -> None:
    d3 = report.get("d3_containment")
    if isinstance(d3, dict) and isinstance(d3.get("items"), list):
        proc = _as_str(mes_ctx.get("occurrence_process")) or _process_from_d4_context(d4_ctx)
        cleaned = _sanitize_d3_items(
            _as_str_list(d3.get("items"), "items", "d3_containment", max_items=MAX_D3_ITEMS),
            proc,
        )
        deduped = _dedupe_d3_items(cleaned)
        append_fn = globals().get("append_d3_shipment_and_notify")
        if append_fn:
            deduped = append_fn(deduped, mes_ctx)
        d3["items"] = _number_d3_items(deduped)
    _scrub_high_defect_rate_wording(report, mes_ctx)


def _finalize_d5_d8_revision(
    report: dict[str, Any],
    d4_ctx: dict[str, Any],
    mes_ctx: dict[str, Any],
    *,
    why_chain: Any,
    pending: list[str],
    canonical_d5: list[str],
) -> None:
    """修订轮：LLM 已改写的 D5–D8 优先保留，仅在不达标时兜底；避免 canonical 覆盖 brief 修订。"""
    d5 = report.setdefault("d5_corrective", {"items": []})
    llm_d5 = [i for i in _usable_list_items(d5.get("items") or [], min_len=12) if _is_usable_d5_item(i)]
    llm_specific = [i for i in llm_d5 if not _is_generic_d5_item(i)]
    if len(llm_specific) >= MIN_D5_ITEMS:
        d5["items"] = llm_specific[:MAX_ITEMS]
    elif len(canonical_d5) >= MIN_D5_ITEMS:
        d5["items"] = canonical_d5[:MAX_ITEMS]
    else:
        d5["items"] = _build_d5_items(d4_ctx, why_chain, mes_ctx)[:MAX_ITEMS]

    d6 = report.setdefault("d6_verification", {"criteria": []})
    d6_from_d5 = _build_d6_from_d5(d5["items"], mes_ctx, d4_ctx)
    d6_good = [c for c in _usable_list_items(d6.get("criteria") or []) if not _is_generic_d5_item(c)]
    if len(d6_good) >= MIN_LIST_ITEMS:
        d6["criteria"] = _normalize_d6_phrasing(d6_good[:MAX_ITEMS])
    elif len(d6_from_d5) >= MIN_LIST_ITEMS:
        d6["criteria"] = _normalize_d6_phrasing(d6_from_d5[:MAX_ITEMS])
    else:
        fallback = pending[:3] or [
            "连续三批次验证改善效果，关键不良率较改善前下降≥50%",
            "客户反馈/出货检验无同类不良再现",
        ]
        d6["criteria"] = _normalize_d6_phrasing(_dedupe_preserve(d6_good + fallback)[:MAX_ITEMS])

    _apply_d3_and_rate_cleanup(report, mes_ctx, d4_ctx)

    d7 = report.setdefault("d7_prevention", {"items": []})
    llm_d7 = [i for i in _usable_list_items(d7.get("items") or [], min_len=12) if not _is_generic_d7_item(i)]
    canonical_d7 = _build_d7_from_d5_d4(d5["items"], why_chain, d4_ctx, mes_ctx)
    if len(llm_d7) >= MIN_LIST_ITEMS:
        d7["items"] = llm_d7[:MAX_ITEMS]
    elif len(canonical_d7) >= MIN_LIST_ITEMS:
        d7["items"] = canonical_d7[:MAX_ITEMS]
    else:
        d7["items"] = _default_d7_items(d4_ctx, mes_ctx)[:MAX_ITEMS]

    d8 = report.setdefault("d8_closure", {"confirmations": []})
    llm_d8 = [
        i for i in _usable_list_items(d8.get("confirmations") or [], min_len=10)
        if not _is_generic_d8_item(i)
    ]
    canonical_d8 = _build_d8_closure(report, d4_ctx, mes_ctx)
    if len(llm_d8) >= 3:
        d8["confirmations"] = llm_d8[:MAX_ITEMS]
    elif len(canonical_d8) >= 3:
        d8["confirmations"] = canonical_d8
    else:
        d8["confirmations"] = canonical_d8


def _finalize_d5_d8(
    report: dict[str, Any],
    d4_ctx: dict[str, Any],
    mes_ctx: dict[str, Any] | None = None,
    *,
    polish_mode: bool = True,
    revision_mode: bool = False,
) -> None:
    """校验后兜底：首轮润色 D5–D8 以骨架为准；修订轮保留 LLM 输出。"""
    mes_ctx = mes_ctx or {}
    sk = _report_skeleton(d4_ctx)
    polish = polish_mode and bool(sk)
    d4 = report.get("d4_root_cause") if isinstance(report.get("d4_root_cause"), dict) else {}
    why_chain = d4.get("why_chain")
    pending = _pending_list(d4_ctx)
    canonical_d5 = _build_d5_from_why_chain(why_chain, d4_ctx, mes_ctx)

    if revision_mode:
        _finalize_d5_d8_revision(
            report, d4_ctx, mes_ctx, why_chain=why_chain, pending=pending, canonical_d5=canonical_d5
        )
        return

    d5 = report.setdefault("d5_corrective", {"items": []})
    llm_d5 = [i for i in _usable_list_items(d5.get("items") or [], min_len=12) if _is_usable_d5_item(i)]
    llm_specific = [i for i in llm_d5 if not _is_generic_d5_item(i)]

    sk_d5_sec = sk.get("d5_corrective") if isinstance(sk.get("d5_corrective"), dict) else {}
    sk_d5_items = _skeleton_list_items(sk, "d5_corrective") if polish else []
    if polish and _skeleton_section_usable(sk_d5_sec, "d5_corrective") and len(sk_d5_items) >= MIN_D5_ITEMS:
        d5["items"] = sk_d5_items[:MAX_ITEMS]
    elif len(canonical_d5) >= MIN_D5_ITEMS:
        d5["items"] = canonical_d5[:MAX_ITEMS]
    elif sk_d5_items and len(sk_d5_items) >= MIN_D5_ITEMS:
        d5["items"] = sk_d5_items[:MAX_ITEMS]
    elif llm_specific and len(llm_specific) >= MIN_D5_ITEMS:
        d5["items"] = llm_specific[:MAX_ITEMS]
    elif llm_specific:
        merged = _dedupe_preserve(llm_specific + canonical_d5)
        d5["items"] = merged[:MAX_ITEMS]
        if len(d5["items"]) < MIN_D5_ITEMS:
            d5["items"] = _build_d5_items(d4_ctx, why_chain, mes_ctx)[:MAX_ITEMS]
    else:
        d5["items"] = _build_d5_items(d4_ctx, why_chain, mes_ctx)[:MAX_ITEMS]

    if (
        polish
        and sk_d5_items
        and _d5_items_have_layer_markers(sk_d5_items)
        and not _d5_items_have_layer_markers(d5.get("items") or [])
    ):
        d5["items"] = sk_d5_items[:MAX_ITEMS]

    d6 = report.setdefault("d6_verification", {"criteria": []})
    d6_from_d5 = _build_d6_from_d5(d5["items"], mes_ctx, d4_ctx)
    d6_good = [c for c in _usable_list_items(d6.get("criteria") or []) if not _is_generic_d5_item(c)]
    sk_d6_sec = sk.get("d6_verification") if isinstance(sk.get("d6_verification"), dict) else {}
    sk_d6_items = _skeleton_list_items(sk, "d6_verification") if polish else []
    if polish and _skeleton_section_usable(sk_d6_sec, "d6_verification"):
        d6["criteria"] = sk_d6_items[:MAX_ITEMS]
    elif len(d6_from_d5) >= MIN_LIST_ITEMS:
        d6["criteria"] = d6_from_d5[:MAX_ITEMS]
    elif _list_needs_fallback(d6.get("criteria") or [], MIN_LIST_ITEMS):
        fallback = pending[:3] or [
            "连续三批次验证改善效果，关键不良率较改善前下降≥50%",
            "客户反馈/出货检验无同类不良再现",
        ]
        d6["criteria"] = _dedupe_preserve(d6_good + fallback)[:MAX_ITEMS]
        if len(d6["criteria"]) < MIN_LIST_ITEMS:
            d6["criteria"] = fallback[:MAX_ITEMS]
    else:
        d6["criteria"] = d6_good[:MAX_ITEMS]

    d6["criteria"] = _normalize_d6_phrasing(_usable_list_items(d6.get("criteria") or []))

    _apply_d3_and_rate_cleanup(report, mes_ctx, d4_ctx)

    d7 = report.setdefault("d7_prevention", {"items": []})
    sk_d7 = sk.get("d7_prevention") if isinstance(sk.get("d7_prevention"), dict) else {}
    sk_d7_items = sk_d7.get("items") or []
    canonical_d7 = _build_d7_from_d5_d4(d5["items"], why_chain, d4_ctx, mes_ctx)
    llm_d7 = [i for i in _usable_list_items(d7.get("items") or [], min_len=12) if not _is_generic_d7_item(i)]
    if polish and _skeleton_section_usable(sk_d7, "d7_prevention"):
        d7["items"] = sk_d7_items[:MAX_ITEMS]
    elif (
        _skeleton_section_usable(sk_d7, "d7_prevention")
        and _list_has_forbidden_terms(canonical_d7, d4_ctx)
    ):
        d7["items"] = sk_d7_items[:MAX_ITEMS]
    elif len(canonical_d7) >= MIN_LIST_ITEMS:
        d7["items"] = canonical_d7[:MAX_ITEMS]
    elif llm_d7:
        merged = _dedupe_preserve(llm_d7 + canonical_d7)
        d7["items"] = merged[:MAX_ITEMS]
        if len(d7["items"]) < MIN_LIST_ITEMS:
            d7["items"] = _default_d7_items(d4_ctx, mes_ctx)[:MAX_ITEMS]
        elif _list_has_forbidden_terms(d7["items"], d4_ctx) and sk_d7_items:
            d7["items"] = sk_d7_items[:MAX_ITEMS]
    else:
        d7["items"] = _default_d7_items(d4_ctx, mes_ctx)[:MAX_ITEMS]

    d8 = report.setdefault("d8_closure", {"confirmations": []})
    canonical_d8 = _build_d8_closure(report, d4_ctx, mes_ctx)
    llm_d8 = [
        i for i in _usable_list_items(d8.get("confirmations") or [], min_len=10)
        if not _is_generic_d8_item(i)
    ]
    sk_d8_sec = sk.get("d8_closure") if isinstance(sk.get("d8_closure"), dict) else {}
    sk_d8_items = _skeleton_list_items(sk, "d8_closure") if polish else []
    if polish and _skeleton_section_usable(sk_d8_sec, "d8_closure") and len(sk_d8_items) >= 3:
        d8["confirmations"] = sk_d8_items[:MAX_ITEMS]
    elif len(canonical_d8) >= 3:
        d8["confirmations"] = canonical_d8
    elif llm_d8:
        merged = _dedupe_preserve(llm_d8 + canonical_d8)
        d8["confirmations"] = merged[:MAX_ITEMS]
        if len(d8["confirmations"]) < 3:
            d8["confirmations"] = canonical_d8
    else:
        d8["confirmations"] = canonical_d8


def _is_usable_d5_item(text: str) -> bool:
    if not _is_substantive(text, min_len=12):
        return False
    if re.search(r"「(?:待确认|待进一步分析|待现场确认)」", text):
        return False
    return True


def _parse_mes_context(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    if isinstance(raw, dict):
        return raw
    return {}


def _parse_ctx(raw: Any) -> dict[str, Any]:
    return _parse_mes_context(raw)


def _valid_process_label(proc: str) -> bool:
    p = _as_str(proc)
    return bool(p) and p not in _LOW_QUALITY_TEXT and p not in ("相关", "无", "N/A")


def _process_from_d4_context(d4_ctx: dict[str, Any]) -> str:
    chain = d4_ctx.get("process_chain") if isinstance(d4_ctx.get("process_chain"), dict) else {}
    proc = _as_str(chain.get("occurrence"))
    if _valid_process_label(proc):
        return proc
    sk = d4_ctx.get("report_skeleton") if isinstance(d4_ctx.get("report_skeleton"), dict) else {}
    d4 = sk.get("d4_root_cause") if isinstance(sk.get("d4_root_cause"), dict) else {}
    phen = _as_str(d4.get("defect_phenomenon"))
    m = re.search(r"在([^，,。；;\s]{2,20}?)工序", phen)
    if m and _valid_process_label(m.group(1)):
        return m.group(1)
    return ""


def _align_mes_context_process(ctx: dict[str, Any], d4_ctx: dict[str, Any]) -> dict[str, Any]:
    """D2/D3 与 D4 工序不一致时，以 d4_context 已解析工序为准修正 mes_context。"""
    if not ctx:
        return ctx
    out = dict(ctx)
    proc = _as_str(out.get("occurrence_process"))
    if not _valid_process_label(proc):
        proc = _process_from_d4_context(d4_ctx)
    if not _valid_process_label(proc):
        return out

    out["occurrence_process"] = proc
    d2 = out.get("d2_problem")
    if isinstance(d2, dict):
        d2 = dict(d2)
        if not _valid_process_label(_as_str(d2.get("discovery_process"))):
            d2["discovery_process"] = proc
        phen = _as_str(d2.get("phenomenon"))
        if phen:
            if "待确认" in phen:
                phen = phen.replace("在待确认工序", f"在{proc}工序").replace("待确认工序", f"{proc}工序")
            elif f"在{proc}工序" not in phen:
                pn = _as_str(out.get("part_no"))
                if pn and f"料号{pn}发生" in phen:
                    phen = phen.replace(f"料号{pn}发生", f"料号{pn}在{proc}工序发生", 1)
            d2["phenomenon"] = phen
        out["d2_problem"] = d2

    d3 = out.get("d3_containment")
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
            out["d3_containment"] = {**d3, "items": patched}
    return out


def _list_from_section(val: Any, field: str) -> list[str]:
    if isinstance(val, dict):
        return _as_str_list(val.get(field), field, "section")
    return []


def _fill_llm_defaults(data: dict[str, Any], d4_ctx: dict[str, Any], mes_ctx: dict[str, Any]) -> None:
    """LLM 漏填 D5-D8 时用 d4_context 补全（不覆盖 D4；润色模式仍须兜底空 D5-D8）。"""
    d4_llm = data.get("d4_root_cause") if isinstance(data.get("d4_root_cause"), dict) else {}
    why = d4_llm.get("why_chain") if isinstance(d4_llm.get("why_chain"), list) else []
    pending_list = _pending_list(d4_ctx)

    # D5
    d5 = data.get("d5_corrective")
    if not isinstance(d5, dict):
        d5 = {}
        data["d5_corrective"] = d5
    d5_items = [i for i in _usable_list_items(_list_from_section(d5, "items"), min_len=12) if _is_usable_d5_item(i)]
    if len(d5_items) < MIN_D5_ITEMS:
        d5["items"] = _build_d5_items(d4_ctx, why, mes_ctx)[:MAX_ITEMS]
    else:
        d5["items"] = d5_items[:MAX_ITEMS]

    # D6
    d6 = data.get("d6_verification")
    if not isinstance(d6, dict):
        d6 = {}
        data["d6_verification"] = d6
    if _list_needs_fallback(_list_from_section(d6, "criteria")):
        alt = _usable_list_items(_list_from_section(d6, "items"))
        if alt:
            d6["criteria"] = alt[:MAX_ITEMS]
        else:
            d6["criteria"] = (
                pending_list[:3]
                or [
                    "连续三批次验证改善效果，关键不良率较改善前下降≥50%",
                    "客户反馈/出货检验无同类不良再现",
                ]
            )[:MAX_ITEMS]
    else:
        d6["criteria"] = _usable_list_items(_list_from_section(d6, "criteria"))[:MAX_ITEMS]

    # D7
    d7 = data.get("d7_prevention")
    if not isinstance(d7, dict):
        d7 = {}
        data["d7_prevention"] = d7
    if _list_needs_fallback(_list_from_section(d7, "items")):
        d5_items = _list_from_section(data.get("d5_corrective"), "items") if isinstance(data.get("d5_corrective"), dict) else []
        if len(d5_items) >= MIN_D5_ITEMS:
            d7["items"] = _build_d7_from_d5_d4(d5_items, why, d4_ctx, mes_ctx)[:MAX_ITEMS]
        else:
            d7["items"] = _default_d7_items(d4_ctx, mes_ctx)
    else:
        d7["items"] = _usable_list_items(_list_from_section(d7, "items"))[:MAX_ITEMS]

    # D8
    d8 = data.get("d8_closure")
    if not isinstance(d8, dict):
        d8 = {}
        data["d8_closure"] = d8
    d8_conf = _list_from_section(d8, "confirmations")
    if _list_needs_fallback(d8_conf):
        alt = _usable_list_items(_list_from_section(d8, "items"))
        if alt and not all(_is_generic_d8_item(x) for x in alt):
            d8["confirmations"] = alt[:MAX_ITEMS]
        else:
            stub_report = {
                "d6_verification": data.get("d6_verification"),
                "d1_team": data.get("d1_team") or mes_ctx.get("d1_team"),
            }
            d8["confirmations"] = _build_d8_closure(stub_report, d4_ctx, mes_ctx)
    else:
        d8["confirmations"] = _usable_list_items(d8_conf)[:MAX_ITEMS]


def _fail(msg: str) -> dict[str, str]:
    return {"report_json": "", "message": msg}


def _parse_stored_report(text: str) -> dict[str, Any] | None:
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def _report_has_all_sections(report: dict[str, Any]) -> bool:
    return all(key in report for key in ALL_KEYS)


def _fallback_previous_report(
    previous_report_json: str,
    round_num: int,
    reason: str,
) -> dict[str, str] | None:
    """修订轮 parse/校验失败时保留上一轮报告，避免空报告导致评估 0 分。"""
    if round_num <= 1:
        return None
    prev = _parse_stored_report(previous_report_json)
    if not prev or not _report_has_all_sections(prev):
        return None
    return _ok(prev, f"第{round_num}轮生成失败，已保留上一轮报告（{reason}）")


_BRIEF_SECTION_PATTERNS: tuple[tuple[str, str], ...] = (
    ("d2 问题描述", "d2_problem"),
    ("d3 临时遏制", "d3_containment"),
    ("d3 围堵", "d3_containment"),
    ("d4 根因", "d4_root_cause"),
    ("d5 永久对策", "d5_corrective"),
    ("d5 对策", "d5_corrective"),
    ("d6 措施验证", "d6_verification"),
    ("d6 验证", "d6_verification"),
    ("d7 预防", "d7_prevention"),
    ("d8 结案", "d8_closure"),
    ("d1 成立", "d1_team"),
    ("d1 团队", "d1_team"),
)


def _match_brief_section(line: str, acc: list[str]) -> None:
    low = line.lower()
    for pat, key in _BRIEF_SECTION_PATTERNS:
        if pat.lower() in low and key not in acc:
            acc.append(key)


def _infer_revision_targets(brief: str) -> set[str]:
    """从 revision_brief 推断允许改动的章节；其余在 parse 阶段冻结为上一轮。"""
    text = _as_str(brief)
    for line in text.splitlines():
        if "**修订章节键：**" in line:
            part = line.split("**修订章节键：**", 1)[-1].strip().strip("`")
            keys = [k.strip() for k in part.split(",") if k.strip()]
            if keys:
                return set(keys)
    if not text:
        return {"d2_problem", "d4_root_cause"}
    targets: list[str] = []
    in_must = False
    for line in text.splitlines():
        s = line.strip()
        if "本轮必改章节" in s:
            in_must = True
            continue
        if in_must and s.startswith("## ") and "必改章节" not in s:
            in_must = False
        if in_must and s.startswith("- "):
            _match_brief_section(s, targets)
        if s.startswith("### "):
            _match_brief_section(s, targets)
    if not targets:
        for line in text.splitlines():
            _match_brief_section(line.strip(), targets)
    if not targets:
        return {"d2_problem", "d4_root_cause"}
    return set(targets)


def _merge_d1_revision(
    mes_sec: dict[str, Any],
    llm_sec: Any,
    *,
    targets: set[str],
    round_num: int = 1,
) -> dict[str, Any]:
    """修订轮：brief 含 d1_team 时采纳 LLM；否则保留 MES 锚。"""
    mes_content = _as_str(mes_sec.get("content"))
    llm_content = _as_str(llm_sec.get("content")) if isinstance(llm_sec, dict) else ""
    if round_num > 1 and "d1_team" in targets and _is_substantive(llm_content, 20):
        return {"content": llm_content[:MAX_TEXT]}
    return {"content": mes_content[:MAX_TEXT]}


def _post_revision_cleanup(result: dict[str, Any], *, round_num: int) -> list[str]:
    """修订轮收尾：仅 D3 语义去重（schema 级，不改写 LLM 语义）。"""
    if round_num <= 1:
        return []
    d3 = result.get("d3_containment")
    if not isinstance(d3, dict):
        return []
    before = _d3_items_from_section(d3)
    deduped = _dedupe_d3_items(before)
    if len(deduped) < len(before):
        d3["items"] = deduped
        return ["D3已去重"]
    return []


_GUARD_FREEZE_KEYS = frozenset({"d7_prevention", "d8_closure"})


def _freeze_guard_sections(
    result: dict[str, Any],
    prev_json: str,
    targets: set[str],
) -> list[str]:
    """修订轮：仅冻结 D7/D8（无 issues 且不在 brief 目标中时不许无关扩写）。"""
    prev = _parse_stored_report(prev_json)
    if not prev:
        return []
    notes: list[str] = []
    labels = {v: k.upper() for k, v in SECTION_KEYS.items()}
    for key in _GUARD_FREEZE_KEYS:
        if key in targets:
            continue
        prev_sec = prev.get(key)
        if prev_sec in (None, "", {}):
            continue
        if result.get(key) != prev_sec:
            result[key] = prev_sec
            notes.append(labels.get(key, key))
    return notes


def _merge_missing_from_previous(data: dict[str, Any], previous_report_json: str) -> dict[str, Any]:
    """修订轮：LLM 漏章时从上一轮补全，降低第 3 轮截断/漏键概率。"""
    prev = _parse_stored_report(previous_report_json)
    if not prev:
        return data
    merged = dict(data)
    for key in ALL_KEYS:
        if key not in merged or merged.get(key) in (None, "", {}):
            if key in prev:
                merged[key] = prev[key]
    return merged


def _ok(report: dict[str, Any], note: str = "") -> dict[str, str]:
    msg = note.strip() if note else "成功"
    return {
        "report_json": json.dumps(report, ensure_ascii=False, indent=2),
        "message": msg,
    }


def _strip_fence(text: str) -> str:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _parse_llm_json(text: str) -> dict[str, Any]:
    raw = _strip_fence(text)
    if not raw:
        raise ValueError("LLM 输出为空")

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("未找到合法 JSON 对象")
        data = json.loads(raw[start : end + 1])

    if not isinstance(data, dict):
        raise ValueError("根节点必须是 JSON 对象")
    return data


def _as_str_list(val: Any, field: str, section: str, *, max_items: int | None = None) -> list[str]:
    cap = max_items if max_items is not None else MAX_ITEMS
    if val is None:
        return []
    if isinstance(val, str):
        text = val.strip()
        return [text[:500]] if text else []
    if not isinstance(val, list):
        raise ValueError(f"{section}.{field} 必须是字符串数组")
    items: list[str] = []
    for i, item in enumerate(val[:cap]):
        if isinstance(item, dict):
            text = item.get("text") or item.get("content") or item.get("item") or ""
        else:
            text = item
        text = _as_str(text)
        if text:
            items.append(text[:500])
    return items


def _coerce_section(key: str, val: Any) -> dict[str, Any]:
    if isinstance(val, dict):
        out = dict(val)
        # LLM 常把 d6/d7/d8 列表字段误写为 items
        if key == "d6_verification" and not out.get("criteria") and out.get("items"):
            out["criteria"] = out.pop("items")
        if key == "d8_closure" and not out.get("confirmations") and out.get("items"):
            out["confirmations"] = out.pop("items")
        return out
    if isinstance(val, str):
        text = val.strip()
        mapping = {
            "d1_team": {"content": text},
            "d2_problem": {"phenomenon": text},
            "d3_containment": {"items": [text] if text else []},
            "d4_root_cause": {"defect_phenomenon": text},
            "d5_corrective": {"items": [text] if text else []},
            "d6_verification": {"criteria": [text] if text else []},
            "d7_prevention": {"items": [text] if text else []},
            "d8_closure": {"confirmations": [text] if text else []},
        }
        return mapping.get(key, {})
    if isinstance(val, list):
        list_mapping = {
            "d1_team": {"content": "\n".join(str(x) for x in val if x)},
            "d3_containment": {"items": val},
            "d5_corrective": {"items": val},
            "d6_verification": {"criteria": val},
            "d7_prevention": {"items": val},
            "d8_closure": {"confirmations": val},
        }
        return list_mapping.get(key, {})
    return {}


def _normalize_why_chain(raw: Any, section: str) -> list[dict[str, str]]:
    if raw is None:
        raw = []
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        raise ValueError(f"{section}.why_chain 必须是数组")

    chain: list[dict[str, str]] = []
    for i, step in enumerate(raw[:5]):
        if isinstance(step, str):
            chain.append({"why": f"为什么（第{i + 1}层）?", "answer": _as_str(step, limit=500)})
            continue
        if not isinstance(step, dict):
            continue
        why = _as_str(step.get("why") or step.get("question"), limit=200)
        answer = _as_str(step.get("answer") or step.get("response"), limit=500)
        extra = _as_str(step.get("evidence"))
        if extra and extra not in answer:
            answer = _append_evidence(answer, extra)
        if why or answer:
            chain.append({"why": why or f"为什么（第{i + 1}层）?", "answer": answer or "待进一步分析"})

    while len(chain) < MIN_WHY_STEPS:
        n = len(chain) + 1
        chain.append({"why": f"为什么（第{n}层）?", "answer": "待进一步分析"})
    return chain


def _validate_section(
    key: str,
    raw: Any,
    d4_ctx: dict[str, Any] | None = None,
    mes_ctx: dict[str, Any] | None = None,
) -> dict[str, Any]:
    section = key
    val = _coerce_section(key, raw)
    if not isinstance(val, dict):
        raise ValueError(f"{section} 必须是对象")

    if key == "d1_team":
        content = _as_str(val.get("content"))
        if not content:
            raise ValueError(f"{section}.content 不能为空")
        return {"content": content[:MAX_TEXT]}

    if key == "d2_problem":
        product = _as_str(val.get("product"))
        phenomenon = _as_str(val.get("phenomenon"))
        if not product:
            part_no = _as_str(val.get("part_no"))
            product = f"料号：{part_no}" if part_no else ""
        if not product:
            raise ValueError(f"{section}.product 不能为空")
        if not phenomenon:
            raise ValueError(f"{section}.phenomenon 不能为空")
        return {
            "product": product[:200],
            "phenomenon": phenomenon[:500],
            "discovery_process": _as_str(val.get("discovery_process"), default="待确认", limit=100),
            "affected_qty": _as_str(val.get("affected_qty"), default="见追溯报告", limit=100),
        }

    if key == "d3_containment":
        items = _as_str_list(val.get("items"), "items", section, max_items=MAX_D3_ITEMS)
        if not items:
            raise ValueError(f"{section}.items 至少 1 条遏制措施")
        return {
            "title": _as_str(val.get("title"), default="紧急遏制措施（24h内执行）", limit=100),
            "items": _number_d3_items(items),
        }

    if key == "d4_root_cause":
        phenomenon = _as_str(val.get("defect_phenomenon"), default="待确认", limit=500)
        chain = _normalize_why_chain(val.get("why_chain"), section)
        use_skeleton = isinstance((d4_ctx or {}).get("report_skeleton"), dict)
        if use_skeleton:
            coherence_issues: list[str] = []
        else:
            chain, coherence_issues = _refine_d4_why_semantics(chain, d4_ctx or {}, mes_ctx or {})
        chain = _ensure_d4_evidence_tags(chain, d4_ctx or {}, mes_ctx or {})
        chain = _ensure_d4_m1e_prefix(chain, d4_ctx or {}, mes_ctx or {})
        out = {"defect_phenomenon": phenomenon, "why_chain": chain}
        if coherence_issues:
            out["_coherence_patched"] = coherence_issues
        return out

    if key == "d5_corrective":
        items = _as_str_list(val.get("items"), "items", section)
        if not items:
            raise ValueError(f"{section}.items 至少 1 条永久对策")
        return {"items": items}

    if key == "d6_verification":
        criteria = _as_str_list(val.get("criteria"), "criteria", section)
        if not criteria:
            raise ValueError(f"{section}.criteria 至少 1 条验证标准")
        return {"criteria": criteria}

    if key == "d7_prevention":
        items = _as_str_list(val.get("items"), "items", section)
        if not items:
            raise ValueError(f"{section}.items 至少 1 条预防措施")
        return {"items": items}

    if key == "d8_closure":
        confirmations = _as_str_list(val.get("confirmations"), "confirmations", section)
        if not confirmations:
            raise ValueError(f"{section}.confirmations 至少 1 条结案确认")
        return {"confirmations": confirmations}

    raise ValueError(f"未知章节: {section}")


def _fallback_d1_team(ctx: dict[str, Any]) -> dict[str, str]:
    raw = ctx.get("d1_team") if isinstance(ctx.get("d1_team"), dict) else {}
    content = _as_str(raw.get("content"))
    if _is_substantive(content, min_len=10):
        return {"content": content[:MAX_TEXT]}
    part_no = _as_str(ctx.get("part_no"))
    c8d = _as_str(ctx.get("c8d_number"))
    lines = ["成立专项改善小组，由品质部牵头，生产、工艺、设备部门协同参与。"]
    if part_no:
        lines.append(f"料号：{part_no}")
    if c8d:
        lines.append(f"异常单：{c8d}")
    lines.append("MES D1 团队数据暂不可用，请现场补充组长及成员名单。")
    return {"content": "\n".join(lines)[:MAX_TEXT]}


def _d2_field_prefer_llm(llm_val: str, mes_val: str, *, weak: tuple[str, ...]) -> str:
    """修订轮：LLM 字段更充实时采纳，MES 占位/过短时保留 LLM 改写。"""
    llm = _as_str(llm_val)
    mes = _as_str(mes_val)
    if not _is_substantive(llm, 8):
        return mes or llm
    if mes in weak or not _is_substantive(mes, 8):
        return llm
    if len(llm) > len(mes) + 12:
        return llm
    return mes or llm


def _merge_d2_revision(
    mes_sec: dict[str, Any],
    llm_sec: Any,
    ctx: dict[str, Any],
) -> dict[str, Any]:
    """第 2 轮起：D2 以 MES 料号/事实为锚，采纳 LLM 对 5W2H 的补全。"""
    mes = dict(mes_sec)
    llm = llm_sec if isinstance(llm_sec, dict) else {}
    part_no = _as_str(ctx.get("part_no"))
    product = _as_str(mes.get("product")) or _as_str(llm.get("product"))
    if not product and part_no:
        product = f"料号：{part_no}"
    phenomenon = _d2_field_prefer_llm(
        _as_str(llm.get("phenomenon")),
        _as_str(mes.get("phenomenon")),
        weak=("", "待确认"),
    )
    discovery = _d2_field_prefer_llm(
        _as_str(llm.get("discovery_process")),
        _as_str(mes.get("discovery_process")),
        weak=("", "待确认", "相关"),
    )
    qty = _d2_field_prefer_llm(
        _as_str(llm.get("affected_qty")),
        _as_str(mes.get("affected_qty")),
        weak=("", "见追溯报告"),
    )
    return {
        "product": product[:200],
        "phenomenon": phenomenon[:500],
        "discovery_process": (discovery or "待确认")[:100],
        "affected_qty": (qty or "见追溯报告")[:100],
    }


def _d3_items_from_section(sec: dict[str, Any]) -> list[str]:
    try:
        return _as_str_list(sec.get("items"), "items", "d3_containment", max_items=MAX_D3_ITEMS)
    except ValueError:
        raw = sec.get("items")
        if isinstance(raw, list):
            return [str(x).strip() for x in raw[:MAX_D3_ITEMS] if str(x).strip()]
        return []


def _merge_d3_revision(mes_sec: dict[str, Any], llm_sec: Any) -> dict[str, Any]:
    """第 2 轮起：D3 合并 LLM 实物围堵与 MES 基线条目，LLM 新增项优先。"""
    mes = dict(mes_sec)
    llm = llm_sec if isinstance(llm_sec, dict) else {}
    title = (
        _as_str(llm.get("title"))
        or _as_str(mes.get("title"))
        or "紧急遏制措施（24h内执行）"
    )
    mes_items = _d3_items_from_section(mes)
    llm_items = _d3_items_from_section(llm)
    if not llm_items:
        return {"title": title[:100], "items": mes_items}
    merged: list[str] = []
    buckets: dict[str, str] = {}
    bucket_order: list[str] = []
    for item in mes_items + llm_items:
        item = item.strip()
        if not item:
            continue
        bucket = _d3_item_bucket(item)
        if bucket not in buckets:
            buckets[bucket] = item
            bucket_order.append(bucket)
        elif bucket.startswith("wip:"):
            buckets[bucket] = item
        elif len(item) > len(buckets[bucket]):
            buckets[bucket] = item
    merged = [buckets[b] for b in bucket_order]
    proc = _proc_from_d3_items(mes_items + merged)
    merged = _sanitize_d3_items(merged, proc)
    cap = 8 if any(b.startswith("wip:") for b in bucket_order) else 6
    return {"title": title[:100], "items": merged[:cap]}


def _mes_code_section(key: str, ctx: dict[str, Any]) -> dict[str, Any] | None:
    """D1/D2/D3 以 mes_context 为准；空 D1 用占位，不采用 LLM 输出。"""
    if key == "d1_team":
        return _fallback_d1_team(ctx)

    ctx_sec = ctx.get(key)
    if not isinstance(ctx_sec, dict):
        return None

    if key == "d2_problem":
        merged = dict(ctx_sec)
        if not _as_str(merged.get("product")):
            part_no = _as_str(ctx.get("part_no"))
            if part_no:
                merged["product"] = f"料号：{part_no}"
        if _is_substantive(_as_str(merged.get("phenomenon"))) or _is_substantive(_as_str(merged.get("product"))):
            return merged
        return None

    if key == "d3_containment":
        items = _as_str_list(ctx_sec.get("items"), "items", key, max_items=MAX_D3_ITEMS)
        if items:
            return {
                "title": _as_str(ctx_sec.get("title"), default="紧急遏制措施（24h内执行）", limit=100),
                "items": items,
            }
    return None


def _skeleton_section_usable(section: Any, key: str) -> bool:
    if not isinstance(section, dict):
        return False
    if key == "d4_root_cause":
        why = section.get("why_chain")
        return _why_chain_usable(why) and _is_substantive(_as_str(section.get("defect_phenomenon")))
    list_key = "items" if key != "d6_verification" else "criteria"
    if key == "d8_closure":
        list_key = "confirmations"
    items = section.get(list_key)
    return isinstance(items, list) and len(_usable_list_items(items, min_len=8)) >= MIN_LIST_ITEMS


def _merge_why_polish(
    sk_chain: list[dict[str, Any]],
    llm_chain: list[dict[str, Any]],
    d4_ctx: dict[str, Any],
) -> list[dict[str, str]]:
    """保留骨架层级/维度/证据标注；仅采纳 LLM 润色后的正文。"""
    matched = d4_ctx.get("matched_rule") if isinstance(d4_ctx.get("matched_rule"), dict) else {}
    l_m1e = matched.get("l_m1e") if isinstance(matched.get("l_m1e"), list) else []
    merged: list[dict[str, str]] = []
    for i, (sk, llm) in enumerate(zip(sk_chain, llm_chain)):
        if not isinstance(sk, dict):
            continue
        why = _as_str(llm.get("why"), limit=200) if isinstance(llm, dict) else ""
        if not why:
            why = _as_str(sk.get("why"), limit=200)
        _, sk_body, sk_tag = _parse_d4_answer_parts(_as_str(sk.get("answer")))
        llm_body, llm_tag = sk_body, sk_tag
        if isinstance(llm, dict):
            _, llm_body, llm_tag = _parse_d4_answer_parts(_as_str(llm.get("answer")))
        body = llm_body if _is_substantive(llm_body, 15) and not _has_placeholder(llm_body) else sk_body
        tag = sk_tag or llm_tag
        dim = l_m1e[i] if i < len(l_m1e) and _as_str(l_m1e[i]) in _M1E_DIMS else ""
        if dim:
            body = re.sub(r"^【[人机料法环]】\s*", "", body)
            answer = f"【{dim}】{body}"
        else:
            answer = _as_str(sk.get("answer")) if body == sk_body else f"{body}"
        if tag and tag not in answer:
            answer = f"{answer} {tag}".strip()
        merged.append({"why": why or f"为什么（第{i + 1}层）?", "answer": answer[:500]})
    return merged


def _merge_d4_polish(
    sk_d4: dict[str, Any] | None,
    llm_d4: Any,
    d4_ctx: dict[str, Any],
    mes_ctx: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(sk_d4, dict):
        return llm_d4 if isinstance(llm_d4, dict) else {}
    out = dict(sk_d4)
    if isinstance(llm_d4, dict):
        llm_phen = _as_str(llm_d4.get("defect_phenomenon"))
        if _is_substantive(llm_phen, 12) and not _has_placeholder(llm_phen):
            out["defect_phenomenon"] = llm_phen[:300]
        sk_why = sk_d4.get("why_chain") if isinstance(sk_d4.get("why_chain"), list) else []
        llm_why = llm_d4.get("why_chain") if isinstance(llm_d4.get("why_chain"), list) else []
        if _why_chain_usable(llm_why) and len(llm_why) == len(sk_why):
            out["why_chain"] = _merge_why_polish(sk_why, llm_why, d4_ctx)
        elif sk_why:
            out["why_chain"] = sk_why
    return out


def _apply_polish_mode(
    skeleton: dict[str, Any],
    llm_data: dict[str, Any],
    d4_ctx: dict[str, Any],
    mes_ctx: dict[str, Any],
) -> dict[str, Any]:
    """模板+润色：D5–D8 以骨架为准；D4 合并润色。"""
    out = dict(llm_data)
    sk_d4 = skeleton.get("d4_root_cause")
    out["d4_root_cause"] = _merge_d4_polish(
        sk_d4 if isinstance(sk_d4, dict) else None,
        llm_data.get("d4_root_cause"),
        d4_ctx,
        mes_ctx,
    )
    for key in ("d5_corrective", "d6_verification", "d7_prevention", "d8_closure"):
        sk_sec = skeleton.get(key)
        if _skeleton_section_usable(sk_sec, key):
            out[key] = sk_sec
    return out


def _merge_d4_revision(mes_d4: dict[str, Any] | None, llm_d4: Any) -> dict[str, Any]:
    """修订轮：LLM 对 why_chain 有实质改写时采纳（保留 MES 现象锚点）。"""
    base = dict(mes_d4) if isinstance(mes_d4, dict) else {}
    llm = llm_d4 if isinstance(llm_d4, dict) else {}
    if not llm:
        return base
    llm_why = llm.get("why_chain") if isinstance(llm.get("why_chain"), list) else []
    base_why = base.get("why_chain") if isinstance(base.get("why_chain"), list) else []
    llm_phen = _as_str(llm.get("defect_phenomenon"))
    if _is_substantive(llm_phen, 15) and not _has_placeholder(llm_phen):
        base["defect_phenomenon"] = llm_phen[:500]
    if _why_chain_usable(llm_why):
        if not base_why:
            base["why_chain"] = [
                {"why": _as_str(w.get("why"), limit=200), "answer": _as_str(w.get("answer"), limit=500)}
                for w in llm_why
                if isinstance(w, dict)
            ]
        elif len(llm_why) == len(base_why):
            merged_chain: list[dict[str, str]] = []
            for bw, lw in zip(base_why, llm_why):
                if not isinstance(bw, dict):
                    continue
                llm_a = _as_str(lw.get("answer")) if isinstance(lw, dict) else ""
                base_a = _as_str(bw.get("answer"))
                why = (
                    _as_str(lw.get("why"))
                    if isinstance(lw, dict) and _is_valid_why(_as_str(lw.get("why")))
                    else _as_str(bw.get("why"))
                )
                if _is_substantive_answer(llm_a) and (len(llm_a) > len(base_a) + 8 or _has_placeholder(base_a)):
                    merged_chain.append({"why": why[:200], "answer": llm_a[:500]})
                else:
                    merged_chain.append({"why": why[:200], "answer": base_a[:500]})
            if merged_chain:
                base["why_chain"] = merged_chain
    return base


def _resolve_section(
    key: str,
    llm_data: dict[str, Any],
    ctx: dict[str, Any],
    d4_ctx: dict[str, Any] | None = None,
    *,
    round_num: int = 1,
    revision_brief: str = "",
) -> Any:
    """D1/D2/D3 首轮以 mes_context 为准；修订轮 D2/D3 合并 LLM 改写；D4–D8 见各分支。"""
    brief_targets = _infer_revision_targets(revision_brief) if round_num > 1 else set()
    if key in CODE_SECTION_KEYS:
        mes_sec = _mes_code_section(key, ctx)
        llm_sec = llm_data.get(key)
        if round_num > 1 and key == "d1_team":
            mes = mes_sec if mes_sec is not None else _fallback_d1_team(ctx)
            return _merge_d1_revision(mes, llm_sec, targets=brief_targets, round_num=round_num)
        if round_num > 1 and key == "d2_problem":
            if mes_sec is not None:
                return _merge_d2_revision(mes_sec, llm_sec, ctx)
            if isinstance(llm_sec, dict):
                return llm_sec
        if round_num > 1 and key == "d3_containment":
            if mes_sec is not None:
                return _merge_d3_revision(mes_sec, llm_sec)
            if isinstance(llm_sec, dict):
                return llm_sec
        if round_num <= 1 and key == "d3_containment":
            best = _best_d3_section(ctx, d4_ctx or {})
            if best is not None:
                return best
        if mes_sec is not None:
            return mes_sec
        if key == "d1_team":
            return _fallback_d1_team(ctx)
        return llm_data.get(key)
    if key == D4_SECTION_KEY:
        llm_d4 = llm_data.get(key)
        if round_num > 1 and isinstance(llm_d4, dict) and _llm_d4_usable(llm_d4, d4_ctx, ctx):
            anchor = llm_data.get("_anchor_d4")
            if not isinstance(anchor, dict):
                sk = (d4_ctx or {}).get("report_skeleton")
                sk_d4 = sk.get("d4_root_cause") if isinstance(sk, dict) else None
                anchor = sk_d4 if isinstance(sk_d4, dict) else {}
            return _merge_d4_revision(anchor, llm_d4)
        if _llm_d4_usable(llm_d4, d4_ctx, ctx):
            return llm_d4
        fb, _ = _d4_emergency_fallback(llm_d4, d4_ctx or {}, ctx)
        return fb
    return llm_data.get(key)


def _agent_round_num(value: Any) -> int:
    try:
        return max(1, int(float(str(value or "1"))))
    except (TypeError, ValueError):
        return 1


def main(
    llm_output: str,
    action: str = "generate_all",
    section: str = "",
    mes_context: Any = None,
    d4_context: Any = None,
    agent_round: str = "1",
    previous_report_json: str = "",
    revision_brief: str = "",
) -> dict[str, str]:
    action = (action or "generate_all").strip()
    section = (section or "").strip()
    ctx = _parse_ctx(mes_context)
    d4_ctx = _parse_ctx(d4_context)
    ctx = _align_mes_context_process(ctx, d4_ctx)
    ctx = _ensure_mes_d3_complete(ctx, d4_ctx)
    ctx = _enrich_ctx_from_skeleton(ctx, d4_ctx)
    round_num = _agent_round_num(agent_round)
    prev_json = (previous_report_json or "").strip()

    try:
        data = _parse_llm_json(llm_output)
    except (json.JSONDecodeError, ValueError) as exc:
        fb = _fallback_previous_report(prev_json, round_num, f"JSON 解析失败: {exc}")
        if fb:
            return fb
        return _fail(f"JSON 解析失败: {exc}")

    if round_num > 1 and prev_json:
        data = _merge_missing_from_previous(data, prev_json)
        try:
            prev_rep = json.loads(prev_json)
            if isinstance(prev_rep.get("d4_root_cause"), dict):
                data["_anchor_d4"] = prev_rep["d4_root_cause"]
        except json.JSONDecodeError:
            pass

    # 智能体第 2 轮起：评估驱动修订，不再用骨架覆盖 LLM 输出
    skeleton = d4_ctx.get("report_skeleton")
    if round_num <= 1 and isinstance(skeleton, dict) and skeleton:
        data = _apply_polish_mode(skeleton, data, d4_ctx, ctx)

    _fill_llm_defaults(data, d4_ctx, ctx)
    result: dict[str, Any] = {}
    d4_notes: list[str] = []
    llm_d4_raw = data.get(D4_SECTION_KEY)
    d4_usable, d4_assess = _assess_d4_llm(llm_d4_raw, d4_ctx, ctx)
    if isinstance(d4_ctx.get("report_skeleton"), dict) and _skeleton_section_usable(
        llm_d4_raw if isinstance(llm_d4_raw, dict) else None, "d4_root_cause"
    ):
        d4_usable = True
        d4_assess = []
    try:
        if action == "regenerate_section" and section in SECTION_KEYS:
            key = SECTION_KEYS[section]
            source = _resolve_section(
                key, data, ctx, d4_ctx, round_num=round_num, revision_brief=revision_brief
            )
            if source is None:
                fb = _fallback_previous_report(prev_json, round_num, f"缺少章节键 {key}")
                if fb:
                    return fb
                return _fail(f"缺少章节键 {key}")
            result[key] = _validate_section(key, source, d4_ctx, ctx)
        else:
            for key in ALL_KEYS:
                source = _resolve_section(
                    key, data, ctx, d4_ctx, round_num=round_num, revision_brief=revision_brief
                )
                if source is None:
                    fb = _fallback_previous_report(prev_json, round_num, f"缺少章节 {key}")
                    if fb:
                        return fb
                    return _fail(f"缺少章节 {key}")
                result[key] = _validate_section(key, source, d4_ctx, ctx)
    except ValueError as exc:
        fb = _fallback_previous_report(prev_json, round_num, f"结构校验失败: {exc}")
        if fb:
            return fb
        return _fail(f"结构校验失败: {exc}")

    d4_sec = result.get(D4_SECTION_KEY)
    if isinstance(d4_sec, dict):
        patched = d4_sec.pop("_coherence_patched", None)
        if patched:
            labels = {
                "logic_break_mechanical_to_sop": "L1机械原因与L3管理根因逻辑断裂",
                "operator_vs_standard_conflict": "L2人为归咎已按规则改写为过程/点检原因",
                "cross_domain_pollution": "跨缺陷类型话术污染",
                "l1_off_domain": "L1偏离匹配规则域",
            }
            d4_notes.append(
                "D4 已按规则库按层修补：" + "；".join(labels.get(i, i) for i in patched)
            )

    if d4_assess or not d4_usable:
        d4_notes.extend(d4_assess)
    if not d4_usable:
        d4_notes.append("D4 未通过质量检查，已用规则骨架兜底；请重试 LLM 或人工审核")

    if action == "generate_all" or not (action == "regenerate_section" and section in ("d1", "d2", "d3", "d4")):
        _finalize_d5_d8(
            result,
            d4_ctx,
            ctx,
            polish_mode=(round_num <= 1),
            revision_mode=(round_num > 1),
        )

    parse_notes: list[str] = []
    if round_num > 1 and prev_json and action == "generate_all":
        targets = _infer_revision_targets(revision_brief)
        frozen = _freeze_guard_sections(result, prev_json, targets)
        if frozen:
            parse_notes.append("已防扩写冻结：" + "、".join(frozen))
        cleanup = _post_revision_cleanup(result, round_num=round_num)
        if cleanup:
            parse_notes.append("收尾：" + "、".join(cleanup))

    all_notes = d4_notes + parse_notes
    if all_notes:
        return _ok(result, "；".join(all_notes))
    return _ok(result)
