# Dify 工作流 — MES 直连 SQL（2026-06 定稿）

> **生产路径：** Dify + **rookie_text2data** 插件直连 CIMOM SQL Server，**不依赖 FastAPI / ngrok**。  
> FastAPI `GET /mes/data-bundle` **保留**，供 Web 前端、本地脚本、批量探活。

---

## 链路

```text
开始 (part_no, abnormal_reason)
  → compose_mes_sql          生成 sql_one_shot
  → rookie_excute_sql ×1     执行 SQL（连 MES 库）
  → assemble_mes_bundle      插件输出 → bundle_body
  → parse_data_bundle        D1/D2/D3
  → build_d4_context → Loop …
```

```mermaid
flowchart LR
  S[开始] --> C[compose_mes_sql]
  C --> SQL[rookie_excute_sql]
  SQL --> A[assemble_mes_bundle]
  A --> P[parse_data_bundle]
  P --> D4[build_d4_context]
  D4 --> L[Loop …]
```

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
| **sql_one_shot_result** | SQL 插件**整段输出** |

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
