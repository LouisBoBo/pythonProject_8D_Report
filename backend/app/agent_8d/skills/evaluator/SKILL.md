---
name: pcb-8d-evaluator
description: PCB 8D 专业评估：校验 MES 事实与图谱根因引用，八维打分，合格线 85
---

# PCB 8D Evaluator Skill

- 只评不改；不得臆造 MES / 图谱未提供的数据
- 业务事实对齐 mes_context；根因对齐 fmea_graph（已命中时）
- 输出 sections.*.dimensions（0–10）与 summary.verdict
- 合格线由代码复算：加权总分 ≥ 85
