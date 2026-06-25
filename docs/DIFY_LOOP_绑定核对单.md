# Dify Loop 绑定核对单（打印对照）

> **假循环 = compose/parse 仍绑「开始」的 agent_round / revision_brief**  
> 追踪第 2 轮：compose 输入 `agent_round` 必须为 **2**，`revision_brief` 非空，输出以 `# 8D 报告修订任务` 开头。

---

## Loop 节点配置

- [ ] 循环次数 = `5`（或与开始.max_agent_rounds 一致）
- [ ] Break：`Loop.qualified` **is** `合格`
- [ ] 8 个 Loop 变量已建（见 [`DIFY_LOOP_手动接线.md`](DIFY_LOOP_手动接线.md)）

---

## Loop 内链路（顺序）

```
loop-start → compose → LLM生成 → parse JSON → LLM评估 → parse评估
  → prepare revision brief → update loop state → 变量赋值(Assigner)
```

- [ ] 缺 prepare / update / Assigner 任一个 = **无修订**

---

## 必查绑定（全部打勾才算真 Loop）

### compose LLM prompt

| 入参 | 绑 |
|------|-----|
| agent_round | **Loop.agent_round** |
| revision_brief | **Loop.revision_brief** |
| previous_report_json | **Loop.previous_report_json** |
| part_no | 开始.part_no |
| abnormal_reason | 开始.abnormal_reason |
| max_agent_rounds | 开始.max_agent_rounds |
| mes_context_json | 解析 data-bundle.mes_context_json |
| d4_context_json | 构建 D4.d4_context_json |
| report_skeleton_json | 构建 D4.report_skeleton_json |

### 解析 JSON（parse_8d_json）

| 入参 | 绑 |
|------|-----|
| agent_round | **Loop.agent_round** |
| previous_report_json | **Loop.previous_report_json**（修订轮 parse 失败回退） |
| llm_output | LLM生成.text |
| mes_context | 解析 data-bundle.mes_context |
| d4_context | 构建 D4.d4_context |

### prepare revision brief

| 入参 | 绑 |
|------|-----|
| agent_round | **Loop.agent_round** |
| max_agent_rounds | 开始.max_agent_rounds |
| evaluation_json | parse评估.evaluation_json |
| total_score | parse评估.total_score |
| qualified | parse评估.qualified |
| previous_report_json | parse JSON.report_json |

### update loop state（汇总结果）

| 入参 | 绑 |
|------|-----|
| previous_report_json | **Loop.previous_report_json**（parse 空时兜底） |
| report_json | parse JSON.report_json |
| 其余 | 同 prepare / parse 评估出参 |

### 变量赋值 Assigner（8 条 over-write）

| Loop 变量 | 值来自 update loop state |
|-----------|--------------------------|
| agent_round | .agent_round |
| revision_brief | .revision_brief |
| previous_report_json | .previous_report_json |
| qualified | .qualified |
| report_json | .report_json |
| evaluation_json | .evaluation_json |
| total_score | .total_score |
| parse_message | .parse_message |

---

## Loop 外

### finalize → 结束

finalize 入参来自 **Loop**；结束节点绑 finalize 出参（含 agent_iterations）。

---

## 跑通验收（追踪里看）

| 轮次 | compose.agent_round | revision_brief | llm_user_prompt 开头 |
|------|---------------------|----------------|----------------------|
| 1 | 1 | 空 | `# 8D 报告润色任务` |
| 2 | 2 | 有内容 | `# 8D 报告修订任务（智能体第 2 轮）` |

第 2 轮若仍是「润色任务」或 compose message 报错 → **绑定未改完**。

---

## 代码文件（粘贴到对应节点）

| 节点 | 文件 |
|------|------|
| compose | `compose_llm_prompt.py` |
| prepare | `prepare_revision_brief.py` |
| update state | `agent_update_loop_state.py` |
| finalize | `finalize_agent_output.py` |

对照完整 DSL：`dify/workflows/8d_report_generator_loop.yml`
