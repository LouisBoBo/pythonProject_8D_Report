# Dify 工作流 — MES 直连 SQL（2026-06 定稿）

> **生产路径：** Dify + **rookie_text2data** 插件直连 CIMOM SQL Server，**不依赖 FastAPI / ngrok**。  
> FastAPI `GET /mes/data-bundle` **保留**，供 Web 前端、本地脚本、批量探活。

---

## 链路（含批次追溯 SQL#2）

```text
开始 (part_no, abnormal_reason)
  → compose_mes_sql          生成 sql_one_shot
  → rookie_excute_sql ×1     SQL#1（客诉/WIP/D1…）
  → compose_batch_trace_sql  取 occurrence_lot，输出 needs_batch_trace
  → IF needs_batch_trace 包含 true
        ├─ true  → rookie_excute_sql ×2  → 变量聚合器 ←┐
        └─ false ─────────────────────────→ 变量聚合器 ←┘（绑 empty_batch_trace）
  → assemble_mes_bundle      batch_trace_result ← 仅绑聚合器
  → parse_data_bundle → build_d4_context → Loop …
```

```mermaid
flowchart TB
  S[开始] --> C1[compose_mes_sql]
  C1 --> SQL1[SQL#1]
  SQL1 --> C2[compose_batch_trace_sql]
  C2 --> IF{needs_batch_trace}
  IF -->|true| SQL2[SQL#2]
  SQL2 --> AGG[变量聚合 batch_trace_result]
  IF -->|false| AGG
  C2 -.->|empty_batch_trace| AGG
  SQL1 --> ASM[assemble_mes_bundle]
  AGG --> ASM
  ASM --> P[parse_data_bundle]
```

---

## IF 的 ELSE：空占位怎么接（逐步操作）

Dify **不允许** `assemble.batch_trace_result` 同时绑 SQL#2 和「不绑」。  
做法：在 IF 和 assemble 之间加 **变量聚合（Variable Aggregator）**，两路各贡献一个值，assemble **只绑聚合器**。

### 第 1 步：确认节点顺序

```text
SQL#1 → compose_batch_trace_sql → IF → … → assemble
```

`compose_batch_trace_sql` 在 IF **之前**，true/false 都会先跑完 compose。

### 第 2 步：拖一个「变量聚合」节点

放在 IF 与 assemble 之间，新增聚合变量名例如：`batch_trace_result`（与 assemble 入参同名即可）。

### 第 3 步：连两根线进聚合器

| 从哪连 | 连到聚合器 |
|--------|------------|
| IF 的 **IF（true）** 出口 → SQL#2 → 聚合器 | 第 1 组输入 |
| IF 的 **ELSE（false）** 出口 → 聚合器 | 第 2 组输入（**不用再加节点**） |

false 路 **不需要** 再建代码节点；ELSE 线直接接到聚合器即可。

### 第 4 步：聚合器里各绑什么

**第 1 组（true 路，走过 SQL#2 时）：**

- 变量：`batch_trace_result`
- 值：`rookie_excute_sql (2)` 的**整段输出**（与原来绑 assemble 的一样）

**第 2 组（false 路，跳过 SQL#2 时）：**

- 变量：同名 `batch_trace_result`
- 值：`compose_batch_trace_sql` → **`empty_batch_trace`**

`empty_batch_trace` 在代码里恒为 `"[]"`，表示「没有批次明细」；assemble 收到后会当空结果处理，不会报错。

> 变量选择器里选 compose 的 `empty_batch_trace` 即可——compose 在 IF 前已执行，false 分支也能选到。

### 第 5 步：assemble 只绑一处

| assemble 入参 | 绑定来源 |
|---------------|----------|
| `sql_one_shot_result` | SQL#1 整段输出（不变） |
| `batch_trace_result` | **变量聚合器** → `batch_trace_result` |
| `part_no` / `abnormal_reason` | 开始 |

**不要再**把 `batch_trace_result` 直接绑 SQL#2。

### 跑通后怎么判断

| 场景 | compose.message | 聚合器实际取值 | assemble.message |
|------|-----------------|----------------|------------------|
| 有 lot（#9） | 成功 | SQL#2 结果 | 成功 |
| 无 lot | 主客诉无 occurrence_lot… | `[]` | 成功（或警告无明细） |

