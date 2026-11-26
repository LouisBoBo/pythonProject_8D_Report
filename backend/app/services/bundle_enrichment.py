"""为 MES data-bundle / d4-context 附加一期结构化相似案例 + FMEA 图谱。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.schemas.mes import MesPartDataBundle, MesSimilarCase
from app.services.case_library_service import search_similar_cases
from app.services.fmea_graph_client import get_fmea_graph_client


def attach_similar_cases(
    bundle: MesPartDataBundle,
    db: Session | None,
    *,
    limit: int = 5,
) -> MesPartDataBundle:
    process = ""
    if bundle.primary_complaint:
        process = (
            bundle.primary_complaint.excep_process
            or bundle.primary_complaint.occurrence_process
            or bundle.primary_complaint.duty_process
            or ""
        )
    cases = search_similar_cases(
        db,
        part_no=bundle.part_no,
        abnormal_reason=bundle.abnormal_reason,
        occurrence_process=process,
        mes_historical=bundle.historical_complaints,
        limit=limit,
    )
    # FMEA 知识图谱（可与案例库并存）
    try:
        client = get_fmea_graph_client()
        if client.enabled and bundle.abnormal_reason:
            hit = client.resolve(bundle.abnormal_reason)
            kg_case = client.to_similar_case(hit)
            if kg_case:
                try:
                    cases = [MesSimilarCase.model_validate(kg_case)] + list(cases or [])
                except Exception:
                    # schema 字段不完全匹配时仍保留原 cases
                    pass
                if "fmea_graph" not in bundle.data_sources:
                    bundle.data_sources.append("fmea_graph")
    except Exception:
        pass

    bundle.similar_cases = cases[: max(limit, 5)]
    if cases and "case_library" not in bundle.data_sources:
        # 仅当存在非图谱案例时标记 case_library；图谱单独有 fmea_graph
        if any(getattr(c, "source", "") != "fmea_graph" for c in cases):
            bundle.data_sources.append("case_library")
    return bundle
