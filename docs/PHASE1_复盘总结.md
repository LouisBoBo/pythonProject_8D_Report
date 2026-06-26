# 一期复盘总结（2026-06-25 结案）

> **状态：** 一期功能验收通过，进入运维/二期规划。  
> **主工作流：** Dify Loop（`PCB 8D 报告生成器` / `8d_report_generator_loop.yml`）  
> **批量基线：** [`batch_results/batch_30_loop_release.md`](batch_results/batch_30_loop_release.md)

---

## 1. 一期目标 vs 结果

| 目标 | 指标 | 结果 |
|------|------|------|
| 8D 自动生成 D1–D8 | parse 成功率 | **30/30** |
| 专业评估合格 | ≥85 分 | Loop 全量 **30/30**（v193 单轮 18/30） |
| 批量合格率 | ≥80%（24/30） | **100%**（评估偏宽，见 §4） |
| 智能体闭环 | R1 润色 → 评估 → R2 修订 | **已验收**（金样本 + 全量） |
| MES 接入 | Dify SQL 插件直连 CIMOM | FastAPI data-bundle 保留（Web/脚本） |

---

## 2. 架构（一期定稿）

```
开始(part_no, abnormal_reason, max_agent_rounds)
  → compose_mes_sql → SQL插件 → assemble → parse_data_bundle (D1/D2/D3)
  → build_d4_context (规则骨架 + report_skeleton)
  → [Loop] … → finalize → 结束
```

> **2026-06 更新：** Dify 改 SQL 直连，不再依赖 ngrok + HTTP data-bundle。详见 [`dify/MES_SQL_接线.md`](../dify/MES_SQL_接线.md)。

**职责分界：**

| 组件 | 职责 |
|------|------|
| 代码 | JSON 解析、骨架合并、R2 merge、D7/D8 冻结、Loop 状态、加权计分 |
| LLM | R1 润色、R2 按 brief 修订、八维专业评估 |
| 已移除 | `verdict_align`、`_apply_revision_patches`、parse 内抬分 hack |

---

## 3. 关键里程碑

| 日期 | 事项 |
|------|------|
| 06-22 | **D3 规则引擎专项验收**（六条 Golden ≥89.6，见 [`D3围堵专项复盘.md`](D3围堵专项复盘.md)） |
| 06-22 | Loop 金样本 #2 PAD 77→89 验收 |
| 06-24 | v193 单轮基线 18/30；测试金字塔 L1/L3/L4 |
| 06-25 | Dify API Key / ngrok BASE_URL 链路修通 |
| 06-25 | L3 抽检 5/5；**Loop 全量 30/30**（均分 88.63） |

---

## 4. 置信度与已知限制

**可信：**

- 工作流可稳定出报告（parse 30/30、eval_json 30/30）
- 规则库 + 骨架对强 MES 案质量高（#14/#17 等 A 类短板已救回）
- Loop 对弱骨架案有效（定位丝印 78→89 等）

**需知：**

- LLM 评估 R1 校准偏宽（均分 +3.4 vs v193）；9 条整 90.0 有模板感
- 多数案 R1 即过（~26s），Loop 修订参与约 6/30
- B 类边界案（#7 85.1）单次跑批可能波动

**一期发版口径（推荐）：**

- 功能：**系统可交付 8D 报告** ✅
- 分数：作参考，不以单次 30/30 等同现场审计

- ngrok + 本机 FastAPI 为一期过渡方案；**2026-06 已改 Dify SQL 直连**

---

## 5. 运维清单

### MES SQL 接入（2026-06 完成）

- `compose_mes_sql.py` + `assemble_mes_bundle.py` + rookie_text2data
- 金样本 `A36P04K18871A0` / PAD位偏移 已验证
- FastAPI `/mes/data-bundle` **保留**（Web、批量脚本）
- 接线：[`dify/MES_SQL_接线.md`](../dify/MES_SQL_接线.md)