---

## 1. compose_mes_sql（代码节点）

粘贴 [`code_nodes/compose_mes_sql.py`](code_nodes/compose_mes_sql.py)。

| 入参 | 来源 |
|------|------|
| part_no | 开始.part_no |
| abnormal_reason | 开始.abnormal_reason |

| 出参 | 说明 |
|------|------|
| **sql_one_shot** | 一条 SQL（`FOR JSON PATH` 查客诉/物料/WIP/D1）→ 绑 SQL 插件 |
| sql_list | 多条 SQL 数组（备用，一般不用） |
| message | 成功 / 失败 |

---

## 2. rookie_excute_sql（插件）

| 配置项 | 值 |
|--------|-----|
| SQL | `compose_mes_sql.sql_one_shot` |
| 数据库 | CIMOM `192.168.49.10:1433` / `CIMOM_TEST`（与 `.env` MES_DB_* 一致） |

插件返回示例（整段绑 assemble）：

```json
{
  "json": [{
    "result": [{
      "complaints": "[{...}]",
      "item_info": "[{...}]",
      "wip": null,
      "d1_leader": "[{...}]",
      "d1_process": "[{...}]",
      "d1_device": null
    }],
    "status": "success"
  }]
}
```

---

## 3. assemble_mes_bundle（代码节点）

粘贴 [`code_nodes/assemble_mes_bundle.py`](code_nodes/assemble_mes_bundle.py)。

| 入参 | 来源 |
|------|------|
| part_no | 开始.part_no |
| abnormal_reason | 开始.abnormal_reason |
| **sql_one_shot_result** | SQL 插件 **#1** 整段输出 |
| **batch_trace_result** | **变量聚合器**.batch_trace_result（见上文） |

| 出参 | 下游 |
|------|------|
| **bundle_body** | parse_data_bundle.bundle_body |
| message | 成功 / 失败原因 |

---

## 4. parse_data_bundle（不变）

| 入参 | 来源 |
|------|------|
| bundle_body | assemble.bundle_body |
| part_no | 开始.part_no |
| abnormal_reason | 开始.abnormal_reason |

---

## SQL 查哪些表

| 块 | 表 / 视图 |
|----|-----------|
| 客诉 | `TBL_QM_CC_EXCEPTION` + 客户/工序 JOIN |
| 物料 | `TBL_BD_ITEM` + `TBL_BD_CUSTOMER`（字段 `CUSTOMER_CODE`） |
| WIP | `TBL_SFC_WIP` |
| D1 组长 | `TBL_SYS_USER` / `TBL_SYS_ORGANIZATION` |
| D1 组员 | `VW_MI_PROCESS_GENERAL` × 工作中心负责人 |

与 FastAPI `mes_adapter.fetch_part_data_bundle()` 同源逻辑；**不含** FastAPI 侧 PostgreSQL `similar_cases`（可选，不影响主流程）。

---

## 与 FastAPI 的关系

| 用途 | 路径 |
|------|------|
| **Dify 工作流（当前）** | compose → SQL 插件 → assemble |
| Web / 脚本 / curl 探活 | `GET /api/v1/mes/data-bundle`（保留） |
| 批量 L1 mock | `scripts/batch_run_8d.py --mock` |

Dify **不再需要** 环境变量 `BASE_URL`（ngrok）拉 MES。

---

## 同步清单（改 MES SQL 代码后）

1. 粘贴 `compose_mes_sql.py` → compose 节点  
2. 粘贴 `assemble_mes_bundle.py` → assemble 节点  
3. 确认 SQL 插件连 MES 库  
4. `parse_data_bundle.py` 无需改（仍吃 bundle_body）  
5. **发布** workflow

---

## 金样本验证

| 料号 | 异常 | 说明 |
|------|------|------|
| A36P04K18871A0 | PAD位偏移 | 客诉+出货324，无WIP；D1 组长于湘泽 |

见 [`docs/batch_results/loop_golden_sample.md`](../docs/batch_results/loop_golden_sample.md)。
