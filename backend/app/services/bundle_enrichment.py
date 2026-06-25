"""为 MES data-bundle / d4-context 附加一期结构化相似案例。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.schemas.mes import MesPartDataBundle
from app.services.case_library_service import search_similar_cases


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
    bundle.similar_cases = cases
    if cases and "case_library" not in bundle.data_sources:
        bundle.data_sources.append("case_library")
    return bundle
