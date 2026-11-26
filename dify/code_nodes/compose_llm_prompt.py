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
    align = _phenomenon_alignment_block(abnormal_reason)
    sources = _enterprise_data_source_block()
    return f"""# 8D 报告修订任务（智能体第 {rnd} 轮）

上一轮专业评估**未达合格线（≥85）**。请根据评审反馈修订完整 8D 报告。
{final_note}
## 用户输入
- part_no：{part_no}
- abnormal_reason：{abnormal_reason}
- **当前轮次：** {rnd} / {cap}

{sources}
{align}

## MES/ERP 上下文（业务事实基准，禁止与之矛盾）
{mes_context_json}

## D4 分析 brief（图谱根因优先）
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

### 写作范式（ReAct）
每条改写先想清楚：事实是什么 → 要读者做什么 → 用**通顺人话**一句说清。D3 有 WIP 时分条写主责/后道/前道，禁止揉成一条长句。

### 必须做
1. **必改章节**须重写，**不得与上一轮逐字相同**
2. **D4→D5→D6 逻辑链**：D5 须【D4-Ln】；D6 须【验D5-Ln】可量化
3. **brief 中每个 issues / critical_gaps 须消失**
4. **D3 若在目标中**：人话重写、合并去重，**不得删减** mes_context 已有动作；前道用「问题未处理好前禁止流入主责工序」类表述
5. 输出完整 D1–D8 JSON（不是 diff）

### 禁止
- 忽略 revision_brief 原样重交
- 仅改标点/同义词糊弄
- 编造 MES 未提供的数值或设备细节
- 输出 Markdown，仅 JSON

---

输出 JSON，键名固定：
`d1_team`, `d2_problem`, `d3_containment`, `d4_root_cause`, `d5_corrective`, `d6_verification`, `d7_prevention`, `d8_closure`
"""


def _phenomenon_alignment_block(abnormal_reason: str) -> str:
    """根据异常说明强制现象-机理对齐，避免缺口被写成欠蚀残铜。"""
    ar = (abnormal_reason or "").strip()
    if not ar:
        return ""
    lines = ["## 现象-机理对齐（硬约束，优先于骨架措辞）"]
    if any(k in ar for k in ("缺口", "开路", "断线", "过蚀", "蚀刻过度", "线细")):
        lines.append(
            "- 现象含**线路缺口/开路/过蚀**：D4 L1 必须按**过蚀或抗蚀层失效**推断；"
            "**禁止**写成蚀刻不足/欠蚀/残铜/蚀刻速率不足"
        )
        lines.append(
            "- D5/D6 验收须针对「无线路缺口/线细/开路类不良」，禁止写成「无残铜类不良」"
        )
    if any(k in ar for k in ("油墨", "粘度")):
        lines.append(
            "- 异常说明含**油墨/粘度**：D4 why_chain 必须含【料】维度（油墨粘度/调墨/批次）；"
            "D5 须有粘度窗口、调墨记录、批次变更首件确认"
        )
    if len(lines) == 1:
        return ""
    lines.append("")
    return "\n".join(lines)


def _enterprise_data_source_block() -> str:
    """企业级数据源铁律：与 Dify 流程一致 — 根因图谱 + 业务 MES/ERP。"""
    return """## 企业级数据源铁律（必须遵守）

| 内容 | 唯一权威来源 | 禁止 |
|------|--------------|------|
| D1 团队 / D2 现象数量工序 / D3 围堵 / 客户料号 WIP | **MES/ERP（mes_context）** | 编造人数、数量、工序、客户 |
| D4 缺陷根因（why 机理、4M1E 要因） | **缺陷知识图谱（fmea_graph / `[图谱:…]`）** 优先；规则库仅补体系层 | 脱离图谱臆造设备故障码/CPK |
| D5 对策 | 图谱 countermeasures + 对齐 D4；MES 可验证项 | 空泛「加强管理」 |
| D6–D8 | 对齐 D5 + MES 可量化事实 | 编造未提供的良率数字 |

- 图谱已 `matched=true` 时：D4 至少 2 层 answer 须保留 `[图谱:缺陷名]` 证据标注
- MES 有批次/参数时：须出现 `[MES:…]`；不得用「待确认」替代已有工序名
"""


def _build_polish_prompt(
    *,
    part_no: str,
    abnormal_reason: str,
    mes_context_json: str,
    d4_context_json: str,
    report_skeleton_json: str,
) -> str:
    align = _phenomenon_alignment_block(abnormal_reason)
    sources = _enterprise_data_source_block()
    return f"""# 8D 报告润色任务（模板 + LLM 润色）

上游代码已生成 **完整 8D 骨架**（`report_skeleton_json`）。你的职责是 **在骨架基础上润色**，不是从零撰写。

## 用户输入
- part_no：{part_no}
- abnormal_reason：{abnormal_reason}

{sources}
{align}

## MES/ERP 上下文（D1/D2/D3 业务事实权威来源，须原样写入输出）
{mes_context_json}

## D4 分析 brief（含 fmea_graph 根因；图谱命中时 why_seed 已注入 `[图谱:…]`）
{d4_context_json}

## 8D 报告骨架（**必须以此为结构基准**）
{report_skeleton_json}

---

## 润色规则（必须遵守）

### 分工（第 1 轮）
- **d1 / d2 / d3**：**原样复制 mes_context**（条数、工序、责任人一致；仅可微调语序）
- **d4**：润色现象与 why 正文；**保留图谱/MES 证据标注**（见下「D4 润色」）
- **d5–d8**：与 report_skeleton 一致（骨架若已含 `[图谱:…]` 对策须保留）

### D4 润色（图谱根因 + MES 批次证据）
- `d4_context.fmea_graph.matched=true`：**优先沿用 why_chain_seed / 骨架中的图谱根因**，禁止改成与图谱矛盾的机理
- 至少两层 why answer 保留 `[图谱:缺陷名]`；体系层（L4）可用 `[规则:…]`
- 若 `mes_batch_evidence.has_data` 为 true：**须引用 `ws_params_text`**（如 `[MES:…]`），正文写「已核对 MES 报工参数」
- 有批次证据时 **禁止** 仍用泛化 `[待现场确认:工艺参数/点检]` 替代具体参数

### D3 分条（mes 有几条写几条，禁止合并）
- 【后道】与【前道】**分开**：AOI=后道，压合=前道；**禁止**「【压合、AOI·后道】」
- 前道：「问题未处理好前，冻结 XX 在制，禁止流入阻焊及后道（不是 XX 工序的品质问题）」
- 禁止「已过待确认」——用真实工序名（如已过阻焊）
- 100% 不良时 D4/D5/D6 禁止写「低不良率」

### 禁止
- 删减/合并 mes_context 的 D3 条目
- 改变 why_chain 层数（必须 4 层）
- 编造 MES 未提供的数据；禁止 Markdown，仅 JSON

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
