# A 类真短板本地调试 — #14 / #17

> 时间：2026-06-24 | 模式：L1 mock + 规则骨架定稿

## 改动摘要

| 文件 | 改动 |
|------|------|
| `backend/app/services/batch30_mock.py` | #14/#17 等 MES Mock（75% 不良率、4200 出货、WIP、客户） |
| `parse_data_bundle.py` | D3 过孔/VIA 加严检；板厚复测围堵；工序推断 |
| `d4_defect_rules.yaml` | `mask_exposed_copper` / `board_thickness_oversize` why_seed 补全 4 层 |

## #14 过孔掉油（mask_exposed_copper）

| 项 | 修复前 | 修复后 |
|----|--------|--------|
| 不良率 | 0.00% | **75.00%** |
| 工序 | 待确认 | **一次阻焊** |
| D3 条数 | 2 | **5**（含 WIP/出货分开 + 过孔AVI加严 + 通知比亚迪） |
| D4 现象 | 缺数量 | 含 3150PNL / 75% |

## #17 板厚不合格（board_thickness_oversize）

| 项 | 修复前 | 修复后 |
|----|--------|--------|
| 不良率 | 0.00% | **55.30%** |
| 工序 | 待确认 | **压合** |
| D3 条数 | 2 | **4–5**（含 WIP 全检 + 板厚复测 + 通知客户） |
| D4 L1 | 占位 | 板厚/EQ 专用 why |

## #17 根因修正（v198）

**问题**：MES 客诉含「PP混料」，但用户输入「板厚不合格」→ 误匹配 `board_thickness_oversize` → D4/D5 与 D2 脱节（评估 72.9）。

**修复**：
- `lamination_pp_error` 增加关键词 `PP混料`/`PP混`
- `build_d4_context`：MES 含物料根因时优先 `lamination_pp_error`（+25 分 boost）
- Mock #17 客诉原文对齐真实 MES

**本地验证**：primary rule = `lamination_pp_error`，D5-L2 含 MES/扫码互锁，D6-L2 含防错拦截测试。

## v199 YAML 补强（84.2→目标≥85）

- D5-L2：MES/条码扫码与工单 PP 互锁（不匹配锁机）
- D6-L2：模拟错误 PP 投料防错拦截测试
- D4 L2/L4、four_m1e 同步扫码/CCP 表述

## 下一步（须 Dify 同步后）

```bash
python3 scripts/batch_run_8d.py --tier fix --dify-only --confirm-dify-sync \
  --out docs/batch_results/batch_fix_ab_v197.md
```

同步：`parse_data_bundle.py`、`build_d4_context.dify.py`、发布 Workflow。

看 `evaluation_json` 中 D3/D4 的 `issues`，目标 #14 ≥85、#17 ≥85。
