from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.models.report import GenerationLog, Report, ReportVersion
from app.schemas.mes import MesComplaintDetail, MesContext, MesPartDataBundle
from app.schemas.report import ReportContent, ReportMeta


def apply_d1_team(content: ReportContent, mes_adapter) -> ReportContent:
    """D1 成立团队由 MES（当前 Mock）按料号拉取，不由 LLM 覆盖。"""
    part_no = content.meta.part_no.strip()
    if not part_no:
        return content
    team = mes_adapter.fetch_d1_team(part_no)
    content.d1_team.content = team.content
    return content


def build_prefill_from_mes(complaint: MesComplaintDetail, mes_adapter=None) -> ReportContent:
    part_no = complaint.part_no or ""
    defect_rate = complaint.defect_rate
    rate_text = f"{defect_rate:.2f}%" if defect_rate is not None else "0.00%"
    main_defect = complaint.problem_desc or "待确认"
    customer = complaint.customer_name or complaint.customer_code or ""
    affected = (
        str(int(complaint.defect_quantity))
        if complaint.defect_quantity is not None
        else "见追溯报告"
    )

    summary = (
        f"料号{part_no}出现品质异常，报废率{rate_text}，主要不良：{main_defect}"
        if part_no
        else f"品质异常，报废率{rate_text}，主要不良：{main_defect}"
    )

    content = ReportContent(
        meta=ReportMeta(
            part_no=part_no,
            customer=customer,
            status="进行中",
            summary=summary,
            mes_complaint_id=complaint.id,
            c8d_number=complaint.c8d_number or "",
        ),
        d2_problem={
            "product": f"料号：{part_no}" if part_no else "",
            "phenomenon": f"报废率{rate_text}，主要不良项目：{main_defect}",
            "discovery_process": complaint.occurrence_process or "",
            "affected_qty": affected,
        },
    )
    if mes_adapter:
        apply_d1_team(content, mes_adapter)
    return content


def build_prefill_from_bundle(bundle: MesPartDataBundle, mes_adapter=None) -> ReportContent:
    """根据料号+异常原因及 MES 数据包预填 meta 与 D2。"""
    part_no = bundle.part_no
    abnormal_reason = bundle.abnormal_reason
    primary = bundle.primary_complaint
    item = bundle.item_info
    stats = bundle.defect_stats

    rate_text = stats.avg_defect_rate or "0.00%"
    if primary and primary.defect_rate is not None:
        rate_text = f"{primary.defect_rate:.2f}%"

    customer = ""
    if item and item.customer_name:
        customer = item.customer_name
    elif primary:
        customer = primary.customer_name or primary.customer_code or ""

    discovery = stats.recent_process or (primary.occurrence_process if primary else "")
    affected = stats.total_defect_qty or (
        str(int(primary.defect_quantity))
        if primary and primary.defect_quantity is not None
        else "见追溯报告"
    )

    summary = f"料号{part_no}出现品质异常，报废率{rate_text}，主要不良：{abnormal_reason}"

    content = ReportContent(
        meta=ReportMeta(
            part_no=part_no,
            customer=customer,
            status="进行中",
            summary=summary,
            abnormal_reason=abnormal_reason,
            mes_complaint_id=primary.id if primary else None,
            c8d_number=primary.c8d_number if primary else "",
        ),
        d2_problem={
            "product": f"料号：{part_no}",
            "phenomenon": f"报废率{rate_text}，主要不良项目：{abnormal_reason}",
            "discovery_process": discovery,
            "affected_qty": affected,
        },
    )
    if mes_adapter:
        apply_d1_team(content, mes_adapter)
    return content


