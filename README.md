# PCB 品质 8D 报告生成系统

基于 **Vue3 + FastAPI + LangGraph/DeepAgents（默认）/ Dify（可回退）+ MES** 的 PCB 品质 8D 报告自动生成与编辑系统。

**项目总体方案（领导汇报）：** [`docs/项目总方案.md`](docs/项目总方案.md)  
**技术落地细则（研发）：** [`docs/技术落地方案.md`](docs/技术落地方案.md)  
**LangGraph 编排：** [`docs/AGENT_8D_LANGGRAPH.md`](docs/AGENT_8D_LANGGRAPH.md)  
**缺陷知识图谱：** [`docs/FMEA_GRAPH_对接.md`](docs/FMEA_GRAPH_对接.md)（http://175.178.238.31/）  
**zr 数据库对接：** [`docs/ZR_DB_对接.md`](docs/ZR_DB_对接.md)（测试/生产对齐 `pythonProject_zr_aicoding`）  
**8D 定稿规范（D4–D8）：** [`docs/8D定稿规范.md`](docs/8D定稿规范.md)  
**批量测试用例（MES 真实料号）：** [`docs/8D批量测试用例.md`](docs/8D批量测试用例.md)  
**一期复盘（2026-06-25）：** [`docs/PHASE1_复盘总结.md`](docs/PHASE1_复盘总结.md)  
**企业级规范（安全/性能）：** [`docs/企业级开发规范.md`](docs/企业级开发规范.md)  
**安全清单：** [`docs/SECURITY.md`](docs/SECURITY.md)

## 架构概要

```
用户输入料号+异常说明
    → LangGraph（默认，8D_ENGINE=langgraph）：
        mes_adapter → parse_data_bundle（D1/D2/D3）→ build_d4_context
        → Loop[ compose → DeepAgent Writer → parse_8d_json
                 → DeepAgent Evaluator → prepare_revision → Assign 状态 ]
        → finalize（仅合格输出 report_json）
    → 或 Dify Loop（8D_ENGINE=dify 回退）
    → FastAPI 存报告 / Web 编辑 / Word 导出
```

- **MES 数据（Dify）：** `compose_mes_sql` + rookie_text2data 直连 CIMOM，见 [`dify/MES_SQL_接线.md`](dify/MES_SQL_接线.md)
- **MES 数据（Web/脚本）：** `GET /mes/data-bundle`（FastAPI 保留）
- **D1/D2/D3：** `parse_data_bundle.py` 代码映射，不经过 LLM
- **D4 brief：** `build_d4_context` + `d4_defect_rules.yaml`（v1.9.5）
- **D4–D8 定稿：** LLM 润色/修订 + `parse_8d_json.py` 骨架合并（见 [`docs/8D定稿规范.md`](docs/8D定稿规范.md)）
- **专业评估：** LLM 八维评分 + 章节加权（≥85 合格）；Loop 全量 30 条基线见 [`docs/batch_results/batch_30_loop_release.md`](docs/batch_results/batch_30_loop_release.md)

## 功能

- 输入料号 + 异常说明，一键生成 D1–D8
- Dify 工作流内 **SQL 插件直连 MES**（无需 FastAPI/ngrok）
- Web 分步表单编辑、自动保存、Word 导出
- 未配置 Dify API Key 时 Mock 兜底（本地演示）

## 快速开始

### 1. 环境准备

```bash
cp .env.example .env
```

### 2. Docker 启动（推荐）

```bash
docker compose up -d --build
```

- 前端: http://localhost:3000
- 后端: http://localhost:8000/docs

### 3. 本地开发

**后端：**

```bash
cd backend
pip install -r requirements.txt
export DATABASE_URL=sqlite:///./report8d_local.db
export MES_DB_HOST=192.168.49.10
export MES_DB_PORT=1433
export MES_DB_NAME=CIMOM_TEST
export MES_DB_USER=sa
export MES_DB_PASSWORD=你的密码
export MES_MOCK_MODE=false
export MES_READONLY=true
uvicorn app.main:app --reload --port 8000
```

macOS 连接 MES（推荐 FreeTDS，秒装；无需等 msodbcsql18 编译）：

```bash
brew install freetds
pip install pymssql
```

未检测到 Microsoft ODBC 驱动时，后端自动使用 `pymssql + FreeTDS` 连库。  
生产/Linux 也可安装 `msodbcsql18` 走 pyodbc（可选）。

**前端：**

```bash
cd frontend
npm install
npm run dev
```

### 4. Dify 工作流

见 [`dify/README.md`](dify/README.md)。

### 5. 生产部署（与品质分析同机）

**端口约定（勿抢 80/443 / 品质 18765·18780）：**

| 用途 | 地址 |
|------|------|
| 8D API | `127.0.0.1:18801` |
| 8D Nginx（可选） | `:18880` |

推荐 systemd（与品质系统一致）：

```bash
sudo bash deploy/install.sh /opt/pcb-8d
# 编辑 /opt/pcb-8d/.env 后
sudo systemctl restart pcb-8d
```

完整步骤与检查清单：[`deploy/DEPLOY.md`](deploy/DEPLOY.md) · [`deploy/SAFE_DEPLOY_CHECKLIST.md`](deploy/SAFE_DEPLOY_CHECKLIST.md)

Docker（可选，仅绑环回专用口）：

```bash
export POSTGRES_PASSWORD='强密码'
export API_KEY='至少16位随机字符串'
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

见 [`docs/企业级开发规范.md`](docs/企业级开发规范.md)。

### 6. 接入 Dify Docker 网络

```bash
DIFY_DOCKER_NETWORK=dify_default docker compose -f docker-compose.yml -f docker-compose.dify-network.yml up -d --build
```

## API

完整接口说明（作用、每个入参/出参）：[`docs/API.md`](docs/API.md)  
在线调试（仅非生产）：http://localhost:8000/docs

**鉴权：** 业务接口需请求头 `X-API-Key`（开发环境 `API_KEY` 为空时可免鉴权）。

| 分类 | 主要接口 |
|------|----------|
| 报告 | `POST /reports/quick-generate` 一键生成 · `GET/PATCH /reports/{id}` 读写 · `POST .../generate` 重生成 · `GET .../export/docx` 导出 |
| MES | `GET /mes/data-bundle` 数据包（含 D1 团队）· `GET /mes/complaints` 客诉检索 |
| 系统 | `GET /health` 健康检查 |
