"""30 条批量测试用例的 MES Mock 覆盖（MES_MOCK_MODE 时生效）。

数据来源：docs/8D批量测试用例.md §1 / §3，使本地 L1 与 Dify 抽检的 MES 字段接近真实客诉。
"""

from __future__ import annotations

from typing import Any

# part_no -> 客诉/WIP 字段（合并进 MesComplaintDetail / WIP）
BATCH30_MOCK: dict[str, dict[str, Any]] = {
    "B60P04L11714A0": {
        "id": 20251044019,
        "c8d_number": "20251044019",
        "problem_desc": "过孔掉油",
        "occurrence_process": "一次阻焊",
        "excep_process": "一次阻焊",
        "defect_rate": 75.0,
        "defect_quantity": 3150.0,
        "shipment_quantity": 4200.0,
        "customer_name": "比亚迪",
        "has_wip": True,
        "wip_processes": ["一次阻焊", "FQC"],
    },
    "B16-1P06L15184A0": {
        "id": 20250940074,
        "c8d_number": "20250940074",
        "problem_desc": "板厚不合格，15184和15792 PP混料，实测板厚2.056mm（标准2.35±0.13mm）",
        "occurrence_process": "压合",
        "excep_process": "压合",
        "defect_rate": 55.3,
        "defect_quantity": 146.0,
        "customer_name": "百能信息",
        "has_wip": True,
        "wip_processes": ["压合", "阻焊"],
    },
    "B12P06S07491A0": {
        "problem_desc": "钉床压伤",
        "occurrence_process": "阻焊",
        "defect_rate": 6.44,
        "defect_quantity": 244.0,
        "shipment_quantity": 3783.0,
        "customer_name": "恩達科技",
        "has_wip": True,
        "wip_processes": ["阻焊"],
    },
    "A36P02I07706A0": {
        "problem_desc": "菲林擦花",
        "defect_rate": 9.71,
        "defect_quantity": 816.0,
        "shipment_quantity": 8400.0,
        "customer_name": "江西景旺",
        "has_wip": True,
        "wip_processes": ["外层线路"],
    },
}


def get_batch30_mock(part_no: str) -> dict[str, Any] | None:
    key = (part_no or "").strip()
    if not key:
        return None
    row = BATCH30_MOCK.get(key)
    if row:
        return dict(row)
    for k, v in BATCH30_MOCK.items():
        if k.lower() == key.lower():
            return dict(v)
    return None
