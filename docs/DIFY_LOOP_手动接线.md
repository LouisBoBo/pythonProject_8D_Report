# Dify 1.13 — Loop 智能体（必须在 Dify 内实现）

> **硬性要求：多轮闭环在 Dify Loop 内完成。**  
> 绑定核对：[`DIFY_LOOP_绑定核对单.md`](DIFY_LOOP_绑定核对单.md)  
> DSL 对照：[`8d_report_generator_loop.yml`](../dify/workflows/8d_report_generator_loop.yml)

---

## 假循环：循环 3 次分数不变

**根因 A：** compose / parse 仍绑「开始」，未绑 Loop 变量。

**根因 B（真 Loop 但涨分少）：** parse 未绑 `Loop.agent_round` → 每轮仍走骨架润色。

**根因 C（第 2 轮涨分、第 3 轮变 0 分）：** 第 3 轮 prompt 过长 → LLM JSON 截断 → parse 失败 → `report_json` 空 → 评估解析失败显示 **0 分**（非真实评审 0 分）。修复：parse 绑 `Loop.previous_report_json` 失败时回退上一轮；compose 第 3 轮省略 d4_context；prepare 最后一轮只聚焦 2 个低分节。

立刻改 compose 三入参 → **Loop.agent_round / Loop.revision_brief / Loop.previous_report_json**  
parse 增加 → **Loop.agent_round**  
compose 的 `report_skeleton_json` → **build_d4.report_skeleton_json**（勿绑 d4_context_json）  
并粘贴最新 `parse_8d_json.py`（修订轮 `polish_mode=False`）。

---

## 1. 架构

```mermaid
flowchart TB
  S[开始] --> C[compose_mes_sql]
  C --> SQL[rookie_excute_sql]
  SQL --> A[assemble_mes_bundle]
  A --> P[parse_data_bundle]
  P --> D4[build_d4_context]
  D4 --> L[Loop 智能体]

  subgraph L[Loop 内 · 最多 N 轮]
    direction LR
    LS[loop-start] --> C[compose LLM prompt]
    C --> G[LLM 生成 D4-D8]
    G --> PJ[parse_8d_json]
    PJ --> E[LLM 专业评估]
    E --> PE[parse_evaluation_json]
    PE --> PR[prepare revision brief]
    PR --> US[update loop state]
    US --> A[变量赋值 Assigner]
  end

  L --> F[finalize 仅合格出报告]
  F --> END[结束]
```

**Loop 退出条件（二选一即停）：**

1. Loop 变量 `qualified` **is** `合格`  
2. 达到 **最大循环次数**（与开始节点 `max_agent_rounds` 一致，默认 5）

---

## 2. 操作顺序（约 30–45 分钟）

### 步骤 0 — 备份

Dify → 工作流 → **导出 DSL** 存一份，改坏了可回滚。

### 步骤 1 — 调整「开始」节点

| 变量 | 保留？ | 说明 |
|------|--------|------|
| part_no | ✅ | 必填 |
| abnormal_reason | ✅ | 必填 |
| max_agent_rounds | ✅ | 默认 `5` |
| agent_round | ❌ 可删 | 改由 **Loop 变量** 维护 |
| revision_brief | ❌ 可删 | 同上 |
| previous_report_json | ❌ 可删 | 同上 |

### 步骤 2 — 插入 Loop 节点

1. 在 **构建 D4 上下文** 与 **compose LLM prompt** 之间插入 **Loop** 节点  
2. 断开旧线：`build_d4` → `compose`（稍后把 compose 挪进 Loop）  
3. 接线：`build_d4` → **Loop** →（Loop 出口）→ 新建 finalize → 结束  

### 步骤 3 — 配置 Loop 节点

**循环次数：** `5`（或与 `max_agent_rounds` 相同）

**Loop 变量（8 个，初始值）：**

| 变量名 | 类型 | 初始值 |
|--------|------|--------|
| agent_round | Number | `1` |
| revision_brief | String | （空） |
| previous_report_json | String | （空） |
| qualified | String | （空） |
| report_json | String | （空） |
| evaluation_json | String | （空） |
| total_score | String | `0` |
| parse_message | String | （空） |

**中断条件（Break）：**

| 变量 | 运算符 | 值 |
|------|--------|-----|
| Loop.qualified | is | `合格` |

逻辑：**AND**（只有这一条即可）

### 步骤 4 — 把现有节点移入 Loop

将下列节点**拖进 Loop 框内**（或删除后在内侧重建）：

1. compose LLM prompt  
2. LLM 生成 D4-D8  
3. 解析 JSON（parse_8d_json）  
4. LLM 专业评估  
5. 解析评估 JSON  

Loop 内链路：

```
loop-start → compose → 生成 LLM → 解析 JSON → 评估 LLM → 解析评估 JSON
  → prepare revision brief（新建）
  → update loop state（新建）
  → 变量赋值（新建）
  →（自动回到下一轮 / 或 Break 退出）
```

### 步骤 5 — 新建 3 个节点（Loop 内）

#### 5a. prepare revision brief

- **代码：** `dify/code_nodes/prepare_revision_brief.py` 全文  
- **入参绑定：**

| 入参 | 来源 |
|------|------|
| evaluation_json | 解析评估 JSON.evaluation_json |
| total_score | 解析评估 JSON.total_score |
| qualified | 解析评估 JSON.qualified |
| agent_round | **Loop.agent_round** |
| max_agent_rounds | **开始.max_agent_rounds** |
| previous_report_json | 解析 JSON.report_json |

- **出参：** revision_brief, should_continue, agent_round_next, message（均 String）

#### 5b. update loop state

- **代码：** `dify/code_nodes/agent_update_loop_state.py` 全文  
- **入参绑定：**

