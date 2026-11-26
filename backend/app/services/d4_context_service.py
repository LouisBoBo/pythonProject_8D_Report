"""FastAPI：聚合 D4 根因分析上下文（复用 build_d4_context 逻辑）。"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from sqlalchemy.orm import Session

from app.schemas.mes import MesD4ContextBrief, MesD4ContextBundle, MesPartDataBundle
from app.services.bundle_enrichment import attach_similar_cases
from app.services.mes_adapter import mes_adapter
from app.services.report_service import mes_context_from_bundle

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_CODE_NODES = _PROJECT_ROOT / "dify" / "code_nodes"
_BUILD_D4_PATH = _CODE_NODES / "build_d4_context.py"


def _ensure_code_nodes_importable() -> None:
    path = str(_CODE_NODES)
    if path not in sys.path:
        sys.path.insert(0, path)


def _load_build_d4_module():
    _ensure_code_nodes_importable()
    spec = importlib.util.spec_from_file_location("build_d4_context", _BUILD_D4_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载 {_BUILD_D4_PATH}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_d4_rules_pack() -> dict:
    _ensure_code_nodes_importable()
    from d4_rules_loader import load_rules_pack  # noqa: WPS433

    return load_rules_pack()


def _mes_context_from_bundle(bundle: MesPartDataBundle) -> dict:
    mes_ctx = mes_context_from_bundle(bundle).model_dump()
    primary = bundle.primary_complaint
    if primary:
        mes_ctx["defect_type"] = primary.defect_type or ""
        mes_ctx["excep_process"] = primary.excep_process or ""
        mes_ctx["duty_process"] = primary.duty_process or ""
        mes_ctx["product_stage"] = str(primary.product_stage or "")
    mes_ctx["wip_status"] = (
        bundle.wip_status.model_dump() if bundle.wip_status else {"has_wip": False, "lines": []}
    )
    mes_ctx["shipment_quantity"] = bundle.shipment_quantity or ""
    if bundle.similar_cases:
        mes_ctx["similar_cases"] = [c.model_dump() for c in bundle.similar_cases]
    return mes_ctx


def fetch_d4_context_bundle(
    part_no: str,
    abnormal_reason: str = "",
    db: Session | None = None,
) -> MesD4ContextBundle:
    from app.services.fmea_graph_client import enrich_mes_context_with_fmea_graph

    bundle = mes_adapter.fetch_part_data_bundle(part_no, abnormal_reason)
    bundle = attach_similar_cases(bundle, db)
    mes_ctx = _mes_context_from_bundle(bundle)
    mes_ctx = enrich_mes_context_with_fmea_graph(mes_ctx)

    mod = _load_build_d4_module()
    brief = mod.build_d4_brief(mes_ctx)
    # Pydantic 忽略未知字段；显式保留 fmea_graph
    brief_data = {k: v for k, v in brief.items() if k in MesD4ContextBrief.model_fields}
    return MesD4ContextBundle(
        part_no=part_no,
        abnormal_reason=abnormal_reason,
        mes_context=mes_ctx,
        d4_context=MesD4ContextBrief(**brief_data),
    )
