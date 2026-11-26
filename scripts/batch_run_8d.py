#!/usr/bin/env python3
"""批量跑 8D 测试用例（docs/8D批量测试用例.md 推荐集前 N 条）。

阶段 1（始终）：data-bundle → parse_data_bundle → build_d4_context → parse_8d_json（规则骨架模拟 LLM）
阶段 2（可选）：Dify Workflow 全链路 + 评估（需 .env 中 DIFY_8D_API_KEY）

用法:
  # L1 本地结构基线（~10s，日常改代码/YAML 后先跑）
  python3 scripts/batch_run_8d.py --limit 30 --mock --force --out docs/batch_results/batch_30_local_baseline.md
  # L3 Dify 抽检：真短板 + parse 回归哨兵（5 条，~3min）
  python3 scripts/batch_run_8d.py --tier l3 --dify-only --confirm-dify-sync --out docs/batch_results/batch_l3_spot.md
  # L4 发版前全量 LLM 评估
  python3 scripts/batch_run_8d.py --limit 30 --dify-only --confirm-dify-sync --out docs/batch_results/batch_30_loop_release.md
  # L5 LangGraph + DeepAgents（MES + 多轮闭环；无 LLM_API_KEY 时走 stub）
  python3 scripts/batch_run_8d.py --limit 3 --langgraph --mock --force --out docs/batch_results/batch_l5_langgraph_smoke.md
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "dify" / "code_nodes"))

import build_d4_context as b4  # noqa: E402
import parse_8d_json as p8  # noqa: E402
import parse_data_bundle as pdb  # noqa: E402

from local_evaluate_8d import evaluate as local_evaluate  # noqa: E402

# docs/8D批量测试用例.md §1 推荐测试集 30 条
CASES: list[tuple[int, str, str, str]] = [
    (1, "P04K02310A2", "钉床压伤", "nail_bed_crush"),
    (2, "A36P04K18871A0", "PAD位偏移", "pad_offset"),
    (3, "A36P04K15500A0", "钻孔漏钻", "drill_miss"),
    (4, "A101P04K17796A0", "钉床压伤", "nail_bed_crush"),
    (5, "A36P02K04591A0", "钉床压伤ICPAD", "nail_bed_crush"),
    (6, "A36P04K05330A0", "钉床压伤", "nail_bed_crush"),
    (7, "B12P06S07491A0", "钉床压伤", "nail_bed_crush"),
    (8, "B62P08K19600A0", "BGA偏位", "pad_offset"),
    (9, "A36P04I15495A0", "批量曝光不良", "exposure_batch_defect"),
    (10, "B99P04L17297A0", "曝光曝反", "exposure_reverse"),
    (11, "A36P08K14767A0", "显影不净", "develop_residue"),
    (12, "B79P04T13762A3", "阻焊显影不净", "develop_residue"),
    (13, "C10P04R17920A0", "显影不净", "develop_residue"),
    (14, "B60P04L11714A0", "过孔掉油", "mask_exposed_copper"),
    (15, "B60P04L14877A0", "PP用错", "lamination_pp_error"),
    (16, "A101-1P04L20089A1", "铜箔用错", "copper_foil_mismatch"),
    (17, "B16-1P06L15184A0", "板厚不合格", "lamination_pp_error"),
    (18, "B62P04I17400A0", "树脂塞孔空洞", "resin_plug_defect"),
    (19, "H-A36P06L18812A0", "树脂塞孔漏钻", "drill_miss"),
    (20, "B65P08T11733A0", "漏树脂塞孔", "resin_plug_defect"),
    (21, "B60S02L19079A0", "槽孔漏锣", "routing_oversize"),
    (22, "B16P02L17968A0", "槽孔偏大", "routing_oversize"),
    (23, "B60-10P06T17653A0", "孔披锋", "drill_burr"),
    (24, "B60P04L13755A0", "固定位掉油上锡", "solder_mask_step_height"),
    (25, "A103S06L20643A0", "字符漏印", "white_ink_missing"),
    (26, "B60P02L16877A1", "周期错误", "silkscreen_cycle_error"),
    (27, "A108-1P04K20094A0", "蚀刻缺胶", "etch_resist_missing"),
    (28, "B62P06I19668A0", "AOI撞断线", "aoi_escape"),
    (29, "A36P02I07706A0", "菲林擦花", "film_imprint"),
    (30, "B60S02L17718A0", "MI阻焊颜色做错", "mi_spec_error"),
]

# batch_30_v193.md 未合格 12 条（2026-06-24 基线）
FAIL_CASES_V193: frozenset[int] = frozenset({7, 8, 10, 11, 14, 17, 20, 22, 23, 25, 28, 29})

# batch_30_v193.md 合格 18 条
PASS_CASES_V193: frozenset[int] = frozenset({1, 2, 3, 4, 5, 6, 9, 12, 13, 15, 16, 18, 19, 21, 24, 26, 27, 30})

# 测试分层（见 docs/8D批量测试用例.md §0.1）
FIX_TARGETS: frozenset[int] = frozenset({14, 17})  # A 类：稳定低分，改 YAML 有意义
VOLATILE_CASES: frozenset[int] = frozenset({7, 8, 10, 11, 20, 22, 23, 25, 28, 29})  # B 类：84.x 波动，勿追着改规则
SENTINEL_CASES: frozenset[int] = frozenset({4, 12, 13})  # parse/骨架回归哨兵
L3_DIFY_SPOT: frozenset[int] = FIX_TARGETS | SENTINEL_CASES  # L3 Dify 抽检集（5 条）

TIER_CASES: dict[str, frozenset[int]] = {
    "fix": FIX_TARGETS,
    "volatile": VOLATILE_CASES,
    "sentinel": SENTINEL_CASES,
    "l3": L3_DIFY_SPOT,
    "fail-v193": FAIL_CASES_V193,
    "pass-v193": PASS_CASES_V193,
}

DIFY_SYNC_REMINDER = """
================================================================================
⚠️  跑 Dify 全链路前，须先把本地代码同步到 Dify 并【发布】Workflow。
    未同步时批量结果 = 线上旧版，与本地 YAML/代码改动无关，无参考价值。

  1. parse_data_bundle.py      → parse_data_bundle（D3）
  2. build_d4_context.dify.py  → build_d4_context（规则 v1.9.5）
  3. parse_8d_json.py           → parse_8d（R2 merge + D7/D8 冻结）
  4. parse_evaluation_json.py  → 解析评估 JSON
  5. compose_llm_prompt.py     → compose（Loop R1/R2 Prompt）
  6. prepare_revision_brief.py   → prepare revision brief
  7. agent_update_loop_state.py → 汇总 Loop 状态
  8. finalize_agent_output.py  → finalize（合格门禁）
  9. LLM Prompt：system_pcb_8d / system_evaluate_8d / evaluate_report
 10. 环境变量 BASE_URL + 发布；.env DIFY_8D_API_KEY 与 Dify App 一致

  本地 rebuild：python3 scripts/build_dify_workflow_yaml.py
  绑定核对：docs/DIFY_LOOP_绑定核对单.md
  确认已同步后，命令加：--confirm-dify-sync