| 入参 | 来源 |
|------|------|
| report_json | 解析 JSON.report_json |
| evaluation_json | 解析评估 JSON.evaluation_json |
| total_score | 解析评估 JSON.total_score |
| qualified | 解析评估 JSON.qualified |
| parse_message | 解析 JSON.message |
| agent_round_next | prepare revision brief.agent_round_next |
| revision_brief | prepare revision brief.revision_brief |
| should_continue | prepare revision brief.should_continue |

- **出参：** agent_round, revision_brief, previous_report_json, qualified, report_json, evaluation_json, total_score, parse_message

#### 5c. 变量赋值（Assigner / 写回 Loop 变量）

类型：**变量赋值**，版本 2  

对 **8 个 Loop 变量** 各加一条，操作 **覆盖（over-write）**，值来自 **update loop state** 同名出参：

| Loop 变量 | 值来源 |
|-----------|--------|
| agent_round | update loop state.agent_round |
| revision_brief | update loop state.revision_brief |
| previous_report_json | update loop state.previous_report_json |
| qualified | update loop state.qualified |
| report_json | update loop state.report_json |
| evaluation_json | update loop state.evaluation_json |
| total_score | update loop state.total_score |
| parse_message | update loop state.parse_message |

Assigner 必须是 Loop 内**最后一步**。

### 步骤 6 — 修改 Loop 内已有节点的绑定

#### compose LLM prompt

| 入参 | 原绑定 | **改为** |
|------|--------|----------|
| agent_round | 开始.agent_round | **Loop.agent_round** |
| revision_brief | 开始.revision_brief | **Loop.revision_brief** |
| previous_report_json | 开始.previous_report_json | **Loop.previous_report_json** |
| part_no / abnormal_reason | 开始 | 不变 |
| max_agent_rounds | 开始 | 不变 |
| mes_context_json / d4_context_json / report_skeleton_json | parse / build_d4 | 不变（Loop 外节点，仍可选） |

#### 解析 JSON（parse_8d_json）

| 入参 | **改为** |
|------|----------|
| agent_round | **Loop.agent_round** |

其余 llm_output / mes_context / d4_context 不变。

### 步骤 7 — Loop 外：finalize + 结束

在 **Loop 出口** 与 **结束** 之间新建代码节点 **finalize（仅合格出报告）**：

- **代码：** `dify/code_nodes/finalize_agent_output.py` 全文  
- **入参：**

| 入参 | 来源 |
|------|------|
| qualified | **Loop.qualified** |
| report_json | **Loop.report_json** |
| total_score | **Loop.total_score** |
| evaluation_json | **Loop.evaluation_json** |
| parse_message | **Loop.parse_message** |
| agent_round | **Loop.agent_round** |
| max_agent_rounds | **开始.max_agent_rounds** |

**结束节点** 全部改绑 finalize：

| 结束出参 | 来源 |
|----------|------|
| report_json | finalize.report_json |
| message | finalize.message |
| evaluation_json | finalize.evaluation_json |
| total_score | finalize.total_score |
| qualified | finalize.qualified |
| evaluation_message | finalize.evaluation_message |
| agent_iterations | finalize.agent_iterations（**新增** String 出参） |

删除旧线：**解析评估 JSON → 结束**。

---

## 3. 行为说明

| 场景 | report_json | qualified | message |
|------|-------------|-----------|---------|
| 第 2 轮评估 ≥85 | ✅ 有全文 | 合格 | 成功 |
| 5 轮仍 <85 | ❌ 空 | 不合格 | 智能体循环 5/5 轮后仍未合格… |
| 第 1 轮就 ≥85 | ✅ | 合格 | 成功 |

第 2 轮起 LLM 会收到 `revision_brief`（来自上一轮 evaluation_json 的 issues/suggestions）。

---

## 4. 自测

1. **保存 → 发布**  
2. 运行：`B65P08T11733A0` / `树脂塞孔`  
3. 打开 **追踪**：应看到 Loop 迭代 ≥2 次（Mock 数据通常首轮 ~70 分）  
4. 结束节点：`agent_iterations` ≥ 2；若仍不合格则 `report_json` 为空属设计如此  

本地等效（不依赖 Dify Loop UI）：

```bash
python3 scripts/agent_run_8d.py --part-no B65P08T11733A0 --abnormal-reason 树脂塞孔 --max-rounds 5
```

---

## 5. 常见问题

| 现象 | 原因 | 处理 |
|------|------|------|
| 不合格但不循环 | 无 Assigner / Break 只绑了结束 | 检查 Assigner 8 项 + Break `qualified is 合格` |
| 第 2 轮 Prompt 仍是首轮 | compose 仍绑「开始」轮次 | 改绑 **Loop.agent_round** 等 |
| Loop 内选不到 mes_context | 跨 Loop 边界 | mes_context_json 用 **String** 从 Loop 外 parse/build 选 |
| 合格但 report_json 空 | 结束仍绑 parse 或未接 finalize | 结束必须绑 finalize |
| 422 on HTTP | Params 格式 | URL 内嵌 query，见 WORKFLOW_WIRING |

---

## 6. 代码文件清单

| 文件 | 节点 |
|------|------|
| `compose_llm_prompt.py` | compose（已有，改绑定） |
| `prepare_revision_brief.py` | **新建** |
| `agent_update_loop_state.py` | **新建** |
| `finalize_agent_output.py` | **新建** Loop 外 |
| `parse_8d_json.py` | 解析 JSON（改 agent_round 绑定） |

YAML 参考（勿直接导入全量）：`python3 scripts/build_dify_workflow_yaml.py` 生成 `8d_report_generator_loop.yml` 仅供对照节点顺序。
