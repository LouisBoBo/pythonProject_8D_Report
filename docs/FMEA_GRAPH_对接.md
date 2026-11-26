# 缺陷知识库 · FMEA 知识图谱对接

门户：http://175.178.238.31/（PCB 不良缺陷知识图谱）  
API 文档：http://175.178.238.31/docs  

## 能力

| 图谱 API | 本系统用法 |
|----------|------------|
| `GET /api/graph/defects` | 缺陷名列表 + 模糊匹配缓存 |
| `GET /api/defect/query?name=` | 根因 / 对策 / 工序 |
| `GET /api/process/query?name=` | 工序 → 关联缺陷 |
| `GET /api/graph/subgraph` | 子图（前端/排障） |

## 配置

```env
FMEA_GRAPH_BASE_URL=http://175.178.238.31
FMEA_GRAPH_ENABLED=true
FMEA_GRAPH_TIMEOUT_SECONDS=15
```

## 注入路径

1. **LangGraph**：`parse_data_bundle` → `enrich_fmea_graph` → `build_d4_context`  
   - 写入 `mes_context.fmea_graph` 与 `similar_cases(source=fmea_graph)`  
   - D4 brief 含图谱根因参考（`case_reference_hint` / why_seed evidence `[图谱:…]`）
2. **MES data-bundle / d4-context**：`attach_similar_cases` + `enrich_mes_context_with_fmea_graph`
3. **HTTP**：  
   - `GET /api/v1/kb/fmea-graph/resolve?abnormal_reason=`  
   - `GET /api/v1/kb/fmea-graph/defects`  
   - `GET /api/v1/kb/fmea-graph/defect?name=`  
   - `GET /api/v1/kb/fmea-graph/process?name=`

## 匹配策略

1. 从长异常说明抽取短语（线路缺口 / 开路 / 蚀刻过度…）  
2. 别名表（如「线路缺口」→「蚀刻过度」，「钉床压伤」→「压伤板面」）  
3. 精确 / 包含 / 分词重叠打分；**拒绝弱 bigram 误配**（阈值 ≥0.65）  
4. 缺口/过蚀优先「蚀刻过度」，残铜/欠蚀优先「蚀刻不净」  
5. 取最高分调用 `defect/query`，写入 `root_causes` / `countermeasures`

## 在 8D 中的权威性

- **缺陷根因**：图谱命中后，`build_d4_context` 将 `root_causes` **前置注入** `why_chain_seed`，骨架 D4 证据标 `[图谱:缺陷名]`  
- **对策**：图谱 `countermeasures` 注入 `fmea_d5_items`，优先进入 D5 骨架  
- **业务事实**：仍只来自 MES/ERP（D1–D3）；规则库仅补 SOP/PFMEA 等体系层  
- LLM **可润色不可编造**；评审在图谱已命中时检查 D4 是否引用图谱
