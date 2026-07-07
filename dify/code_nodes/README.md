# Dify 代码节点 — 入参 / 出参说明

> **D4–D8 定稿规范：** [`docs/8D定稿规范.md`](../../docs/8D定稿规范.md) · D4 细则 [`docs/D4定稿规范.md`](../../docs/D4定稿规范.md)

在 Dify 代码节点中：**先声明与下表同名的输入/输出变量**，再将对应 `.py` 全文粘贴进代码框。

## 出参规范（所有代码节点统一）

| 变量 | 类型 | 说明 |
|------|------|------|
| `message` | string | **成功**返回 `成功`；**失败**返回具体原因 |

不再使用 `ok` / `error` 双字段。

---

## 推荐链路（Loop 智能体，2026-06 定稿）

```
开始 → compose_mes_sql → rookie_excute_sql → assemble_mes_bundle → parse_data_bundle
  → build_d4_context
  → [Loop] compose → LLM → parse_8d_json → LLM评估 → parse_evaluation_json
       → prepare_revision_brief → agent_update_loop_state → Assigner
  → finalize → 结束
```

**MES 接线详解：** [`../MES_SQL_接线.md`](../MES_SQL_接线.md)

**架构要点：**

| 阶段 | 负责 | 说明 |
|------|------|------|
| MES 查询 | compose + SQL 插件 + assemble | 直连 CIMOM，不经 FastAPI |
| D1–D3 | `parse_data_bundle` | 代码映射 |
| D4 骨架 | `build_d4_context` | YAML → `report_skeleton` |
| R1/R2 | `compose_llm_prompt` + LLM | 润色 / 按 brief 修订 |
| 定稿 | `parse_8d_json` | skeleton merge；R2 不 patch；D7/D8 冻结 |
| 评估 | LLM + `parse_evaluation_json` | 纯加权，无抬分 |
| 修订 | `prepare_revision_brief` | 不合格 → brief + targets |

**Loop 批量基线（2026-06-25）：** **30/30 合格** → [`docs/batch_results/batch_30_loop_release.md`](../../docs/batch_results/batch_30_loop_release.md)

**主流程代码节点（11 个）：**  
`compose_mes_sql` · `assemble_mes_bundle` · `parse_data_bundle` · `build_d4_context` · `compose_llm_prompt` · LLM · `parse_8d_json` · LLM评估 · `parse_evaluation_json` · `prepare_revision_brief` · `agent_update_loop_state` · `finalize_agent_output`

**备用：** `build_d4_context.py`（本地/FastAPI，非 Dify 粘贴版）

---

## 0. 生成 MES SQL — `compose_mes_sql.py` ★

| 入参 | 类型 | 必填 | 绑定 |
|------|------|------|------|
| part_no | string | 是 | 开始.part_no |
| abnormal_reason | string | 否 | 开始.abnormal_reason |

| 出参 | 类型 | 说明 |
|------|------|------|
| **sql_one_shot** | string | 绑 rookie_excute_sql #1 |
| sql_list | array | 多条 SQL 备用 |
| sql_list_json | string | sql_list 的 JSON |
| message | string | 成功 / 失败 |

## 0a. 生成批次追溯 SQL — `compose_batch_trace_sql.py` ★

接 SQL 插件 #1 之后；无批次时 `needs_batch_trace=false`，跳过 SQL #2。

| 入参 | 类型 | 必填 | 绑定 |
|------|------|------|------|
| abnormal_reason | string | 是 | 开始.abnormal_reason |
| sql_one_shot_result | string/object | 是 | SQL 插件 #1 整段输出 |

| 出参 | 类型 | 说明 |
|------|------|------|
| **sql_batch_trace** | string | 绑 rookie_excute_sql #2（仅 IF true 路） |
| **needs_batch_trace** | string | `"true"` / `"false"`，IF 条件 |
| **empty_batch_trace** | string | 恒 `"[]"`；IF **ELSE** → 变量聚合器 |
| message | string | 成功 / 跳过原因 |

IF 两路汇合见 [`../MES_SQL_接线.md`](../MES_SQL_接线.md)「变量聚合器」一节。

---

## 0b. 组装 data-bundle — `assemble_mes_bundle.py` ★

| 入参 | 类型 | 必填 | 绑定 |
|------|------|------|------|
| part_no | string | 是 | 开始 |
| abnormal_reason | string | 是 | 开始 |
| sql_one_shot_result | string/object | 是 | SQL 插件整段输出 |

