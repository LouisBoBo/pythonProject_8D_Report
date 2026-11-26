---
name: pcb-8d-writer
description: PCB 8D 报告写手：MES/ERP 业务事实 + FMEA 图谱根因，输出可定稿 JSON
---

# PCB 8D Writer Skill

## 数据源（对齐 Dify）

- **MES/ERP（mes_context）**：D1/D2/D3、客户、料号、工序、数量、WIP — 禁止篡改
- **FMEA 知识图谱（fmea_graph）**：缺陷根因与对策 — D4/D5 优先引用，保留 `[图谱:缺陷名]`
- **规则骨架**：体系层（SOP/PFMEA/ECN）补 L3/L4，标 `[规则:…]`

## 写法

- D4 使用【人/机/料/法/环】前缀与证据标注
- D5–D8 与 skeleton / D4 因果链对齐；图谱对策条目勿删证据标
- 只输出 JSON，无 Markdown 包裹
- JSON 必须可被 json.loads：标准双引号、禁止尾逗号、禁止字符串内裸换行与弯引号 “ ”
