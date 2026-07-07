#!/usr/bin/env python3
"""将 docs/知识库 不良/工序知识库同步进 dify/rules/d4_defect_rules.yaml。

用法：
  python3 scripts/sync_kb_to_d4_rules.py              # 预览
  python3 scripts/sync_kb_to_d4_rules.py --write    # 写回 YAML
  python3 scripts/sync_kb_to_d4_rules.py --write && python3 scripts/build_dify_workflow_yaml.py
"""

from __future__ import annotations

import argparse
import re
import unicodedata
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
DEFECT_KB = ROOT / "docs/知识库/PCB品质-不良知识库总结.md"
PROCESS_KB = ROOT / "docs/知识库/PCB品质-工序知识库总结.md"
RULES_PATH = ROOT / "dify/rules/d4_defect_rules.yaml"

# 不良库条目 → 已有规则 id（优先合并，不新建）
ENTRY_TO_RULE: dict[str, str] = {
    "1": "missing_board_shipment",
    "2": "label_mix_up",
    "3": "smt_tombstone",
    "4": "mask_exposed_copper",
    "4a": "mask_exposed_copper",
    "5": "mask_exposed_copper",
    "6": "mask_oil_accumulation",
    "6a": "mask_oil_accumulation",
    "7": "develop_residue",
    "8": "solder_mask_defect",
    "9": "mask_handling_scratch",
    "10": "ink_on_pad",
    "11": "ink_on_pad",
    "12": "mask_oil_accumulation",
    "13": "aoi_escape",
    "14": "aoi_escape",
    "15": "ink_on_pad",
    "16": "hasl_tin_height",
    "17": "mask_exposed_copper",
    "18": "routing_edge_burst",
    "19": "routing_oversize",
    "20": "routing_oversize",
    "21": "routing_burn_open",
    "22": "panel_shrinkage_mark",
    "23": "copper_debris_contamination",
    "24": "board_thickness_oversize",
    "25": "routing_oversize",
    "26": "solder_mask_step_height",
    "27": "qr_code_defect",
    "28": "inner_layer_open_short",
    "29": "copper_debris_contamination",
    "30": "label_mix_up",
    "31": "nail_bed_crush",
    "32": "pad_offset",
    "33": "drill_miss",
    "34": "exposure_reverse",
    "35": "etch_resist_missing",
    "36": "mask_exposed_copper",
    "37": "lamination_pp_error",
    "38": "copper_foil_mismatch",
    "39": "lamination_pp_error",
    "40": "resin_plug_defect",
    "41": "drill_miss",
    "42": "resin_plug_defect",
    "43": "drill_burr",
    "44": "routing_oversize",
    "45": "routing_oversize",
    "46": "solder_mask_step_height",
    "47": "white_ink_missing",
    "48": "silkscreen_cycle_error",
    "49": "etch_resist_missing",
    "50": "aoi_escape",
    "51": "film_imprint",
    "52": "exposure_batch_defect",
    "53": "mi_spec_error",
    "54": "immersion_tin_white_pad",
    "55": "sm_pretreat_volcano_ash",
    "56": "mask_handling_scratch",
    "57": "lamination_pp_error",
    "58": "drill_miss",
    "59": "routing_oversize",
    "60": "pad_offset",
    "61": "edge_exposed_copper",
    "62": "drill_burr",
    "63": "resin_plug_defect",
    "64": "inner_layer_open_short",
    "72": "via_plating_defect",
    "73": "inner_layer_open_short",
    "74": "inner_layer_open_short",
    "75": "inner_layer_open_short",
    "76": "inner_layer_open_short",
    "77": "inner_layer_open_short",
    "78": "inner_layer_open_short",
    "79": "inner_layer_open_short",
    "80": "etch_resist_missing",
    "81": "board_thickness_oversize",
    "82": "plating_delamination",
    "83": "etch_resist_missing",
    "84": "lamination_stack_reversed",
    "85": "etch_resist_missing",
    "86": "pad_offset",
    "87": "via_plating_defect",
    "88": "etch_unclean",
    "89": "resin_plug_defect",
    "90": "pad_offset",
    "91": "char_blur",
    "92": "routing_oversize",
    "93": "edge_exposed_copper",
    "94": "punch_forming_defect",
    "95": "electrical_test_miss",
    "96": "electrical_test_miss",
    "97": "fqc_gold_surface_mix",
    "98": "enig_surface_defect",
    "99": "enig_surface_defect",
    "100": "hasl_tin_height",
    "101": "osp_reflow_fail",
    "102": "plating_delamination",
    "103": "via_plating_defect",
}

