from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.report import (
    GenerateRequest,
    QuickGenerateRequest,
    ReportContent,
    ReportCreateRequest,
    ReportDetail,
    ReportSummary,
    ReportUpdateRequest,
)
from app.security import rate_limit_generate, verify_api_key
from app.services.dify_client import DifyClientError, dify_client
from app.services.export_service import export_report_docx
from app.services.mes_adapter import mes_adapter
from app.services.report_service import (
    apply_d1_team,
    build_prefill_from_bundle,
    build_prefill_from_mes,
    create_report,
    get_report,
    list_reports,
    log_generation,
    resolve_mes_context,
    update_report,
)

router = APIRouter(prefix="/reports", tags=["reports"], dependencies=[Depends(verify_api_key)])


@router.get(
    "",
    response_model=list[ReportSummary],
    summary="报告列表",
    description="获取全部 8D 报告摘要列表，按最后更新时间倒序排列。",
)
def api_list_reports(
    skip: int = Query(0, ge=0, description="跳过条数，用于分页"),
    limit: int = Query(50, ge=1, le=200, description="每页条数，最大 200"),
    db: Session = Depends(get_db),
) -> list[ReportSummary]:
    reports = list_reports(db, skip=skip, limit=limit)
    result = []
    for r in reports:
        content = ReportContent.model_validate(r.content)
        result.append(
            ReportSummary(
                id=r.id,
                part_no=content.meta.part_no,
                customer=content.meta.customer,
                status=content.meta.status,
                c8d_number=content.meta.c8d_number,
                summary=content.meta.summary,
                created_at=r.created_at,
                updated_at=r.updated_at,
            )
        )
    return result


@router.post(
    "/quick-generate",
    response_model=ReportDetail,
    status_code=201,
    summary="一键生成 8D 报告（主入口）",
    description=(
        "用户输入料号与异常原因：拉取 MES 数据包、预填 D1/D2，"
        "调用 Dify 工作流生成 D1–D8 全文并持久化为新报告。"
    ),
)
async def api_quick_generate(
    body: QuickGenerateRequest,
    db: Session = Depends(get_db),
    _: None = Depends(rate_limit_generate),
) -> ReportDetail:
    part_no = body.part_no.strip()
    abnormal_reason = body.abnormal_reason.strip()
    if not part_no:
        raise HTTPException(status_code=400, detail="料号不能为空")
    if not abnormal_reason:
        raise HTTPException(status_code=400, detail="异常原因不能为空")

    bundle = mes_adapter.fetch_part_data_bundle(part_no, abnormal_reason)
    content = build_prefill_from_bundle(bundle, mes_adapter)
    report = create_report(db, content)
    mes_context = resolve_mes_context(content, mes_adapter)

    try:
        current = ReportContent.model_validate(report.content)
        generated = await dify_client.run_workflow(
            action="generate_all",
            mes_context=mes_context,
            current_report=current,
            user_notes="",
            user=f"report-{report.id}",
        )
        merged = dify_client.merge_generated(current, generated)
        merged = apply_d1_team(merged, mes_adapter)
        report = update_report(db, report, merged, note="quick-generate")
        log_generation(db, report.id, "quick-generate", None, True)
    except DifyClientError as exc:
        log_generation(db, report.id, "quick-generate", None, False, str(exc))
        raise HTTPException(status_code=502, detail="报告生成服务暂时不可用，请稍后重试") from exc

    return ReportDetail(
        id=report.id,
        content=ReportContent.model_validate(report.content),
        created_at=report.created_at,
        updated_at=report.updated_at,
    )