================================================================================
"""


def _require_dify_sync_confirm(*, use_dify: bool, confirmed: bool, forced: bool) -> bool:
    """Dify 模式未确认同步时拒绝开跑。返回 True 表示可继续。"""
    if not use_dify or confirmed or forced:
        return True
    print(DIFY_SYNC_REMINDER, file=sys.stderr)
    return False


def _rule_matches(expected: str, matched: str) -> bool:
    if not matched:
        return expected == "default"
    if matched == expected:
        return True
    aliases: dict[str, frozenset[str]] = {
        "pad_offset": frozenset({"pad_offset", "film_imprint"}),
        "routing_oversize": frozenset({"routing_oversize", "drill_hole_offset"}),
    }
    allowed = aliases.get(expected)
    return bool(allowed and matched in allowed)


def _select_cases(
    limit: int,
    *,
    fail_v193: bool = False,
    passed_v193: bool = False,
    tier: str = "",
    case_ids: list[int] | None = None,
) -> list[tuple[int, str, str, str]]:
    if case_ids:
        wanted = set(case_ids)
        picked = [c for c in CASES if c[0] in wanted]
        return sorted(picked, key=lambda x: x[0])
    if tier:
        wanted = TIER_CASES.get(tier)
        if wanted is None:
            raise ValueError(f"未知 tier: {tier}，可选: {', '.join(TIER_CASES)}")
        return [c for c in CASES if c[0] in wanted]
    if fail_v193:
        return [c for c in CASES if c[0] in FAIL_CASES_V193]
    if passed_v193:
        return [c for c in CASES if c[0] in PASS_CASES_V193]
    return CASES[: max(1, min(limit, len(CASES)))]


def _load_env() -> None:
    env_path = ROOT / ".env"
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip())


def _mes_preflight() -> tuple[bool, str]:
    """3 秒内探测 MES SQL 端口，避免每条用例等 80 秒超时。"""
    if os.environ.get("MES_MOCK_MODE", "").lower() in ("1", "true", "yes"):
        return True, "MES_MOCK_MODE=true"
    host = os.environ.get("MES_DB_HOST", "192.168.49.10").strip()
    port = int(os.environ.get("MES_DB_PORT", "1433"))
    import socket

    try:
        with socket.create_connection((host, port), timeout=3):
            return True, f"{host}:{port} 可达"
    except OSError as exc:
        return False, f"{host}:{port} 不可达（{exc}）"


def _dify_preflight(base: str, key: str, timeout: int = 15) -> tuple[bool, str]:
    url = f"{base.rstrip('/')}/info"
    headers = {"Authorization": f"Bearer {key}"}
    if "ngrok" in base:
        headers["ngrok-skip-browser-warning"] = "true"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False, f"HTTP {resp.status}"
            return True, "Dify API 可达"
    except Exception as exc:
        return False, str(exc)[:120]


def _fetch_bundle_direct(part_no: str, reason: str) -> dict[str, Any]:
    sys.path.insert(0, str(ROOT / "backend"))
    from app.services.mes_adapter import MesAdapter

    bundle = MesAdapter().fetch_part_data_bundle(part_no, reason)
    return bundle.model_dump(mode="json")


def _run_langgraph_case(part_no: str, reason: str, expected_rule: str) -> dict[str, Any]:
    """L5：LangGraph + DeepAgents 全链路（与 Dify Loop 同构）。"""
    t0 = time.perf_counter()
    row: dict[str, Any] = {
        "part_no": part_no,
        "reason": reason,
        "expected_rule": expected_rule,
        "ok": False,
        "score_mode": "langgraph",
    }
    sys.path.insert(0, str(ROOT / "backend"))
    try:
        from app.agent_8d import run_8d

        result = run_8d(part_no, reason)
        row["elapsed_s"] = round(time.perf_counter() - t0, 2)
        row["total_score"] = result.total_score
        row["qualified"] = result.qualified
        row["ok"] = bool(result.ok)
        row["message"] = result.message
        row["agent_iterations"] = result.agent_iterations
        row["thread_id"] = result.thread_id
        if result.report:
            d4 = result.report.get("d4_root_cause") if isinstance(result.report, dict) else None
            # matched_rule 在 d4_context，不在最终 report；保留合格标记即可
            row["has_d4"] = bool(isinstance(d4, dict) and d4.get("why_chain"))
        if not result.ok:
            row["error"] = result.message
        return row
    except Exception as exc:
        row["elapsed_s"] = round(time.perf_counter() - t0, 2)
        row["error"] = str(exc)
        return row


def _fetch_bundle(api_base: str, api_key: str, part_no: str, reason: str) -> dict[str, Any]:
    url = (
        f"{api_base.rstrip('/')}/api/v1/mes/data-bundle?"
        + urllib.parse.urlencode({"part_no": part_no, "abnormal_reason": reason})
    )
    req = urllib.request.Request(url, headers={"X-API-Key": api_key})
    with urllib.request.urlopen(req, timeout=90) as resp:
        return json.loads(resp.read().decode())


def _stub_llm_from_brief(mes_ctx: dict[str, Any], d4_ctx: dict[str, Any]) -> dict[str, Any]:
    """批量 smoke：优先 matched_rule.layer_semantics 构造 D4，避免触发「照抄 seed」门禁。"""
    rule = d4_ctx.get("matched_rule") if isinstance(d4_ctx.get("matched_rule"), dict) else {}
    semantics = rule.get("layer_semantics") if isinstance(rule.get("layer_semantics"), dict) else {}
    process = ""
    pc = d4_ctx.get("process_chain")
    if isinstance(pc, dict):
        process = str(pc.get("occurrence") or "").strip()
    why_chain: list[dict[str, str]] = []
    whys_seed = d4_ctx.get("why_chain_seed") or []

    for i in range(4):
        layer_key = f"l{i + 1}"
        ans = str(semantics.get(layer_key) or "").strip()
        why = ""
        if i < len(whys_seed) and isinstance(whys_seed[i], dict):
            why = str(whys_seed[i].get("why") or "").strip()
        if not ans and i < len(whys_seed) and isinstance(whys_seed[i], dict):
            raw = str(whys_seed[i].get("answer") or "").strip()
            # 轻改写，避免与 seed 逐字相同
            ans = raw if raw.startswith("待") else f"结合 brief 分析，{raw}"
        if ans:
            why_chain.append({"why": why or f"为什么（第{i + 1}层）?", "answer": ans[:500]})

    while len(why_chain) < 4:
        n = len(why_chain) + 1
        why_chain.append({"why": f"为什么（第{n}层）?", "answer": f"结合{process or '该'}工序与 MES 数据待进一步分析"})

    phenomenon = str(d4_ctx.get("defect_phenomenon") or "").strip()
    d2 = mes_ctx.get("d2_problem") if isinstance(mes_ctx.get("d2_problem"), dict) else {}

    return {
        "d1_team": mes_ctx.get("d1_team"),
        "d2_problem": d2,
        "d3_containment": mes_ctx.get("d3_containment"),
        "d4_root_cause": {
            "defect_phenomenon": phenomenon or d2.get("phenomenon") or "待确认",
            "why_chain": why_chain,
        },
        "d5_corrective": {"items": []},
        "d6_verification": {"criteria": []},
        "d7_prevention": {"items": []},
        "d8_closure": {"confirmations": []},
    }


def _run_local_case(
    api_base: str,
    api_key: str,
    part_no: str,
    reason: str,
    expected_rule: str,
    *,
    use_http: bool = False,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    row: dict[str, Any] = {
        "part_no": part_no,
        "reason": reason,
        "expected_rule": expected_rule,
        "ok": False,
    }
    try:
        bundle = (
            _fetch_bundle(api_base, api_key, part_no, reason)
            if use_http
            else _fetch_bundle_direct(part_no, reason)
        )
        row["bundle_http"] = 200

        pdb_out = pdb.main(json.dumps(bundle, ensure_ascii=False), part_no, reason)
        row["parse_bundle"] = pdb_out.get("message", "")
        mes_ctx = pdb_out.get("mes_context")
        if not mes_ctx:
            row["error"] = pdb_out.get("message") or "parse_data_bundle 失败"
            row["elapsed_s"] = round(time.perf_counter() - t0, 2)
            return row
        b4_out = b4.main(mes_ctx, part_no, reason)
        row["build_d4"] = b4_out.get("message", "")
        d4_ctx = b4_out.get("d4_context") or {}

        matched = (d4_ctx.get("matched_rule_ids") or [""])[0]
        row["matched_rule"] = matched
        row["rule_ok"] = _rule_matches(expected_rule, matched)

        d3_items = (mes_ctx.get("d3_containment") or {}).get("items") or []
        row["d3_count"] = len(d3_items)
        row["d3_has_owner"] = any("责任人" in str(x) for x in d3_items)

        stub = _stub_llm_from_brief(mes_ctx, d4_ctx)
        p8_out = p8.main(
            json.dumps(stub, ensure_ascii=False),
            "generate_all",
            "",
            mes_ctx,
            d4_ctx,
        )
        row["parse_8d"] = p8_out.get("message", "")
        report_raw = p8_out.get("report_json")
        if not report_raw:
            row["error"] = row["parse_8d"] or "parse_8d_json 无 report_json"
        else:
            report = json.loads(report_raw)
            d4 = report.get("d4_root_cause") or {}
            chain = d4.get("why_chain") or []
            row["d4_layers"] = len(chain)
            row["d5_count"] = len((report.get("d5_corrective") or {}).get("items") or [])
            row["d6_count"] = len((report.get("d6_verification") or {}).get("criteria") or [])
            row["d8_count"] = len((report.get("d8_closure") or {}).get("confirmations") or [])
            row["parse_ok"] = row["d4_layers"] >= 4 and row["d5_count"] >= 3 and row["d8_count"] >= 3
            row["ok"] = row["parse_ok"] and (row["rule_ok"] or expected_rule == "default")
            if "失败" in str(row["parse_8d"]):
                row["ok"] = False
                row["error"] = row["parse_8d"]
            else:
                ev = local_evaluate(report, mes_ctx, d4_ctx)
                row["total_score"] = ev["total_score"]
                row["qualified"] = ev["qualified"]
                row["score_mode"] = ev["mode"]
                sec = ev.get("sections") or {}
                row["d4_score"] = sec.get("d4_root_cause")
                row["d3_score"] = sec.get("d3_containment")
                row["d5_score"] = sec.get("d5_corrective")
    except urllib.error.HTTPError as exc:
        row["error"] = f"HTTP {exc.code}"
    except Exception as exc:
        row["error"] = str(exc)[:200]
    row["elapsed_s"] = round(time.perf_counter() - t0, 2)
    return row


def _run_dify_case(
    dify_base: str,
    dify_key: str,
    part_no: str,
    reason: str,
    timeout: int,
) -> dict[str, Any]:
    payload = json.dumps(
        {
            "inputs": {"part_no": part_no, "abnormal_reason": reason},
            "response_mode": "blocking",
            "user": f"batch-{part_no}",
        },
        ensure_ascii=False,
    ).encode()
    url = f"{dify_base.rstrip('/')}/workflows/run"
    headers: dict[str, str] = {
        "Authorization": f"Bearer {dify_key}",
        "Content-Type": "application/json",
    }
    if "ngrok" in dify_base:
        headers["ngrok-skip-browser-warning"] = "true"
    req = urllib.request.Request(
        url,
        data=payload,
        headers=headers,
        method="POST",
    )
    out: dict[str, Any] = {"dify": True, "dify_ok": False}
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode()
            data = json.loads(body)
        run_data = data.get("data") or {}
        status = str(run_data.get("status") or "")
        outputs = run_data.get("outputs") or {}
        if status != "succeeded":
            err = run_data.get("error") or data.get("message") or f"status={status}"
            out["error"] = f"Dify workflow {err}"
            out["ok"] = False
            return out
        out["dify_ok"] = True
        out["message"] = outputs.get("message") or outputs.get("error") or ""
        out["total_score"] = outputs.get("total_score", "")
        out["qualified"] = outputs.get("qualified", "")
        out["evaluation_message"] = outputs.get("evaluation_message") or ""
        out["ok"] = str(outputs.get("qualified", "")) == "合格"
        out["eval_json_ok"] = bool(outputs.get("evaluation_json"))
        out["dify_elapsed"] = run_data.get("elapsed_time")
        if outputs.get("report_json"):
            try:
                report = (
                    json.loads(outputs["report_json"])
                    if isinstance(outputs["report_json"], str)
                    else outputs["report_json"]
                )
                if isinstance(report, dict):
                    out["report"] = report
            except (json.JSONDecodeError, TypeError):
                out["report_json_raw"] = outputs.get("report_json")
        if outputs.get("evaluation_json"):
            try:
                ev = json.loads(outputs["evaluation_json"]) if isinstance(outputs["evaluation_json"], str) else outputs["evaluation_json"]
                out["evaluation_json"] = ev
                out["d4_score"] = (ev.get("sections") or {}).get("d4_root_cause", {}).get("raw_score")
                out["d3_score"] = (ev.get("sections") or {}).get("d3_containment", {}).get("raw_score")
                out["d5_score"] = (ev.get("sections") or {}).get("d5_corrective", {}).get("raw_score")
                out["d6_score"] = (ev.get("sections") or {}).get("d6_verification", {}).get("raw_score")
            except (json.JSONDecodeError, TypeError):
                pass
        if outputs.get("report_json") and not out.get("parse_8d"):
            out["parse_8d"] = outputs.get("error") or outputs.get("message") or ""
            out["parse_ok"] = str(outputs.get("error") or outputs.get("message") or "").startswith("成功")
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode(errors="replace")[:300]
        except Exception:
            pass
        out["error"] = f"Dify HTTP {exc.code}: {err_body or exc.reason}"
        out["ok"] = False
    except Exception as exc:
        out["error"] = f"Dify 调用失败: {exc}"
        out["ok"] = False
    return out


def _render_report(
    rows: list[dict[str, Any]], *, mode: str, api_base: str, score_mode: str = "dify"
) -> str:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        f"# 8D 批量测试报告（前 {len(rows)} 条）",
        "",
        f"- 时间：{ts}",
        f"- 模式：{mode}",
        f"- API：{api_base}",
        "",
        "| # | 料号 | 异常 | 期望规则 | 匹配规则 | 规则✓ | D3 | D4 | D5 | parse | **总分** | 合格 | 耗时 | 备注 |",
        "|---|------|------|----------|----------|-------|-----|-----|-----|-------|--------|------|------|------|",
    ]
    ok_count = 0
    for r in rows:
        if r.get("ok"):
            ok_count += 1
        note = r.get("error") or r.get("parse_8d") or r.get("parse_bundle") or ""
        if score_mode == "dify" and not r.get("eval_json_ok") and r.get("total_score"):
            note = (note + "；缺evaluation_json").strip("；")
        tier = r.get("case_tier")
        if tier:
            note = (note + f"；{tier}").strip("；")
        if len(note) > 40:
            note = note[:37] + "…"
        lines.append(
            "| {idx} | {part} | {reason} | {exp} | {mat} | {rok} | {d3s} | {d4s} | {d5s} | {p8} | {score} | {qual} | {t}s | {note} |".format(
                idx=r.get("idx", ""),
                part=r.get("part_no", ""),
                reason=r.get("reason", "")[:12],
                exp=r.get("expected_rule", ""),
                mat=r.get("matched_rule", r.get("matched_rule", "-")),
                rok="✓" if r.get("rule_ok") else "✗",
                d3s=r.get("d3_score", "-"),
                d4s=r.get("d4_score", "-"),
                d5s=r.get("d5_score", "-"),
                p8="✓" if r.get("parse_ok") else "✗",
                score=r.get("total_score", "-"),
                qual=r.get("qualified", "-"),
                t=r.get("elapsed_s", "-"),
                note=note.replace("|", "/"),
            )
        )
    smoke_ok = sum(1 for r in rows if r.get("parse_ok"))
    rule_ok = sum(1 for r in rows if r.get("rule_ok"))
    eval_json_ok = sum(1 for r in rows if r.get("eval_json_ok"))
    lines.extend(["", f"**定稿通过：{smoke_ok}/{len(rows)}** | **规则匹配：{rule_ok}/{len(rows)}** | **整体：{ok_count}/{len(rows)}**"])
    if score_mode == "dify":
        lines.append(
            f"**evaluation_json 有效：{eval_json_ok}/{len(rows)}**（结束节点须绑定 parse_evaluation_json.evaluation_json）"
        )
        lines.extend(
            [
                "",
                "> Dify 模式：LLM 专业评估加权分，≥85 合格。D3/D4/D5 列为各章 raw_score。",
                "> 日常迭代请先用 `--mock --force` 本地基线；全量 30 条仅发版前跑。",
            ]
        )
    else:
        lines.extend(
            [
                "",
                "> **L1 本地基线**：stub LLM + 结构启发式评分，**不可与 Dify LLM 评估对比**。",
                "> 门禁看 **定稿通过 + 规则匹配**；结构总分仅供 D3/D4/D5 相对参考。",
                "> 发版合格线仍以 Dify LLM 评估为准（`--tier l3` 或全量 30 条）。",
            ]
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="批量跑 8D 测试用例")
    parser.add_argument("--limit", type=int, default=10, help="跑前 N 条（默认 10）")
    parser.add_argument("--api", default="http://127.0.0.1:8000", help="FastAPI 基址（--http 时用）")
    parser.add_argument("--http", action="store_true", help="经 FastAPI HTTP 拉 data-bundle（默认直连 MES）")
    parser.add_argument("--mock", action="store_true", help="MES_MOCK_MODE=true，无 VPN 时 smoke 用")
    parser.add_argument(
        "--confirm-dify-sync",
        action="store_true",
        help="确认已同步 Dify 并发布 Workflow（--dify / --dify-only 时必填，除非 --force）",
    )
    parser.add_argument("--force", action="store_true", help="跳过 MES/Dify 预检及同步确认")
    parser.add_argument("--api-key", default=os.environ.get("API_KEY", "dev-local-key"))
    parser.add_argument("--dify", action="store_true", help="调用 Dify Workflow（需 DIFY_8D_API_KEY）")
    parser.add_argument(
        "--dify-only",
        action="store_true",
        help="仅调 Dify 全链路（跳过本地 MES，适合 VPN 不通时拿 LLM 评分）",
    )
    parser.add_argument(
        "--langgraph",
        action="store_true",
        help="L5：LangGraph+DeepAgents 全链路（MES→多轮生成评估；见 docs/AGENT_8D_LANGGRAPH.md）",
    )
    parser.add_argument(
        "--passed-v193",
        action="store_true",
        help="仅跑 batch_30_v193 合格 18 条",
    )
    parser.add_argument(
        "--fail-v193",
        action="store_true",
        help="仅跑 batch_30_v193 未合格 12 条（同 --tier fail-v193）",
    )
    parser.add_argument(
        "--tier",
        default="",
        choices=sorted(TIER_CASES.keys()),
        help="测试分层：fix(14,17) volatile(B类) sentinel(4,12,13) l3(抽检5条) pass-v193 fail-v193",
    )
    parser.add_argument(
        "--cases",
        default="",
        help="仅跑指定序号，逗号分隔，如 7,10,29",
    )
    parser.add_argument(
        "--out",
        default="",
        help="报告输出路径（默认 docs/batch_results/batch_YYYYMMDD_HHMMSS.md）",
    )
    args = parser.parse_args()

    _load_env()
    if args.mock:
        os.environ["MES_MOCK_MODE"] = "true"

    dify_key = os.environ.get("DIFY_8D_API_KEY", "")
    dify_base = os.environ.get("DIFY_BASE_URL", "http://localhost/v1")
    dify_timeout = int(os.environ.get("DIFY_TIMEOUT_SECONDS", "180"))

    if args.dify_only:
        args.dify = True

    if args.dify and not dify_key:
        print("错误：--dify 需要 .env 中配置 DIFY_8D_API_KEY", file=sys.stderr)
        return 1

    if not _require_dify_sync_confirm(
        use_dify=args.dify,
        confirmed=args.confirm_dify_sync,
        forced=args.force,
    ):
        return 1

    if args.dify and args.confirm_dify_sync:
        print("Dify 同步：已确认 (--confirm-dify-sync)")

    if not args.force and not args.mock:
        if not args.dify_only:
            mes_ok, mes_msg = _mes_preflight()
            print(f"MES 预检：{'✓' if mes_ok else '✗'} {mes_msg}")
            if not mes_ok:
                print("  → 连接公司 VPN 后再跑；或 --dify-only / --mock", file=sys.stderr)
                return 1
        if args.dify:
            dify_ok, dify_msg = _dify_preflight(dify_base, dify_key)
            print(f"Dify 预检：{'✓' if dify_ok else '✗'} {dify_msg}")
            if not dify_ok:
                print("  → 检查 DIFY_BASE_URL（例：http://218.95.67.64:28080/v1）", file=sys.stderr)
                return 1
        print("-" * 72)

    case_ids: list[int] | None = None
    if args.cases.strip():
        case_ids = [int(x.strip()) for x in args.cases.split(",") if x.strip()]
    tier = args.tier.strip()
    if args.fail_v193 and not tier:
        tier = "fail-v193"
    if args.passed_v193 and not tier:
        tier = "pass-v193"
    try:
        cases = _select_cases(
            args.limit,
            fail_v193=args.fail_v193 and not tier,
            passed_v193=args.passed_v193 and not tier,
            tier=tier,
            case_ids=case_ids,
        )
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    rows: list[dict[str, Any]] = []

    mode_label = []
    if args.langgraph:
        mode_label.append("LangGraph")
    if args.dify:
        mode_label.append("Dify")
    if args.mock:
        mode_label.append("Mock")
    if args.dify_only:
        mode_label.append("DifyOnly")
    elif args.langgraph:
        mode_label.append("L5")
    elif args.http:
        mode_label.append("HTTP")
    else:
        mode_label.append("直连MES")
    print(f"批量测试 {len(cases)} 条 | {'+'.join(mode_label)} | API={args.api}")
    print("-" * 72)

    tier_label = {i: k for k, ids in TIER_CASES.items() for i in ids if k in ("fix", "volatile", "sentinel")}
    for idx, part_no, reason, expected in cases:
        print(f"[{idx}/{len(cases)}] {part_no} | {reason} …", flush=True)
        if args.langgraph:
            row = _run_langgraph_case(part_no, reason, expected)
            row["idx"] = idx
        elif args.dify_only:
            t0 = time.perf_counter()
            row: dict[str, Any] = {
                "part_no": part_no,
                "reason": reason,
                "expected_rule": expected,
                "idx": idx,
                "ok": False,
            }
            dify_row = _run_dify_case(dify_base, dify_key, part_no, reason, dify_timeout)
            row["elapsed_s"] = round(time.perf_counter() - t0, 2)
            if dify_row.get("dify_ok"):
                row.update({k: v for k, v in dify_row.items() if k != "dify_ok"})
                row["score_mode"] = "dify_llm"
                row["error"] = dify_row.get("message") if not row.get("ok") else ""
            else:
                row["error"] = dify_row.get("error", "Dify 无响应")
        else:
            row = _run_local_case(
                args.api, args.api_key, part_no, reason, expected, use_http=args.http
            )
            row["idx"] = idx
            if args.dify:
                t1 = time.perf_counter()
                local_score = row.get("total_score")
                dify_row = _run_dify_case(dify_base, dify_key, part_no, reason, dify_timeout)
                row["elapsed_s"] = round(row.get("elapsed_s", 0) + time.perf_counter() - t1, 2)
                if dify_row.get("dify_ok"):
                    row.update({k: v for k, v in dify_row.items() if k not in ("dify_ok",)})
                    row["score_mode"] = "dify_llm"
                    row["ok"] = bool(dify_row.get("ok"))
                else:
                    row["dify_error"] = dify_row.get("error", "Dify 无响应")
                    row["error"] = row["dify_error"]
                    row["local_score"] = local_score
                    row["total_score"] = "-"
                    row["qualified"] = "-"
                    row["ok"] = False
        row["case_tier"] = tier_label.get(idx, tier or "")
        rows.append(row)
        status = "OK" if row.get("ok") else "FAIL"
        if args.dify and row.get("dify_error"):
            print(f"    → {status} | Dify: {row['dify_error'][:80]}")
        else:
            score = row.get("total_score")
            qual = row.get("qualified", "")
            extra = f" score={score} {qual}" if score not in (None, "", "-") else ""
            rule = row.get("matched_rule")
            prefix = f"rule={rule} " if rule else ""
            print(f"    → {status} {prefix}{extra}".strip())

    out_path = args.out.strip()
    if not out_path:
        out_dir = ROOT / "docs" / "batch_results"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = str(out_dir / f"batch_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md")

    if args.langgraph:
        report_score_mode = "langgraph"
        mode_name = "L5 LangGraph+DeepAgents" + ("(Mock)" if args.mock else "")
    elif args.dify_only:
        report_score_mode = "dify"
        mode_name = "Dify全链路"
    elif args.dify:
        report_score_mode = "dify"
        mode_name = "Dify+本地"
    else:
        report_score_mode = "local"
        mode_name = "L1本地基线(Mock)" if args.mock else "L1本地基线"
    report = _render_report(
        rows,
        mode=mode_name,
        api_base=args.api,
        score_mode=report_score_mode,
    )
    Path(out_path).write_text(report, encoding="utf-8")
    print("-" * 72)
    print(f"报告：{out_path}")
    passed = sum(1 for r in rows if r.get("ok"))
    print(f"通过 {passed}/{len(rows)}")
    return 0 if passed == len(rows) else 2


if __name__ == "__main__":
    raise SystemExit(main())
