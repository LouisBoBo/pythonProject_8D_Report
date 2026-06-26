# Dify 工作流接线说明 — PCB 8D 报告生成器

> D4–D8 定稿规范：[`docs/8D定稿规范.md`](../../docs/8D定稿规范.md)  
> 专业评估规范：[`docs/8D评估规范.md`](../../docs/8D评估规范.md)

## 架构原则（Dify 内 Loop — 唯一交付方式）

**Loop 必须在 Dify 工作流内**：生成 → 评估 → 不合格带 `revision_brief` 再生成 → **仅 `qualified==合格` 时 finalize 输出 `report_json`**。

| 节点 | 文件 |
|------|------|
| compose LLM prompt | `compose_llm_prompt.py` |
| prepare revision brief | `prepare_revision_brief.py` |
| update loop state | `agent_update_loop_state.py` |
| finalize（合格门禁） | `finalize_agent_output.py` |

**绑定核对单：** [`docs/DIFY_LOOP_绑定核对单.md`](../docs/DIFY_LOOP_绑定核对单.md)  
**接线步骤：** [`docs/DIFY_LOOP_手动接线.md`](../docs/DIFY_LOOP_手动接线.md)  
**DSL 对照：** [`8d_report_generator_loop.yml`](8d_report_generator_loop.yml)

## 搭建方式

1. **已有 Loop 画布：** 按绑定核对单改 compose/parse（**Loop 变量，禁止绑「开始」agent 三字段**）
2. **从零：** 导入 `8d_report_generator_loop_import.yml` → 粘贴 `.py` → 对照 loop 全量 yml
3. 单轮 `8d_report_generator.yml` 无 Loop，绑定方式不可混用

---

## Loop 内单轮链路

```mermaid
flowchart LR
  Start[开始] --> Compose[compose_mes_sql]
  Compose --> SQL[rookie_excute_sql]
  SQL --> Assemble[assemble_mes_bundle]
  Assemble --> Parse[parse_data_bundle]
  Parse --> D4[build_d4_context]
  D4 --> LLM[LLM 润色 D4-D8]
  LLM --> ParseJson[parse_8d_json]
  ParseJson --> EvalLLM[LLM 专业评估]
  EvalLLM --> ParseEval[parse_evaluation_json]
  ParseEval --> End[结束]
```

| 序号 | 节点 | 文件 / Prompt |
|------|------|---------------|
| 1 | 开始 | part_no, abnormal_reason |
| 2 | compose MES SQL | `compose_mes_sql.py` |
| 3 | SQL 插件 | rookie_text2data + `sql_one_shot` |
| 4 | assemble | `assemble_mes_bundle.py` |
| 5 | 解析 + D1/D2/D3 | `parse_data_bundle.py` |
| 6 | 构建 D4 brief + 骨架 | `build_d4_context.py` |
| 4b | **Prompt 路由（首轮/修订）** | `compose_llm_prompt.py` |
| 5 | LLM 生成/修订 D4–D8 | `system_pcb_8d.md` + compose 输出 |
| 6 | 解析 JSON（定稿） | `parse_8d_json.py` |
| 7 | LLM 专业评估 | `system_evaluate_8d.md` + `evaluate_report.md` |
| 8 | 解析评估 JSON | `parse_evaluation_json.py` |
| 9 | 结束 | **report_json**, message, **evaluation_json**, total_score, qualified |

生成命令：`python3 scripts/build_dify_workflow_yaml.py`

---

## 节点绑定

### parse_data_bundle

| 出参 | 类型 | 下游 |
|------|------|------|
| mes_context | Object | build_d4_context、parse_8d_json |
| **mes_context_json** | **String** | **LLM Prompt** |
| problem_summary | String | — |
| message | String | — |

### build_d4_context

| 出参 | 类型 | 下游 |
|------|------|------|
| d4_context | Object | parse_8d_json（含 report_skeleton） |
| **d4_context_json** | **String** | **LLM Prompt**（brief） |
| **report_skeleton_json** | **String** | **LLM Prompt**（8D 骨架） |
| message | String | — |

### LLM「生成 D4-D8」

User Prompt 须绑定（**String 变量**）：

- `mes_context_json` ← parse_data_bundle
- `d4_context_json` ← build_d4_context
- **`report_skeleton_json`** ← build_d4_context
- `part_no` / `abnormal_reason` ← 开始

### parse_8d_json

| 入参 | 来源 |
|------|------|
| llm_output | LLM.text |
| mes_context | parse_data_bundle.mes_context |
| d4_context | build_d4_context.d4_context |

| 出参 | 说明 |
|------|------|
| **report_json** | **定稿 8D JSON（D4–D8）** |
| message | `成功` 或警告/失败原因 |

### LLM「专业评估」

User Prompt 绑定：

- `part_no` / `abnormal_reason` ← 开始
- `mes_context_json` ← parse_data_bundle
- `report_json` ← parse_8d_json

### parse_evaluation_json

| 入参 | 来源 |
|------|------|
| llm_output | LLM 专业评估.text |
| report_json | parse_8d_json.report_json |

| 出参 | 说明 |
|------|------|
| **evaluation_json** | 完整评估（八维 + 加权总分） |
| **total_score** | 0–100 |
| **qualified** | 合格 / 不合格（≥85） |
| message | 成功 / 解析失败 |

详见 [`docs/8D评估规范.md`](../../docs/8D评估规范.md)

### 结束节点

| 出参 | 来源 | 说明 |
|------|------|------|
| **report_json** | parse_8d_json | 定稿 8D JSON |
| message | parse_8d_json | D4 定稿状态 |
| **evaluation_json** | parse_evaluation_json | 专业评估全文 |
| **total_score** | parse_evaluation_json | 加权总分 |
| **qualified** | parse_evaluation_json | 合格 / 不合格（≥85 合格） |

绑 **`parse_8d_json.report_json`** 作为报告正文；评估结果独立输出，见 [`docs/8D评估规范.md`](../../docs/8D评估规范.md)。

---

## 部署与同步（2026-06 质量优化后）

| 组件 | 需更新 | 说明 |
|------|--------|------|
| Dify `parse_data_bundle` | ✅ | D1 设备兜底、D3 WIP/出货澄清 |
| Dify `parse_8d_json` | ✅ | D4 语义、D6/D7/D8 定稿增强 |
| FastAPI `mes_adapter` | ✅ 需重启 | `fetch_d1_team(abnormal_reason=…)` 补设备工程师 |
| Dify `parse_evaluation_json` | 无变更 | 合格线 85、权重未改 |
| 工作流 YAML | 可选 | `python3 scripts/build_dify_workflow_yaml.py` 后重新导入 |

**主测例 P04K02310A2 评估轨迹（标准不变）：** 85.4 → 88.0 → **90.4**

---

## build_d4_context 输出字段

`d4_context` 含：process_chain、four_m1e、analysis_anchors、why_chain_seed、pending_verification、matched_rule_ids

规则源：`dify/rules/d4_defect_rules.yaml`

---

## 后续扩展

1. HTTP → `GET /api/v1/mes/d4-context`（FastAPI 已提供）
2. SPC / 设备维修查询 → 扩展 `build_d4_context.py`
3. 单节重生成 → 工作流增加 `action`/`section` 入参并传入 `parse_8d_json`

详见 [`../code_nodes/README.md`](../code_nodes/README.md)
