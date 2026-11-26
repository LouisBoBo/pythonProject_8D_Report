from datetime import datetime

from pydantic import BaseModel, Field


class MesComplaintSummary(BaseModel):
    """MES 客诉/异常记录摘要。"""

    id: int = Field(..., description="客诉主键 ID")
    c8d_number: str | None = Field(None, description="8D/异常单号")
    part_no: str | None = Field(None, description="厂内料号")
    customer_code: str | None = Field(None, description="客户代码")
    customer_name: str | None = Field(None, description="客户名称")
    defect_rate: float | None = Field(None, description="不良率（数值，如 21.2 表示 21.2%）")
    defect_quantity: float | None = Field(None, description="不良数量")
    occurrence_process: str | None = Field(None, description="发生/责任工序")
    excep_process: str | None = Field(None, description="异常发生工序 CEXCEP_PROCESS")
    problem_desc: str | None = Field(None, description="问题/异常描述")
    defect_type: str | None = Field(None, description="不良类型 CBAD_TYPE")
    product_stage: str | None = Field(None, description="产品阶段 CPRODUCT_STAGE")
    complaint_date: datetime | None = Field(None, description="客诉/异常日期")


class MesComplaintDetail(MesComplaintSummary):
    """MES 客诉详情（含扩展字段）。"""

    outflow_process: str | None = Field(None, description="流出工序")
    duty_process: str | None = Field(None, description="责任工序（CDUTY_PROCESS_NAME）")
    outflow_responsible: str | None = Field(None, description="流出工序责任人")
    handling_method: str | None = Field(None, description="处理方式")
    responsible_unit: str | None = Field(None, description="责任单位或责任人")
    complaint_type: str | None = Field(None, description="客诉类型")
    affected_amount: float | None = Field(None, description="影响金额")
    shipment_quantity: float | None = Field(None, description="出货/影响批量 CSHIPMENT_QTY（PNL）")
    occurrence_lot: str | None = Field(None, description="异常批次/LOT（zr：检验 batch_no/mo_lot）")


class MesHistoricalCase(BaseModel):
    """同料号历史客诉摘要。"""

    c8d_number: str = Field("", description="8D/异常单号")
    problem_desc: str = Field("", description="问题描述")
    occurrence_process: str = Field("", description="发生工序")
    defect_rate: str = Field("", description="不良率文本，如 21.20%")
    complaint_date: str = Field("", description="客诉日期 YYYY-MM-DD")


class MesSimilarCase(BaseModel):
    """结构化相似案例（一期案例库，非向量 RAG）。"""

    source: str = Field(
        ...,
        description="mes=历史客诉 report=本系统8D报告 fmea_graph=缺陷知识图谱",
    )
    ref_id: str = Field("", description="8D单号或报告UUID")
    part_no: str = Field("", description="料号")
    occurrence_process: str = Field("", description="发生/责任工序")
    phenomenon: str = Field("", description="异常/问题现象")
    root_cause_summary: str = Field("", description="D4根因摘要（报告有则填）")
    corrective_summary: str = Field("", description="D5对策摘要（报告有则填）")
    match_reason: str = Field("", description="匹配原因，如 同料号+关键词")
    complaint_date: str = Field("", description="日期 YYYY-MM-DD")


class MesItemInfo(BaseModel):
    """物料主数据。"""

    item_no: str = Field("", description="料号")
    item_name: str = Field("", description="物料名称")
    customer_name: str = Field("", description="客户名称")
    item_spec: str = Field("", description="规格型号")


class MesWipLine(BaseModel):
    """在制品（TBL_SFC_WIP）单行摘要。"""

    wip_no: str = Field("", description="在制品编号")
    process: str = Field("", description="当前工序")
    qty: str = Field("", description="数量 PNL")


class MesWipStatus(BaseModel):
    """料号在制品状态（TBL_SFC_WIP）。"""

    has_wip: bool = Field(False, description="是否存在在制品记录")
    lines: list[MesWipLine] = Field(default_factory=list, description="在制品明细（最多 10 条）")


class MesDefectStats(BaseModel):
    """不良统计聚合。"""

    avg_defect_rate: str = Field("", description="平均/当前不良率，如 21.20%")
    total_defect_qty: str = Field("", description="不良数量合计")
    recent_process: str = Field("", description="最近/主责工序")
    complaint_count: int = Field(0, description="历史客诉条数")


class MesD1TeamLeader(BaseModel):
    """D1 团队组长。"""

    name: str = Field("", description="姓名")
    title: str = Field("品质经理", description="职务")


class MesD1TeamMember(BaseModel):
    """D1 团队成员（各工序工艺工程师）。"""

    name: str = Field("", description="姓名")
    process: str = Field("", description="负责工序")
    role: str = Field("", description="角色说明，如「阻焊工艺工程师」")


