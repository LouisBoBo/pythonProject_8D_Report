"""Dify 代码节点：构建 D4 根因分析上下文 — build_d4_context

独立节点：从 mes_context 生成 **D4 brief** 与 **完整 8D 骨架（report_skeleton）**。

【出参】
  d4_context       object  → parse_8d_json（含 report_skeleton）
  d4_context_json  string  → LLM Prompt（brief）
  report_skeleton_json string → LLM Prompt（8D 骨架，润色基准）
  message          string

规则唯一源文件：dify/rules/d4_defect_rules.yaml
改规则后：本地直接生效；Dify 需运行 python scripts/build_dify_workflow_yaml.py 重新生成 YAML
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from resolve_process import apply_process_resolution, patch_d2_d3_with_process
from mes_batch_trace import (
    d6_criteria_from_batch_trace,
    mes_ipqc_l3_tag,
    mes_l2_evidence_tag,
    pending_items_from_batch_trace,
    summarize_batch_trace,
)

try:
    from d3_containment_builder import rebuild_d2_d3_sections
except ImportError:
    pass

# 由 scripts/build_dify_workflow_yaml.py 生成 DSL 时注入（Dify 沙箱无 rules 文件时使用）
_EMBEDDED_RULES_PACK: dict[str, Any] | None = None

_RULES_YAML_PATH = Path(__file__).resolve().parent.parent / "rules" / "d4_defect_rules.yaml"


def _parse_rules_yaml(text: str) -> dict[str, Any]:
    text = (text or "").strip()
    if not text:
        return {}
    try:
        import yaml

        data = yaml.safe_load(text)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _coerce_rules_pack(raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    if isinstance(raw, dict):
        if "rules" in raw or "default_rule" in raw:
            return raw
        return None
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
        return _parse_rules_yaml(text) or None
    return None


def _load_rules_from_file(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        return _parse_rules_yaml(path.read_text(encoding="utf-8")) or None
    except OSError:
        return None


def _minimal_rules_pack() -> dict[str, Any]:
    return {
        "version": "fallback",
        "rules": [],
        "default_rule": {
            "four_m1e": [
                {"dim": "法", "check": "工艺参数、作业指导书", "relevance": "高", "basis": "4M1E通用"},
                {"dim": "机", "check": "关键设备参数与点检记录", "relevance": "中", "basis": "4M1E通用"},
            ],
            "why_seed": [
                {
                    "why": "为什么在{process}工序出现{abnormal}？",
                    "answer": "待结合MES工序与现场确认排查",
                    "evidence": "[规则:默认+{process}]",
                },
            ],
        },
    }


def _embedded_rules_pack() -> dict[str, Any] | None:
    """Dify 沙箱内嵌规则（build 脚本注入）；本地源文件默认为 None。"""
    if isinstance(_EMBEDDED_RULES_PACK, dict) and (
        _EMBEDDED_RULES_PACK.get("rules") or _EMBEDDED_RULES_PACK.get("default_rule")
    ):
        return _EMBEDDED_RULES_PACK
    return None


def load_rules_pack(*, payload: Any = None) -> dict[str, Any]:
    """加载顺序：内嵌(Dify) → 入参覆盖(FastAPI) → 本地 YAML 文件 → 最小兜底。"""
    for candidate in (
        _embedded_rules_pack(),
        _coerce_rules_pack(payload),
        _load_rules_from_file(_RULES_YAML_PATH),
    ):
        if candidate and (candidate.get("rules") or candidate.get("default_rule")):
            return candidate
    return _minimal_rules_pack()


def load_rules_and_default(*, payload: Any = None) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    pack = load_rules_pack(payload=payload)
    rules = pack.get("rules") if isinstance(pack.get("rules"), list) else []
    default = pack.get("default_rule") if isinstance(pack.get("default_rule"), dict) else _minimal_rules_pack()["default_rule"]
    return rules, default, pack


def _g(val: Any, default: str = "") -> str:
    if val is None:
        return default
    s = str(val).strip()
    return s if s and s.lower() != "null" else default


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


def _primary_process(ctx: dict) -> str:
    return (
        _g(ctx.get("excep_process"))
        or _g(ctx.get("occurrence_process"))
        or _g(ctx.get("duty_process"))
        or "待确认"
    )


def _build_process_chain(ctx: dict) -> dict[str, str]:
    occurrence = _g(ctx.get("excep_process")) or _g(ctx.get("occurrence_process")) or "待确认"
    duty = _g(ctx.get("duty_process")) or occurrence
    outflow = _g(ctx.get("outflow_process")) or "待确认"

    escape_hint = ""
    if occurrence != "待确认" and outflow != "待确认" and occurrence != outflow:
        escape_hint = f"不良在{occurrence}产生，{outflow}为流出/检出工序，需分析为何未被拦截"
    elif occurrence != "待确认":
        escape_hint = f"主责分析工序：{duty or occurrence}"

    return {
        "occurrence": occurrence,
        "duty": duty,
        "outflow": outflow,
        "escape_hint": escape_hint,
    }


def _keyword_in_text(keyword: str, text: str) -> bool:
    return keyword.upper() in text.upper()


def _build_search_text(ctx: dict, abnormal: str) -> str:
    """规则关键词匹配用：合并用户异常说明与 MES/ D2 现象描述。"""
    d2 = ctx.get("d2_problem") if isinstance(ctx.get("d2_problem"), dict) else {}
    parts = [
        abnormal,
        _g(ctx.get("problem_desc")),
        _g(d2.get("phenomenon")),
    ]
    return " ".join(p for p in parts if p)


def _extend_why_seed(seeds: list[dict], process: str, four_m1e: list[dict]) -> list[dict]:
    """默认规则 why 层数不足时，按 4M1E 高相关项补全至 4 层。"""
    out = list(seeds)
    high_checks = [
        _g(x.get("check"))
        for x in four_m1e
        if _g(x.get("relevance")) == "高" and _g(x.get("check"))
    ]
    check_hint = high_checks[0] if high_checks else "关键工艺参数"
    proc = process if process and process != "待确认" else "该"

    extras = [
        {
            "why": f"为什么{check_hint}在该批次出现偏差？",
            "answer": f"待现场确认：{proc}工序当班参数设定、设备点检及首件检验记录",
            "evidence": "[待现场确认:参数与点检记录]",
        },
        {
            "why": "为什么现有标准或点检未能提前识别风险？",
            "answer": f"相关SOP/Control Plan可能对{check_hint}的控制要求不充分",
            "evidence": "[规则库:4M1E]",
        },
    ]
    seen = {(_g(s.get("why")), _g(s.get("answer"))) for s in out}
    for item in extras:
        key = (_g(item.get("why")), _g(item.get("answer")))
        if key not in seen and len(out) < 4:
            out.append(item)
            seen.add(key)
    return out[:5]


def _match_rules(
    defect_rules: list[dict[str, Any]],
    search_text: str,
    defect_type: str,
    process: str,
) -> list[dict]:
    """匹配规则：必须命中 keywords，工序/不良类型仅加分（禁止仅因工序命中）。"""
    text = search_text or ""
    dtype = defect_type or ""
    proc = process or ""
    matched: list[tuple[int, dict]] = []

    for rule in defect_rules:
        keyword_hit = False
        score = 0
        for kw in rule.get("keywords") or []:
            if _keyword_in_text(str(kw), text):
                keyword_hit = True
                score += 10
                break
        if not keyword_hit:
            continue
        for p in rule.get("processes") or []:
            if p and p in proc:
                score += 5
                break
        for dt in rule.get("defect_types") or []:
            if dt and dt in dtype:
                score += 3
                break
        score += _material_cause_boost(str(rule.get("id") or ""), text)
        matched.append((score, rule))

    matched.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in matched]


# MES 客诉已写明物料根因时，优先于用户输入的现象关键词（如「板厚不合格」）
_MATERIAL_CAUSE_RULES: dict[str, tuple[str, ...]] = {
    "lamination_pp_error": (
        "PP混料",
        "PP混",
        "PP用错",
        "用错PP",
        "PP错",
        "PP规格错误",
        "PP型号错误",
        "PP层用错",
        "叠层PP错误",
    ),
    "copper_foil_mismatch": (
        "铜箔用错",
        "用错铜箔",
        "铜箔错",
        "铜箔规格错误",
        "铜箔厚度错误",
    ),
}


def _material_cause_boost(rule_id: str, search_text: str) -> int:
    markers = _MATERIAL_CAUSE_RULES.get(rule_id)
    if not markers:
        return 0
    text = search_text or ""
    return 25 if any(m in text for m in markers) else 0


def _pick_primary_rule(rules: list[dict], search_text: str) -> dict | None:
    """MES 已暴露物料根因（PP混料/铜箔用错等）时，优先物料规则而非伴生现象规则（板厚）。"""
    if not rules:
        return None
    text = search_text or ""
    for rule_id in _MATERIAL_CAUSE_RULES:
        if any(m in text for m in _MATERIAL_CAUSE_RULES[rule_id]):
            for rule in rules:
                if rule.get("id") == rule_id:
                    return rule
    return rules[0]


def _order_rules_with_primary(rules: list[dict], primary: dict | None) -> list[dict]:
    if not primary or not rules:
        return rules
    pid = primary.get("id")
    rest = [r for r in rules if r.get("id") != pid]
    return [primary] + rest


def _format_template(text: str, process: str, abnormal: str) -> str:
    return (
        text.replace("{process}", process or "待确认")
        .replace("{abnormal}", abnormal or "品质异常")
    )


def _rule_focus_variant(rule: dict[str, Any] | None, abnormal: str) -> str:
    """规则内分场景变体（如过孔掉油 vs 板面露铜）。"""
    if not rule:
        return "default"
    text = abnormal or ""
    via_kws = rule.get("via_focus_keywords") or ["过孔", "VIA", "Via", "via"]
    if any(k in text for k in via_kws) and (
        rule.get("layer_semantics_via") or rule.get("d5_hints_via")
    ):
        return "via"
    return "default"


def _rule_dict_layer(rule: dict[str, Any], base_key: str, variant: str) -> dict[str, Any]:
    if variant == "via":
        via_key = f"{base_key}_via"
        alt = rule.get(via_key)
        if isinstance(alt, dict):
            return alt
    raw = rule.get(base_key)
    return raw if isinstance(raw, dict) else {}


def _build_matched_rule_pack(
    primary_rule: dict[str, Any] | None,
    process: str,
    abnormal: str,
) -> dict[str, Any]:
    """将主匹配规则的 layer_semantics 等元数据注入 brief，供 parse 一致性修补。"""
    if not primary_rule or not primary_rule.get("id"):
        return {}
    variant = _rule_focus_variant(primary_rule, abnormal)
    layer_raw = _rule_dict_layer(primary_rule, "layer_semantics", variant)
    layer_semantics: dict[str, str] = {}
    for key, val in layer_raw.items():
        text = _format_template(_g(val), process, abnormal)
        if text:
            layer_semantics[_g(key)] = text
    l_m1e = [
        _g(x)
        for x in (primary_rule.get("l_m1e") or [])
        if _g(x) in ("人", "机", "料", "法", "环")
    ]
    domain_keywords = [_g(x) for x in (primary_rule.get("domain_keywords") or []) if _g(x)]
    forbidden_terms = [_g(x) for x in (primary_rule.get("forbidden_terms") or []) if _g(x)]
    d5_hints: dict[str, str] = {}
    d6_hints: dict[str, str] = {}
    for hint_key in ("d5_hints", "d6_hints"):
        raw_hints = _rule_dict_layer(primary_rule, hint_key, variant)
        target = d5_hints if hint_key == "d5_hints" else d6_hints
        for key, val in raw_hints.items():
            text = _format_template(_g(val), process, abnormal)
            if text:
                target[_g(key)] = text
    pack: dict[str, Any] = {
        "id": _g(primary_rule.get("id")),
        "layer_semantics": layer_semantics,
        "l_m1e": l_m1e,
        "domain_keywords": domain_keywords,
        "forbidden_terms": forbidden_terms,
        "d5_hints": d5_hints,
        "d6_hints": d6_hints,
    }
    if variant != "default":
        pack["focus_variant"] = variant
    return pack


def _build_four_m1e(rules: list[dict], default_rule: dict) -> list[dict]:
    if not rules:
        return list(default_rule.get("four_m1e") or [])
    # 仅合并主规则（得分最高的一条），避免多规则 4M1E 杂糅
    primary = rules[0]
    seen: set[str] = set()
    items: list[dict] = []
    for item in primary.get("four_m1e") or []:
        key = f"{item.get('dim')}:{item.get('check')}"
        if key in seen:
            continue
        seen.add(key)
        items.append(dict(item))
    fallback = default_rule.get("four_m1e") or []
    return items[:8] or list(fallback)


def _build_why_seed(
    rules: list[dict],
    default_rule: dict,
    process: str,
    abnormal: str,
) -> list[dict]:
    seeds: list[dict] = []
    source_rules = rules if rules else [{"why_seed": default_rule.get("why_seed") or []}]
    for rule in source_rules:
        for step in rule.get("why_seed") or []:
            seeds.append(
                {
                    "why": _format_template(_g(step.get("why")), process, abnormal),
                    "answer": _format_template(_g(step.get("answer")), process, abnormal),
                    "evidence": _format_template(_g(step.get("evidence")), process, abnormal),
                }
            )
        if seeds:
            break
    return seeds[:5]


def _similar_keyword(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    tokens = re.split(r"[\s,，、/]+", a)
    return any(len(t) >= 2 and t in b for t in tokens)


def _build_historical_hint(ctx: dict, abnormal: str) -> str:
    """兼容旧字段：优先用 structured similar_cases 生成摘要。"""
    hint = _build_case_reference_hint(ctx.get("similar_cases"), abnormal)
    if hint:
        return hint

    hist = ctx.get("historical_cases")
    if not isinstance(hist, list) or not hist:
        return ""

    process = _primary_process(ctx)
    hits: list[str] = []
    for case in hist[:10]:
        if not isinstance(case, dict):
            continue
        desc = _g(case.get("problem_desc"))
        proc = _g(case.get("occurrence_process"))
        c8d = _g(case.get("c8d_number"))
        if not desc and not proc:
            continue
        same_proc = process != "待确认" and proc and process in proc
        same_kw = _similar_keyword(abnormal, desc)
        if same_proc or same_kw:
            label = c8d or "历史客诉"
            hits.append(f"{label}（{proc or '工序待确认'}：{desc[:40]}）")

    if not hits:
        count = len(hist)
        if count >= 2:
            return f"同料号近{count}条历史客诉，建议核对是否重复发生"
        return ""

    return "同料号历史相关客诉：" + "；".join(hits[:3])


def _normalize_similar_cases(raw: Any) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out: list[dict] = []
    for item in raw[:8]:
        if isinstance(item, dict):
            out.append(item)
    return out


def _build_case_reference_hint(similar_cases: Any, abnormal: str) -> str:
    cases = _normalize_similar_cases(similar_cases)
    if not cases:
        return ""

    lines: list[str] = []
    for case in cases[:3]:
        source = _g(case.get("source"))
        ref = _g(case.get("ref_id")) or "案例"
        proc = _g(case.get("occurrence_process"))
        phen = _g(case.get("phenomenon"))[:50]
        root = _g(case.get("root_cause_summary"))
        fix = _g(case.get("corrective_summary"))
        if source == "mes":
            tag = "MES客诉"
        elif source == "fmea_graph":
            tag = "FMEA图谱"
        else:
            tag = "历史8D"
        chunk = f"[{tag}]{ref}（{proc or '工序待确认'}：{phen}）"
        if root:
            chunk += f" 根因参考：{root[:60]}"
        if fix:
            chunk += f" 对策参考：{fix[:60]}"
        lines.append(chunk)

    return "相似案例（结构化检索，可引用不可编造）：" + "；".join(lines)


def _merge_case_into_why_seed(why_seed: list[dict], similar_cases: list[dict]) -> list[dict]:
    """若历史 8D / FMEA 图谱含根因摘要，追加一条带 evidence 的 Why 参考。"""
    for case in similar_cases:
        source = _g(case.get("source"))
        if source not in ("report", "fmea_graph"):
            continue
        root = _g(case.get("root_cause_summary"))
        if not root:
            continue
        ref = _g(case.get("ref_id")) or ("FMEA图谱" if source == "fmea_graph" else "历史8D")
        evidence = f"[图谱:{ref}]" if source == "fmea_graph" else f"[案例:{ref}]"
        why_seed.append(
            {
                "why": f"知识库/历史上类似问题（{ref}）的根因是什么？",
                "answer": root,
                "evidence": evidence,
            }
        )
        break
    return why_seed[:5]


_FMEA_CAT_TO_DIM: dict[str, str] = {
    "方法": "法",
    "法": "法",
    "设备": "机",
    "机": "机",
    "材料": "料",
    "料": "料",
    "人员": "人",
    "人": "人",
    "环境": "环",
    "环": "环",
}


# 仅作 category 缺失时的兜底；优先使用图谱 category → 4M1E
_FMEA_MACHINE_KW = ("温度", "喷淋", "压力", "传送", "减铜", "喷嘴", "速度", "设备", "主轴", "夹头", "钉床")
_FMEA_METHOD_KW = ("PH", "Cl", "Cu", "比重", "药液", "离子", "SOP", "点检", "窗口", "标准")
_FMEA_MATERIAL_KW = ("油墨", "粘度", "干膜", "抗蚀", "膜", "PP", "铜箔", "板材", "辅料", "批次")


def _normalize_fmea_cause_text(cause: str) -> str:
    """图谱残缺字段（如「主轴-偏大」）写成可读工程表述，避免流入正式报告。"""
    t = _g(cause)
    if not t:
        return t
    # 常见「部件-偏大/偏小/异常」残缺写法
    t = re.sub(r"主轴\s*[-—_]?\s*偏大", "主轴偏摆（跳动）量偏大", t)
    t = re.sub(r"主轴\s*[-—_]?\s*偏小", "主轴偏摆（跳动）量偏小", t)
    t = re.sub(r"钻咀\s*[-—_]?\s*异常", "钻咀质量异常", t)
    t = re.sub(r"^\s*([^\s]{1,12})\s*[-—_]\s*(偏大|偏小|过高|过低|异常)\s*$", r"\1\2", t)
    return t


def _partition_fmea_causes(roots: list) -> tuple[list[str], list[str], list[str]]:
    """将图谱要因按 4M1E 分组：优先 category，其次关键词；输出 (机, 法, 料)。"""
    machine: list[str] = []
    method: list[str] = []
    material: list[str] = []
    if not isinstance(roots, list):
        return machine, method, material

    def _add(bucket: list[str], cause: str) -> None:
        if cause and cause not in bucket:
            bucket.append(cause)

    for item in roots:
        if not isinstance(item, dict):
            continue
        cause = _normalize_fmea_cause_text(_g(item.get("cause")))
        if not cause:
            continue
        cat = _g(item.get("category"))
        dim = _FMEA_CAT_TO_DIM.get(cat, "")
        # 图谱常把设备/物料参数也标成「方法」：用正文信号校正（通用 4M1E，非某缺陷特判）
        if any(k in cause for k in _FMEA_MATERIAL_KW):
            dim = "料"
        elif any(k in cause for k in _FMEA_MACHINE_KW):
            dim = "机"
        elif not dim:
            dim = "法" if any(k in cause for k in _FMEA_METHOD_KW) else "法"
        if dim == "料":
            _add(material, cause)
        elif dim == "机":
            _add(machine, cause)
        else:
            # 人/环/法 统一纳入过程方法层
            _add(method, cause)
    return machine, method, material


def _mes_ok_param_tokens(batch_trace: dict | None) -> set[str]:
    """MES 实测 result=OK/合格 的参数主题词，用于过滤与实测矛盾的图谱要因。"""
    tokens: set[str] = set()
    if not isinstance(batch_trace, dict):
        return tokens
    for p in batch_trace.get("ws_params_at_occurrence") or []:
        if not isinstance(p, dict):
            continue
        result = _g(p.get("result")).upper()
        if result not in ("OK", "PASS", "合格", "PASSED"):
            continue
        name = _g(p.get("param_name"))
        for kw in ("温度", "PH", "喷淋", "传送", "减铜", "CCD", "主轴", "涨缩", "夹具", "钻咀", "压力", "速度"):
            if kw in name:
                tokens.add(kw)
    return tokens


def _filter_causes_contradicting_mes(causes: list[str], ok_tokens: set[str]) -> list[str]:
    """剔除与 MES 合格实测明显矛盾的图谱要因（保留其它要因）。"""
    if not ok_tokens or not causes:
        return causes
    kept: list[str] = []
    for c in causes:
        hit = [t for t in ok_tokens if t in c]
        # 「温度系统失控」vs 温度实测 OK → 剔除；多主题夹带时仅当主冲突词命中也剔
        if hit and any(t in c for t in hit):
            # 若句子还有其它独立设备主题，去掉冲突片段较难，整条剔除更稳
            continue
        kept.append(c)
    return kept or causes  # 全被滤空时回退，避免 L2 空洞


def _inject_fmea_graph_roots(
    why_seed: list[dict],
    fmea_graph: dict,
    *,
    process: str,
    batch_trace: dict | None = None,
) -> list[dict]:
    """缺陷根因以 FMEA 知识图谱为权威：按标准 5Why 分层注入（与具体缺陷文案解耦）。"""
    if not isinstance(fmea_graph, dict) or not fmea_graph.get("matched"):
        return why_seed
    try:
        score = float(fmea_graph.get("score") or 0)
    except (TypeError, ValueError):
        score = 0.0
    if score < 0.65:
        return why_seed

    name = _g(fmea_graph.get("matched_name")) or "图谱缺陷"
    roots = fmea_graph.get("root_causes") if isinstance(fmea_graph.get("root_causes"), list) else []
    machine, method, material = _partition_fmea_causes(roots)
    ok_tokens = _mes_ok_param_tokens(batch_trace)
    if ok_tokens:
        machine = _filter_causes_contradicting_mes(machine, ok_tokens)
        method = _filter_causes_contradicting_mes(method, ok_tokens)
        material = _filter_causes_contradicting_mes(material, ok_tokens)
    proc = process or "相关"
    rest = [s for s in why_seed if isinstance(s, dict) and s.get("source") != "fmea_graph"]

    def _kg_step(dim: str, causes: list[str], why: str) -> dict:
        body = "、".join(causes[:5])
        return {
            "why": why[:200],
            "answer": f"【{dim}】{body}",
            "evidence": f"[图谱:{name}]",
            "source": "fmea_graph",
        }

    kg_steps: list[dict] = [
        {
            "why": f"为什么在{proc}工序出现「{name}」类不良？（L1·【机】）",
            "answer": f"【机】{name}直接导致本工序不良现象发生",
            "evidence": f"[图谱:{name}]",
            "source": "fmea_graph",
        }
    ]
    if machine:
        kg_steps.append(
            _kg_step("机", machine, f"为什么{proc}设备/工艺参数会导致{name}？（L2·【机】）")
        )
    if method:
        kg_steps.append(
            _kg_step("法", method, f"为什么{proc}过程方法/控制条件会偏离窗口导致{name}？（L3·【法】）")
        )
    elif machine:
        # 仅有设备要因时，用规则 L3（执行/点检）占位，避免 L2 设备直接跳到 L4 体系
        rule_l3 = ""
        for s in rest:
            ans = _g(s.get("answer"))
            why_s = _g(s.get("why"))
            if any(k in f"{why_s} {ans}" for k in ("L3", "执行", "点检", "SOP", "WI")):
                if "PFMEA" not in ans or "SOP" in ans or "点检" in ans:
                    rule_l3 = ans
                    break
        if not rule_l3:
            rule_l3 = (
                f"{proc}开班点检/首件确认未按 SOP 拦截关键参数偏离，"
                f"当班未能阻止{name}流出"
            )
        body = re.sub(r"^【[人机料法环]】\s*", "", rule_l3)
        kg_steps.append(
            {
                "why": f"为什么{proc}点检/执行层未能拦截{name}？（L3·【法】）",
                "answer": f"【法】{body}",
                "evidence": f"[图谱:{name}]",
                "source": "fmea_graph",
            }
        )
    if material:
        kg_steps.append(
            _kg_step("料", material, f"为什么物料/辅料条件会放大{name}？（L4·【料】）")
        )
    elif machine or method:
        # 无物料要因：用规则库体系层补 L4（通用，不写死某缺陷物料）
        rule_l4 = ""
        for s in rest:
            ans = _g(s.get("answer"))
            if "PFMEA" in ans or "Control Plan" in ans or "CCP" in ans or "ECN" in ans:
                rule_l4 = ans
                break
        if not rule_l4:
            for s in rest:
                ans = _g(s.get("answer"))
                if "SOP" in ans:
                    rule_l4 = ans
                    break
        if not rule_l4 and rest:
            rule_l4 = _g(rest[-1].get("answer"))
        if not rule_l4:
            rule_l4 = (
                f"{proc}相关 SOP/Control Plan/PFMEA 对关键参数窗口与变更验证不足，"
                f"开班点检未能拦截{name}"
            )
        body = re.sub(r"^【[人机料法环]】\s*", "", rule_l4)
        kg_steps.append(
            {
                "why": f"为什么体系层未能防止{name}复发？（L4·【法】）",
                "answer": f"【法】{body}",
                "evidence": f"[图谱:{name}]",
                "source": "fmea_graph",
            }
        )

    if len(kg_steps) <= 1 and not (machine or method or material):
        return why_seed

    return (kg_steps + rest)[:6]


def _fmea_countermeasure_items(fmea_graph: dict) -> list[str]:
    """将图谱对策转为 D5 条目（可执行、带图谱证据）。"""
    if not isinstance(fmea_graph, dict) or not fmea_graph.get("matched"):
        return []
    name = _g(fmea_graph.get("matched_name")) or "图谱缺陷"
    measures = fmea_graph.get("countermeasures") if isinstance(fmea_graph.get("countermeasures"), list) else []
    items: list[str] = []
    for i, m in enumerate(measures[:4]):
        if not isinstance(m, dict):
            continue
        measure = _g(m.get("measure"))
        if not measure:
            continue
        standard = _g(m.get("standard"))
        text = f"【D4-L{i + 1}】{measure}"
        if standard:
            text += f"；标准/频次：{standard}"
        text += f" [图谱:{name}]"
        items.append(text[:500])
    directs = fmea_graph.get("direct_solutions") if isinstance(fmea_graph.get("direct_solutions"), list) else []
    for d in directs[:2]:
        t = _g(d)
        if t and not any(t in x for x in items):
            items.append(f"【图谱直达】{t} [图谱:{name}]"[:500])
    return items[:5]


def _pending_item_key(text: str) -> str:
    t = _g(text)
    for prefix in ("待现场确认：", "待现场确认:", "现场确认：", "现场确认:", "调取"):
        if t.startswith(prefix):
            t = t[len(prefix) :]
    return re.sub(r"[\s,，、/]+", "", t)


def _pending_item_similar(a: str, b: str) -> bool:
    ka = _pending_item_key(a)
    kb = _pending_item_key(b)
    if not ka or not kb:
        return False
    if ka == kb or ka in kb or kb in ka:
        return True
    overlap = ("参数", "点检", "记录", "工艺", "设备", "首件", "保养", "当班")
    hits_a = {k for k in overlap if k in a}
    hits_b = {k for k in overlap if k in b}
    return len(hits_a) >= 2 and hits_a == hits_b


def _build_pending_verification(ctx: dict, process: str, four_m1e: list[dict]) -> list[str]:
    """待核实项：优先 MES 批次证据，再补 four_m1e 核查点，最后泛化 WIP/记录。"""
    items: list[str] = []

    batch_trace = ctx.get("batch_trace") if isinstance(ctx.get("batch_trace"), dict) else {}
    abnormal = _g(ctx.get("abnormal_reason")) or _g(ctx.get("problem_desc"))
    for fact in pending_items_from_batch_trace(batch_trace, abnormal_reason=abnormal):
        if fact and not any(_pending_item_similar(fact, x) for x in items):
            items.append(fact)

    high_checks = [x.get("check") for x in four_m1e if x.get("relevance") == "高" and x.get("check")]
    for check in high_checks[:3]:
        text = f"现场确认：{check}"
        if not any(_pending_item_similar(text, x) for x in items):
            items.append(text)

    if process and process != "待确认":
        generic = f"调取{process}工序当班工艺参数与设备点检记录"
        if not batch_trace.get("has_data") and not any(_pending_item_similar(generic, x) for x in items):
            items.append(generic)

    wip = ctx.get("wip_status")
    if isinstance(wip, dict) and wip.get("has_wip"):
        lines = wip.get("lines") if isinstance(wip.get("lines"), list) else []
        procs = [_g(ln.get("process")) for ln in lines if isinstance(ln, dict)]
        procs = [p for p in procs if p]
        if procs:
            wip_item = f"追溯在制品 WIP 工序：{'、'.join(dict.fromkeys(procs))}"
            if not any(_pending_item_similar(wip_item, x) for x in items):
                items.append(wip_item)

    c8d = _g(ctx.get("c8d_number"))
    if c8d:
        mes_item = f"核对 MES 异常单 {c8d} 关联生产记录"
        if not any(_pending_item_similar(mes_item, x) for x in items):
            items.append(mes_item)

    return items[:6]


def _build_defect_phenomenon(part_no: str, abnormal: str, process: str, ctx: dict) -> str:
    """D4 现象：简短摘要，不整段复制 D2 客诉原文。"""
    d2 = ctx.get("d2_problem") if isinstance(ctx.get("d2_problem"), dict) else {}
    rate = _g(ctx.get("defect_rate"))
    qty = _g(d2.get("affected_qty"))

    chunks: list[str] = []
    if part_no:
        chunks.append(f"料号{part_no}")
    if process and process != "待确认":
        chunks.append(f"在{process}工序")
    focus = abnormal or _g(d2.get("phenomenon"))[:80] or "品质异常"
    if abnormal:
        chunks.append(f"发生{abnormal}")
    elif focus != "品质异常":
        chunks.append(f"发生{focus}")
    else:
        chunks.append("发生品质异常")
    if rate:
        chunks.append(f"不良率{rate}")
    if qty:
        chunks.append(f"影响{qty}PNL")
    summary = "，".join(chunks)
    if _is_substantive_summary(summary):
        return summary

    full = _g(d2.get("phenomenon"))
    return full[:200] if full else summary


def _is_substantive_summary(text: str) -> bool:
    return len(text.strip()) >= 8


def _build_analysis_anchors(
    four_m1e: list[dict],
    abnormal: str,
    process: str,
    why_seed: list[dict],
) -> list[str]:
    """供 LLM / parse 校验：D4 分析须覆盖的关键术语。"""
    import re

    anchors: list[str] = []
    seen: set[str] = set()

    def add(text: str) -> None:
        t = text.strip()
        if len(t) >= 2 and t not in seen:
            seen.add(t)
            anchors.append(t)

    if abnormal:
        add(abnormal)
        for part in re.split(r"[/、，,\s]+", abnormal):
            if len(part.strip()) >= 2:
                add(part.strip())
    if process and process != "待确认":
        add(process)
    for item in four_m1e or []:
        if _g(item.get("relevance")) != "高":
            continue
        for part in re.split(r"[/、，,]", _g(item.get("check"))):
            if len(part.strip()) >= 2:
                add(part.strip())
    seed_text = " ".join(
        _g(s.get("why")) + _g(s.get("answer")) for s in (why_seed or []) if isinstance(s, dict)
    )
    for kw in ("钉床", "压伤", "PIN", "首件", "SOP", "点检", "对位", "压力"):
        if kw in seed_text or kw in abnormal:
            add(kw)
    return anchors[:12]


def build_d4_brief(mes_context: dict[str, Any], rules_payload: Any = None) -> dict[str, Any]:
    """从 mes_context 构建 D4 brief（FastAPI / 单测可调用）。"""
    ctx = dict(mes_context or {})
    apply_process_resolution(
        ctx,
        _g(ctx.get("abnormal_reason")) or _g(ctx.get("problem_desc")),
    )

    part_no = _g(ctx.get("part_no"))
    abnormal = _g(ctx.get("abnormal_reason")) or _g(ctx.get("problem_desc"))
    defect_type = _g(ctx.get("defect_type"))
    process = _primary_process(ctx)
    chain = _build_process_chain(ctx)

    defect_rules, default_rule, pack = load_rules_and_default(payload=rules_payload)
    rules_version = _g(pack.get("version"), default="unknown")

    search_text = _build_search_text(ctx, abnormal)
    rules = _match_rules(defect_rules, search_text, defect_type, process)
    primary_rule = _pick_primary_rule(rules, search_text)
    rules = _order_rules_with_primary(rules, primary_rule)
    rule_ids = [str(r.get("id")) for r in rules if r.get("id")]
    four_m1e = _build_four_m1e(rules, default_rule)
    seed_rules = list(rules)
    if primary_rule:
        variant = _rule_focus_variant(primary_rule, abnormal)
        via_seed = primary_rule.get("why_seed_via") if variant == "via" else None
        if isinstance(via_seed, list) and via_seed:
            patched = dict(primary_rule)
            patched["why_seed"] = via_seed
            seed_rules = [patched] + [r for r in rules if r.get("id") != primary_rule.get("id")]
    why_seed = _build_why_seed(seed_rules, default_rule, process, abnormal)
    why_seed = _extend_why_seed(why_seed, process, four_m1e)
    similar_cases = _normalize_similar_cases(ctx.get("similar_cases"))
    fmea_graph = ctx.get("fmea_graph") if isinstance(ctx.get("fmea_graph"), dict) else {}
    batch_trace = ctx.get("batch_trace") if isinstance(ctx.get("batch_trace"), dict) else {}
    # 缺陷根因：知识图谱优先；与 MES 合格实测矛盾的要因剔除
    why_seed = _inject_fmea_graph_roots(
        why_seed, fmea_graph, process=process, batch_trace=batch_trace
    )
    why_seed = _merge_case_into_why_seed(why_seed, similar_cases)
    case_reference_hint = _build_case_reference_hint(similar_cases, abnormal)
    historical_hint = case_reference_hint or _build_historical_hint(ctx, abnormal)
    pending = _build_pending_verification(ctx, process, four_m1e)
    matched_rule = _build_matched_rule_pack(primary_rule or (rules[0] if rules else None), process, abnormal)
    mes_batch_evidence = summarize_batch_trace(batch_trace, abnormal)
    fmea_d5_items = _fmea_countermeasure_items(fmea_graph)

    sources = list(ctx.get("data_sources") or [])
    if isinstance(sources, list):
        sources = [str(s) for s in sources if s]
    sources.append(f"build_d4_context.rules:{rules_version}")
    if similar_cases:
        sources.append("case_library:structured")
    if fmea_graph.get("matched"):
        sources.append("fmea_graph:primary_root_cause")

    phenomenon = _build_defect_phenomenon(part_no, abnormal, process, ctx)
    return {
        "defect_phenomenon": phenomenon,
        "process_chain": chain,
        "defect_type": defect_type or "待确认",
        "product_stage": _g(ctx.get("product_stage")) or "待确认",
        "historical_hint": historical_hint,
        "similar_cases": similar_cases,
        "case_reference_hint": case_reference_hint,
        "fmea_graph": {
            "matched": bool(fmea_graph.get("matched")),
            "matched_name": _g(fmea_graph.get("matched_name")),
            "score": fmea_graph.get("score"),
            "processes": fmea_graph.get("processes") or [],
            "root_causes": fmea_graph.get("root_causes") or [],
            "countermeasures": fmea_graph.get("countermeasures") or [],
            "portal": _g(fmea_graph.get("portal")),
            "primary_for_d4": bool(fmea_graph.get("matched"))
            and float(fmea_graph.get("score") or 0) >= 0.65,
        }
        if fmea_graph
        else {},
        "fmea_d5_items": fmea_d5_items,
        "four_m1e": four_m1e,
        "why_chain_seed": why_seed,
        "analysis_anchors": _build_analysis_anchors(four_m1e, abnormal, process, why_seed),
        "pending_verification": pending,
        "mes_batch_evidence": mes_batch_evidence,
        "matched_rule_ids": rule_ids,
        "matched_rule": matched_rule,
        "rules_version": rules_version,
        "data_sources": sources,
    }


def _default_why_questions(process: str, abnormal: str) -> list[str]:
    proc = process or "相关"
    abn = abnormal or "该不良"
    return [
        f"为什么在{proc}工序出现{abn}？",
        "为什么过程参数/点检未能当班拦截？",
        "为什么相关 SOP/Control Plan 未能预防？",
        "为什么体系管控未能识别并消除风险？",
    ]


def _pending_tag_detail(item: str) -> str:
    t = _g(item)
    for prefix in ("现场确认：", "现场确认:", "待现场确认：", "待现场确认:"):
        if t.startswith(prefix):
            t = t[len(prefix) :]
    return t[:40] or "关键工艺参数/点检记录"


def build_report_skeleton(mes_context: dict[str, Any], brief: dict[str, Any]) -> dict[str, Any]:
    """由规则库 + MES 生成完整 8D 骨架（模板层）；LLM 仅润色，parse 以骨架为基准合并。"""
    ctx = mes_context or {}
    brief = brief or {}
    process = _g((brief.get("process_chain") or {}).get("occurrence")) or _primary_process(ctx)
    abnormal = _g(ctx.get("abnormal_reason")) or _g(ctx.get("problem_desc"))
    part_no = _g(ctx.get("part_no"))
    rate = _g(ctx.get("defect_rate"))
    matched = brief.get("matched_rule") if isinstance(brief.get("matched_rule"), dict) else {}
    semantics = matched.get("layer_semantics") if isinstance(matched.get("layer_semantics"), dict) else {}
    l_m1e = [
        x
        for x in (matched.get("l_m1e") or ["机", "机", "法", "法"])
        if x in ("人", "机", "料", "法", "环")
    ]
    pending = brief.get("pending_verification") if isinstance(brief.get("pending_verification"), list) else []
    why_seed = brief.get("why_chain_seed") if isinstance(brief.get("why_chain_seed"), list) else []
    d5_hints = matched.get("d5_hints") if isinstance(matched.get("d5_hints"), dict) else {}
    d6_hints = matched.get("d6_hints") if isinstance(matched.get("d6_hints"), dict) else {}
    mes_label = (abnormal or "品质异常")[:16]
    rule_label = f"{mes_label[:8]}+{process or '相关'}"
    default_whys = _default_why_questions(process, abnormal)
    batch_trace = ctx.get("batch_trace") if isinstance(ctx.get("batch_trace"), dict) else {}
    mes_l2_tag = mes_l2_evidence_tag(batch_trace, abnormal)
    mes_evidence = brief.get("mes_batch_evidence")
    if not isinstance(mes_evidence, dict) or not mes_evidence.get("has_data"):
        mes_evidence = summarize_batch_trace(batch_trace, abnormal)
    ipqc_l3_tag = mes_ipqc_l3_tag(batch_trace, abnormal)

    fmea_pack = brief.get("fmea_graph") if isinstance(brief.get("fmea_graph"), dict) else {}
    fmea_primary = bool(fmea_pack.get("primary_for_d4") or fmea_pack.get("matched"))
    fmea_name = _g(fmea_pack.get("matched_name")) or "图谱缺陷"

    why_chain: list[dict[str, str]] = []
    for i in range(4):
        lk = f"l{i + 1}"
        seed_i = why_seed[i] if i < len(why_seed) and isinstance(why_seed[i], dict) else {}
        body = _g(seed_i.get("answer")) if seed_i else ""
        # 图谱命中时 L1–L4 优先 why_seed（含温度/喷淋等优选要因），勿被规则 layer_semantics 覆盖
        seed_is_kg = _g(seed_i.get("source")) == "fmea_graph" or _g(seed_i.get("evidence")).startswith(
            "[图谱:"
        )
        if not body:
            body = _g(semantics.get(lk))
        if not body:
            body = f"待结合{process or '该'}工序与 MES/图谱数据进一步分析根因机理"
        # 去掉 answer 里已带的【维】以免重复
        body_plain = re.sub(r"^【[人机料法环]】\s*", "", body)
        if i == 2 and mes_evidence.get("ipqc_summary"):
            ipqc_note = _g(mes_evidence.get("ipqc_summary"))
            if ipqc_note and ipqc_note not in body_plain:
                body_plain = f"{body_plain}（MES记录：{ipqc_note[:56]}）"
        dim_from_seed = ""
        m_dim = re.match(r"^【([人机料法环])】", body)
        if m_dim:
            dim_from_seed = m_dim.group(1)
        dim = dim_from_seed or (l_m1e[i] if i < len(l_m1e) else ("法" if i >= 2 else "机"))
        seed_ev = _g(seed_i.get("evidence"))
        if seed_ev.startswith("[图谱:"):
            tag = seed_ev
        elif fmea_primary and (seed_is_kg or i < 4):
            tag = f"[图谱:{fmea_name}]"
        elif i == 0:
            tag = f"[MES:{mes_label}]"
        elif i == 1 and mes_l2_tag:
            tag = mes_l2_tag
        elif i == 2 and ipqc_l3_tag:
            tag = ipqc_l3_tag
        elif i == 3:
            tag = f"[规则:{rule_label}]"
        else:
            tag = f"[待现场确认:{_pending_tag_detail(pending[i - 1] if i - 1 < len(pending) else '')}]"
        why_q = _g(seed_i.get("why")) if seed_i else ""
        if not why_q:
            why_q = default_whys[i] if i < len(default_whys) else f"为什么（第{i + 1}层）?"
        why_chain.append(
            {"why": why_q[:200], "answer": f"【{dim}】{body_plain} {tag}".strip()[:500]}
        )

    fmea_d5 = brief.get("fmea_d5_items") if isinstance(brief.get("fmea_d5_items"), list) else []
    d5_items = [str(x) for x in fmea_d5 if str(x).strip()][:5]
    if not d5_items:
        d5_items = [
            f"【D4-L{i + 1}】{_g(d5_hints.get(f'l{i + 1}'))}"
            for i in range(4)
            if _g(d5_hints.get(f"l{i + 1}"))
        ]
    d6_criteria = [
        f"【验D5-L{i + 1}】{_g(d6_hints.get(f'l{i + 1}'))}"
        for i in range(4)
        if _g(d6_hints.get(f"l{i + 1}"))
    ]
    if not d6_criteria and d5_items:
        d6_criteria = [
            f"【验D5-L{i + 1}】连续3批次验证对策有效，相关记录完整"
            for i in range(min(4, len(d5_items)))
        ]
    if len(d5_items) < 1:
        proc = process or "相关"
        d5_items = [
            f"【D4-L1】针对{proc}工序根因制定设备/工艺参数纠正措施并完成首件确认",
            f"【D4-L2】修订{proc}相关SOP/WI与点检标准，班组长复核并培训考核",
            f"【D4-L3】完善{proc}工序Control Plan/CCP控制要求并纳入LPA审核",
            f"【D4-L4】将{proc}根因纳入PFMEA/ECN横展，品质经理批准发布",
        ]
    if not d6_criteria:
        d6_criteria = [
            f"【验D5-L{i + 1}】连续3批次验证对策有效，相关记录完整"
            for i in range(min(4, len(d5_items)))
        ]
    mes_d6 = d6_criteria_from_batch_trace(batch_trace, process)
    if mes_d6:
        d6_criteria = mes_d6 + [c for c in d6_criteria if c not in mes_d6][:5 - len(mes_d6)]
        d6_criteria = d6_criteria[:5]

    proc_label = process or "相关"
    d7_items = [
        f"【防D5-L4】将{proc_label}工序根因纳入 PFMEA/Control Plan 季度评审及 ECN 横展确认",
        f"【防D5-L2/L3】{proc_label}点检/SOP 纳入 LPA 分层审核，班组长抽检+品质稽核",
        f"【横展】同{proc_label}线体/同结构料号对照 D5 清单开展风险排查",
        f"【沉淀】将「{abnormal}+{proc_label}」纳入 Lesson Learn 与岗前培训",
    ]
    rate_note = f"，改善前不良率{rate}" if rate else ""
    d8_confirmations = [
        f"【结案】确认 D6 验证指标达标（连续3批次无同类不良{rate_note}），异常批次已隔离处置，批准关闭本 8D",
        "【表彰】对 D1 改善小组及各工序工程师在根因分析、对策落实与验证中的贡献予以表彰",
        f"【沉淀】将「{abnormal}+{proc_label}」经验纳入品质知识库，供后续类似问题参考",
    ]

    return {
        "d1_team": ctx.get("d1_team"),
        "d2_problem": ctx.get("d2_problem"),
        "d3_containment": ctx.get("d3_containment"),
        "d4_root_cause": {
            "defect_phenomenon": brief.get("defect_phenomenon")
            or _build_defect_phenomenon(part_no, abnormal, process, ctx),
            "why_chain": why_chain,
        },
        "d5_corrective": {"items": d5_items[:5]},
        "d6_verification": {"criteria": d6_criteria[:5]},
        "d7_prevention": {"items": d7_items[:4]},
        "d8_closure": {"confirmations": d8_confirmations[:3]},
    }


def _json_str(obj: Any) -> str:
    if not obj:
        return "{}"
    return json.dumps(obj, ensure_ascii=False, indent=2)


def _fail(message: str) -> dict[str, Any]:
    return {
        "d4_context": {},
        "d4_context_json": "{}",
        "report_skeleton_json": "{}",
        "message": message,
    }


def _refresh_mes_d2_d3(ctx: dict[str, Any], part_no: str, abnormal: str) -> None:
    """parse 节点 D2/D3 与 build_d4 工序解析不一致时，以规则结果为准重建或修正。"""
    rebuild_fn = globals().get("rebuild_d2_d3_sections")
    if rebuild_fn is None:
        patch_d2_d3_with_process(ctx, part_no, abnormal)
        return
    rebuild_fn(
        ctx,
        part_no,
        abnormal,
        apply_process_resolution=apply_process_resolution,
        patch_d2_d3_with_process=patch_d2_d3_with_process,
    )


def main(
    mes_context: Any = None,
    part_no: str = "",
    abnormal_reason: str = "",
) -> dict[str, Any]:
    ctx = _parse_mes_context(mes_context)
    if not ctx:
        return _fail("mes_context 为空")

    if part_no.strip():
        ctx.setdefault("part_no", part_no.strip())
    if abnormal_reason.strip():
        ctx.setdefault("abnormal_reason", abnormal_reason.strip())

    if not _g(ctx.get("part_no")):
        return _fail("缺少料号 part_no")
    if not _g(ctx.get("abnormal_reason")) and not _g(ctx.get("problem_desc")):
        return _fail("缺少异常说明 abnormal_reason")

    part = _g(ctx.get("part_no"))
    abnormal = _g(ctx.get("abnormal_reason")) or _g(ctx.get("problem_desc"))
    brief = build_d4_brief(ctx)
    _refresh_mes_d2_d3(ctx, part, abnormal)
    skeleton = build_report_skeleton(ctx, brief)
    d4_context = {**brief, "report_skeleton": skeleton}
    warnings: list[str] = []
    if not brief.get("matched_rule_ids"):
        if brief.get("rules_version") == "fallback":
            warnings.append(
                "规则库未加载：请重新导入 8d_report_generator.yml，"
                "或粘贴 dify/code_nodes/build_d4_context.dify.py（勿粘贴未注入的源文件）"
            )
        else:
            warnings.append("未命中专用不良规则，已使用默认4M1E模板")
    if _g(brief.get("process_chain", {}).get("occurrence")) == "待确认":
        warnings.append("MES 未提供发生工序，Why 分析需人工补充")

    message = "成功" if not warnings else "；".join(warnings)
    return {
        "d4_context": d4_context,
        "d4_context_json": _json_str(brief),
        "report_skeleton_json": _json_str(skeleton),
        "message": message,
    }