| 出参 | 类型 | 说明 |
|------|------|------|
| **bundle_body** | string | → parse_data_bundle |
| message | string | 成功 / 失败 |

---

## 1. 解析 data-bundle（含 D1/D2/D3）— `parse_data_bundle.py` ★

接在 **assemble.bundle_body** 或 **FastAPI data-bundle**（Web/脚本）之后。

| 入参 | 类型 | 必填 | 绑定来源 | 说明 |
|------|------|------|----------|------|
| `bundle_body` | string/object | 是 | assemble 或 HTTP.body | data-bundle JSON |
| `part_no` | string | 是 | 开始.part_no | 用户料号 |
| `abnormal_reason` | string | 是 | 开始.abnormal_reason | 用户异常说明 |

| 出参 | 类型 | 说明 |
|------|------|------|
| `problem_summary` | string | D2 一句话（仅此一处） |
| `mes_context` | **object** | → build_d4_context / parse_8d_json |
| `mes_context_json` | **string** | → **LLM Prompt**（见下方 Object 限制） |
| `message` | string | 成功 / 失败原因 |

`mes_context` 内主要结构：

| 字段 | 说明 |
|------|------|
| `d1_team` | `leader`（品质/生产经理）、`members`（核心工序负责人，≤8；设备类异常含设备工程师）、`content` |
| `d2_problem` | `product`、`phenomenon`、`discovery_process`、`affected_qty` |
| `d3_containment` | `title` + `items[]`，见下方 **D3 规则** |
| `wip_status` | `has_wip`、`lines[]`（`TBL_SFC_WIP`） |
| `shipment_quantity` | 出货 PNL（`CSHIPMENT_QTY`，顶层与 mes_context 均有） |
| 其余 | `part_no`、`occurrence_process`、`problem_desc`、`defect_rate` 等 |

### D1 团队规则（`parse_data_bundle.py` + `mes_adapter.py`）

| 规则 | 说明 |
|------|------|
| 组长 | MES 组织表 `CIS_DEPT_MANAGER=Y`（品质→生产）或角色表兜底 |
| 组员 | 优先客诉责任/发生/WIP 工序负责人，同人只保留一条，上限 8 |
| 设备工程师 | 异常含钉床/压伤/PIN/治具等时，后端 `fetch_d1_team(abnormal_reason=…)` 查 `TBL_SYS_ROLE` 补入；parse 侧 `_ensure_d1_device_member` 兜底 |
| 禁止占位 | 不使用「待现场确认」假姓名（评估扣分） |

### D3 临时措施规则（`d3_containment_builder.py` · 共享）

**唯一逻辑源：** `d3_containment_builder.py`，由 `parse_data_bundle` / `build_d4_context` / `parse_8d_json` 共用；Dify 粘贴版经 `scripts/build_dify_workflow_yaml.py` 内联。

**定稿：** `parse_8d_json` 首轮以 `mes_context.d3_containment` 为准；`_ensure_mes_d3_complete` 补 WIP 分条与出货/客户尾条；最终输出 **`1.` … `n.` 编号**（最多 8 条有 WIP 时）。

措施**可叠加**（非互斥，按 MES 信号动态组合，非按料号写死）：

| MES 信号 | 条件 | 措施 |
|----------|------|------|
| 在制品 | `wip_status.has_wip = true` | 暂停主责工序 + 对在制品其它工序加严 + 100% 全检 + **24h 内 IPQC 确认** |
| 出库 | `shipment_quantity > 0` | 追溯出货、评估召回/拦截 |
| WIP + 出货 | 同时在制与登记出货 | **在制与已出货分开处置**，分别全检/追溯 |
| 超大出货 | `shipment_quantity ≥ 5000` | 批次追溯 + 在途拦截 + 客户端风险通报 |
| 低不良率 | `defect_rate < 10%` 且有出货/在制 | 仍加严全检，不因低不良率放宽 |
| 出货为空 | `shipment_quantity` 缺失 | 按在制/WIP/库存 100% 排查，登记缺失不豁免围堵 |
| WIP+同量出货 | 异常数量 ≈ 登记出货量 | **澄清本批均为在制品**，比对出货登记非本异常批次 |
| 客户 | `customer_name` 有值 | 通知客户 |

**停产第一句（主责 + WIP 合并）：**

- 有主责工序 `occurrence_process` 且 WIP 含其它工序 →  
  `暂停该料号{主责}工序生产；对在{WIP其它工序}在制品加严管控、禁止流入下道工序`