def mes_context_from_complaint(complaint: MesComplaintDetail) -> MesContext:
    rate = f"{complaint.defect_rate:.2f}%" if complaint.defect_rate is not None else ""
    qty = (
        str(int(complaint.defect_quantity))
        if complaint.defect_quantity is not None
        else ""
    )
    complaint_date = (
        complaint.complaint_date.date().isoformat()
        if complaint.complaint_date
        else ""
    )
    return MesContext(
        complaint_id=complaint.id,
        c8d_number=complaint.c8d_number or "",
        part_no=complaint.part_no or "",
        customer_code=complaint.customer_code or "",
        customer_name=complaint.customer_name or "",
        defect_rate=rate,
        defect_quantity=qty,
        defect_type=complaint.defect_type or "",
        excep_process=complaint.excep_process or "",
        duty_process=complaint.duty_process or "",
        occurrence_process=complaint.occurrence_process or "",
        outflow_process=complaint.outflow_process or "",
        product_stage=str(complaint.product_stage or ""),
        problem_desc=complaint.problem_desc or "",
        complaint_date=complaint_date,
        handling_method=complaint.handling_method or "",
        responsible_unit=complaint.responsible_unit or "",
    )


def mes_context_from_bundle(bundle: MesPartDataBundle) -> MesContext:
    """将 MES 数据包转为 Dify 工作流上下文。"""
    primary = bundle.primary_complaint
    base = mes_context_from_complaint(primary) if primary else MesContext(part_no=bundle.part_no)

    base.abnormal_reason = bundle.abnormal_reason
    base.part_no = bundle.part_no
    base.problem_desc = bundle.abnormal_reason or base.problem_desc

    if bundle.defect_stats.avg_defect_rate:
        base.defect_rate = bundle.defect_stats.avg_defect_rate
    if bundle.defect_stats.total_defect_qty:
        base.defect_quantity = bundle.defect_stats.total_defect_qty
    if bundle.defect_stats.recent_process:
        base.occurrence_process = bundle.defect_stats.recent_process

    if bundle.item_info:
        base.item_info = bundle.item_info.model_dump()
        if bundle.item_info.customer_name:
            base.customer_name = bundle.item_info.customer_name

    base.historical_cases = [h.model_dump() for h in bundle.historical_complaints]
    base.defect_stats = bundle.defect_stats.model_dump()
    base.data_sources = bundle.data_sources

    return base


def resolve_mes_context(content: ReportContent, mes_adapter) -> MesContext:
    """生成时解析 MES 上下文：优先按料号+异常原因拉取最新数据包。"""
    if content.meta.part_no and content.meta.abnormal_reason:
        bundle = mes_adapter.fetch_part_data_bundle(
            content.meta.part_no,
            content.meta.abnormal_reason,
        )
        return mes_context_from_bundle(bundle)
    if content.meta.mes_complaint_id:
        complaint = mes_adapter.get_complaint(content.meta.mes_complaint_id)
        if complaint:
            return mes_context_from_complaint(complaint)
    raise ValueError("缺少料号/异常原因或 MES 客诉关联，无法获取数据支撑")


def create_report(db: Session, content: ReportContent) -> Report:
    report = Report(content=content.model_dump(mode="json"))
    db.add(report)
    db.flush()
    content.meta.report_id = report.id
    report.content = content.model_dump(mode="json")
    db.add(ReportVersion(report_id=report.id, content=report.content, note="create"))
    db.commit()
    db.refresh(report)
    return report


def list_reports(db: Session, *, skip: int = 0, limit: int = 50) -> list[Report]:
    return (
        db.query(Report)
        .order_by(Report.updated_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )


def get_report(db: Session, report_id: UUID) -> Report | None:
    return db.query(Report).filter(Report.id == report_id).first()


def update_report(db: Session, report: Report, content: ReportContent, note: str = "save") -> Report:
    from datetime import datetime, timezone

    content.meta.report_id = report.id
    report.content = content.model_dump(mode="json")
    report.updated_at = datetime.now(timezone.utc)
    db.add(ReportVersion(report_id=report.id, content=report.content, note=note))
    db.commit()
    db.refresh(report)
    return report


def log_generation(
    db: Session,
    report_id: UUID,
    action: str,
    section: str | None,
    success: bool,
    error_message: str | None = None,
) -> GenerationLog:
    log = GenerationLog(
        report_id=report_id,
        action=action,
        section=section,
        success=success,
        error_message=error_message,
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return log