PROCESS_ALIASES = {
    "开料": ["开料", "来料"],
    "内层": ["内层", "曝光/蚀刻", "内层线路", "内层曝光", "内层涂布", "内层蚀刻", "内层AOI", "IDF"],
    "压合": ["压合", "层压", "叠层"],
    "钻孔": ["钻孔", "机械钻孔", "镭射钻孔", "镭射", "CNC", "DR"],
    "沉铜": ["沉铜", "除胶/孔金属化", "孔金属化", "水平沉铜", "黑影"],
    "电镀": ["电镀", "图形电镀", "图电", "VCP", "树脂塞孔", "板电"],
    "外层线路": ["外层线路", "外层", "线路", "曝光", "蚀刻", "AOI", "干膜", "外层压膜", "外层显影"],
    "阻焊": ["阻焊", "防焊", "绿油", "一次阻焊", "阻焊丝印", "阻焊曝光", "阻焊显影", "阻焊前处理", "阻焊塞孔", "阻焊返工", "阻焊QC"],
    "字符": ["字符", "文字", "丝印", "喷印", "镭雕"],
    "表面处理": ["表面处理", "喷锡", "无铅喷锡", "沉锡", "沉镍金", "沉金", "OSP", "HAL"],
    "成型": ["成型", "锣", "锣板", "V-CUT", "V割", "冲压成型", "成型洗板", "成型锣板"],
    "测试": ["测试", "电测", "飞针", "孔金属化/电测"],
    "FQC": ["FQC", "AVI", "检验"],
    "FQA": ["FQA", "OQA"],
    "包装": ["包装", "OQA"],
    "工程": ["工程", "MI", "工程部", "锣带设计"],
}


def _slug(text: str) -> str:
    text = re.sub(r"[^\w\u4e00-\u9fff]+", "_", text.strip())
    text = unicodedata.normalize("NFKC", text)
    text = text.strip("_").lower()
    if not text:
        text = "defect"
    if text[0].isdigit():
        text = f"kb_{text}"
    return text[:48]


def _parse_process_tag(tag: str) -> list[str]:
    if not tag:
        return []
    parts = re.split(r"[/、（(]", tag)
    out: list[str] = []
    for p in parts:
        p = re.sub(r"[）)].*$", "", p).strip()
        if p and p not in out:
            out.append(p)
    return out


def _normalize_processes(raw: list[str]) -> list[str]:
    found: list[str] = []
    blob = " ".join(raw)
    for std, aliases in PROCESS_ALIASES.items():
        if any(a in blob for a in aliases) or std in blob:
            if std not in found:
                found.append(std)
    return found or ([raw[0]] if raw else ["相关工序"])


def _keywords_from_defect(defect: str, proc_tag: str) -> list[str]:
    kws: list[str] = []
    base = defect.split("/")[0].split("（")[0].strip()
    if base:
        kws.append(base)
    for part in re.split(r"[/、,，\s]+", defect):
        part = part.strip()
        if len(part) >= 2 and part not in kws:
            kws.append(part)
    for p in _parse_process_tag(proc_tag):
        if len(p) >= 2 and p not in kws and p not in ("SMT", "回流焊"):
            pass
    return kws[:8]


