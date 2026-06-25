from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


ReportStatus = Literal["进行中", "已关闭", "待审核"]


class WhyStep(BaseModel):
    why: str = ""
    answer: str = ""


class ReportMeta(BaseModel):
    report_id: UUID | None = None
    part_no: str = ""
    customer: str = ""
    status: ReportStatus = "进行中"
    summary: str = ""
    abnormal_reason: str = ""
    mes_complaint_id: int | None = None
    c8d_number: str = ""


class D1Team(BaseModel):
    content: str = ""


class D2Problem(BaseModel):
    product: str = ""
    phenomenon: str = ""
    discovery_process: str = ""
    affected_qty: str = "见追溯报告"


class D3Containment(BaseModel):
    title: str = "紧急遏制措施（24h内执行）"
    items: list[str] = Field(default_factory=list)


class D4RootCause(BaseModel):
    defect_phenomenon: str = "待确认"
    why_chain: list[WhyStep] = Field(default_factory=list)


class D5Corrective(BaseModel):
    items: list[str] = Field(default_factory=list)


class D6Verification(BaseModel):
    criteria: list[str] = Field(default_factory=list)


class D7Prevention(BaseModel):
    items: list[str] = Field(default_factory=list)


class D8Closure(BaseModel):
    confirmations: list[str] = Field(default_factory=list)


class ReportContent(BaseModel):
    meta: ReportMeta = Field(default_factory=ReportMeta)
    d1_team: D1Team = Field(default_factory=D1Team)
    d2_problem: D2Problem = Field(default_factory=D2Problem)
    d3_containment: D3Containment = Field(default_factory=D3Containment)
    d4_root_cause: D4RootCause = Field(default_factory=D4RootCause)
    d5_corrective: D5Corrective = Field(default_factory=D5Corrective)
    d6_verification: D6Verification = Field(default_factory=D6Verification)
    d7_prevention: D7Prevention = Field(default_factory=D7Prevention)
    d8_closure: D8Closure = Field(default_factory=D8Closure)


class ReportCreateRequest(BaseModel):
    """从 MES 客诉 ID 创建报告草稿（旧流程）。"""

    mes_complaint_id: int = Field(..., description="MES 客诉表主键 ID")


class QuickGenerateRequest(BaseModel):
    """料号 + 异常原因，一键生成 8D 报告。"""

    part_no: str = Field(..., max_length=64, description="厂内料号，如 A36P04K18871A0")
    abnormal_reason: str = Field(..., max_length=2000, description="用户描述的异常现象，如 PAD位偏移；写入 D2/D4")


class ReportUpdateRequest(BaseModel):
    """保存编辑后的完整报告内容。"""

    content: ReportContent = Field(..., description="完整 8D 结构：meta + d1_team ~ d8_closure")


class GenerateRequest(BaseModel):
    """调用 Dify 全文生成或单节重生成。"""

    action: Literal["generate_all", "regenerate_section"] = Field(
        "generate_all",
        description="generate_all=全文生成；regenerate_section=单节重生成",
    )
    section: Literal["d1", "d2", "d3", "d4", "d5", "d6", "d7", "d8"] | None = Field(
        None,
        description="单节重生成时必填，指定 d1~d8 之一",
    )
    user_notes: str = Field("", description="用户补充说明，传入 Dify Prompt")


class ReportSummary(BaseModel):
    id: UUID
    part_no: str
    customer: str
    status: str
    c8d_number: str
    summary: str
    created_at: datetime
    updated_at: datetime


class ReportDetail(BaseModel):
    id: UUID
    content: ReportContent
    created_at: datetime
    updated_at: datetime


class GenerationLogOut(BaseModel):
    id: int
    report_id: UUID
    action: str
    section: str | None
    success: bool
    error_message: str | None
    created_at: datetime

    model_config = {"from_attributes": True}
