from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.mes import (
    MesComplaintDetail,
    MesComplaintSummary,
    MesD1TeamInfo,
    MesD4ContextBundle,
    MesSimilarCase,
    MesPartDataBundle,
)
from app.security import verify_api_key
from app.services.bundle_enrichment import attach_similar_cases
from app.services.case_library_service import search_similar_cases
from app.services.d4_context_service import fetch_d4_context_bundle, load_d4_rules_pack
from app.services.mes_adapter import mes_adapter

router = APIRouter(prefix="/mes", tags=["mes"], dependencies=[Depends(verify_api_key)])


@router.get(
    "/d1-team",
    response_model=MesD1TeamInfo,
    summary="查询 D1 成立团队",
    description=(
        "按料号从 MES 主数据库查询 D1 团队：组长（品质经理优先，其次生产经理）+ 问题相关工序负责人（可传 focus 工序）。"
    ),
)
def api_get_d1_team(
    part_no: str = Query(..., description="厂内料号，必填"),
) -> MesD1TeamInfo:
    if not part_no.strip():
        raise HTTPException(status_code=400, detail="料号不能为空")
    return mes_adapter.fetch_d1_team(part_no.strip())


@router.get(
    "/data-bundle",
    response_model=MesPartDataBundle,
    summary="聚合 MES 数据包（Query 传料号）",
    description=(
        "按料号聚合主客诉、历史客诉、物料信息与不良统计，供 Dify HTTP 节点或生成前预览。"
        "part_no 通过 Query 传递，便于 Dify Params 配置。"
    ),
)
def api_get_data_bundle(
    part_no: str = Query(..., description="厂内料号，必填"),
    abnormal_reason: str = Query(
        "",
        description="用户输入的异常说明；写入响应体供 D2/D4 引用，不参与 SQL 过滤",
    ),
    db: Session = Depends(get_db),
) -> MesPartDataBundle:
    if not part_no.strip():
        raise HTTPException(status_code=400, detail="料号不能为空")
    bundle = mes_adapter.fetch_part_data_bundle(part_no.strip(), abnormal_reason.strip())
    return attach_similar_cases(bundle, db)


@router.get(
    "/parts/{part_no}/data-bundle",
    response_model=MesPartDataBundle,
    summary="聚合 MES 数据包（路径传料号）",
    description="与 GET /mes/data-bundle 相同，part_no 放在 URL 路径中，供 Web 前端调用。",
)
def api_get_part_data_bundle(
    part_no: str = Path(..., description="厂内料号"),
    abnormal_reason: str = Query(
        "",
        description="用户输入的异常说明；写入响应体供 D2/D4 引用",
    ),
    db: Session = Depends(get_db),
) -> MesPartDataBundle:
    if not part_no.strip():
        raise HTTPException(status_code=400, detail="料号不能为空")
    bundle = mes_adapter.fetch_part_data_bundle(part_no.strip(), abnormal_reason.strip())
    return attach_similar_cases(bundle, db)


@router.get(
    "/d4-context",
    response_model=MesD4ContextBundle,
    summary="聚合 D4 根因分析上下文",
    description=(
        "按料号聚合 MES 事实并生成 D4 分析 brief（工序链、4M1E、Why 骨架、待核实项）。"
        "供 Dify build_d4_context 节点 HTTP 扩展或本地调试；P0 工作流可直接用 mes_context 入参。"
    ),
)
def api_get_d4_context(
    part_no: str = Query(..., description="厂内料号，必填"),
    abnormal_reason: str = Query("", description="用户异常说明"),
    db: Session = Depends(get_db),
) -> MesD4ContextBundle:
    if not part_no.strip():
        raise HTTPException(status_code=400, detail="料号不能为空")
    return fetch_d4_context_bundle(part_no.strip(), abnormal_reason.strip(), db=db)


@router.get(
    "/similar-cases",
    summary="检索相似 8D 案例（一期结构化）",
    description="按料号/异常/工序匹配 MES 历史客诉与本系统已存 8D 报告，不走向量 RAG。",
)
def api_get_similar_cases(
    part_no: str = Query(..., description="厂内料号"),
    abnormal_reason: str = Query("", description="用户异常说明"),
    occurrence_process: str = Query("", description="发生工序，可选"),
    limit: int = Query(5, ge=1, le=20),
    db: Session = Depends(get_db),
) -> list[MesSimilarCase]:
    if not part_no.strip():
        raise HTTPException(status_code=400, detail="料号不能为空")
    bundle = mes_adapter.fetch_part_data_bundle(part_no.strip(), abnormal_reason.strip())
    return search_similar_cases(
        db,
        part_no=part_no.strip(),
        abnormal_reason=abnormal_reason.strip(),
        occurrence_process=occurrence_process.strip(),
        mes_historical=bundle.historical_complaints,
        limit=limit,
    )


@router.get(
    "/d4-rules",
    summary="获取 D4 不良规则库",
    description="返回 dify/rules/d4_defect_rules.yaml 解析结果，供规则热更新或 Dify HTTP 节点拉取。",
)
def api_get_d4_rules() -> dict:
    return load_d4_rules_pack()


@router.get(
    "/complaints",
    response_model=list[MesComplaintSummary],
    summary="检索 MES 客诉列表",
    description="按料号、8D 单号、日期等条件筛选客诉/异常记录，用于列表选择与旧版创建流程。",
)
def api_list_complaints(
    part_no: str | None = Query(None, description="料号，模糊匹配"),
    c8d_no: str | None = Query(None, description="8D/异常单号，模糊匹配"),
    date_from: str | None = Query(None, description="客诉日期下限，格式 YYYY-MM-DD"),
    limit: int = Query(50, ge=1, le=200, description="返回条数上限，默认 50，最大 200"),
) -> list[MesComplaintSummary]:
    return mes_adapter.list_complaints(part_no=part_no, c8d_no=c8d_no, date_from=date_from, limit=limit)


@router.get(
    "/complaints/{complaint_id}",
    response_model=MesComplaintDetail,
    summary="获取 MES 客诉详情",
    description="根据客诉主键 ID 返回单条完整客诉记录。",
)
def api_get_complaint(
    complaint_id: int = Path(..., description="MES 客诉表主键 ID"),
) -> MesComplaintDetail:
    complaint = mes_adapter.get_complaint(complaint_id)
    if not complaint:
        raise HTTPException(status_code=404, detail="MES 客诉记录不存在")
    return complaint


@router.get(
    "/complaints/{complaint_id}/trace",
    summary="获取客诉追溯摘要",
    description="返回与客诉关联的工序、料号等追溯说明文本，供 D2 影响范围参考。",
)
def api_get_trace(
    complaint_id: int = Path(..., description="MES 客诉表主键 ID"),
) -> dict:
    return mes_adapter.get_trace_summary(complaint_id)