@router.post(
    "",
    response_model=ReportDetail,
    status_code=201,
    summary="从 MES 客诉创建报告（旧流程）",
    description="根据 MES 客诉 ID 创建报告草稿，仅预填 meta 与 D1/D2，不自动调用 Dify 生成 D3–D8。",
)
def api_create_report(body: ReportCreateRequest, db: Session = Depends(get_db)) -> ReportDetail:
    complaint = mes_adapter.get_complaint(body.mes_complaint_id)
    if not complaint:
        raise HTTPException(status_code=404, detail="MES 客诉记录不存在")
    content = build_prefill_from_mes(complaint, mes_adapter)
    report = create_report(db, content)
    return ReportDetail(
        id=report.id,
        content=ReportContent.model_validate(report.content),
        created_at=report.created_at,
        updated_at=report.updated_at,
    )


@router.get(
    "/{report_id}",
    response_model=ReportDetail,
    summary="获取报告详情",
    description="按报告 UUID 返回完整 8D 内容，供编辑页加载。",
)
def api_get_report(
    report_id: UUID = Path(..., description="报告唯一 ID（UUID）"),
    db: Session = Depends(get_db),
) -> ReportDetail:
    report = get_report(db, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="报告不存在")
    return ReportDetail(
        id=report.id,
        content=ReportContent.model_validate(report.content),
        created_at=report.created_at,
        updated_at=report.updated_at,
    )


@router.patch(
    "/{report_id}",
    response_model=ReportDetail,
    summary="保存报告",
    description="更新报告完整内容（前端编辑后自动保存或手动保存）。",
)
def api_update_report(
    report_id: UUID = Path(..., description="报告唯一 ID（UUID）"),
    body: ReportUpdateRequest = ...,
    db: Session = Depends(get_db),
) -> ReportDetail:
    report = get_report(db, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="报告不存在")
    report = update_report(db, report, body.content)
    return ReportDetail(
        id=report.id,
        content=ReportContent.model_validate(report.content),
        created_at=report.created_at,
        updated_at=report.updated_at,
    )


@router.post(
    "/{report_id}/generate",
    response_model=ReportDetail,
    summary="调用 Dify 生成/重生成",
    description="对已有报告调用 Dify 工作流：全文生成 generate_all，或单节重生成 regenerate_section。",
)
async def api_generate_report(
    report_id: UUID = Path(..., description="报告唯一 ID（UUID）"),
    body: GenerateRequest = ...,
    db: Session = Depends(get_db),
    _: None = Depends(rate_limit_generate),
) -> ReportDetail:
    report = get_report(db, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="报告不存在")

    current = ReportContent.model_validate(report.content)

    if body.action == "regenerate_section" and not body.section:
        raise HTTPException(status_code=400, detail="单节重生成需指定 section")

    try:
        mes_context = resolve_mes_context(current, mes_adapter)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        generated = await dify_client.run_workflow(
            action=body.action,
            mes_context=mes_context,
            current_report=current,
            user_notes=body.user_notes,
            section=body.section,
            user=f"report-{report_id}",
        )
        merged = dify_client.merge_generated(current, generated)
        if body.action == "generate_all" or body.section == "d1":
            merged = apply_d1_team(merged, mes_adapter)
        report = update_report(db, report, merged, note=f"generate:{body.action}")
        log_generation(db, report_id, body.action, body.section, True)
    except DifyClientError as exc:
        log_generation(db, report_id, body.action, body.section, False, str(exc))
        raise HTTPException(status_code=502, detail="报告生成服务暂时不可用，请稍后重试") from exc

    return ReportDetail(
        id=report.id,
        content=ReportContent.model_validate(report.content),
        created_at=report.created_at,
        updated_at=report.updated_at,
    )


@router.get(
    "/{report_id}/export/docx",
    summary="导出 Word 报告",
    description="将当前报告内容填充 8D Word 模板，以附件形式下载 .docx 文件。",
)
def api_export_docx(
    report_id: UUID = Path(..., description="报告唯一 ID（UUID）"),
    db: Session = Depends(get_db),
) -> Response:
    report = get_report(db, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="报告不存在")
    content = ReportContent.model_validate(report.content)
    data = export_report_docx(content)
    filename = f"8D_{content.meta.part_no or report_id}.docx"
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