### Dify 同步（改代码/Prompt 后）

1. `compose_mes_sql.py` / `assemble_mes_bundle.py`（MES SQL 路径）
2. `python3 scripts/build_dify_workflow_yaml.py`
3. `parse_data_bundle.dify.py` · `build_d4_context.dify.py` · `parse_8d_json.dify.py`（含内联 `d3_containment_builder`）
4. `parse_evaluation_json.py`
5. `compose_llm_prompt.py` / `prepare_revision_brief.py` / `agent_update_loop_state.py` / `finalize_agent_output.py`
6. LLM Prompt：`system_pcb_8d.md`、`system_evaluate_8d.md`、`evaluate_report.md`
7. 粘贴 `.dify.py` 至对应节点；**发布** workflow
8. `.env` 的 `DIFY_8D_API_KEY` 与 Dify App API Key 一致

### 日常测试

```bash
# L1 改代码后 (~10s)
python3 scripts/batch_run_8d.py --limit 30 --mock --force --out docs/batch_results/batch_30_local_baseline.md

# L3 改 Loop/parse 后 (~5min)
python3 scripts/batch_run_8d.py --tier l3 --dify-only --confirm-dify-sync --out docs/batch_results/batch_l3_loop_spot.md
```

### 跑批前环境

- Dify 工作流：SQL 插件连 MES（见 MES_SQL_接线）
- 本地脚本探活（可选）：`uvicorn` + `curl /mes/data-bundle`

---

## 6. 二期 backlog（未做，勿在一期 scope）

| 项 | 说明 |
|----|------|
| FastAPI 上内网服务器 | Web 前端部署（Dify 已不依赖） |
| 评估 Prompt 收紧 | 禁止多节全 9.0；`[待现场确认]` 上限 |
| B 类 10 条复跑中位数 | 稳定性验证 |
| HTTP 节点 Query 中文 URL 编码 | ~~Dify 已改 SQL 直连，可关闭~~ |
| `#19` 规则别名 | L1 规则匹配 29/30 |
| Web 前端与 Dify Loop 对接 | 产品化 |

---

## 7. 文档索引

| 文档 | 用途 |
|------|------|
| [`D3围堵专项复盘.md`](D3围堵专项复盘.md) | **D3 Golden + 同步清单** |
| [`8D批量测试用例.md`](8D批量测试用例.md) | 30 条用例、跑批命令 |
| [`DIFY_LOOP_绑定核对单.md`](DIFY_LOOP_绑定核对单.md) | Loop 绑定验收 |
| [`batch_results/batch_30_loop_release.md`](batch_results/batch_30_loop_release.md) | **一期 Loop 全量基线** |
| [`batch_results/batch_30_v193.md`](batch_results/batch_30_v193.md) | 单轮对照基线 |
| [`batch_results/loop_golden_sample.md`](batch_results/loop_golden_sample.md) | 金样本 trace |
| [`dify/MES_SQL_接线.md`](../dify/MES_SQL_接线.md) | **Dify MES SQL 接线（当前生产）** |
| [`dify/code_nodes/README.md`](../dify/code_nodes/README.md) | 节点 IO |

---

## 8. 已清理的一期中间产物

以下文件已从仓库删除（结论已并入本文与 `batch_30_loop_release.md`）：

- 发版前多次试跑报告（`batch_20260624_*`、`batch_30_phase1_*`、`batch_30_v195_*`、`batch_20260626_*`、`batch_5_process_smoke.md` 等）
- A/B 类调试批（`batch_fix_ab_*`）
- 旧导出日志（`export_passed_log.txt`、`passed_8d_full_report.md`）
- 废弃 Prompt `dify/prompts/generate_revise.md`（已由 `compose_llm_prompt.py` 替代）

**保留：** v193 基线、loop_release、L3 spot、L1 baseline、金样本、`reports_json/` 样例。
