"""一期案例库：结构化检索相似案例（MES 历史客诉 + 本系统 8D 报告），不走向量 RAG。"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from app.models.report import Report
from app.schemas.mes import MesHistoricalCase, MesSimilarCase

_TOKEN_SPLIT = re.compile(r"[\s,，、/]+")


def _similar_keyword(a: str, b: str) -> bool:
    a, b = (a or "").strip(), (b or "").strip()
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    return any(len(t) >= 2 and t in b for t in _TOKEN_SPLIT.split(a))


def _score_match(
    *,
    part_no: str,
    abnormal: str,
    process: str,
    case_part: str,
    case_phenomenon: str,
    case_process: str,
) -> tuple[int, list[str]]:
    score = 0
    reasons: list[str] = []
    if part_no and case_part and part_no.upper() == case_part.upper():
        score += 20
        reasons.append("同料号")
    if process and case_process and process in case_process:
        score += 10
        reasons.append("同工序")
    if abnormal and case_phenomenon and _similar_keyword(abnormal, case_phenomenon):
        score += 15
        reasons.append("关键词相似")
    return score, reasons


def _extract_d4_summary(content: dict) -> str:
    d4 = content.get("d4_root_cause") if isinstance(content.get("d4_root_cause"), dict) else {}
    chain = d4.get("why_chain") if isinstance(d4.get("why_chain"), list) else []
    for step in reversed(chain):
        if isinstance(step, dict):
            ans = str(step.get("answer") or "").strip()
            if ans and ans not in ("待进一步分析", "待现场确认"):
                return ans[:200]
    return str(d4.get("defect_phenomenon") or "").strip()[:200]


def _extract_d5_summary(content: dict) -> str:
    d5 = content.get("d5_corrective") if isinstance(content.get("d5_corrective"), dict) else {}
    items = d5.get("items") if isinstance(d5.get("items"), list) else []
    for item in items:
        text = str(item or "").strip()
        if text:
            return text[:200]
    return ""


def _case_from_mes_hist(h: MesHistoricalCase, part_no: str, abnormal: str, process: str) -> MesSimilarCase | None:
    score, reasons = _score_match(
        part_no=part_no,
        abnormal=abnormal,
        process=process,
        case_part=part_no,
        case_phenomenon=h.problem_desc,
        case_process=h.occurrence_process,
    )
    if score <= 0 and not h.problem_desc:
        return None
    if score <= 0 and len(reasons) == 0:
        # 同料号历史列表内默认保留较低相关条目
        score = 5
        reasons = ["同料号历史客诉"]
    return MesSimilarCase(
        source="mes",
        ref_id=h.c8d_number or "",
        part_no=part_no,
        occurrence_process=h.occurrence_process,
        phenomenon=h.problem_desc,
        root_cause_summary="",
        corrective_summary="",
        match_reason="+".join(reasons) if reasons else "同料号历史",
        complaint_date=h.complaint_date,
    )


def _case_from_report(report: Report, part_no: str, abnormal: str, process: str) -> MesSimilarCase | None:
    content = report.content if isinstance(report.content, dict) else {}
    meta = content.get("meta") if isinstance(content.get("meta"), dict) else {}
    d2 = content.get("d2_problem") if isinstance(content.get("d2_problem"), dict) else {}

    case_part = str(meta.get("part_no") or "").strip()
    case_phenomenon = str(meta.get("abnormal_reason") or d2.get("phenomenon") or "").strip()
    case_process = str(d2.get("discovery_process") or "").strip()

    score, reasons = _score_match(
        part_no=part_no,
        abnormal=abnormal,
        process=process,
        case_part=case_part,
        case_phenomenon=case_phenomenon,
        case_process=case_process,
    )
    if score <= 0:
        return None

    created = report.created_at.date().isoformat() if report.created_at else ""
    return MesSimilarCase(
        source="report",
        ref_id=str(meta.get("c8d_number") or report.id),
        part_no=case_part,
        occurrence_process=case_process,
        phenomenon=case_phenomenon,
        root_cause_summary=_extract_d4_summary(content),
        corrective_summary=_extract_d5_summary(content),
        match_reason="+".join(reasons),
        complaint_date=created,
    )


def search_similar_cases(
    db: Session | None,
    *,
    part_no: str,
    abnormal_reason: str = "",
    occurrence_process: str = "",
    mes_historical: list[MesHistoricalCase] | None = None,
    limit: int = 5,
) -> list[MesSimilarCase]:
    """检索相似案例：优先本系统 8D 报告（含 D4/D5），补充 MES 历史客诉。"""
    part_no = (part_no or "").strip()
    abnormal = (abnormal_reason or "").strip()
    process = (occurrence_process or "").strip()
    if not part_no:
        return []

    scored: list[tuple[int, MesSimilarCase]] = []
    seen_keys: set[str] = set()

    if db is not None:
        reports = (
            db.query(Report)
            .order_by(Report.updated_at.desc())
            .limit(300)
            .all()
        )
        for report in reports:
            case = _case_from_report(report, part_no, abnormal, process)
            if not case:
                continue
            key = f"report:{case.ref_id}:{case.phenomenon[:30]}"
            if key in seen_keys:
                continue
            seen_keys.add(key)
            score, _ = _score_match(
                part_no=part_no,
                abnormal=abnormal,
                process=process,
                case_part=case.part_no,
                case_phenomenon=case.phenomenon,
                case_process=case.occurrence_process,
            )
            scored.append((score, case))

    for h in mes_historical or []:
        case = _case_from_mes_hist(h, part_no, abnormal, process)
        if not case:
            continue
        key = f"mes:{case.ref_id}:{case.phenomenon[:30]}"
        if key in seen_keys:
            continue
        seen_keys.add(key)
        score, _ = _score_match(
            part_no=part_no,
            abnormal=abnormal,
            process=process,
            case_part=part_no,
            case_phenomenon=case.phenomenon,
            case_process=case.occurrence_process,
        )
        scored.append((max(score, 5), case))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [case for _, case in scored[:limit]]


def similar_cases_to_dicts(cases: list[MesSimilarCase]) -> list[dict[str, Any]]:
    return [c.model_dump() for c in cases]
