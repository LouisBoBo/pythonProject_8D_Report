# 对接 pythonProject_zr_aicoding 数据库（测试 / 生产）

厂内 CIMOM（`192.168.49.10`）与旧 Postgres 不可达时，本系统与 **zr_aicoding** 共用同一套库路径约定。

> **原则**：8D 参数以 **本厂 zr MES 业务数据** 为准，不再按他司 CIMOM 字段硬套。MES 缺字段时在 MES 侧补齐，适配层只做映射与聚合，不杜撰业务事实。

## 两套库

用 **`8D_ENV=test|prod`** 一键切换（对齐品质系统 `QA_ENV`）。未设时回退 `APP_ENV`（`dev`/`test`→测试，`prod`→生产）。

| 用途 | 环境变量 | 测试（`8D_ENV=test`） | 正式（`8D_ENV=prod`） |
|------|----------|----------------------|------------------------|
| **8D 报告存储** | `DATABASE_URL` / `8D_TEST_REPORT_DB` / `8D_PROD_REPORT_DB` | `sqlite:///./report8d_local.db` | `sqlite:////www/wwwroot/zr-aicoding/data/report8d.db` |
| **MES/品质事实** | `MES_SOURCE=zr_sqlite` + `8D_TEST_ERP_DB` / `8D_PROD_ERP_DB`（或 `8D_ZR_DB` 桥接） | 本地 `.../zr_aicoding/backend/erp.db` | `/www/wwwroot/zr-aicoding/backend/erp.db`（同 [database.server.yaml](../../pythonProject_zr_aicoding/backend/database.server.yaml)） |

**解析优先级（MES/ERP）**：`ZR_ERP_DB_PATH` → 当前环境的 `8D_*_ERP_DB` → `8D_ZR_DB` 桥接 → 内置默认。  
生产库文件不存在时：`8D_PROD_ALLOW_BRIDGE=1` 可回退桥接库（本机联调）；真生产库就绪后改 `0`。

## 配置示例

```env
# ★ 只改这一行即可切库
8D_ENV=test

8D_ZR_DB=/Users/hebo/Desktop/中软项目/pythonProject_zr_aicoding/backend/erp.db
# 8D_TEST_ERP_DB=
8D_PROD_ERP_DB=/www/wwwroot/zr-aicoding/backend/erp.db
8D_PROD_ALLOW_BRIDGE=1

DATABASE_URL=sqlite:///./report8d_local.db
MES_SOURCE=zr_sqlite
MES_MOCK_MODE=false
```

正式（与 zr 同机）：**`APP_ENV=prod` 时强制 `8D_ENV=prod`**（启动校验 + Docker Compose 覆盖），禁止误连测试库。

```env
8D_ENV=prod
APP_ENV=prod
API_KEY=至少16位随机串
MES_SOURCE=zr_sqlite
8D_PROD_ERP_DB=/www/wwwroot/zr-aicoding/backend/erp.db
8D_PROD_ALLOW_BRIDGE=0
```

`docker-compose.prod.yml` / `deploy/install.sh` 已写死 `8D_ENV=prod`、`8D_PROD_ALLOW_BRIDGE=0`。  
同机部署端口与步骤见 [`deploy/DEPLOY.md`](../deploy/DEPLOY.md)（API `127.0.0.1:18801`，勿抢品质分析 `18765/18780`）。

本机只想读生产库、仍免鉴权开发：只改 `8D_ENV=prod`，保持 `APP_ENV=dev`。

## 数据来源映射（zr erp.db → 8D）

| 8D 所需 | zr 表 / 字段 | 适配逻辑（`zr_erp_mes.py`） |
|---------|--------------|------------------------------|
| 客诉 / 历史案例 | `customer_complaints` | 主客诉 + 同料号历史；按异常关键词优选 |
| 物料 / 客户 | `products` / 客诉客户字段 | `item_info` |
| WIP | `wip_snapshots` + `production_lines` | D3 在制 |
| 发生工序 | 客诉扩展列 → 品质异常/缺陷 → 检验 | 跨表补齐 |
| 不良类型 | `defect_type_detail` / 品质细类 | 覆盖粗分类 |
| 不良数量 | 缺陷明细合计 / `affected_qty` | `defect_stats` |
| 不良率 | 客诉 `defect_rate` / 检验 NG 比 | 正式值优先 |
| 异常批次 | `occurrence_lot` / 检验 `batch_no` | D2/D3 追溯 |
| 处理人 / D1 | `handler` / `assigned_to` | 有则写入组员 |
| 设备 / 班次 / 参数 / 首件 | `equipment` + 检验明细 + 工单 | `batch_trace`（`has_data` 时供 D4 `[MES:…]`） |

