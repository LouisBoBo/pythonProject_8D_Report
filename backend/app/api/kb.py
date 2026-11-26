"""缺陷知识库 / FMEA 知识图谱接口。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.security import verify_api_key
from app.services.fmea_graph_client import get_fmea_graph_client

router = APIRouter(prefix="/kb", tags=["缺陷知识库"], dependencies=[Depends(verify_api_key)])


class FmeaResolveResponse(BaseModel):
    """图谱缺陷解析结果。"""

    matched: bool = Field(..., description="是否命中缺陷节点")
    query: str = Field(..., description="原始异常描述")
    matched_name: str = Field("", description="命中的图谱缺陷名")
    score: float = Field(0.0, description="匹配分 0–1")
    candidates: list[dict[str, Any]] = Field(default_factory=list, description="候选缺陷")
    root_causes: list[dict[str, Any]] = Field(default_factory=list, description="根因列表")
    countermeasures: list[dict[str, Any]] = Field(default_factory=list, description="对策列表")
    direct_solutions: list[str] = Field(default_factory=list, description="直接措施")
    processes: list[str] = Field(default_factory=list, description="关联工序")
    similar_case: dict[str, Any] | None = Field(None, description="可注入 8D similar_cases 的结构")
    portal: str = Field("", description="图谱门户地址")
    error: str = Field("", description="失败原因")


@router.get(
    "/fmea-graph/health",
    summary="知识图谱健康检查",
    description="探测 FMEA_GRAPH_BASE_URL 的 /health。",
)
def api_fmea_health() -> dict[str, Any]:
    return get_fmea_graph_client().health()


@router.get(
    "/fmea-graph/defects",
    summary="图谱缺陷名列表",
    description="返回知识图谱全部 Defect 节点名称（有内存缓存）。",
)
def api_fmea_defects(
    force: bool = Query(False, description="是否强制刷新缓存"),
) -> dict[str, Any]:
    client = get_fmea_graph_client()
    if not client.enabled:
        raise HTTPException(status_code=503, detail="FMEA 图谱未启用，请检查 FMEA_GRAPH_ENABLED / BASE_URL")
    names = client.list_defects(force=force)
    return {"count": len(names), "defects": names, "portal": client.base_url}


@router.get(
    "/fmea-graph/resolve",
    response_model=FmeaResolveResponse,
    summary="按异常描述解析图谱缺陷",
    description=(
        "将用户异常说明模糊匹配到图谱缺陷名，并拉取根因/对策/工序；"
        "供 8D D4 brief 与 LangGraph 注入 similar_cases。"
    ),
)
def api_fmea_resolve(
    abnormal_reason: str = Query(..., min_length=1, description="异常说明 / 缺陷关键词"),
    top_k: int = Query(5, ge=1, le=20, description="候选缺陷数量"),
) -> FmeaResolveResponse:
    client = get_fmea_graph_client()
    hit = client.resolve(abnormal_reason.strip(), top_k=top_k)
    pack = client.to_brief_pack(hit)
    return FmeaResolveResponse(
        matched=bool(pack.get("matched")),
        query=pack.get("query") or abnormal_reason,
        matched_name=pack.get("matched_name") or "",
        score=float(pack.get("score") or 0),
        candidates=list(pack.get("candidates") or []),
        root_causes=list(pack.get("root_causes") or []),
        countermeasures=list(pack.get("countermeasures") or []),
        direct_solutions=[str(x) for x in (pack.get("direct_solutions") or [])],
        processes=[str(x) for x in (pack.get("processes") or [])],
        similar_case=pack.get("similar_case"),
        portal=pack.get("portal") or "",
        error=pack.get("error") or "",
    )


@router.get(
    "/fmea-graph/defect",
    summary="按缺陷名精确查询",
    description="调用图谱 GET /api/defect/query?name=。",
)
def api_fmea_defect_exact(
    name: str = Query(..., min_length=1, description="图谱缺陷精确名称，如：压伤板面"),
) -> dict[str, Any]:
    client = get_fmea_graph_client()
    if not client.enabled:
        raise HTTPException(status_code=503, detail="FMEA 图谱未启用")
    data = client.query_defect(name.strip())
    if data.get("error"):
        raise HTTPException(status_code=404, detail=str(data["error"]))
    return data


@router.get(
    "/fmea-graph/process",
    summary="按工序名查询关联缺陷",
    description="调用图谱 GET /api/process/query?name=。",
)
def api_fmea_process(
    name: str = Query(..., min_length=1, description="工序名称，如：电测"),
) -> dict[str, Any]:
    client = get_fmea_graph_client()
    if not client.enabled:
        raise HTTPException(status_code=503, detail="FMEA 图谱未启用")
    data = client.query_process(name.strip())
    if data.get("error"):
        raise HTTPException(status_code=404, detail=str(data["error"]))
    return data
