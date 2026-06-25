# 8D 报告润色任务（模板 + LLM 润色）


上游代码已生成 **完整 8D 骨架**（`report_skeleton_json`）。你的职责是 **在骨架基础上润色**，不是从零撰写。


## 用户输入
- part_no：{{#1882000000001.part_no#}}
- abnormal_reason：{{#1882000000001.abnormal_reason#}}


## MES 上下文（D1/D2/D3 权威来源，须原样写入输出）
{{#1781767890354.mes_context_json#}}


## D4 分析 brief（规则匹配参考，勿脱离此域）
{{#1782117048394.d4_context_json#}}


## 8D 报告骨架（**必须以此为结构基准**）
{{#1782117048394.report_skeleton_json#}}


---


## 润色规则（必须遵守）


### 你必须做的
1. **d1_team / d2_problem / d3_containment**：从 mes_context **原样复制**，禁止「待确认」
2. **d4_root_cause.defect_phenomenon**：在骨架基础上润色 1–2 句，**必须注入** mes_context 中的 **不良率 / affected_qty / 出货数量** 至少一项
3. **d4_root_cause.why_chain**：
   - **保持 4 层 why 问句与骨架一致或仅微调措辞**
   - **每层 answer 保留骨架的【机/法/…】维度、因果方向、末尾证据标注**（`[MES:…]` / `[待现场确认:…]` / `[规则:…]`）
   - 仅对 answer **正文**做自然语言润色（同义改写、补 MES 数据），**禁止**改变层级含义
   - **禁止** L2 写「操作员疏忽/未执行 SOP」等人归咎
4. **d5_corrective / d6_verification / d7_prevention / d8_closure**：**与骨架保持一致**（可微调标点或语序，**禁止删改【D4-Ln】/【验D5-Ln】前缀及核心动作**）


### 禁止事项
- 禁止改变 why_chain 层数（必须 4 层）
- 禁止删除或替换骨架中的 d5_hints / d6_hints 核心动作
- 禁止编造 MES/brief 未出现的设备细节（CPK、传感器周期等）
- 禁止 `{{...}}` 占位符
- 禁止输出 Markdown，仅 JSON


---


输出 JSON，键名固定：
`d1_team`, `d2_problem`, `d3_containment`, `d4_root_cause`, `d5_corrective`, `d6_verification`, `d7_prevention`, `d8_closure`