- 仅有主责 → `暂停该料号{主责}工序生产`
- 仅有 WIP → `暂停该料号{WIP工序列表}工序生产`

**D3 Golden 回归（改 builder 后）：** 见 [`docs/D3围堵专项复盘.md`](../../docs/D3围堵专项复盘.md) §4。

| 料号 | 场景 | 复验得分 |
|------|------|----------|
| `P04K02310A2` | WIP + 同量出货（7 条） | 90.0 |
| `B60P04L11714A0` | WIP + 大出货（7 条） | 90.0 |
| `A36P04K18871A0` | 无 WIP，出货 324 | 89.6 |
| `A36P04K15500A0` | 无 WIP，出货 576 | 90.0 |
| `B65P08T11733A0` | 出货登记为空 | 90.0 |
| `B16P02L17968A0` | 超大出货 18076 | 90.3 |

---

## 2. 构建 D4 上下文 — `build_d4_context.py` ★

**独立节点**，接在 `parse_data_bundle` 之后。从 `mes_context` 生成 D4 brief，并输出完整 **8D 骨架 `report_skeleton`**（D5–D8 模板 + D4 why 种子）。

| 入参 | 类型 | 必填 | 绑定来源 |
|------|------|------|----------|
| `mes_context` | object | 是 | parse_data_bundle.mes_context |
| `part_no` | string | 否 | 开始.part_no |
| `abnormal_reason` | string | 否 | 开始.abnormal_reason |

| 出参 | 类型 | 说明 |
|------|------|------|
| `d4_context` | **object** | → parse_8d_json（含 `report_skeleton`、`matched_rule`） |
| `d4_context_json` | **string** | → **LLM Prompt**（brief） |
| `report_skeleton_json` | **string** | → **LLM Prompt**（8D 骨架，润色基准） |
| `message` | string | 成功 / 警告 |

规则唯一源文件：**`dify/rules/d4_defect_rules.yaml`**（当前 **v2.0.0**，含不良/工序知识库同步）

| 场景 | 规则来源 |
|------|----------|
| 本地 / FastAPI | 运行时读 `dify/rules/d4_defect_rules.yaml` |
| **Dify（无需传参）** | 代码内 `_EMBEDDED_RULES_PACK`，由 build 脚本注入 |

**Dify 更新（改规则或代码后）：**

| 优先级 | 操作 |
|--------|------|
| 必做 | 粘贴 `parse_data_bundle.dify.py` · `build_d4_context.dify.py` · `parse_8d_json.dify.py` |
| 必做 | LLM Prompt 绑定 `report_skeleton_json`（见 [`dify/prompts/generate_all.md`](../prompts/generate_all.md)） |
| 必做 | **发布** workflow |
| 可选 | 全量导入 `dify/workflows/8d_report_generator.yml` |
| 可选 | 更新评估/润色 Prompt |

改 YAML 或 `d3_containment_builder.py` 后务必：`python3 scripts/build_dify_workflow_yaml.py`

**知识库 → 规则库同步**（改 `docs/知识库/*.md` 后）：

```bash
python3 scripts/sync_kb_to_d4_rules.py --write
python3 scripts/build_dify_workflow_yaml.py
```

不良库 103 条合并进规则 `why_seed` / `d5_hints`；工序库 15 工序写入 `default_rule.process_hints` 作未命中兜底。

**一期案例库（FastAPI 路径）：** `GET /mes/data-bundle` 含 `similar_cases`；Dify SQL 路径暂无此字段。

---

## 3. 解析 JSON / 定稿 — `parse_8d_json.py` ★

定稿规范：[`docs/8D定稿规范.md`](../../docs/8D定稿规范.md) · D4 细则 [`docs/D4定稿规范.md`](../../docs/D4定稿规范.md)

| 入参 | 类型 | 必填 | 绑定来源 | 说明 |
|------|------|------|----------|------|
| `llm_output` | string | 是 | LLM.text | LLM 原始输出 |
| `mes_context` | object | 是 | parse_data_bundle.mes_context | D1/D2/D3 权威来源 |
| `d4_context` | object | 否 | build_d4_context.d4_context | D4 质量门禁、D5–D8 定稿 |
| `action` | string | 否 | — | 默认 `generate_all` |
| `section` | string | 否 | — | 单节重生成 `d1`…`d8` |