def _parse_defect_kb(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    chunks = re.split(r"\n(?=### \d+[a-z]?\. )", text)
    entries: list[dict[str, Any]] = []
    for chunk in chunks[1:]:
        m = re.match(r"### (\d+[a-z]?)\. (.+?)\n", chunk)
        if not m:
            continue
        num, title = m.group(1), m.group(2)
        defect = re.sub(r"\s*@.+$", "", title).strip()
        proc_m = re.search(r"@(.+)$", title)
        proc_tag = proc_m.group(1).strip() if proc_m else ""
        desc_m = re.search(r"\*\*问题描述：\*\* (.+?)(?=\n\|)", chunk, re.S)
        desc = (desc_m.group(1).strip() if desc_m else "").split("**来源")[0].strip()
        rows: list[tuple[str, str]] = []
        for line in chunk.splitlines():
            rm = re.match(r"\| 原因：(.+?) \| 对策：(.+?) \|", line)
            if rm:
                c, f = rm.group(1).strip(), rm.group(2).strip()
                if c != "—":
                    rows.append((c, f))
        entries.append(
            {
                "num": num,
                "defect": defect,
                "proc_tag": proc_tag,
                "processes": _normalize_processes(_parse_process_tag(proc_tag)),
                "desc": desc,
                "rows": rows,
                "keywords": _keywords_from_defect(defect, proc_tag),
            }
        )
    return entries


def _parse_process_kb(path: Path) -> dict[str, dict[str, Any]]:
    """解析工序库：### N. 工序 + **典型不良：** + 表行。"""
    text = path.read_text(encoding="utf-8")
    sections: dict[str, dict[str, Any]] = {}
    current_proc = ""
    current_sub = ""
    for line in text.splitlines():
        m = re.match(r"^### (\d+(?:\.\d+)?)\. (.+)$", line)
        if m:
            sid, name = m.group(1), m.group(2).strip()
            if "." not in sid:
                current_proc = name
                sections.setdefault(current_proc, {"defects": [], "rows": []})
                current_sub = ""
            else:
                current_sub = name
            continue
        tm = re.match(r"^\*\*典型不良：\*\*(.+)$", line)
        if tm and current_proc:
            defects = [x.strip() for x in tm.group(1).replace(" 等", "").split("、") if x.strip()]
            sections[current_proc]["defects"].extend(defects)
            continue
        rm = re.match(r"^\| 原因：(.+?) \| 对策：(.+?) \|", line)
        if rm and current_proc:
            c, f = rm.group(1).strip(), rm.group(2).strip()
            if c != "—":
                sections[current_proc]["rows"].append((c, f))
    return sections


def _std_d5_hints(entry: dict[str, Any]) -> dict[str, str]:
    rows = entry["rows"]
    fixes = [f for _, f in rows]
    causes = [c for c, _ in rows]
    proc = entry["processes"][0] if entry["processes"] else "{process}"
    l1 = fixes[0] if fixes else f"针对{entry['defect']}立即围堵并首件确认"
    l2 = fixes[1] if len(fixes) > 1 else f"建立{proc}工序开班点检与过程监控记录"
    l3 = fixes[2] if len(fixes) > 2 else f"修订{proc}相关SOP/WI，明确量化标准并完成培训考核"
    l4 = fixes[3] if len(fixes) > 3 else "更新Control Plan/PFMEA，纳入CCP并完成ECN横展"
    return {"l1": l1, "l2": l2, "l3": l3, "l4": l4}


def _std_d6_hints() -> dict[str, str]:
    return {
        "l1": "连续3批次无同类不良，围堵/首件记录完整",
        "l2": "点检表运行≥2周，超差停线处置率100%",
        "l3": "新版SOP/WI已受控发放，培训考核100%",
        "l4": "Control Plan/PFMEA/ECN已批准生效",
    }


def _std_layer_semantics(entry: dict[str, Any]) -> dict[str, str]:
    defect = entry["defect"]
    proc = entry["processes"][0] if entry["processes"] else "{process}"
    l1 = entry["desc"][:120] if entry["desc"] else f"{{process}}工序出现{defect}"
    cause1 = entry["rows"][0][0] if entry["rows"] else "待结合现场确认分析直接原因"
    cause2 = entry["rows"][1][0] if len(entry["rows"]) > 1 else "过程点检/参数偏离工艺窗口"
    return {
        "l1": l1,
        "l2": cause1,
        "l3": f"【执行层】{proc}相关SOP/点检标准缺乏量化判定基准，当班难以拦截{defect}",
        "l4": "【管理层】Control Plan/PFMEA未将关键工艺参数纳入CCP及ECN横展",
    }


def _build_rule_from_entry(entry: dict[str, Any], rule_id: str | None = None) -> dict[str, Any]:
    defect = entry["defect"]
    proc = entry["processes"][0] if entry["processes"] else "相关工序"
    rid = rule_id or _slug(defect)
    kws = entry["keywords"]
    d5 = _std_d5_hints(entry)
    d6 = _std_d6_hints()
    layers = _std_layer_semantics(entry)
    why_seed = [
        {
            "why": f"为什么在{{process}}工序出现{defect}？（L1·【机】）",
            "answer": layers["l1"][:200],
            "evidence": f"[规则:{defect}+{{process}}]",
        },
        {
            "why": f"为什么过程控制未能当班拦截？（L2·【法】）",
            "answer": f"待现场确认：{entry['rows'][0][0][:80]}" if entry["rows"] else "待现场确认：当班参数与首件记录",
            "evidence": f"[待现场确认:{defect}过程记录]",
        },
        {
            "why": f"为什么SOP/点检无法有效拦截？（L3·【法】）",
            "answer": layers["l3"],
            "evidence": f"[规则:{defect}标准缺失]",
        },
    ]
    four_m1e = [
        {"dim": "机", "check": f"{proc}关键设备参数与点检", "relevance": "高", "basis": f"知识库-{defect}"},
        {"dim": "法", "check": f"{proc}SOP/WI与首件确认", "relevance": "高", "basis": "知识库沉淀"},
        {"dim": "人", "check": "当班培训与操作复核", "relevance": "中", "basis": "4M1E"},
        {"dim": "料", "check": "辅料/油墨/钻咀批次与有效期", "relevance": "中", "basis": "4M1E"},
    ]
    return {
        "id": rid,
        "keywords": kws,
        "processes": entry["processes"],
        "defect_types": [],
        "domain_keywords": kws[:6],
        "forbidden_terms": [],
        "l_m1e": ["机", "法", "法", "法"],
        "layer_semantics": layers,
        "four_m1e": four_m1e,
        "why_seed": why_seed,
        "d5_hints": d5,
        "d6_hints": d6,
        "kb_ref": f"不良#{entry['num']}",
    }


def _merge_keywords(existing: list[str], new: list[str]) -> list[str]:
    out = list(existing or [])
    for k in new:
        if k and k not in out:
            out.append(k)
    return out[:12]


# 规则 id → 额外关键词（缩短词/口语，便于 MES 异常描述命中）
RULE_KEYWORD_ALIASES: dict[str, list[str]] = {
    "immersion_tin_white_pad": ["沉锡焊盘发白", "焊盘发白", "沉锡发白"],
    "enig_surface_defect": ["沉金发白", "金面发白", "沉金粗糙", "金面粗糙"],
    "sm_pretreat_volcano_ash": ["火山灰", "火山灰前处理"],
    "lamination_stack_reversed": ["叠反", "芯板叠反", "MES防叠反"],
    "laser_blind_drill_defect": ["镭射盲孔钻穿", "盲孔钻穿", "盲孔未钻透"],
    "electrical_test_miss": ["电测漏测", "治具漏针", "飞针漏测"],
    "punch_forming_defect": ["冲压破孔", "冲反", "冲压爆边"],
    "fqc_gold_surface_mix": ["金面氧化", "相似板混放", "FQC混板"],
    "routing_oversize": ["槽孔漏锣", "槽孔偏大", "漏锣"],
    "nail_bed_crush": ["钉床压伤ICPAD"],
}

# 合并后从其它规则剔除的误吸收关键词
CROSS_RULE_KEYWORD_REMOVALS: dict[str, list[str]] = {
    "pattern_circuit_short": ["叠反短路"],
    "ink_on_pad": ["PAD"],  # 过宽，易误吃 ICPAD/钉床压伤
}

RULE_FORBIDDEN_ALIASES: dict[str, list[str]] = {
    "ink_on_pad": ["压伤"],
}


def _apply_keyword_aliases(rules: list[dict[str, Any]]) -> None:
    by_id = {r["id"]: r for r in rules if r.get("id")}
    for rid, aliases in RULE_KEYWORD_ALIASES.items():
        rule = by_id.get(rid)
        if not rule:
            continue
        # 别名前置，避免被 keywords[:12] 截断
        kws = list(aliases)
        for k in rule.get("keywords") or []:
            if k not in kws:
                kws.append(k)
        rule["keywords"] = kws[:15]
        dom = list(aliases[:6])
        for k in rule.get("domain_keywords") or []:
            if k not in dom:
                dom.append(k)
        rule["domain_keywords"] = dom[:8]
    for rid, remove_kws in CROSS_RULE_KEYWORD_REMOVALS.items():
        rule = by_id.get(rid)
        if not rule:
            continue
        for field in ("keywords", "domain_keywords"):
            vals = rule.get(field) or []
            rule[field] = [k for k in vals if k not in remove_kws]
    for rid, extra_ft in RULE_FORBIDDEN_ALIASES.items():
        rule = by_id.get(rid)
        if not rule:
            continue
        ft = list(rule.get("forbidden_terms") or [])
        for t in extra_ft:
            if t not in ft:
                ft.append(t)
        rule["forbidden_terms"] = ft


def _merge_rule(existing: dict[str, Any], entry: dict[str, Any]) -> None:
    existing["keywords"] = _merge_keywords(existing.get("keywords") or [], entry["keywords"])
    existing["domain_keywords"] = _merge_keywords(existing.get("domain_keywords") or [], entry["keywords"][:6])
    procs = list(existing.get("processes") or [])
    for p in entry["processes"]:
        if p not in procs:
            procs.append(p)
    existing["processes"] = procs[:8]
    refs = existing.get("kb_refs") or []
    ref = f"不良#{entry['num']}"
    if ref not in refs:
        refs.append(ref)
    existing["kb_refs"] = refs
    # 若缺 d5_hints 则用知识库首条对策补强
    if entry["rows"] and not existing.get("d5_hints"):
        existing["d5_hints"] = _std_d5_hints(entry)
    if entry["rows"] and not existing.get("d6_hints"):
        existing["d6_hints"] = _std_d6_hints()


def _load_rules_pack() -> dict[str, Any]:
    text = RULES_PATH.read_text(encoding="utf-8")
    # 保留文件头注释
    header = ""
    if text.startswith("#"):
        end = text.find("\nversion:")
        if end == -1:
            end = text.find("\n\nversion:")
        header = text[: end + 1] if end > 0 else ""
    pack = yaml.safe_load(text)
    if not isinstance(pack, dict):
        raise SystemExit("规则 YAML 解析失败")
    pack["_header"] = header
    return pack


def _dump_rules_pack(pack: dict[str, Any]) -> str:
    header = pack.pop("_header", "")
    header = header or (
        "# D4 根因分析规则库\n"
        "# 唯一维护入口：本文件。改完后运行 python scripts/build_dify_workflow_yaml.py 同步到 Dify DSL\n"
        "# 匹配：异常描述 keywords 必填命中；processes / defect_types 仅加分\n"
        "#\n"
        "# 知识来源（按优先级）：\n"
        "#   1. docs/知识库/PCB品质-不良知识库总结.md — SMB 体系原因对策（sync_kb_to_d4_rules.py）\n"
        "#   2. docs/知识库/PCB品质-工序知识库总结.md — 工序检查项 → default_rule.process_hints\n"
        "#   3. docs/品质分析/*.pptx|docx — 历史8D原因分析/改善报告\n"
        "#   4. docs/品质分析/PCB品质智能分析系统.html — TOP10缺陷/工序良率\n"
        "#   5. 项目 MES 批量测试与评估反馈\n"
        "#\n"
    )
    if "2.0.0" not in header:
        pass
    body = yaml.dump(
        {k: v for k, v in pack.items() if not k.startswith("_")},
        allow_unicode=True,
        sort_keys=False,
        width=120,
        default_flow_style=False,
    )
    return header + body


# 历史误生成中文 id，同步时剔除
STALE_RULE_IDS = frozenset({
    "前处理做错_火山灰",
    "冲压破孔_冲反_爆边",
    "电测漏测_治具漏针",
    "飞针低阻测不出_孔铜偏薄",
    "fqc_金面氧化_相似板混放",
    "沉金金面发白粗糙",
})

# 镭射盲孔多条合并为一条
LASER_DRILL_NUMS = {"65", "66", "67", "68", "69", "70", "71"}


def sync(write: bool = False) -> dict[str, Any]:
    entries = _parse_defect_kb(DEFECT_KB)
    process_kb = _parse_process_kb(PROCESS_KB)
    pack = _load_rules_pack()
    rules: list[dict[str, Any]] = [
        r for r in (pack.get("rules") or []) if r.get("id") not in STALE_RULE_IDS
    ]
    by_id = {r["id"]: r for r in rules if r.get("id")}

    merged = 0
    created = 0
    skipped = 0

    laser_bundle: list[dict[str, Any]] = []

    for entry in entries:
        num = entry["num"]
        if num in LASER_DRILL_NUMS:
            laser_bundle.append(entry)
            continue

        target_id = ENTRY_TO_RULE.get(num)
        if target_id:
            if target_id not in by_id:
                new_rule = _build_rule_from_entry(entry, target_id)
                rules.append(new_rule)
                by_id[target_id] = new_rule
                created += 1
            _merge_rule(by_id[target_id], entry)
            merged += 1
            continue

        # 尝试关键词命中已有规则
        hit = None
        for rule in rules:
            for kw in rule.get("keywords") or []:
                if kw and kw in entry["defect"]:
                    hit = rule
                    break
            if hit:
                break
        if hit:
            _merge_rule(hit, entry)
            merged += 1
            continue

        rid = _slug(entry["defect"])
        if rid in by_id:
            _merge_rule(by_id[rid], entry)
            merged += 1
            continue

        new_rule = _build_rule_from_entry(entry, rid)
        rules.append(new_rule)
        by_id[rid] = new_rule
        created += 1

    # 镭射盲孔合并规则
    if laser_bundle and "laser_blind_drill_defect" not in by_id:
        combined_rows: list[tuple[str, str]] = []
        for e in laser_bundle:
            combined_rows.extend(e["rows"])
        combined = {
            "num": "65-71",
            "defect": "镭射盲孔不良",
            "proc_tag": "镭射钻孔",
            "processes": ["钻孔"],
            "desc": "镭射盲孔钻穿/未钻透/残胶/漏钻/孔偏/孔径比/悬铜/玻纤突出等（ZL-PD-DR-12）",
            "rows": combined_rows[:8],
            "keywords": [
                "镭射盲孔",
                "镭射钻孔",
                "盲孔钻穿",
                "盲孔未钻透",
                "盲孔残胶",
                "盲孔漏钻",
                "孔径比",
                "悬铜",
            ],
        }
        new_rule = _build_rule_from_entry(combined, "laser_blind_drill_defect")
        rules.append(new_rule)
        by_id["laser_blind_drill_defect"] = new_rule
        created += 1
        for e in laser_bundle:
            _merge_rule(new_rule, e)
            merged += 1

    # default_rule：工序级检查项
    default_rule = pack.get("default_rule") or {}
    process_hints: dict[str, Any] = {}
    for proc, data in process_kb.items():
        if not data.get("rows"):
            continue
        process_hints[proc] = {
            "typical_defects": list(dict.fromkeys(data.get("defects") or []))[:12],
            "checks": [c for c, _ in data["rows"][:5]],
            "countermeasures": [f for _, f in data["rows"][:5]],
        }
    default_rule["process_hints"] = process_hints
    _apply_keyword_aliases(rules)
    pack["version"] = "2.0.0"
    pack["rules"] = rules
    pack["default_rule"] = default_rule

    stats = {
        "total_rules": len(rules),
        "merged_entries": merged,
        "new_rules": created,
        "skipped": skipped,
        "kb_entries": len(entries),
        "process_sections": len(process_hints),
    }

    if write:
        RULES_PATH.write_text(_dump_rules_pack(pack), encoding="utf-8")
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="同步知识库到 d4_defect_rules.yaml")
    parser.add_argument("--write", action="store_true", help="写回规则文件")
    args = parser.parse_args()
    stats = sync(write=args.write)
    action = "已写入" if args.write else "预览"
    print(f"[{action}] {RULES_PATH}")
    for k, v in stats.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
