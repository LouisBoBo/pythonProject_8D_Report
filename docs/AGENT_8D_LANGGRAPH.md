# LangGraph + DeepAgents 企业级 8D 编排

> 对齐 Dify Loop 语义；业务规则仍以 `dify/code_nodes` 为单一真相源。  
> **目标是流程标准化**（任意料号/异常可走同一闭环），不是把某一份报告抠到及格线。

## 标准化交付物（每条异常都必须满足）

| 环节 | 标准要求 | 权威来源 |
|------|----------|----------|
| 业务事实 | 料号/客户/工序/批次/不良率/数量/WIP/D1 可追溯 | **MES**（`mes_adapter`） |
| 根因知识 | 命中则注入；未命中不编造 | **FMEA 图谱** |
| 体系层 | SOP/CP/PFMEA/CCP 话术与 4M1E | **`d4_defect_rules.yaml`** |
| D3 围堵 | 有 WIP → 主责/后道/前道分条；无 WIP → 主责隔离 + 后道清点 + 前道冻结 + 出货/客户 | `d3_containment_builder` |
| 证据标注 | `[MES:…]` / `[图谱:…]` / `[规则:…]` / `[待现场确认:…]` | parse / build_d4 |
| 多轮闭环 | Generate → Evaluate → Revise；合格≥85 或达 `max_agent_rounds` | LangGraph Loop |
| 定稿门禁 | 合格输出；近线草稿可「待审核」；禁止因单节点异常整轮变 0 分 | finalize / parse 容错 |

单案演示数据（如某料号蚀刻样本）只用于联调 MES，**不得**写进控制面分支。

## 数据源铁律

| 内容 | 权威来源 | 注入节点 |
|------|----------|----------|
| 客诉 / 料号 / 客户 / 工序 / 数量 / WIP / D1 | **MES/ERP** | `fetch_mes` → `parse_data_bundle` |
| 缺陷根因 / 对策知识 | **FMEA 知识图谱** | `enrich_fmea_graph` |
| D4 why / D5 骨架 | 图谱 4M1E 分层 + 规则库体系层 | `build_d4_context` |
| D1–D8 润色 / 评分 | Writer / Evaluator（只读，禁止编造） | Loop |

## 标准链路

```
MES(data-bundle)
 → parse_data_bundle          # D1–D3 业务映射（通用）
 → enrich_fmea_graph          # 缺陷根因检索
 → build_d4_context           # 图谱按 机/法/料 分层 + 规则骨架
 → Loop[ compose → Writer → parse_8d → Evaluator → revise ]
 → finalize
```

- **LangGraph**：控制面（确定性）  
- **DeepAgents**：仅 Writer / Evaluator  
- **引擎开关**：`8D_ENGINE=langgraph|dify`（默认 `langgraph`）

## 配置

| 变量 | 说明 |
|------|------|
| `8D_ENGINE` | `langgraph`（默认）或 `dify` |
| `MES_SOURCE` | `zr_sqlite` / `cimom` / `mock` |
| `FMEA_GRAPH_BASE_URL` | 默认 `http://175.178.238.31` |
| `FMEA_GRAPH_ENABLED` | 默认 `true` |
| `LLM_API_BASE` / `LLM_API_KEY` | OpenAI 兼容；空 Key 则 stub |
| `MAX_AGENT_ROUNDS` | 最大轮次，默认 5 |

## API

- `POST /api/v1/reports/quick-generate` — 生成并落库（近线草稿可落「待审核」）
- `POST /api/v1/reports/agent-run-preview` — 试跑；未合格也返回草稿 JSON
- 测试台：`http://127.0.0.1:8001/ui/`

## 代码入口

- 包：`backend/app/agent_8d/`
- 运行：`app.agent_8d.run_8d(part_no, abnormal_reason)`
- 图谱：`backend/app/services/fmea_graph_client.py`
- MES 字段约定：`docs/ZR_DB_对接.md`
