#!/usr/bin/env python3
"""8D 智能体闭环 — 本地调试脚本（非主路径）。

**生产/批量请用 Dify Loop 画布**（见 docs/DIFY_LOOP_手动接线.md、docs/PHASE1_复盘总结.md）。
本脚本在不建 Loop 时多次调单轮 API 的遗留方案，仅作离线调试。

用法:
  python3 scripts/agent_run_8d.py --case 14 --max-rounds 3
  python3 scripts/agent_run_8d.py --part-no B65P08T11733A0 --abnormal-reason 树脂塞孔
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "dify" / "code_nodes"))

import prepare_revision_brief as prb  # noqa: E402

from batch_run_8d import CASES  # noqa: E402


def _load_env() -> None:
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _dify_run(
    *,
    base_url: str,
    api_key: str,
    part_no: str,
    abnormal_reason: str,
    agent_round: int,
    max_agent_rounds: int,
    revision_brief: str,
    previous_report_json: str,
    user: str,
) -> dict[str, Any]:
    payload = {
        "inputs": {
            "part_no": part_no,
            "abnormal_reason": abnormal_reason,
            "agent_round": str(agent_round),
            "max_agent_rounds": str(max_agent_rounds),
            "revision_brief": revision_brief or "",
            "previous_report_json": previous_report_json or "",
        },
        "response_mode": "blocking",
        "user": user,
    }
    url = f"{base_url.rstrip('/')}/workflows/run"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if "ngrok" in base_url:
        headers["ngrok-skip-browser-warning"] = "true"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=600) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    data = body.get("data") or {}
    if data.get("status") == "failed":
        raise RuntimeError(data.get("error") or "Dify workflow failed")
    outputs = data.get("outputs") or {}
    if not outputs:
        raise RuntimeError("Dify 返回无 outputs")
    return outputs


def run_agent_loop(
    *,
    part_no: str,
    abnormal_reason: str,
    max_rounds: int = 5,
    dify_base: str | None = None,
    dify_key: str | None = None,
) -> dict[str, Any]:
    _load_env()
    base = (dify_base or os.environ.get("DIFY_BASE_URL") or "").rstrip("/")
    key = dify_key or os.environ.get("DIFY_8D_API_KEY") or ""
    if not base or not key:
        raise SystemExit("需要 DIFY_BASE_URL 与 DIFY_8D_API_KEY（.env 或参数）")

    revision_brief = ""
    previous_report = ""
    trace: list[dict[str, Any]] = []
    best: dict[str, Any] | None = None

    for round_num in range(1, max_rounds + 1):
        t0 = time.time()
        outputs = _dify_run(
            base_url=base,
            api_key=key,
            part_no=part_no,
            abnormal_reason=abnormal_reason,
            agent_round=round_num,
            max_agent_rounds=max_rounds,
            revision_brief=revision_brief,
            previous_report_json=previous_report,
            user=f"agent-r{round_num}",
        )
        elapsed = round(time.time() - t0, 1)
        score = float(outputs.get("total_score") or 0)
        qualified = str(outputs.get("qualified") or "")
        report_json = outputs.get("report_json") or ""
        eval_json = outputs.get("evaluation_json") or ""

        row = {
            "round": round_num,
            "total_score": score,
            "qualified": qualified,
            "elapsed_s": elapsed,
            "agent_iterations": outputs.get("agent_iterations"),
            "message": outputs.get("message") or outputs.get("evaluation_message"),
        }
        trace.append(row)

        if best is None or score > best["total_score"]:
            best = {
                "round": round_num,
                "total_score": score,
                "qualified": qualified,
                "report_json": report_json,
                "evaluation_json": eval_json,
                "outputs": outputs,
            }

        print(f"  轮次 {round_num}: {score:.1f} 分 · {qualified} · {elapsed}s")

        if qualified == "合格" or score >= 85:
            return {
                "part_no": part_no,
                "abnormal_reason": abnormal_reason,
                "success": True,
                "rounds_used": round_num,
                "trace": trace,
                "best": best,
            }

        prep = prb.main(
            evaluation_json=eval_json if isinstance(eval_json, str) else json.dumps(eval_json, ensure_ascii=False),
            total_score=str(score),
            qualified=qualified,
            agent_round=str(round_num),
            max_agent_rounds=str(max_rounds),
            previous_report_json=report_json if isinstance(report_json, str) else json.dumps(report_json, ensure_ascii=False),
        )
        if prep.get("should_continue") != "true":
            print(f"  停止: {prep.get('message')}")
            break
        revision_brief = prep.get("revision_brief") or ""
        previous_report = report_json if isinstance(report_json, str) else json.dumps(report_json, ensure_ascii=False)

    return {
        "part_no": part_no,
        "abnormal_reason": abnormal_reason,
        "success": best is not None and best.get("qualified") == "合格",
        "rounds_used": len(trace),
        "trace": trace,
        "best": best,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="8D 智能体闭环（Dify 多轮）")
    parser.add_argument("--part-no", type=str, default="")
    parser.add_argument("--abnormal-reason", type=str, default="")
    parser.add_argument("--case", type=int, default=0, help="docs/8D批量测试用例.md 用例编号 1-30")
    parser.add_argument("--max-rounds", type=int, default=5)
    parser.add_argument("--out", type=str, default="")
    args = parser.parse_args()

    part_no = args.part_no.strip()
    abnormal = args.abnormal_reason.strip()
    if args.case:
        for num, pno, abn, _ in CASES:
            if num == args.case:
                part_no, abnormal = pno, abn
                break
        else:
            raise SystemExit(f"未知用例 #{args.case}")

    if not part_no or not abnormal:
        raise SystemExit("请提供 --part-no + --abnormal-reason，或 --case N")

    print(f"智能体闭环 · {part_no} · {abnormal} · 最多 {args.max_rounds} 轮")
    result = run_agent_loop(
        part_no=part_no,
        abnormal_reason=abnormal,
        max_rounds=args.max_rounds,
    )
    best = result.get("best") or {}
    print(
        f"\n结果: {'合格' if result.get('success') else '未合格'} "
        f"· 最佳 {best.get('total_score', '-')} 分（第 {best.get('round', '-')} 轮）"
        f" · 共 {result.get('rounds_used')} 轮"
    )

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        # 不把完整 report 重复写两遍
        save = {**result}
        if isinstance(save.get("best"), dict) and "outputs" in save["best"]:
            slim = dict(save["best"])
            slim.pop("outputs", None)
            save["best"] = slim
        out_path.write_text(json.dumps(save, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已写入 {out_path}")


if __name__ == "__main__":
    main()