## 字段缺口对照（旧 CIMOM vs zr）

| 企业级 8D 字段 | 旧 CIMOM | zr 现状（本地已补） |
|----------------|----------|---------------------|
| 发生/责任工序 | `CEXCEP/CDUTY_PROCESS` | 客诉扩展列 + 品质/检验 |
| 不良率 | `CBAD_RATIO` | 客诉 `defect_rate` + 检验估算 |
| 异常批次 LOT | 客诉/WS_LOG | `occurrence_lot` / `batch_no` |
| 不良细类 | `CBAD_TYPE` | `defect_type_detail` + 品质表 |
| 料号一致性 | 统一料号 | 本地已对齐厂内码；正式库需同步 |

## MES 补齐清单

### P0 — 本地 `erp.db` 已落地（2026-11-26）

备份：`pythonProject_zr_aicoding/backend/erp.db.bak_8d_mes`

| 项 | 状态 | 说明 |
|----|------|------|
| 统一料号 | ✅ | 客诉/缺陷/检验/产品对齐 `PCB-2024-A`、`PCB-A100` 等 |
| 客诉扩展列 | ✅ | `occurrence_process/duty_process/defect_rate/occurrence_lot/defect_type_detail` |
| 异常绑定料号 | ✅ | `quality_anomalies.product_code` + `batch_no/defect_rate/problem_description` |
| 真实问题描述 | ✅ | 去掉「演示客诉」占位 |
| 蚀刻/线路样本 | ✅ | 异常#7–9 + 缺陷明细 + IPQC NG |
| 检验缺陷类型 | ✅ | `quality_inspection_records.defect_type` |
| 工序主数据 | ✅ | `TBL_BD_PROCESS` 增加「蚀刻」 |
| 现场追溯 P0 | ✅ | 仅 A/B：设备编号、班次、首件/IPQC、关键参数实测 → `batch_trace` |

**主联调料号**：
- `PCB-2024-A`（蚀刻/线路缺口，LOT=`WO2261120-ETCH-001`，设备 `EQ-ETCH-01`）
- `PCB-2024-B`（钻孔偏位，LOT=`WO2261118-DRILL-001`，设备 `EQ-DRILL-01`）

**现场侧补数范围（谨慎，2026-11-26）**：只动演示料号 A/B；备份 `erp.db.bak_before_field_trace`。  
含：`EQ-ETCH-01` / `EQ-DRILL-01`、产线 `LINE-ETCH-1`/`LINE-DRILL-1`、IPQC/X-RAY/首件检验项、对应工单备注挂设备。

### P1 — 仍建议在 zr 业务侧长期治理

1. **D1 组织**：工序/角色 → 责任人主数据（品质经理、工艺、设备）。
2. **生产库同步**：将 DDL + 样本策略同步到正式 `/www/wwwroot/zr-aicoding/backend/erp.db`。
3. **料号治理**：新建客诉/检验强制选 `products.product_code`。
4. **报工参数主数据**：正式环境用真实 WS_LOG/点检表替代演示检验明细。

### 已执行 DDL

```sql
ALTER TABLE customer_complaints ADD COLUMN occurrence_process TEXT;
ALTER TABLE customer_complaints ADD COLUMN duty_process TEXT;
ALTER TABLE customer_complaints ADD COLUMN defect_rate REAL;
ALTER TABLE customer_complaints ADD COLUMN occurrence_lot TEXT;
ALTER TABLE customer_complaints ADD COLUMN defect_type_detail TEXT;

ALTER TABLE quality_anomalies ADD COLUMN product_code TEXT;
ALTER TABLE quality_anomalies ADD COLUMN batch_no TEXT;
ALTER TABLE quality_anomalies ADD COLUMN defect_rate REAL;
ALTER TABLE quality_anomalies ADD COLUMN problem_description TEXT;

ALTER TABLE quality_inspection_records ADD COLUMN defect_type TEXT;
```

## 联调自检

```bash
curl -s 'http://127.0.0.1:8001/api/mes/part-data-bundle?part_no=PCB-2024-A&abnormal_reason=蚀刻线路缺口' | head
```

期望：`occurrence_process=蚀刻`，`defect_rate`/`occurrence_lot` 非空，`data_sources` 含客诉 + 品质异常/检验。
