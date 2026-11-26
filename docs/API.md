# FastAPI 接口说明

> 基础地址（开发）：`http://{host}:8000` 或 `:8001`  
> 生产同机（与品质分析共用服务器）：`http://127.0.0.1:18801`（可选 Nginx `:18880`）；见 [`deploy/DEPLOY.md`](../deploy/DEPLOY.md)  

> 业务接口前缀：`/api/v1`  
> 在线调试：[`/docs`](http://localhost:8000/docs)（仅非生产环境）  
> 企业规范：[`企业级开发规范.md`](企业级开发规范.md)

---

## 鉴权

除 `/health`、`/ready` 外，所有 `/api/v1/*` 接口需请求头：

| Header | 说明 |
|--------|------|
| X-API-Key | 与环境变量 `API_KEY` 一致；开发环境 `API_KEY` 为空时可免鉴权 |

正式环境 `APP_ENV=prod` 时 `API_KEY` 必填（≥16 位），否则服务拒绝启动。

---

## 目录

1. [系统](#1-系统)
2. [8D 对外 external](#2-8d-对外-external)
3. [报告 reports](#3-报告-reports)
4. [MES mes](#4-mes-mes)

---

## 1. 系统

### GET `/health`

**作用：** 健康检查，用于 Docker / 负载均衡 / ngrok 探活，确认服务进程已启动。

**入参：** 无

**响应：**

| 字段 | 类型 | 说明 |
|------|------|------|
| status | string | 固定为 `ok` 表示服务正常 |

**示例：**

```bash
curl http://localhost:8000/health
# {"status":"ok"}
```

### GET `/ready`

**作用：** 就绪探针，检查数据库是否可连接；K8s/Docker 编排用。

**入参：** 无

**响应：**

| 状态码 | 字段 | 说明 |
|--------|------|------|
| 200 | status | `ready` |
| 503 | status | `not_ready`（数据库不可用） |

---

## 2. 8D 对外 `external`

供外部系统同步调用的标准闭环入口（默认不落库；需要落库请用 `/api/v1/reports/quick-generate`）。

### POST `/api/v1/8d/generate`

**作用：** 传入料号与问题描述，执行 MES → D4 brief → Generate/Evaluate/Revise Loop → finalize，返回 8D 报告 JSON 与可追溯日志。

**鉴权：** 请求头 `X-API-Key`

**入参（JSON Body）：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| part_no | string | 是 | 料号 |
| problem_desc | string | 是 | 问题描述（也可用别名 `abnormal_reason` / `abnormal_desc`） |
| max_agent_rounds | int | 否 | 最大闭环轮次 1–10，默认取服务端配置 |

**响应要点：**

| 字段 | 说明 |
|------|------|
| ok / qualified / total_score | 是否合格与总分 |
| report | D1–D8 报告对象（未合格也可能有完整草稿） |
| round_logs | MES/图谱/生成/评估等步骤日志 |
| thread_id / elapsed_s | 排障追溯与耗时 |

**示例：**

```bash
curl -s -X POST 'http://localhost:8000/api/v1/8d/generate' \
  -H 'Content-Type: application/json' \
  -H 'X-API-Key: YOUR_KEY' \
  -d '{
    "part_no": "PCB-2024-A",
    "problem_desc": "铝基板线路缺口，疑似油墨粘度异常导致蚀刻不良"
  }'
```

---

## 3. 报告 `reports`

报告 CRUD、一键生成、Dify 调用、Word 导出。数据持久化在 PostgreSQL / SQLite。

### GET `/api/v1/reports`

**作用：** 获取报告列表，按更新时间倒序，用于 Web 首页列表展示。

**入参（Query）：**

| 参数 | 类型 | 必填 | 默认 | 说明 |
|------|------|------|------|------|
| skip | integer | 否 | 0 | 跳过条数（分页） |
| limit | integer | 否 | 50 | 每页条数，最大 200 |

**鉴权：** 需要 `X-API-Key`

**响应：** `ReportSummary[]`

| 字段 | 类型 | 说明 |
|------|------|------|
| id | UUID | 报告唯一 ID |
| part_no | string | 料号 |
| customer | string | 客户名称或代码 |
| status | string | 报告状态：`进行中` / `已关闭` / `待审核` |
| c8d_number | string | 关联 8D 单号 |
| summary | string | 报告摘要（一行描述） |
| created_at | datetime | 创建时间（ISO 8601） |
| updated_at | datetime | 最后更新时间 |

---

### POST `/api/v1/reports/quick-generate`

**作用：** **主入口**。用户输入料号 + 异常原因后，拉取 MES 数据包（含 D1/D2/D3 代码映射），调用 Dify 工作流生成 D4–D8，合并为完整 D1–D8 报告并保存。

**请求体：** `application/json`

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| part_no | string | 是 | 厂内料号，如 `A36P04K18871A0` |
| abnormal_reason | string | 是 | 用户描述的异常现象，如 `PAD位偏移`；写入 D2/D4，不被 MES 覆盖 |

**响应：** `ReportDetail`（201 Created）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | UUID | 新建报告 ID |
| content | ReportContent | 完整 8D 内容（meta + d1–d8） |
| created_at | datetime | 创建时间 |
| updated_at | datetime | 更新时间 |

**错误：**

| 状态码 | 说明 |
|--------|------|
| 400 | 料号或异常原因为空 |
| 502 | Dify 工作流调用失败 |

**示例：**

```bash
curl -X POST http://localhost:8000/api/v1/reports/quick-generate \
  -H "Content-Type: application/json" \
  -d '{"part_no":"A36P04K18871A0","abnormal_reason":"PAD位偏移"}'
```

---

### POST `/api/v1/reports`

**作用：** 兼容旧流程：根据 MES 客诉记录 ID 创建报告草稿，仅预填 meta 与 D1/D2，**不自动调用 Dify 生成 D3–D8**。

**请求体：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| mes_complaint_id | integer | 是 | MES 客诉表主键 ID（`TBL_QM_COMPLAINT` / Mock 数据中的 `id`） |

**响应：** `ReportDetail`（201）

**错误：**

| 状态码 | 说明 |
|--------|------|
| 404 | 客诉记录不存在 |

---

### GET `/api/v1/reports/{report_id}`

**作用：** 按 ID 获取单份报告完整内容，供编辑页加载。

**路径参数：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| report_id | UUID | 是 | 报告 ID |

**响应：** `ReportDetail`

**错误：** 404 报告不存在

---

### PATCH `/api/v1/reports/{report_id}`

**作用：** 保存用户在前端编辑后的报告内容（自动保存 / 手动保存）。

**路径参数：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| report_id | UUID | 是 | 报告 ID |

**请求体：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| content | ReportContent | 是 | 完整 8D 结构，见下方 [ReportContent 字段](#reportcontent-字段) |

**响应：** `ReportDetail`

---

### POST `/api/v1/reports/{report_id}/generate`

**作用：** 对已有报告调用 Dify 工作流：全文生成或单节重生成，并写回数据库。

**路径参数：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| report_id | UUID | 是 | 报告 ID |

**请求体：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| action | string | 否 | `generate_all`（默认）全文生成；`regenerate_section` 单节重生成 |
| section | string | 条件 | 当 `action=regenerate_section` 时必填：`d1`～`d8` 之一 |
| user_notes | string | 否 | 用户补充说明，传入 Dify Prompt |

**响应：** `ReportDetail`

**错误：**

| 状态码 | 说明 |
|--------|------|
| 400 | 缺少 section；或报告无料号/异常原因无法解析 MES 上下文 |
| 404 | 报告不存在 |
| 502 | Dify 调用失败 |

**示例（重生成 D4）：**

```bash
curl -X POST "http://localhost:8000/api/v1/reports/{id}/generate" \
  -H "Content-Type: application/json" \
  -d '{"action":"regenerate_section","section":"d4","user_notes":"重点分析阻焊工序"}'
```

---

### GET `/api/v1/reports/{report_id}/export/docx`

**作用：** 将当前报告内容填充 Word 模板并下载 `.docx` 文件。

**路径参数：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| report_id | UUID | 是 | 报告 ID |

**响应：** `application/vnd.openxmlformats-officedocument.wordprocessingml.document` 二进制流

**响应头：**

| Header | 说明 |
|--------|------|
| Content-Disposition | 附件文件名，如 `8D_A36P04K18871A0.docx` |

**错误：** 404 报告不存在

---

### ReportContent 字段

`content` 对象结构（PATCH / 响应体中的 `content`）：

**meta**

| 字段 | 类型 | 说明 |
|------|------|------|
| report_id | UUID | 报告 ID（只读，服务端维护） |
| part_no | string | 料号 |
| customer | string | 客户 |
| status | string | `进行中` / `已关闭` / `待审核` |
| summary | string | 报告摘要 |
| abnormal_reason | string | 用户输入的异常原因 |
| mes_complaint_id | int | 关联 MES 客诉 ID（可选） |
| c8d_number | string | 8D 单号 |

**d1_team ~ d8_closure**

| 节点 | 主要字段 | 说明 |
|------|----------|------|
| d1_team | content | D1 成立团队文本 |
| d2_problem | product, phenomenon, discovery_process, affected_qty | D2 问题描述 |
| d3_containment | title, items[] | D3 遏制措施列表 |
| d4_root_cause | defect_phenomenon, why_chain[{why,answer}] | D4 根因与 5Why；**定稿格式** `【机/法/…】正文 [MES/待现场确认/规则:…]`（见 [`D4定稿规范.md`](./D4定稿规范.md)） |
| d5_corrective | items[] | D5 纠正措施；**定稿** 条数 = D4 why 层数，前缀 `【D4-Ln】`（见 [`8D定稿规范.md` §4](./8D定稿规范.md#4-d5-永久纠正措施)） |
| d6_verification | criteria[] | D6 验证标准；**定稿** 与 D5 逐条对应，前缀 `【验D5-Ln】`（见 [`8D定稿规范.md` §5](./8D定稿规范.md#5-d6-措施验证)） |
| d7_prevention | items[] | D7 预防再发；**定稿** 前缀 `【防D5-L4】`/`【横展】`/`【沉淀】`（见 [`8D定稿规范.md` §6](./8D定稿规范.md#6-d7-预防再发)） |
| d8_closure | confirmations[] | D8 结案确认；**定稿** 固定 3 条 `【结案】`/`【表彰】`/`【沉淀】`（见 [`8D定稿规范.md` §7](./8D定稿规范.md#7-d8-团队表彰与关闭)） |

---

## 4. MES `mes`

从 CIMOM 数据库只读查询品质数据（`MES_MOCK_MODE=true` 时使用内置 Mock）。

> **Dify 工作流（2026-06）：** 不经本 API，直连 SQL，见 [`dify/MES_SQL_接线.md`](../dify/MES_SQL_接线.md)。  
> 以下接口 **保留**，供 Web 前端、本地脚本、批量探活。

### GET `/api/v1/mes/data-bundle`

**作用：** 按料号聚合 MES 数据包，供 **Web / 脚本** 或历史 HTTP 节点预览。

**Query 参数：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| part_no | string | 是 | 厂内料号 |
| abnormal_reason | string | 否 | 用户异常说明；写入返回体，供 D2/D4 引用，不参与 SQL 过滤 |

**响应：** `MesPartDataBundle`

| 字段 | 类型 | 说明 |
|------|------|------|
| part_no | string | 料号 |
| abnormal_reason | string | 回显用户异常说明 |
| primary_complaint | object | 匹配到的主客诉/异常记录 |
| historical_complaints | array | 同料号历史客诉摘要列表 |
| item_info | object | 物料主数据（`TBL_BD_ITEM`） |
| defect_stats | object | 不良率、数量、工序等聚合统计 |
| d1_team | object | D1 成立团队（leader、members、content） |
| wip_status | object | 在制品 TBL_SFC_WIP：`has_wip`、`lines[]` |
| shipment_quantity | string | 出货数量 CSHIPMENT_QTY（PNL），与 `primary_complaint.shipment_quantity` 一致 |
| data_sources | string[] | 实际数据来源 |

**primary_complaint 主要字段：**

| 字段 | 说明 |
|------|------|
| id | 记录 ID |
| c8d_number | 8D/异常单号 |
| part_no | 料号 |
| customer_code / customer_name | 客户 |
| defect_rate | 不良率（数值，如 21.2） |
| defect_quantity | 不良数量 |
| occurrence_process | 发生/责任工序 |
| problem_desc | MES 异常描述 |
| shipment_quantity | 出货/影响批量 CSHIPMENT_QTY（PNL，>0 时 D3 触发召回措施） |
| complaint_date | 客诉日期 |
| responsible_unit | 责任人 |

**错误：** 400 料号为空

**示例（Dify / curl）：**

```bash
curl -G "https://{ngrok}/api/v1/mes/data-bundle" \
  --data-urlencode "part_no=A36P04K18871A0" \
  --data-urlencode "abnormal_reason=PAD位偏移"
```

---

### GET `/api/v1/mes/parts/{part_no}/data-bundle`

**作用：** 与上一接口相同，**路径传 part_no**，供 Web 前端 `ReportNew.vue` 数据预览。

**路径参数：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| part_no | string | 是 | 厂内料号 |

**Query 参数：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| abnormal_reason | string | 否 | 用户异常说明 |

**响应 / 错误：** 同 `GET /api/v1/mes/data-bundle`

---

### GET `/api/v1/mes/d1-team`

> **Dify / 前端推荐只用 `GET /mes/data-bundle`**，响应内已含 `d1_team`，无需单独调用本接口。

**作用：** 按料号从 **MES 主数据库** 查询 D1 成立团队。`data-bundle` 会附带客诉责任工序/WIP 信息，自动精简为核心工序负责人（最多 8 人）。

**Query 参数：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| part_no | string | 是 | 厂内料号 |

**MES 查询逻辑：**

| 角色 | 数据表 / 规则 |
|------|----------------|
| **组长**（品质经理优先，其次生产经理） | `TBL_SYS_USER` + `TBL_SYS_ORGANIZATION`（`CIS_DEPT_MANAGER=Y`） |
| 料号工序清单 | `VW_MI_PROCESS_GENERAL`，无则 `VW_MO_ROUTE` |
| 工序负责人 | `TBL_BD_WC_PROCESS_LINK` + `TBL_OUTSOURCE_SHIFT_EMPLOYEE` |
| **组员精简**（`data-bundle` 内） | 优先责任/发生/流出工序 + WIP 工序 + 客诉责任人；同人只保留一条；最多 8 人 |

**响应：** `MesD1TeamInfo`

| 字段 | 类型 | 说明 |
|------|------|------|
| part_no | string | 料号 |
| intro | string | 团队成立说明段落 |
| leader | object | 组长：`name` 姓名，`title` 职务（默认品质经理） |
| members | array | 成员：`name`、`process` 工序、`role` 角色（如阻焊工艺工程师） |
| content | string | 格式化后的 D1 团队全文，可直接写入报告 |
| data_sources | string[] | MES 表来源，如 `VW_MI_PROCESS_GENERAL` |
| is_mock | boolean | `true` 表示内置示例数据，生产环境必须为 `false` |

**content 示例：**

```
成立专项改善小组，由品质部牵头，生产、工艺、设备部门协同参与。
组长：张伟 品质经理
组员：许婷 阻焊工艺工程师
组员：孙杰 线路工艺工程师
```

**错误：** 400 料号为空

**示例：**

```bash
curl -H "X-API-Key: $API_KEY" \
  "http://localhost:8000/api/v1/mes/d1-team?part_no=A36P04K18871A0"
```

---

### GET `/api/v1/mes/complaints`

**作用：** 检索 MES 客诉/异常记录列表，供旧版「从客诉选择创建报告」或管理端筛选。

**Query 参数：**

| 参数 | 类型 | 必填 | 默认 | 说明 |
|------|------|------|------|------|
| part_no | string | 否 | — | 料号模糊匹配 |
| c8d_no | string | 否 | — | 8D 单号模糊匹配 |
| date_from | string | 否 | — | 客诉日期下限，如 `2026-01-01` |
| limit | integer | 否 | 50 | 返回条数上限，范围 1–200 |

**响应：** `MesComplaintSummary[]`

| 字段 | 说明 |
|------|------|
| id | 客诉 ID |
| c8d_number | 8D 单号 |
| part_no | 料号 |
| customer_code / customer_name | 客户 |
| defect_rate | 不良率 |
| defect_quantity | 不良数量 |
| occurrence_process | 发生工序 |
| problem_desc | 问题描述 |
| complaint_date | 客诉日期 |

---

### GET `/api/v1/mes/complaints/{complaint_id}`

**作用：** 获取单条 MES 客诉详情，用于旧流程创建报告或详情展示。

**路径参数：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| complaint_id | integer | 是 | MES 客诉主键 ID |

**响应：** `MesComplaintDetail`（在 Summary 基础上增加）

| 字段 | 说明 |
|------|------|
| outflow_process | 流出工序 |
| handling_method | 处理方式 |
| responsible_unit | 责任单位/人 |
| complaint_type | 客诉类型 |
| affected_amount | 影响金额 |

**错误：** 404 记录不存在

---

### GET `/api/v1/mes/complaints/{complaint_id}/trace`

**作用：** 获取客诉关联的追溯摘要文本（工序、料号等），用于 D2 影响范围参考。

**路径参数：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| complaint_id | integer | 是 | MES 客诉主键 ID |

**响应：** JSON 对象

| 字段 | 说明 |
|------|------|
| complaint_id | 客诉 ID |
| part_no | 料号 |
| occurrence_process | 发生工序 |
| trace | 一段可读的追溯说明文本 |

**错误：** 404 记录不存在

---

## 环境变量（影响 MES 接口行为）

| 变量 | 说明 |
|------|------|
| MES_MOCK_MODE | `true` 使用 Mock 数据，不连 SQL Server |
| MES_DB_HOST / PORT / NAME / USER / PASSWORD | CIMOM 数据库连接 |
| MES_READONLY | `true` 时仅允许 SELECT |
| MES_API_BASE | SQL 失败时 GetPageData HTTP 兜底（FastAPI 内部，Dify 不用） |

---

## Dify MES 接入（非本 FastAPI）

Dify 工作流直连 CIMOM SQL，见 [`dify/MES_SQL_接线.md`](../dify/MES_SQL_接线.md)。
