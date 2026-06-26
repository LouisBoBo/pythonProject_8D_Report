# PCB 8D 报告生成 — Dify Loop 工作流

> **MES 接入：** [`MES_SQL_接线.md`](MES_SQL_接线.md)（SQL 插件直连 CIMOM，2026-06 定稿）  
> **架构：** compose → SQL → assemble → D1/D2/D3 → D4 骨架 → **Loop** → finalize  
> **一期复盘：** [`docs/PHASE1_复盘总结.md`](../docs/PHASE1_复盘总结.md)  
> **定稿规范：** [`docs/8D定稿规范.md`](../docs/8D定稿规范.md) · **评估：** [`docs/8D评估规范.md`](../docs/8D评估规范.md)

## 导入与发布

1. **Loop 全量 DSL（对照绑定）：** [`workflows/8d_report_generator_loop.yml`](workflows/8d_report_generator_loop.yml)  
   **或** 画布已对齐的 [`workflows/PCB 8D 报告生成器2.yml`](workflows/PCB%208D%20报告生成器2.yml)  
   > ⚠️ 仓库内 YAML 可能仍含旧 **HTTP data-bundle** 节点；生产画布请按 [`MES_SQL_接线.md`](MES_SQL_接线.md) 手工替换为 compose → SQL → assemble。
2. **骨架导入：** [`workflows/8d_report_generator_loop_import.yml`](workflows/8d_report_generator_loop_import.yml) → 按 [`docs/DIFY_LOOP_绑定核对单.md`](../docs/DIFY_LOOP_绑定核对单.md) 粘贴代码
3. 安装 **OpenAI-API-compatible** 模型；LLM 温度建议 **0.3**
4. 安装 **rookie_text2data**，配置 MES 数据库连接（见 MES_SQL_接线）
5. **发布** → 复制 App API Key → 项目 `.env` 的 `DIFY_8D_API_KEY`

改代码/Prompt 后：粘贴对应 `.py` 到 Dify 节点 + **发布**（YAML 再生可选：`python3 scripts/build_dify_workflow_yaml.py`）

## 开始节点

| 变量 | 必填 | 说明 |
|------|------|------|
| part_no | 是 | 料号 |
| abnormal_reason | 是 | 异常说明 |
| max_agent_rounds | 否 | 默认 2–3；Loop 最大轮次 |

## MES 代码节点（SQL 路径）

| 文件 | 节点 |
|------|------|
| `compose_mes_sql.py` | 生成 sql_one_shot |
| `assemble_mes_bundle.py` | 插件结果 → bundle_body |
| `parse_data_bundle.py` | D1/D2/D3 |

## Loop 代码节点

| 文件 | 节点 |
|------|------|
| `build_d4_context.dify.py` | D4 骨架 |
| `compose_llm_prompt.py` | R1/R2 Prompt 路由 |
| `parse_8d_json.py` | 定稿 / R2 merge |
| `parse_evaluation_json.py` | 加权计分 |
| `prepare_revision_brief.py` | 修订指令 |
| `agent_update_loop_state.py` | Loop 状态汇总 |
| `finalize_agent_output.py` | 合格门禁 |

## Prompt

| 文件 | 用途 |
|------|------|
| `prompts/system_pcb_8d.md` | 生成 System |
| `prompts/generate_all.md` | R1 润色 User（参考） |
| `prompts/system_evaluate_8d.md` | 评估 System |
| `prompts/evaluate_report.md` | 评估 User |

R2 修订 Prompt 由 **`compose_llm_prompt.py`** 代码组装。

## 结束节点输出

| 变量 | 说明 |
|------|------|
| report_json | 合格时的定稿 JSON |
| total_score / qualified | 评估结果 |
| evaluation_json | 评估全文 |
| agent_iterations | 实际轮次 |
