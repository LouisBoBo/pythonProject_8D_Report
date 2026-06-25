# Dify Loop 金样本 — 2 轮合格（77 → 89）

> **用途：** Loop 接线/代码变更后的**人工抽检对照**；证明 Generate → Evaluate → Revise 闭环有效。  
> **工作流：** `PCB 8D 报告生成器`（Dify Loop，`loop_count` = `max_agent_rounds` = 3）  
> **验收日期：** 2026-06-22

---

## 1. 用例输入

| 字段 | 值 |
|------|-----|
| **料号 `part_no`** | `A36P04K18871A0` |
| **异常 `abnormal_reason`** | `PAD位偏移` |
| **最大轮次 `max_agent_rounds`** | `3` |
| **对应 §1 表** | #2 |
| **期望 D4 规则** | `pad_offset` |
| **工序** | 阻焊 |
| **不良率** | 21.2% |
| **D3 场景** | 仅出货（无 WIP，出货 324PNL） |
| **数据环境** | 本机 FastAPI + **真实 MES** + Dify 经 **ngrok**（2026-06-22 验收） |

```bash
# 本机探活（真实 MES，不经过 ngrok）
curl -G "http://127.0.0.1:8000/api/v1/mes/data-bundle" \
  -H "X-API-Key: ${API_KEY}" \
  --data-urlencode "part_no=A36P04K18871A0" \
  --data-urlencode "abnormal_reason=PAD位偏移"

# Dify 侧仍走 https://{{#env.BASE_URL#}}/...（ngrok 域名）
```

Dify「开始」节点填上表两字段即可复现。

---

## 2. 轮次得分（LLM 专业评估）

| 轮次 | `agent_round` | 模式 | 总分 | 合格 | Loop 动作 |
|------|---------------|------|------|------|-----------|
| **1** | 1 | 骨架润色 | **77.0** | 不合格 | 写回 `revision_brief` + `previous_report_json`，进入第 2 轮 |
| **2** | 2 | 评估驱动修订 | **89.0** | **合格** | Break：`qualified is 合格`，**不跑第 3 轮** |

**Δ 分：** +12.0

---

## 3. 结束节点期望输出

| 出参 | 期望 |
|------|------|
| `total_score` | `89.0`（或 `89`） |
| `qualified` | `合格` |
| `report_json` | 非空（完整 D1–D8 JSON） |
| `agent_iterations` | `2` |
| `message` | `成功`（或 parse 可接受警告） |
| `evaluation_message` | `成功` |

---

## 4. 追踪验收清单（每轮）

### 第 1 轮

| 节点 | 检查点 |
|------|--------|
| COMPOSE | User 以 `# 8D 报告润色任务` 开头；`agent_round=1` |
| 解析JSON | `message=成功`；D5–D8 与骨架一致 |
| 专业评估 → 解析评估JSON | `total_score≈77`，`qualified=不合格` |
| 修订指令 | `revision_brief` 非空，含「必改章节」/ D4–D6 扣分项 |
| 变量赋值 | Loop.`revision_brief`、`previous_report_json` 已写回 |

### 第 2 轮

| 节点 | 检查点 |
|------|--------|
| COMPOSE | User 以 `# 8D 报告修订任务` 开头；`agent_round=2`；`revision_brief` 非空 |
| 解析JSON | `message=成功`；**D5/D6 与第 1 轮不完全相同**（修订生效） |
| 专业评估 → 解析评估JSON | `total_score≥85`，`qualified=合格` |
| 修订指令 | `should_continue=false`（已合格） |
| Loop | **提前退出**，未进入第 3 轮 |

---

## 5. 与单轮基线对比

| 模式 | 得分 | 出报告 | 说明 |
|------|------|--------|------|
| 单轮（v1.9.3 批量） | 87.1 | 是 | [`batch_30_v193.md`](batch_30_v193.md) #2；LLM 评估有 ±5 波动 |
| **Dify Loop（本样本）** | **77 → 89** | **是（第 2 轮）** | 第 1 轮润色未过线 → 修订轮 +12 分合格 |

> 说明：同一料号单轮批量曾评 87.1，Loop 第 1 轮 77 属润色基线 + 评估波动；**Loop 价值在本样本体现为第 2 轮修订抬分过线**，而非单轮必失败。

---

## 6. 相关修复（本样本验证项）

以下改动使 Loop 从「假循环 / 涨分少 / 第 3 轮 0 分」变为可用：

1. compose：`agent_round` / `revision_brief` / `previous_report_json` → **Loop 变量**
2. parse：绑 `Loop.agent_round`；修订轮 `polish_mode=False`；失败回退 `Loop.previous_report_json`
3. prepare：绑 `qualified` + `max_agent_rounds`；最后一轮聚焦低分节
4. 生成 LLM System：润色 vs 修订模式分离（修订允许重写 D4–D8）

详见 [`DIFY_LOOP_手动接线.md`](../DIFY_LOOP_手动接线.md)、[`DIFY_LOOP_绑定核对单.md`](../DIFY_LOOP_绑定核对单.md)。

---

## 7. 复现步骤（约 3 分钟）

1. 确认 Dify 已发布最新 `PCB 8D 报告生成器`（含 Loop + 上述节点代码）
2. 开始节点：`part_no=A36P04K18871A0`，`abnormal_reason=PAD位偏移`，`max_agent_rounds=3`
3. 运行 → 打开追踪，核对 §4 清单
4. 结束节点：`qualified=合格`，`total_score≥85`，`report_json` 非空

若第 1 轮 75–80、第 2 轮 ≥85，即与本金样本同类**合格**；若第 2 轮仍在 80–84，保留追踪中 `revision_brief` 摘要供规则/Prompt 微调。
