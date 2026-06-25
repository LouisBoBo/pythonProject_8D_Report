"""Dify 代码节点 — 按智能体轮次选择「首轮润色」或「修订再生成」LLM User Prompt。

入参（Loop 内 agent 字段绑 Loop 变量，勿绑「开始」）:
  agent_round           Loop.agent_round
  revision_brief        Loop.revision_brief
  revision_targets_json prepare.revision_targets_json（可选，优先于 brief 解析）
  previous_report_json  Loop.previous_report_json
  part_no / abnormal_reason / max_agent_rounds
  mes_context_json / d4_context_json / report_skeleton_json

出参:
  llm_user_prompt  string
  message          string
"""

from __future__ import annotations

import json
from typing import Any


ALL_REPORT_KEYS: tuple[str, ...] = (
    "d1_team",
    "d2_problem",
    "d3_containment",
    "d4_root_cause",
    "d5_corrective",
    "d6_verification",
    "d7_prevention",
    "d8_closure",
)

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
)


def _round_num(value: Any) -> int:
    try:
        return max(1, int(float(str(value or "1"))))
    except (TypeError, ValueError):
        return 1


def _as_str(value: Any) -> str:
    return str(value or "").strip()


def _trim_text(text: Any, limit: int) -> str:
    s = _as_str(text)
    if len(s) <= limit:
        return s
    return s[:limit] + "\n... [内容过长已截断，请以上文要点为准]"


def _match_brief_section(line: str, acc: list[str]) -> None:
    low = line.lower()
    for pat, key in _BRIEF_SECTION_PATTERNS:
        if pat.lower() in low and key not in acc:
            acc.append(key)


def _parse_revision_targets(
    revision_targets_json: Any,
    revision_brief: str,
) -> set[str]:
    raw = _as_str(revision_targets_json)
    if raw and raw not in ("[]", "{}"):
        try:
            data = json.loads(raw)
            if isinstance(data, list) and data:
                return {str(k).strip() for k in data if str(k).strip()}
        except json.JSONDecodeError:
            pass

    text = _as_str(revision_brief)
    for line in text.splitlines():
        if "**修订章节键：**" in line:
            part = line.split("**修订章节键：**", 1)[-1].strip().strip("`")
            keys = [k.strip() for k in part.split(",") if k.strip()]
            if keys:
                return set(keys)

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


def _build_revision_prompt(
    *,
    rnd: int,
    part_no: str,
    abnormal_reason: str,
    max_agent_rounds: Any,
    mes_context_json: str,
    d4_block: str,
    prev_display: str,
    brief_display: str,
    must_change: str,
    frozen_sections: str,
    is_final: bool = False,
) -> str:
    cap = _as_str(max_agent_rounds) or "5"
    final_note = ""
    if is_final:
        keys = [k.strip() for k in must_change.split(",") if k.strip()]
        target_list = "\n".join(f"- `{k}`" for k in keys) if keys else "- d2_problem\n- d4_root_cause"
        final_note = f"""
## ⚠ 终轮修订（最后一次机会）

这是**最后一轮**修订。须**一次性**消除 revision_brief 中全部 critical_gaps 与 issues，使评估加权总分 **≥85**。
优先重写 D4→D5→D6 逻辑链（合计权重 60%）；每条 D5 须【D4-Ln】，D6 须【验D5-Ln】可量化。

**brief 列出的每一节键都须与上一轮 JSON 有可见差异（禁止逐字相同）：**
{target_list}

**D3 若在目标中：** 须合并去重 items、补全检验工具/判定标准（如 5 倍放大镜），不得原样复制。
**D4 若在目标中：** L2–L3 须写清「标准缺失 → 执行失效」因果，禁止仍写逻辑跳跃。
**禁止**原样重交或仅改标点——评估将对比上一轮报告，未实质改进将维持不合格。
"""
    return f"""# 8D 报告修订任务（智能体第 {rnd} 轮）

上一轮专业评估**未达合格线（≥85）**。请根据评审反馈修订完整 8D 报告。
{final_note}
## 用户输入
- part_no：{part_no}
- abnormal_reason：{abnormal_reason}
- **当前轮次：** {rnd} / {cap}

## MES 上下文（事实基准，禁止与之矛盾）
{mes_context_json}

## D4 分析 brief
{d4_block}

## 上一轮定稿报告（修订基准）
```json
{prev_display or "{}"}
```

## 评审修订指令（必须逐条响应）
{brief_display}

---

## 修订范围（由评估智能体指定）

**本轮必须实质改写的章节键：**
{must_change}

**未列入上述列表的章节：** 保持与上一轮一致（MES 事实不变），除非 brief 明确要求联动修改。

**冻结章节（勿改动）：** {frozen_sections}

---

## 修订规则

### 必须做
1. **必改章节**（见上文「本轮必改章节」与「修订范围」）：须重写对应 JSON 字段，**不得与上一轮逐字相同**
2. **D4→D5→D6 逻辑链**：D5 每条须【D4-Ln】；D6 须【验D5-Ln】可量化
3. **brief 中每个 issues / critical_gaps 须在本轮消失**
4. 输出完整 D1–D8 JSON（不是 diff）

### 禁止
- 忽略 revision_brief 原样重交
- 仅改标点/同义词糊弄
- 编造 MES 未提供的数值或设备细节
- 输出 Markdown，仅 JSON

---

输出 JSON，键名固定：
`d1_team`, `d2_problem`, `d3_containment`, `d4_root_cause`, `d5_corrective`, `d6_verification`, `d7_prevention`, `d8_closure`
"""