| 出参 | 类型 | 说明 |
|------|------|------|
| `report_json` | string | **定稿** 8D JSON（D4–D8 含层级前缀） |
| `message` | string | `成功` = D4 LLM 通过门禁；含警告 = 见 [`8D定稿规范.md`](../../docs/8D定稿规范.md) |

**定稿后处理（模板+润色模式）：**

1. D1/D2/D3 以 `mes_context` 为准覆盖 LLM（D3 含编号、最多 8 条、出货/客户补尾）
2. **D4：** `_apply_polish_mode` 合并 skeleton + LLM 润色 → 质量门禁 → 4M1E 前缀 → 证据标注
3. **D5–D8：** 优先 `report_skeleton`；D5 优先规则 `d5_hints`；D7 对 `forbidden_terms` 跨域污染回退 skeleton
4. **D6：** 与 D5 逐条对应，`【验D5-Ln】`
5. **D7/D8：** 制度化 / 横展 / 结案模板（见 [`8D定稿规范.md`](../../docs/8D定稿规范.md)）

**合并职责：** 本节点已以 `mes_context` 覆盖 D1/D2/D3，并输出完整 `report_json`，无需额外合并节点。

---

## 5. 解析评估 JSON — `parse_evaluation_json.py` ★

评估规范：[`docs/8D评估规范.md`](../../docs/8D评估规范.md)

| 入参 | 类型 | 必填 | 绑定来源 | 说明 |
|------|------|------|----------|------|
| `llm_output` | string | 是 | LLM 专业评估.text | 评估 LLM 原始输出 |
| `report_json` | string | 否 | parse_8d_json.report_json | 交叉校验章节完整性 |

| 出参 | 类型 | 说明 |
|------|------|------|
| `evaluation_json` | string | 完整评估结果（含复算 weighted total） |
| `total_score` | string | 加权总分 0–100 |
| `qualified` | string | `合格`（≥85）/ `不合格` |
| `message` | string | 成功 / 解析失败原因 |

**计分：** D4 权重 25、D5 20、D6 15；八维 0–10 取均值得节分，再加权求和。**合格线 85**。

---

## Dify 配置注意

1. **输入变量顺序**与 `main()` 参数一致。
2. `mes_context`、`d4_context` 声明为 **Object**；`report_json` 为 **String**。
3. 修改 `.py` 后运行 `python scripts/build_dify_workflow_yaml.py` 重新生成 YAML。

### LLM 节点：Object 不能注入 Prompt（最常见）

**现象：** 代码节点已声明 `mes_context` / `d4_context`（Object），但 LLM 变量选择器里**只出现 `message`（String）**；`prompt_tokens≈600`；LLM 全输出「待确认」。

**原因：** Dify LLM 节点的 Prompt **只能引用 String 类型变量**；Object 可声明、可传给下游代码节点，但**无法插入 Prompt 文本**。

**修复：**

| 节点 | 保留 Object（给代码节点） | 新增 String（给 LLM） |
|------|--------------------------|----------------------|
| parse_data_bundle | `mes_context` | **`mes_context_json`** |
| build_d4_context | `d4_context` | **`d4_context_json`** |

LLM User Prompt 绑定：
- `mes_context_json` ← D1-D2-D3 数据解析
- `d4_context_json` ← D4 brief
- `report_skeleton_json` ← 8D 骨架（润色基准，**必填**）

**验收：** 重跑后 `prompt_tokens > 3000`；Prompt 中可见 `"d1_team"` JSON。

**模型建议：** Qwen3-4B 易输出占位符；建议 ≥7B。

### 4M1E 前缀仍是全【法】？

1. **看哪个节点输出**：LLM 节点 `text` 常全写【法】——**以「解析 JSON」节点的 `report_json` 为准**（parse 会重算【机/法】）。
2. **确认代码已更新**：Dify「解析 JSON」代码里须含 `_ensure_d4_m1e_prefix`（约 2025-06 版）；仅改 Prompt 无效。
3. **结束节点**须绑 `parse_8d_json.report_json`，不要绑 LLM.text。
4. **结束节点评估出参**（来自 `parse_evaluation_json`）：`evaluation_json`、`total_score`、`qualified`、`evaluation_message`（`message` 仍来自 parse_8d_json）。
5. **parse_8d_json 润色定稿**：有 `report_skeleton` 时 D5–D8 以骨架为准；`_finalize_d5_d8` 不再用 canonical 覆盖 YAML 模板。
