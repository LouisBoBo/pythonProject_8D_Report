#!/usr/bin/env python3
"""导出测试通过用例的完整 8D 报告及 LLM 评分。

调用 Dify 全链路，将合格用例的 report_json + evaluation_json 汇总为一份 Markdown，
并可选保存每条用例的 JSON 快照。

用法:
  python3 scripts/export_passed_8d_report.py --passed-v193
  python3 scripts/export_passed_8d_report.py --passed-v193 --out docs/batch_results/passed_8d_full_report.md
  python3 scripts/export_passed_8d_report.py --cases 1,2,3 --json-dir docs/batch_results/reports_json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import batch_run_8d as _batch
import importlib

_render_mod = importlib.import_module("8d_report_md")
render_passed_report = _render_mod.render_passed_report

CASES = _batch.CASES
PASS_CASES_V193 = _batch.PASS_CASES_V193
_load_env = _batch._load_env
_dify_preflight = _batch._dify_preflight
_run_dify_case = _batch._run_dify_case
_select_cases = _batch._select_cases


def _save_json_snapshot(
    out_dir: Path,
    idx: int,
    part_no: str,
    report: dict[str, Any] | None,
    evaluation: dict[str, Any] | None,
    meta: dict[str, Any],
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_part = part_no.replace("/", "_").replace(" ", "_")
    path = out_dir / f"{idx:02d}_{safe_part}.json"
    payload = {
        "meta": meta,
        "report": report,
        "evaluation": evaluation,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _load_rows_from_json_dir(
    json_dir: Path,
    *,
    min_score: float,
    only_qualified: bool,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in sorted(json_dir.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
        report = payload.get("report") if isinstance(payload.get("report"), dict) else None
        if not report:
            continue
        try:
            score = float(meta.get("total_score") or 0)
        except (TypeError, ValueError):
            score = 0.0
        qualified = str(meta.get("qualified") or "")
        qualified_ok = qualified == "合格" and score >= min_score
        if only_qualified and not qualified_ok:
            continue
        rows.append(
            {
                "idx": meta.get("idx"),
                "part_no": meta.get("part_no", ""),
                "reason": meta.get("reason", ""),
                "expected_rule": meta.get("expected_rule", ""),
                "total_score": meta.get("total_score"),
                "qualified": qualified,
                "elapsed_s": meta.get("elapsed_s"),
                "report": report,
                "evaluation_json": payload.get("evaluation"),
                "include_in_report": True,
            }
        )
    rows.sort(key=lambda r: int(r.get("idx") or 0))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="导出测试通过用例的完整 8D 报告及评分")
    parser.add_argument(
        "--passed-v193",
        action="store_true",
        help="导出 batch_30_v193 基线合格的 18 条（默认行为）",
    )
    parser.add_argument("--cases", default="", help="指定序号，逗号分隔")
    parser.add_argument("--limit", type=int, default=30, help="未指定筛选时跑前 N 条")
    parser.add_argument(
        "--min-score",
        type=float,
        default=85.0,
        help="仅收录总分 ≥ 此值的用例（默认 85）",
    )
    parser.add_argument(
        "--only-qualified",
        action="store_true",
        help="仅收录本次运行总分≥85 且 Dify 返回「合格」的用例（默认收录所选全部用例）",
    )
    parser.add_argument(
        "--include-failed",
        action="store_true",
        help="同 --only-qualified 的反向开关（兼容旧参数，无实际效果）",
    )
    parser.add_argument(
        "--out",
        default="docs/batch_results/passed_8d_full_report.md",
        help="Markdown 输出路径",
    )
    parser.add_argument(
        "--json-dir",
        default="docs/batch_results/reports_json",
        help="每条用例 JSON 快照目录（空字符串则不写）",
    )
    parser.add_argument(
        "--from-json-dir",
        default="",
        help="从已有 JSON 快照生成报告（不调用 Dify），与 --only-qualified 联用",
    )
    parser.add_argument(
        "--confirm-dify-sync",
        action="store_true",
        help="确认已同步 Dify 并发布 Workflow（调用 Dify 时必填，除非 --force）",
    )
    parser.add_argument("--force", action="store_true", help="跳过 Dify 预检及同步确认")
    args = parser.parse_args()

    if not args.cases.strip() and not args.passed_v193 and not args.from_json_dir.strip():
        args.passed_v193 = True

    if args.from_json_dir.strip():
        json_src = Path(args.from_json_dir)
        if not json_src.is_absolute():
            json_src = ROOT / json_src
        if not json_src.is_dir():
            print(f"错误：目录不存在 {json_src}", file=sys.stderr)
            return 1
        rows = _load_rows_from_json_dir(
            json_src,
            min_score=args.min_score,
            only_qualified=not args.include_failed,
        )
        md = render_passed_report(
            rows,
            title="8D 测试合格用例报告（含全文及评分）",
            mode="JSON 快照（Dify 全链路生成）",
            baseline="",
            qualified_only=True,
        )
        out_path = Path(args.out)
        if not out_path.is_absolute():
            out_path = ROOT / out_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(md, encoding="utf-8")
        print(f"从 {json_src} 生成 {len(rows)} 条合格用例 → {out_path}")
        return 0 if rows else 2

    _load_env()
    dify_key = os.environ.get("DIFY_8D_API_KEY", "")
    dify_base = os.environ.get("DIFY_BASE_URL", "http://localhost/v1")
    dify_timeout = int(os.environ.get("DIFY_TIMEOUT_SECONDS", "180"))

    if not dify_key:
        print("错误：需 .env 中配置 DIFY_8D_API_KEY", file=sys.stderr)
        return 1

    if not _batch._require_dify_sync_confirm(
        use_dify=True,
        confirmed=args.confirm_dify_sync,
        forced=args.force,
    ):
        return 1

    if args.confirm_dify_sync:
        print("Dify 同步：已确认 (--confirm-dify-sync)")

    if not args.force:
        ok, msg = _dify_preflight(dify_base, dify_key)
        print(f"Dify 预检：{'✓' if ok else '✗'} {msg}")
        if not ok:
            return 1

    case_ids: list[int] | None = None
    if args.cases.strip():
        case_ids = [int(x.strip()) for x in args.cases.split(",") if x.strip()]

    cases = _select_cases(
        args.limit,
        passed_v193=args.passed_v193,
        case_ids=case_ids,
    )

    print("-" * 72)
    print(f"导出 {len(cases)} 条 | Dify 全链路 | 合格线 ≥ {args.min_score}")
    print("-" * 72)

    rows: list[dict[str, Any]] = []
    json_dir = Path(args.json_dir) if args.json_dir.strip() else None

    for idx, part_no, reason, expected in cases:
        print(f"[{idx}] {part_no} | {reason} …", flush=True)
        t0 = time.perf_counter()
        dify_row = _run_dify_case(dify_base, dify_key, part_no, reason, dify_timeout)
        elapsed = round(time.perf_counter() - t0, 2)

        row: dict[str, Any] = {
            "idx": idx,
            "part_no": part_no,
            "reason": reason,
            "expected_rule": expected,
            "elapsed_s": elapsed,
        }

        if not dify_row.get("dify_ok"):
            row["error"] = dify_row.get("error", "Dify 失败")
            row["include_in_report"] = False
            rows.append(row)
            print(f"    → FAIL {row['error'][:60]}")
            continue

        row.update({k: v for k, v in dify_row.items() if k not in ("dify_ok", "dify")})
        try:
            score = float(row.get("total_score") or 0)
        except (TypeError, ValueError):
            score = 0.0

        qualified_ok = str(row.get("qualified", "")) == "合格"
        score_ok = score >= args.min_score
        if args.only_qualified:
            include = qualified_ok and score_ok and bool(row.get("report"))
        else:
            include = bool(row.get("report"))

        row["include_in_report"] = include
        rows.append(row)

        if json_dir and row.get("report"):
            snap = _save_json_snapshot(
                json_dir,
                idx,
                part_no,
                row.get("report"),
                row.get("evaluation_json"),
                {
                    "idx": idx,
                    "part_no": part_no,
                    "reason": reason,
                    "expected_rule": expected,
                    "total_score": row.get("total_score"),
                    "qualified": row.get("qualified"),
                    "elapsed_s": elapsed,
                    "exported_at": datetime.now().isoformat(timespec="seconds"),
                },
            )
            row["json_snapshot"] = str(snap)

        status = "收录" if include else "跳过"
        print(f"    → {status} score={row.get('total_score')} {row.get('qualified', '')}")

    baseline = "batch_30_v193.md（18 条合格基线）" if args.passed_v193 else ""
    title = (
        "8D 测试合格用例报告（含全文及评分）"
        if args.only_qualified
        else "8D 测试通过用例报告（含全文及评分）"
    )
    md = render_passed_report(
        rows,
        title=title,
        mode="Dify 全链路 + LLM 专业评估",
        baseline=baseline,
        qualified_only=args.only_qualified,
    )

    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md, encoding="utf-8")

    included = sum(1 for r in rows if r.get("include_in_report"))
    print("-" * 72)
    print(f"Markdown：{out_path}")
    if json_dir:
        print(f"JSON 快照：{json_dir}（{included} 条）")
    print(f"收录 {included}/{len(rows)} 条合格用例")
    return 0 if included > 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
