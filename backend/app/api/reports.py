import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import get_settings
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
from app.services.report_merge import merge_generated_report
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


class AgentRunPreviewRequest(BaseModel):
    """LangGraph 试跑请求（不落库）。"""

    part_no: str = Field(..., description="料号")
    abnormal_reason: str = Field(..., description="异常说明")
    max_agent_rounds: int | None = Field(None, ge=1, le=10, description="最大智能体轮次，默认取配置")


class AgentRunPreviewResponse(BaseModel):
    """LangGraph 试跑结果摘要。"""

    ok: bool = Field(..., description="是否合格并产出报告")
    qualified: str = Field(..., description="合格 / 不合格")
    total_score: str = Field(..., description="加权总分")
    agent_iterations: str = Field(..., description="实际迭代轮次")
    message: str = Field(..., description="结果说明")
    thread_id: str = Field(..., description="LangGraph thread_id")
    elapsed_s: float = Field(..., description="耗时秒")
    engine: str = Field("langgraph", description="引擎标识")
    round_logs: list[dict[str, Any]] = Field(default_factory=list, description="各步可追溯日志")
    report: dict[str, Any] = Field(default_factory=dict, description="合格时的 report 对象")


@router.post(
    "/quick-generate",
    response_model=ReportDetail,
    status_code=201,
    summary="一键生成 8D 报告（主入口）",
    description=(
        "用户输入料号与异常原因：拉取 MES 数据包、预填 D1/D2，"
        "按环境变量 8D_ENGINE 调用 LangGraph+DeepAgents 或 Dify 多轮生成+评估闭环，"
        "并将 D1–D8 全文持久化为新报告。"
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

    settings = get_settings()
    bundle = mes_adapter.fetch_part_data_bundle(part_no, abnormal_reason)
    content = build_prefill_from_bundle(bundle, mes_adapter)
    report = create_report(db, content)
    mes_context = resolve_mes_context(content, mes_adapter)
    engine = (settings.eight_d_engine or "langgraph").strip().lower()

    try:
        current = ReportContent.model_validate(report.content)
        if engine == "dify":
            generated = await dify_client.run_workflow(
                action="generate_all",
                mes_context=mes_context,
                current_report=current,
                user_notes="",
                user=f"report-{report.id}",
            )
            note = "quick-generate:dify"
        else:
            from app.agent_8d import run_8d

            result = run_8d(
                part_no,
                abnormal_reason,
                thread_id=f"report-{report.id}",
            )
            try:
                score_val = float(result.total_score or 0)
            except (TypeError, ValueError):
                score_val = 0.0
            # 合格定稿；未合格但已有完整 D1–D8 草稿则落库「待审核」，避免用户空跑
            draft_keys = set((result.report or {}).keys())
            has_full_draft = {"d1_team", "d2_problem", "d3_containment", "d4_root_cause", "d5_corrective"}.issubset(
                draft_keys
            )
            near_miss = (not result.ok) and has_full_draft
            if (not result.ok or not result.report) and not near_miss:
                detail = result.message or "LangGraph 8D 未合格，报告未落定稿"
                log_generation(
                    db,
                    report.id,
                    "quick-generate:langgraph",
                    None,
                    False,
                    json.dumps(
                        {
                            "message": detail,
                            "total_score": result.total_score,
                            "qualified": result.qualified,
                            "thread_id": result.thread_id,
                            "round_logs": result.round_logs[-20:],
                        },
                        ensure_ascii=False,
                    )[:2000],
                )
                raise HTTPException(status_code=502, detail=detail)
            generated = result.report
            note = (
                "quick-generate:langgraph"
                if result.ok
                else f"quick-generate:langgraph:near_miss:{result.total_score}"
            )
            log_generation(
                db,
                report.id,
                note,
                None,
                True,
                json.dumps(
                    {
                        "total_score": result.total_score,
                        "agent_iterations": result.agent_iterations,
                        "thread_id": result.thread_id,
                        "elapsed_s": result.elapsed_s,
                        "qualified": result.qualified,
                        "near_miss": near_miss,
                    },
                    ensure_ascii=False,
                )[:2000],
            )

        merged = merge_generated_report(current, generated)
        merged = apply_d1_team(merged, mes_adapter)
        if engine != "dify" and "near_miss" in note:
            # 近线草稿：状态改为待审核，摘要标注评分
            try:
                merged.meta.status = "待审核"
                score_note = f"[AI近线草稿 {result.total_score}分，未达85合格线]"
                summary = (merged.meta.summary or "").strip()
                if score_note not in summary:
                    merged.meta.summary = f"{score_note} {summary}".strip()
            except Exception:
                pass
        report = update_report(db, report, merged, note=note)
        if engine == "dify":
            log_generation(db, report.id, "quick-generate:dify", None, True)
    except HTTPException:
        raise
    except DifyClientError as exc:
        log_generation(db, report.id, "quick-generate:dify", None, False, str(exc))
        raise HTTPException(status_code=502, detail="报告生成服务暂时不可用，请稍后重试") from exc
    except Exception as exc:
        log_generation(db, report.id, f"quick-generate:{engine}", None, False, str(exc))
        raise HTTPException(status_code=502, detail="报告生成服务暂时不可用，请稍后重试") from exc

    return ReportDetail(
        id=report.id,
        content=ReportContent.model_validate(report.content),
        created_at=report.created_at,
        updated_at=report.updated_at,
    )


@router.post(
    "/agent-run-preview",
    response_model=AgentRunPreviewResponse,
    summary="LangGraph 8D 试跑（不落库）",
    description=(
        "仅执行 LangGraph + DeepAgents 多轮闭环，返回评分与 round_logs，"
        "不创建报告记录，用于基线对齐与排障。"
    ),
)
def api_agent_run_preview(
    body: AgentRunPreviewRequest,
    _: None = Depends(rate_limit_generate),
) -> AgentRunPreviewResponse:
    part_no = body.part_no.strip()
    abnormal_reason = body.abnormal_reason.strip()
    if not part_no:
        raise HTTPException(status_code=400, detail="料号不能为空")
    if not abnormal_reason:
        raise HTTPException(status_code=400, detail="异常原因不能为空")

    from app.agent_8d import run_8d

    result = run_8d(
        part_no,
        abnormal_reason,
        max_agent_rounds=body.max_agent_rounds,
    )
    return AgentRunPreviewResponse(
        ok=result.ok,
        qualified=result.qualified,
        total_score=result.total_score,
        agent_iterations=result.agent_iterations,
        message=result.message,
        thread_id=result.thread_id,
        elapsed_s=result.elapsed_s,
        engine="langgraph",
        round_logs=result.round_logs,
        # 未合格也返回草稿，便于测试台查看与继续人工修订
        report=result.report or {},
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
