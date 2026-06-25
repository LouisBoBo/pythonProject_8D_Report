# 8D 批量测试报告（前 30 条）

- 时间：2026-06-25 14:45:44
- 模式：L1本地基线(Mock)
- API：http://127.0.0.1:8000

| # | 料号 | 异常 | 期望规则 | 匹配规则 | 规则✓ | D3 | D4 | D5 | parse | **总分** | 合格 | 耗时 | 备注 |
|---|------|------|----------|----------|-------|-----|-----|-----|-------|--------|------|------|------|
| 1 | P04K02310A2 | 钉床压伤 | nail_bed_crush | nail_bed_crush | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.58s | 成功 |
| 2 | A36P04K18871A0 | PAD位偏移 | pad_offset | pad_offset | ✓ | 66.2 | 81.2 | 62.5 | ✓ | 68.7 | 不合格 | 0.27s | 成功 |
| 3 | A36P04K15500A0 | 钻孔漏钻 | drill_miss | drill_miss | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.22s | 成功 |
| 4 | A101P04K17796A0 | 钉床压伤 | nail_bed_crush | nail_bed_crush | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.22s | 成功；sentinel |
| 5 | A36P02K04591A0 | 钉床压伤ICPAD | nail_bed_crush | nail_bed_crush | ✓ | 66.2 | 81.2 | 62.5 | ✓ | 68.7 | 不合格 | 0.22s | 成功 |
| 6 | A36P04K05330A0 | 钉床压伤 | nail_bed_crush | nail_bed_crush | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.22s | 成功 |
| 7 | B12P06S07491A0 | 钉床压伤 | nail_bed_crush | nail_bed_crush | ✓ | 70.0 | 81.2 | 62.5 | ✓ | 69.0 | 不合格 | 0.23s | 成功；volatile |
| 8 | B62P08K19600A0 | BGA偏位 | pad_offset | pad_offset | ✓ | 66.2 | 81.2 | 62.5 | ✓ | 68.7 | 不合格 | 0.25s | 成功；volatile |
| 9 | A36P04I15495A0 | 批量曝光不良 | exposure_batch_defect | exposure_batch_defect | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.25s | 成功 |
| 10 | B99P04L17297A0 | 曝光曝反 | exposure_reverse | exposure_reverse | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.22s | 成功；volatile |
| 11 | A36P08K14767A0 | 显影不净 | develop_residue | develop_residue | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.23s | 成功；volatile |
| 12 | B79P04T13762A3 | 阻焊显影不净 | develop_residue | develop_residue | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.33s | 成功；sentinel |
| 13 | C10P04R17920A0 | 显影不净 | develop_residue | develop_residue | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.28s | 成功；sentinel |
| 14 | B60P04L11714A0 | 过孔掉油 | mask_exposed_copper | mask_exposed_copper | ✓ | 70.0 | 81.2 | 62.5 | ✓ | 69.0 | 不合格 | 0.32s | 成功；fix |
| 15 | B60P04L14877A0 | PP用错 | lamination_pp_error | lamination_pp_error | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.23s | 成功 |
| 16 | A101-1P04L20089A1 | 铜箔用错 | copper_foil_mismatch | copper_foil_mismatch | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.21s | 成功 |
| 17 | B16-1P06L15184A0 | 板厚不合格 | lamination_pp_error | lamination_pp_error | ✓ | 70.0 | 81.2 | 62.5 | ✓ | 69.0 | 不合格 | 0.22s | 成功；fix |
| 18 | B62P04I17400A0 | 树脂塞孔空洞 | resin_plug_defect | resin_plug_defect | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.21s | 成功 |
| 19 | H-A36P06L18812A0 | 树脂塞孔漏钻 | drill_miss | resin_plug_defect | ✗ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.22s | 成功 |
| 20 | B65P08T11733A0 | 漏树脂塞孔 | resin_plug_defect | resin_plug_defect | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.22s | 成功；volatile |
| 21 | B60S02L19079A0 | 槽孔漏锣 | routing_oversize | routing_oversize | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.21s | 成功 |
| 22 | B16P02L17968A0 | 槽孔偏大 | routing_oversize | routing_oversize | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.22s | 成功；volatile |
| 23 | B60-10P06T17653A0 | 孔披锋 | drill_burr | drill_burr | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.21s | 成功；volatile |
| 24 | B60P04L13755A0 | 固定位掉油上锡 | solder_mask_step_height | solder_mask_step_height | ✓ | 66.2 | 81.2 | 62.5 | ✓ | 68.7 | 不合格 | 0.23s | 成功 |
| 25 | A103S06L20643A0 | 字符漏印 | white_ink_missing | white_ink_missing | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.21s | 成功；volatile |
| 26 | B60P02L16877A1 | 周期错误 | silkscreen_cycle_error | silkscreen_cycle_error | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.22s | 成功 |
| 27 | A108-1P04K20094A0 | 蚀刻缺胶 | etch_resist_missing | etch_resist_missing | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.22s | 成功 |
| 28 | B62P06I19668A0 | AOI撞断线 | aoi_escape | aoi_escape | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.23s | 成功；volatile |
| 29 | A36P02I07706A0 | 菲林擦花 | film_imprint | film_imprint | ✓ | 70.0 | 81.2 | 62.5 | ✓ | 69.0 | 不合格 | 0.22s | 成功；volatile |
| 30 | B60S02L17718A0 | MI阻焊颜色做错 | mi_spec_error | mi_spec_error | ✓ | 62.5 | 81.2 | 62.5 | ✓ | 68.3 | 不合格 | 0.22s | 成功 |

**定稿通过：30/30** | **规则匹配：29/30** | **整体：29/30**

> **L1 本地基线**：stub LLM + 结构启发式评分，**不可与 Dify LLM 评估对比**。
> 门禁看 **定稿通过 + 规则匹配**；结构总分仅供 D3/D4/D5 相对参考。
> 发版合格线仍以 Dify LLM 评估为准（`--tier l3` 或全量 30 条）。