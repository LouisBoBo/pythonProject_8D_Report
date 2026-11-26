"""对外 8D 生成接口：料号 + 问题描述 → 标准闭环报告。"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from app.config import get_settings
from app.security import rate_limit_generate, verify_api_key

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/8d",
    tags=["8D对外"],
    dependencies=[Depends(verify_api_key)],
)


class External8DGenerateRequest(BaseModel):
    """对外生成请求：仅需料号与问题描述。"""

    model_config = ConfigDict(populate_by_name=True)

    part_no: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="料号（厂内料号 / 产品编码）",
        examples=["PCB-2024-A"],
    )
    problem_desc: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="问题描述（异常说明）",
        validation_alias=AliasChoices("problem_desc", "abnormal_reason", "abnormal_desc"),
        examples=["铝基板线路缺口，疑似油墨粘度异常导致蚀刻不良"],
    )
    max_agent_rounds: int | None = Field(
        None,
        ge=1,
        le=10,
        description="最大智能体轮次；不传则使用服务端配置",
    )


class External8DGenerateResponse(BaseModel):
    """对外生成响应：报告正文 + 评分与可追溯信息。"""

    ok: bool = Field(..., description="是否达到合格线并成功产出")
    qualified: str = Field(..., description="合格 / 不合格")
    total_score: str = Field(..., description="加权总分")
    agent_iterations: str = Field(..., description="实际闭环轮次")
    message: str = Field(..., description="结果说明")
    part_no: str = Field(..., description="回显料号")
    problem_desc: str = Field(..., description="回显问题描述")
    engine: str = Field(..., description="执行引擎：langgraph 或 dify")
    thread_id: str = Field(..., description="本次运行线程 ID，便于排障追溯")
    elapsed_s: float = Field(..., description="耗时（秒）")
    report: dict[str, Any] = Field(
        default_factory=dict,
        description="8D 报告 JSON（D1–D8；未合格时也可能含完整草稿）",
    )
    round_logs: list[dict[str, Any]] = Field(
        default_factory=list,
        description="各步骤可追溯日志（MES/图谱/生成/评估等）",
    )


@router.post(
    "/generate",
    response_model=External8DGenerateResponse,
    summary="生成 8D 报告（对外）",
    description=(
        "外部系统传入料号与问题描述，服务端走标准闭环："
        "MES data-bundle → D4 brief → Generate/Evaluate/Revise Loop → finalize。"
        "默认引擎为 LangGraph（可用环境变量 8D_ENGINE 切换）。"
        "请求头需携带 X-API-Key（开发环境未配置 API_KEY 时可免）。"
    ),
)
def api_external_8d_generate(
    body: External8DGenerateRequest,
    _: None = Depends(rate_limit_generate),
) -> External8DGenerateResponse:
    part_no = (body.part_no or "").strip()
    problem_desc = (body.problem_desc or "").strip()
    if not part_no:
        raise HTTPException(status_code=400, detail="料号不能为空")
    if not problem_desc:
        raise HTTPException(status_code=400, detail="问题描述不能为空")

    settings = get_settings()
    engine = (settings.eight_d_engine or "langgraph").strip().lower()

    if engine == "dify":
        raise HTTPException(
            status_code=501,
            detail="当前对外接口仅支持 8D_ENGINE=langgraph；请切换引擎或使用 /api/v1/reports/quick-generate",
        )

    from app.agent_8d import run_8d

    try:
        result = run_8d(
            part_no,
            problem_desc,
            max_agent_rounds=body.max_agent_rounds,
        )
    except Exception as exc:
        # 对外不回传异常正文（避免路径/上游 URL/密钥片段泄露）；细节只写日志
        logger.exception(
            "external 8d generate failed part_no=%s err=%s", part_no, type(exc).__name__
        )
        raise HTTPException(
            status_code=502,
            detail="8D 生成失败，请稍后重试或联系管理员",
        ) from exc

    return External8DGenerateResponse(
        ok=bool(result.ok),
        qualified=result.qualified or "不合格",
        total_score=str(result.total_score or "0"),
        agent_iterations=str(result.agent_iterations or "0"),
        message=result.message or "",
        part_no=part_no,
        problem_desc=problem_desc,
        engine="langgraph",
        thread_id=result.thread_id or "",
        elapsed_s=float(result.elapsed_s or 0),
        report=result.report or {},
        round_logs=result.round_logs or [],
    )