def _build_polish_prompt(
    *,
    part_no: str,
    abnormal_reason: str,
    mes_context_json: str,
    d4_context_json: str,
    report_skeleton_json: str,
) -> str:
    return f"""# 8D 报告润色任务（模板 + LLM 润色）

上游代码已生成 **完整 8D 骨架**（`report_skeleton_json`）。你的职责是 **在骨架基础上润色**，不是从零撰写。

## 用户输入
- part_no：{part_no}
- abnormal_reason：{abnormal_reason}

## MES 上下文（D1/D2/D3 权威来源，须原样写入输出）
{mes_context_json}

## D4 分析 brief（规则匹配参考，勿脱离此域）
{d4_context_json}

## 8D 报告骨架（**必须以此为结构基准**）
{report_skeleton_json}

---

## 润色规则（必须遵守）

### 你必须做的
1. **d1_team / d2_problem / d3_containment**：从 mes_context 复制；discovery_process 用 occurrence_process，禁止留空「待确认」
2. **d4_root_cause.defect_phenomenon**：在骨架基础上润色 1–2 句，**必须注入** mes_context 中的 **不良率 / affected_qty / 出货数量** 至少一项
3. **d4_root_cause.why_chain**：
   - **保持 4 层 why 问句与骨架一致或仅微调措辞**
   - **每层 answer 保留骨架的【机/法/…】维度、因果方向、末尾证据标注**（`[MES:…]` / `[待现场确认:…]` / `[规则:…]`）
   - L2/L3 可补充人/机排除说明，但**禁止** L2 写「操作员疏忽/未执行 SOP」等人归咎
4. **d5_corrective / d6_verification / d7_prevention / d8_closure**：**与骨架保持一致**（可微调语序；D5-L1 须为永久对策，禁止「立即隔离」类围堵措辞）

### R1 质量目标（评估智能体第 1 轮打分）
- MES 数据注入完整 + D4 四层 why 格式正确 + D5→D6 链完整 → 目标 **≥85 分**
- 润色时**强化**而非削弱：D5 每条保留【D4-Ln】；D6 每条保留【验D5-Ln】及可量化指标（批次/比例/天数）
- D2 须含不良率或 affected_qty；D3 须含 24h 围堵动作

### 禁止事项
- 禁止改变 why_chain 层数（必须 4 层）
- 禁止删除或替换骨架中的 d5_hints / d6_hints 核心动作
- 禁止编造 MES/brief 未出现的设备细节（CPK、传感器周期等）
- 禁止 `{{{{...}}}}` 占位符
- 禁止输出 Markdown，仅 JSON

---

输出 JSON，键名固定：
`d1_team`, `d2_problem`, `d3_containment`, `d4_root_cause`, `d5_corrective`, `d6_verification`, `d7_prevention`, `d8_closure`
"""


def main(
    agent_round: str = "1",
    revision_brief: str = "",
    revision_targets_json: str = "",
    part_no: str = "",
    abnormal_reason: str = "",
    max_agent_rounds: str = "5",
    mes_context_json: str = "{}",
    d4_context_json: str = "{}",
    report_skeleton_json: str = "{}",
    previous_report_json: str = "",
) -> dict[str, str]:
    rnd = _round_num(agent_round)
    brief = _as_str(revision_brief)
    prev = _as_str(previous_report_json)

    if rnd > 1 and not brief:
        return {
            "llm_user_prompt": "",
            "message": (
                f"智能体第 {rnd} 轮缺少 revision_brief：请检查 "
                "prepare revision brief → Assigner → Loop.revision_brief 绑定。"
            ),
        }
    if rnd > 1 and not prev:
        return {
            "llm_user_prompt": "",
            "message": f"智能体第 {rnd} 轮缺少 previous_report_json，无法修订。",
        }

    if rnd > 1:
        targets = _parse_revision_targets(revision_targets_json, brief)
        frozen = [k for k in ALL_REPORT_KEYS if k not in targets]
        must_change = ", ".join(sorted(targets)) if targets else "d2_problem, d4_root_cause"
        frozen_sections = ", ".join(frozen) if frozen else "（无）"
        max_r = _round_num(max_agent_rounds)
        is_final = rnd >= max_r or (max_r <= 2 and rnd == 2)

        prev_display = _trim_text(prev, 12000)
        brief_display = _trim_text(brief, 5000)
        d4_block = (
            "（最后一轮修订：请仅按 revision_brief 中 D4 扣分项修正，勿脱离 MES 主因）"
            if is_final and rnd >= 3
            else d4_context_json
        )
        prompt = _build_revision_prompt(
            rnd=rnd,
            part_no=part_no,
            abnormal_reason=abnormal_reason,
            max_agent_rounds=max_agent_rounds,
            mes_context_json=mes_context_json,
            d4_block=d4_block,
            prev_display=prev_display,
            brief_display=brief_display,
            must_change=must_change,
            frozen_sections=frozen_sections,
            is_final=is_final,
        )
    else:
        prompt = _build_polish_prompt(
            part_no=part_no,
            abnormal_reason=abnormal_reason,
            mes_context_json=mes_context_json,
            d4_context_json=d4_context_json,
            report_skeleton_json=report_skeleton_json,
        )

    return {"llm_user_prompt": prompt.strip(), "message": "成功"}