class MesD1TeamInfo(BaseModel):
    """D1 成立团队：品质经理 + 各工序工艺工程师。"""

    part_no: str = Field(..., description="料号")
    intro: str = Field(
        "成立专项改善小组，由品质部牵头，生产、工艺、设备部门协同参与。",
        description="团队成立说明",
    )
    leader: MesD1TeamLeader = Field(default_factory=MesD1TeamLeader, description="组长信息")
    members: list[MesD1TeamMember] = Field(default_factory=list, description="成员列表")
    content: str = Field("", description="格式化 D1 团队全文，可直接写入报告")
    data_sources: list[str] = Field(default_factory=list, description="数据来源")
    is_mock: bool = Field(False, description="True=内置示例数据；生产必须为 False")


class MesPartDataBundle(BaseModel):
    """按料号聚合的 MES 数据包，供 D1–D8 生成引用。"""

    part_no: str = Field(..., description="料号")
    abnormal_reason: str = Field(..., description="用户输入的异常说明（回显）")
    primary_complaint: MesComplaintDetail | None = Field(None, description="匹配到的主客诉/异常记录")
    historical_complaints: list[MesHistoricalCase] = Field(
        default_factory=list,
        description="同料号历史客诉列表",
    )
    item_info: MesItemInfo | None = Field(None, description="物料主数据")
    defect_stats: MesDefectStats = Field(default_factory=MesDefectStats, description="不良统计")
    d1_team: MesD1TeamInfo | None = Field(None, description="D1 成立团队（品质/生产经理 + 核心工序负责人）")
    wip_status: MesWipStatus | None = Field(None, description="在制品状态 TBL_SFC_WIP")
    shipment_quantity: str = Field(
        "",
        description="主客诉出货数量 CSHIPMENT_QTY（PNL），来自 primary_complaint",
    )
    similar_cases: list[MesSimilarCase] = Field(
        default_factory=list,
        description="结构化相似案例（MES历史+本系统8D报告）",
    )
    batch_trace: dict = Field(
        default_factory=dict,
        description="批次现场追溯：设备/班次/报工参数/IPQC首件（has_data 时供 D4 证据）",
    )
    data_sources: list[str] = Field(
        default_factory=list,
        description="实际数据来源，如 TBL_QM_CC_EXCEPTION、GetPageData HTTP",
    )


class MesD4ContextBrief(BaseModel):
    """D4 根因分析 brief（build_d4_context 节点输出 / GET /mes/d4-context）。"""

    defect_phenomenon: str = Field("", description="不良现象描述")
    process_chain: dict = Field(default_factory=dict, description="发生/责任/流出工序链")
    defect_type: str = Field("待确认", description="不良类型")
    product_stage: str = Field("待确认", description="产品阶段")
    historical_hint: str = Field("", description="历史客诉提示")
    similar_cases: list[dict] = Field(default_factory=list, description="结构化相似案例")
    case_reference_hint: str = Field("", description="供 LLM 引用的案例摘要")
    fmea_graph: dict = Field(
        default_factory=dict,
        description="缺陷知识图谱命中摘要（matched/matched_name/root_causes/countermeasures）",
    )
    four_m1e: list[dict] = Field(default_factory=list, description="4M1E 排查清单")
    why_chain_seed: list[dict] = Field(default_factory=list, description="5Why 骨架")
    pending_verification: list[str] = Field(default_factory=list, description="待现场确认项")
    matched_rule_ids: list[str] = Field(default_factory=list, description="命中的规则 ID")
    data_sources: list[str] = Field(default_factory=list, description="数据来源")


class MesD4ContextBundle(BaseModel):
    """D4 专用数据包：mes 事实 + d4 brief。"""

    part_no: str = Field(..., description="料号")
    abnormal_reason: str = Field("", description="用户异常说明")
    mes_context: dict = Field(default_factory=dict, description="来自 data-bundle 的 MES 上下文")
    d4_context: MesD4ContextBrief = Field(default_factory=MesD4ContextBrief, description="D4 分析 brief")


class MesContext(BaseModel):
    complaint_id: int | None = None
    c8d_number: str = ""
    part_no: str = ""
    abnormal_reason: str = ""
    customer_code: str = ""
    customer_name: str = ""
    defect_rate: str = ""
    defect_quantity: str = ""
    occurrence_process: str = ""
    excep_process: str = ""
    duty_process: str = ""
    outflow_process: str = ""
    defect_type: str = ""
    product_stage: str = ""
    problem_desc: str = ""
    complaint_date: str = ""
    handling_method: str = ""
    responsible_unit: str = ""
    historical_cases: list[dict] = Field(default_factory=list)
    item_info: dict = Field(default_factory=dict)
    defect_stats: dict = Field(default_factory=dict)
    data_sources: list[str] = Field(default_factory=list)
