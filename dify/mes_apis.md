# MES HTTP 接口说明（Dify 工作流）

> **用户输入（开始节点，必填）：** `part_no` 料号、`abnormal_reason` 异常说明  
> **推荐：** 走 FastAPI [`GET /api/v1/mes/data-bundle`](../docs/API.md)（含 D1 团队、WIP、出货数量），由 `parse_data_bundle.py` 解析并映射 D1/D2/D3。  
> 下文 GetPageData 为**直连 MES 备用**（不含 D1 团队 / WIP / D3）。

---

## GetPageData — 获取客诉/异常分页数据

**作用：** 按料号等条件从 CIMOM 品质模块拉取客诉异常列表，供 `parse_mes_item.py` / `parse_data_bundle.py` 解析为 `mes_context`。

| 项 | 值 |
|----|-----|
| 方法 | GET |
| Base URL | `http://192.168.49.11:6682`（环境变量 `MES_API_BASE`） |
| 路径 | `/api/QM/CC/Approval/GetPageData` |
| 完整示例 | `{MES_API_BASE}/api/QM/CC/Approval/GetPageData?itemNo=A36P04K18871A0&dataType=1&status=0&...` |

### Query 参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| itemNo | string | **是** | 厂内料号；Dify 绑定 `{{#开始.part_no#}}`，为空则查不到数据 |
| dataType | int | 是 | 数据类型，固定 `1`（异常/客诉数据） |
| status | int | 是 | 状态筛选，常用 `0`（按 MES 页面默认） |
| startTime | string | 是 | 查询开始时间，如 `2020-01-01`；可用环境变量 `MES_QUERY_START` |
| endTime | string | 是 | 查询结束时间，如 `2030-12-31`；可用环境变量 `MES_QUERY_END` |
| pageIndex | int | 否 | 页码，默认 `1` |
| pageSize | int | 否 | 每页条数，默认 `10` |
| excepProcessId | int | 否 | 异常工序 ID 筛选，`0` 表示不限 |
| dutyProcessId | int | 否 | 责任工序 ID 筛选，`0` 表示不限 |
| createdUser | string | 否 | 创建人筛选，通常留空 |
| receiveUser | string | 否 | 接收人筛选，通常留空 |
| custmoerModel | string | 否 | 客户型号筛选（MES 字段拼写保留） |
| custmoerNo | string | 否 | 客户编号筛选 |

### Dify HTTP 节点配置要点

- **Params 页** 增加 `itemNo` = `{{#开始.part_no#}}`（不要留空）
- 其余 Query 见上表固定值或环境变量

### 响应结构

```json
{
  "data": {
    "Success": true,
    "Datas": [ { "CITEM_NO": "A36P04K18871A0", "CBAD_RATIO": "21.2%", ... } ],
    "TotalRows": "2"
  },
  "code": 200,
  "success": true
}
```

列表在 **`data.Datas`**（注意大小写 `Datas`）。

### 响应主要字段说明（`Datas[]` 单条）

| 字段 | 说明 |
|------|------|
| CEXCEP_CODE | 异常/8D 单号 |
| CITEM_NO | 厂内料号 |
| CCUSTOMER_NO | 客户代码 |
| CCUSTOMER_MODEL | 客户型号 |
| COCCUR_DATE | 发生日期 |
| COCCUR_PLACE | 发生地点/工序 |
| CBAD_RATIO | 不良比例 |
| CBAD_QTY | 不良数量 |
| CSHIPMENT_QTY | 出货数量 |
| CBAD_TYPE | 不良类型 |
| CNEED_DATE | 报告要求日期 |
| CDUTY_PROCESS_NAME | 产生责任工序 |
| CDUTY_PROCESS_USER_NAME | 责任人姓名 |
| CEXCEP_PROCESS_NAME | 异常发生工序 |
| CPROMOTER_USER | 发起人 |
| CPRODUCT_STAGE | 产品阶段（3=量产） |
| CEXCEP_DESC | MES 异常描述（不覆盖用户 abnormal_reason） |
| CCUR_PROCESS_NAME | 当前 8D 步骤名称 |
| CID | MES 记录主键 |

### 字段映射 → mes_context

| MES 字段 | mes_context | D1 截图 |
|----------|-------------|---------|
| （用户输入） | part_no | 厂内型号 |
| （用户输入） | abnormal_reason | 异常说明 |
| CCUSTOMER_NO | customer_code | 客户代码 |
| CCUSTOMER_MODEL | customer_model | 客户型号 |
| COCCUR_DATE | occurrence_date | 发生日期 |
| COCCUR_PLACE | occurrence_location | 发生地点 |
| CBAD_RATIO | defect_rate | 不良比例 |
| CSHIPMENT_QTY | shipped_qty | 出货数量 |
| CBAD_QTY | defect_qty | 不良数量 |
| CBAD_TYPE | defect_type | 不良类型 |
| CNEED_DATE | report_due_date | 报告要求日期 |
| CDUTY_PROCESS_NAME | responsible_process | 产生责任工序 |
| CDUTY_PROCESS_USER_NAME | responsible_person | 责任人 |
| CEXCEP_PROCESS_NAME | anomaly_process | 异常发生工序 |
| CPROMOTER_USER | initiator | 发起人 |
| CPRODUCT_STAGE | product_stage | 产品阶段 |
| CEXCEP_DESC | mes_item_remark | MES 描述 |
| CEXCEP_CODE | excep_code | 异常单号 |

解析代码：`parse_mes_item.py`、`parse_data_bundle.py`
