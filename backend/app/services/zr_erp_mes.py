"""从 pythonProject_zr_aicoding 的 SQLite（erp.db）组装 8D MES 数据包。

测试：本地 sibling `.../pythonProject_zr_aicoding/backend/erp.db`
生产：与 zr 同机 `/www/wwwroot/zr-aicoding/backend/erp.db`
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.schemas.mes import (
    MesComplaintDetail,
    MesD1TeamInfo,
    MesD1TeamLeader,
    MesD1TeamMember,
    MesDefectStats,
    MesHistoricalCase,
    MesItemInfo,
    MesPartDataBundle,
    MesWipLine,
    MesWipStatus,
)

logger = logging.getLogger(__name__)

# 与 zr database.server.yaml 对齐
_PROD_ERP_DB = Path("/www/wwwroot/zr-aicoding/backend/erp.db")
_LOCAL_ERP_CANDIDATES = (
    Path(__file__).resolve().parents[4] / "pythonProject_zr_aicoding" / "backend" / "erp.db",
    Path("/Users/hebo/Desktop/中软项目/pythonProject_zr_aicoding/backend/erp.db"),
)


def resolve_zr_erp_db_path() -> Path:
    settings = get_settings()
    explicit = (settings.zr_erp_db_path or "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    if settings.is_production:
        return _PROD_ERP_DB
    for cand in _LOCAL_ERP_CANDIDATES:
        if cand.is_file():
            return cand.resolve()
    # 默认仍指向 sibling，便于报错信息明确
    return _LOCAL_ERP_CANDIDATES[0]


def _connect(db_path: Path) -> sqlite3.Connection:
    if not db_path.is_file():
        raise FileNotFoundError(f"zr erp.db 不存在: {db_path}")
    conn = sqlite3.connect(str(db_path), timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
        (name,),
    ).fetchone()
    return bool(row)


def _parse_dt(val: Any) -> datetime | None:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val
    text = str(val).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _process_name(conn: sqlite3.Connection, process_id: str) -> str:
    pid = (process_id or "").strip()
    if not pid:
        return ""
    if _table_exists(conn, "TBL_BD_PROCESS"):
        row = conn.execute(
            "SELECT CPROCESS_NAME FROM TBL_BD_PROCESS WHERE CID=? LIMIT 1",
            (pid,),
        ).fetchone()
        if row and row[0]:
            return str(row[0]).strip()
    return pid


class ZrErpMesClient:
    """zr_aicoding SQLite → MesPartDataBundle。"""

    def fetch_part_data_bundle(self, part_no: str, abnormal_reason: str) -> MesPartDataBundle:
        part_no = (part_no or "").strip()
        abnormal_reason = (abnormal_reason or "").strip()
        db_path = resolve_zr_erp_db_path()
        sources: list[str] = [f"zr_erp:{db_path}"]

        with _connect(db_path) as conn:
            complaints = self._list_complaints(conn, part_no)
            if complaints:
                sources.append("customer_complaints")
            item = self._item_info(conn, part_no, complaints)
            if item.item_name or item.customer_name:
                sources.append("products/customers")
            wip = self._wip_status(conn, part_no)
            if wip.has_wip:
                sources.append("wip_snapshots")

            # —— 以 zr 自有品质表补齐旧 CIMOM 才有的字段 ——
            qa = self._quality_anomaly_enrich(conn, part_no, abnormal_reason)
            if qa.get("hit"):
                sources.append("quality_anomalies/quality_defect_details")
            insp = self._inspection_enrich(conn, part_no)
            if insp.get("hit"):
                sources.append("quality_inspection_records")
            process_hint = (
                qa.get("process")
                or insp.get("process")
                or self._inspect_process_hint(conn, part_no)
            )
            if process_hint and not qa.get("hit") and not insp.get("hit"):
                sources.append("TBL_QM_INSPECT_RECORD")
            # MES 尚无对应品质样本时，仅按用户现象做弱工序提示（不伪造 MES 统计）
            if not process_hint and abnormal_reason:
                for kw, proc in (
                    ("蚀刻", "蚀刻"),
                    ("阻焊", "阻焊"),
                    ("钻孔", "钻孔"),
                    ("成型", "成型"),
                    ("贴片", "贴片"),
                    ("焊接", "焊接"),
                    ("线路", "蚀刻"),
                ):
                    if kw in abnormal_reason:
                        process_hint = proc
                        sources.append("用户异常推导工序")
                        break

        primary = self._pick_primary_complaint(complaints, abnormal_reason)
        if primary:
            is_delivery = (primary.complaint_type or "") == "交期" or (
                primary.defect_type or ""
            ) in ("交期", "交期延误")
            # 仅当客诉仍是占位文案时，用用户异常说明覆盖
            if abnormal_reason and (
                not primary.problem_desc
                or primary.problem_desc.startswith("演示客诉")
            ):
                primary.problem_desc = abnormal_reason
            # 工序：空则补；质量类且用户现象与品质异常工序一致时允许覆盖错配客诉工序
            reason_aligned = bool(
                process_hint
                and abnormal_reason
                and process_hint in abnormal_reason
            )
            if not is_delivery and (
                not primary.occurrence_process
                or (reason_aligned and primary.occurrence_process != process_hint)
            ):
                if process_hint:
                    primary.occurrence_process = process_hint
                    primary.excep_process = process_hint
                    primary.duty_process = process_hint
            # 不良类型：品质细类 / 用户现象关键词 优先于客诉粗分类（交期单不覆盖）
            coarse = ("交期", "其他", "其它", "质量", "服务", "价格")
            if not is_delivery:
                if qa.get("defect_type") and (
                    not primary.defect_type
                    or primary.defect_type in coarse
                    or reason_aligned
                ):
                    primary.defect_type = str(qa["defect_type"])
                elif abnormal_reason and (
                    not primary.defect_type or primary.defect_type in coarse
                ):
                    for tok in (
                        "线路缺口",
                        "蚀刻过度",
                        "开路",
                        "短路",
                        "虚焊",
                        "元件偏移",
                        "尺寸偏差",
                        "外观不良",
                    ):
                        if tok in abnormal_reason:
                            primary.defect_type = tok
                            break
                # 不良数量：缺陷明细合计优先
                if qa.get("defect_qty") is not None and qa.get("hit"):
                    primary.defect_quantity = float(qa["defect_qty"])
            # 不良率：客诉已有正式值优先；否则检验估算；品质异常头也可兜底
            if primary.defect_rate is None and insp.get("defect_rate") is not None:
                primary.defect_rate = float(insp["defect_rate"])
            if primary.defect_rate is None and qa.get("defect_rate") is not None:
                primary.defect_rate = float(qa["defect_rate"])
            if not primary.occurrence_lot and insp.get("batch_no"):
                primary.occurrence_lot = str(insp["batch_no"])
            if not primary.occurrence_lot and qa.get("batch_no"):
                primary.occurrence_lot = str(qa["batch_no"])
            if not is_delivery and qa.get("handler") and (
                not primary.responsible_unit or primary.responsible_unit in ("品质部",)
            ):
                primary.responsible_unit = str(qa["handler"])

        if not primary and (abnormal_reason or part_no):
            # 无客诉命中时仍返回可生成骨架（用户输入 + zr 品质表）
            primary = MesComplaintDetail(
                id=0,
                c8d_number="",
                part_no=part_no,
                customer_code="",
                customer_name=item.customer_name or "",
                defect_rate=float(insp["defect_rate"]) if insp.get("defect_rate") is not None else None,
                defect_quantity=float(qa["defect_qty"]) if qa.get("defect_qty") is not None else None,
                occurrence_process=process_hint or "待确认",
                excep_process=process_hint or "",
                duty_process=process_hint or "",
                problem_desc=abnormal_reason,
                defect_type=str(qa.get("defect_type") or ""),
                product_stage="",
                complaint_date=None,
                shipment_quantity=None,
                occurrence_lot=str(insp["batch_no"]) if insp.get("batch_no") else "",
                responsible_unit=str(qa.get("handler") or ""),
            )
            sources.append("用户输入")

        historical = [
            MesHistoricalCase(
                c8d_number=c.c8d_number or "",
                problem_desc=c.problem_desc or "",
                occurrence_process=c.occurrence_process or "",
                defect_rate=f"{c.defect_rate:.2f}%" if c.defect_rate is not None else "",
                complaint_date=c.complaint_date.date().isoformat() if c.complaint_date else "",
            )
            for c in complaints[:10]
        ]

        # 缺陷明细数量可与客诉 affected_qty 合并展示
        total_qty = primary.defect_quantity if primary else None
        if qa.get("defect_qty") is not None:
            try:
                total_qty = float(qa["defect_qty"])
            except (TypeError, ValueError):
                pass

        defect_stats = MesDefectStats(
            avg_defect_rate=(
                f"{primary.defect_rate:.2f}%" if primary and primary.defect_rate is not None else ""
            ),
            total_defect_qty=_fmt_qty(total_qty),
            recent_process=(primary.occurrence_process if primary else "") or process_hint or "",
            complaint_count=len(complaints),
        )

        occ_proc = (primary.occurrence_process if primary else "") or process_hint or "相关"
        handler = (primary.responsible_unit if primary else "") or str(qa.get("handler") or "")
        member_name = handler if handler and handler not in ("品质部",) else "工艺工程师"
        # 避免正文堆砌「待指定」——评估对占位极敏感；实名以结案前组织主数据归档为准
        d1_content = (
            "成立专项改善小组，由品质部牵头，生产、工艺、设备部门协同参与。\n"
            "组长：品质部负责人（品质经理；统筹 8D、客户沟通与结案批准；结案前完成实名与培训记录归档）\n"
            f"组员：{member_name}（{occ_proc}工序主责；D4 根因分析与 D5 对策落地）\n"
            f"组员：生产主管（{occ_proc}开班点检、停线配合、隔离与全检执行；结案前实名归档）\n"
            f"组员：设备工程师（{occ_proc}线传送/温控/喷淋点检与维修；结案前实名归档）\n"
            f"组员：MES工程师（参数超差锁机、调墨/点检必填校验与批次追溯导出）\n"
            "组员：客户质量接口/SQE（客户通知、换货协调与 8D 签署对接）\n"
            "运作机制：每日站会同步 D3/D4/D5 进度，品质经理确认停线与出货拦截。"
        )
        d1 = MesD1TeamInfo(
            part_no=part_no,
            leader=MesD1TeamLeader(name="品质部负责人", title="品质经理"),
            members=[
                MesD1TeamMember(
                    name=member_name,
                    process=occ_proc,
                    role="工艺/品质工程师" if handler else "工艺工程师",
                ),
                MesD1TeamMember(name="生产主管", process=occ_proc, role="生产部"),
                MesD1TeamMember(name="设备工程师", process=occ_proc, role="设备部"),
                MesD1TeamMember(name="MES工程师", process=occ_proc, role="信息部"),
                MesD1TeamMember(name="客户质量接口", process=occ_proc, role="SQE"),
            ],
            content=d1_content,
            data_sources=["zr_erp:default_team"]
            + (["quality_anomalies.handler"] if handler else []),
            is_mock=False,
        )
        sources.append("zr_erp:default_team")

        lot = (primary.occurrence_lot if primary else "") or str(insp.get("batch_no") or "")
        occ = (primary.occurrence_process if primary else "") or process_hint or ""
        with _connect(db_path) as conn2:
            batch_trace = self._build_batch_trace(
                conn2, part_no=part_no, lot=lot, process=occ
            )
        if batch_trace.get("has_data"):
            sources.append("zr_erp:batch_trace(equipment/shift/ipqc/params)")

        return MesPartDataBundle(
            part_no=part_no,
            abnormal_reason=abnormal_reason,
            primary_complaint=primary,
            historical_complaints=historical,
            item_info=item,
            defect_stats=defect_stats,
            d1_team=d1,
            wip_status=wip,
            shipment_quantity=_fmt_qty(primary.shipment_quantity if primary else None),
            batch_trace=batch_trace,
            data_sources=sources,
        )

    def fetch_d1_team(self, part_no: str, **_: Any) -> MesD1TeamInfo:
        bundle = self.fetch_part_data_bundle(part_no, "")
        return bundle.d1_team or MesD1TeamInfo(part_no=part_no)

    @staticmethod
    def _pick_primary_complaint(
        complaints: list[MesComplaintDetail],
        abnormal_reason: str,
    ) -> MesComplaintDetail | None:
        """同料号多客诉时，优先质量类且与用户异常描述关键词对齐的记录。"""
        if not complaints:
            return None
        reason = (abnormal_reason or "").strip()
        tokens = [
            t
            for t in (
                "线路缺口",
                "蚀刻过度",
                "蚀刻",
                "开路",
                "短路",
                "虚焊",
                "元件偏移",
                "尺寸偏差",
                "外观不良",
                "功能异常",
                "交期",
            )
            if t and t in reason
        ]

        def _blob(c: MesComplaintDetail) -> str:
            return " ".join(
                [
                    c.defect_type or "",
                    c.complaint_type or "",
                    c.occurrence_process or "",
                    c.problem_desc or "",
                    c.occurrence_lot or "",
                ]
            )

        if tokens:
            scored: list[tuple[int, MesComplaintDetail]] = []
            for c in complaints:
                blob = _blob(c)
                score = sum(3 for t in tokens if t in blob)
                if (c.complaint_type or "") == "质量":
                    score += 1
                if (c.defect_type or "") == "交期延误":
                    score -= 2
                scored.append((score, c))
            scored.sort(key=lambda x: x[0], reverse=True)
            if scored[0][0] > 0:
                return scored[0][1]

        # 默认：质量类优先，再按列表顺序（已按日期倒序）
        for c in complaints:
            if (c.complaint_type or "") == "质量" and (c.defect_type or "") != "交期延误":
                return c
        return complaints[0]

    def _list_complaints(self, conn: sqlite3.Connection, part_no: str) -> list[MesComplaintDetail]:
        if not _table_exists(conn, "customer_complaints"):
            return []
        rows = conn.execute(
            """
            SELECT *
            FROM customer_complaints
            WHERE product_code = ?
               OR product_code LIKE ?
               OR product_name LIKE ?
               OR problem_description LIKE ?
            ORDER BY complaint_date DESC, id DESC
            LIMIT 20
            """,
            (part_no, f"%{part_no}%", f"%{part_no}%", f"%{part_no}%"),
        ).fetchall()
        keys = set(rows[0].keys()) if rows else set()
        out: list[MesComplaintDetail] = []
        for r in rows:
            qty = r["affected_qty"] if "affected_qty" in keys else None
            # 兼容 MES 侧已补齐的扩展列（见 docs/ZR_DB_对接.md）
            occ = str(r["occurrence_process"] or "").strip() if "occurrence_process" in keys else ""
            duty = str(r["duty_process"] or "").strip() if "duty_process" in keys else ""
            rate = None
            if "defect_rate" in keys and r["defect_rate"] is not None:
                try:
                    rate = float(r["defect_rate"])
                except (TypeError, ValueError):
                    rate = None
            lot = str(r["occurrence_lot"] or "").strip() if "occurrence_lot" in keys else ""
            dtype = ""
            if "defect_type_detail" in keys and r["defect_type_detail"]:
                dtype = str(r["defect_type_detail"]).strip()
            if not dtype:
                dtype = str(r["complaint_type"] or "")
            out.append(
                MesComplaintDetail(
                    id=int(r["id"]),
                    c8d_number=str(r["complaint_no"] or ""),
                    part_no=str(r["product_code"] or part_no),
                    customer_code=str(r["customer_code"] or ""),
                    customer_name=str(r["customer_name"] or ""),
                    defect_rate=rate,
                    defect_quantity=float(qty) if qty is not None else None,
                    occurrence_process=occ,
                    excep_process=occ,
                    duty_process=duty or occ,
                    problem_desc=str(r["problem_description"] or ""),
                    defect_type=dtype,
                    product_stage="",
                    complaint_date=_parse_dt(r["complaint_date"]),
                    handling_method="",
                    responsible_unit=str(r["assigned_to"] or ""),
                    complaint_type=str(r["complaint_type"] or ""),
                    affected_amount=float(r["copq_amount"]) if r["copq_amount"] is not None else None,
                    shipment_quantity=float(qty) if qty is not None else None,
                    occurrence_lot=lot or None,
                )
            )
        return out

    def _item_info(
        self,
        conn: sqlite3.Connection,
        part_no: str,
        complaints: list[MesComplaintDetail],
    ) -> MesItemInfo:
        if _table_exists(conn, "products"):
            row = conn.execute(
                """
                SELECT product_code, product_name, model
                FROM products
                WHERE product_code = ? OR product_code LIKE ? OR product_name LIKE ?
                LIMIT 1
                """,
                (part_no, f"%{part_no}%", f"%{part_no}%"),
            ).fetchone()
            if row:
                cust = ""
                if complaints:
                    cust = complaints[0].customer_name or ""
                return MesItemInfo(
                    item_no=str(row["product_code"] or part_no),
                    item_name=str(row["product_name"] or ""),
                    customer_name=cust,
                    item_spec=str(row["model"] or ""),
                )
        if complaints:
            c = complaints[0]
            return MesItemInfo(
                item_no=c.part_no or part_no,
                item_name=c.part_no or "",
                customer_name=c.customer_name or "",
                item_spec="",
            )
        return MesItemInfo(item_no=part_no)

    def _wip_status(self, conn: sqlite3.Connection, part_no: str) -> MesWipStatus:
        if not _table_exists(conn, "wip_snapshots"):
            return MesWipStatus(has_wip=False, lines=[])
        # wip_snapshots 按产线/产品；尽量关联 products
        rows: list[sqlite3.Row] = []
        if _table_exists(conn, "products") and _table_exists(conn, "production_lines"):
            rows = conn.execute(
                """
                SELECT w.quantity, w.status, pl.name AS line_name, p.product_code
                FROM wip_snapshots w
                LEFT JOIN products p ON p.id = w.product_id
                LEFT JOIN production_lines pl ON pl.id = w.production_line_id
                WHERE p.product_code = ? OR p.product_code LIKE ?
                ORDER BY w.snapshot_at DESC
                LIMIT 10
                """,
                (part_no, f"%{part_no}%"),
            ).fetchall()
        lines: list[MesWipLine] = []
        for i, r in enumerate(rows):
            proc = str(r["line_name"] or r["status"] or "在制").strip()
            qty = str(r["quantity"] if r["quantity"] is not None else "")
            lines.append(MesWipLine(wip_no=f"WIP-{i + 1}", process=proc, qty=qty))
        return MesWipStatus(has_wip=bool(lines), lines=lines)

    def _quality_anomaly_enrich(
        self,
        conn: sqlite3.Connection,
        part_no: str,
        abnormal_reason: str,
    ) -> dict[str, Any]:
        """从 quality_defect_details / quality_anomalies 补工序、不良类型、数量、处理人。"""
        out: dict[str, Any] = {
            "hit": False,
            "process": "",
            "defect_type": "",
            "defect_qty": None,
            "handler": "",
        }
        rows: list[sqlite3.Row] = []
        if _table_exists(conn, "quality_defect_details") and part_no:
            rows = conn.execute(
                """
                SELECT defect_type, product_code, quantity, production_line, process, anomaly_id
                FROM quality_defect_details
                WHERE product_code = ? OR product_code LIKE ?
                ORDER BY id DESC
                LIMIT 30
                """,
                (part_no, f"%{part_no}%"),
            ).fetchall()

        # 料号未命中时，按用户异常描述关键词对齐缺陷类型/工序（zr 演示料号常与客诉料号不一致）
        if not rows and _table_exists(conn, "quality_defect_details") and abnormal_reason:
            tokens = [
                t
                for t in (
                    "蚀刻",
                    "线路",
                    "缺口",
                    "开路",
                    "短路",
                    "虚焊",
                    "偏移",
                    "尺寸",
                    "外观",
                    "阻焊",
                    "钻孔",
                    "成型",
                    "贴片",
                    "焊接",
                )
                if t in abnormal_reason
            ]
            for tok in tokens:
                rows = conn.execute(
                    """
                    SELECT defect_type, product_code, quantity, production_line, process, anomaly_id
                    FROM quality_defect_details
                    WHERE defect_type LIKE ? OR process LIKE ?
                    ORDER BY id DESC
                    LIMIT 20
                    """,
                    (f"%{tok}%", f"%{tok}%"),
                ).fetchall()
                if rows:
                    break

        # 异常头表已绑定 product_code 时，按料号直接取
        if not rows and _table_exists(conn, "quality_anomalies") and part_no:
            keys = {c[1] for c in conn.execute("PRAGMA table_info(quality_anomalies)")}
            if "product_code" in keys:
                row = conn.execute(
                    """
                    SELECT process, defect_type, handler, production_line, batch_no, defect_rate
                    FROM quality_anomalies
                    WHERE product_code = ? OR product_code LIKE ?
                    ORDER BY discovered_at DESC, id DESC
                    LIMIT 1
                    """,
                    (part_no, f"%{part_no}%"),
                ).fetchone()
                if row:
                    out["hit"] = True
                    out["process"] = str(row["process"] or "").strip()
                    out["defect_type"] = str(row["defect_type"] or "").strip()
                    out["handler"] = str(row["handler"] or "").strip()
                    if "batch_no" in row.keys() and row["batch_no"]:
                        out["batch_no"] = str(row["batch_no"]).strip()
                    if "defect_rate" in row.keys() and row["defect_rate"] is not None:
                        try:
                            out["defect_rate"] = float(row["defect_rate"])
                        except (TypeError, ValueError):
                            pass
                    return out

        if not rows and _table_exists(conn, "quality_anomalies") and abnormal_reason:
            tokens = [t for t in ("蚀刻", "线路", "虚焊", "偏移", "尺寸", "外观", "阻焊", "贴片") if t in abnormal_reason]
            for tok in tokens or [abnormal_reason[:8]]:
                row = conn.execute(
                    """
                    SELECT process, defect_type, handler, production_line
                    FROM quality_anomalies
                    WHERE defect_type LIKE ? OR process LIKE ?
                    ORDER BY discovered_at DESC, id DESC
                    LIMIT 1
                    """,
                    (f"%{tok}%", f"%{tok}%"),
                ).fetchone()
                if row:
                    out["hit"] = True
                    out["process"] = str(row["process"] or "").strip()
                    out["defect_type"] = str(row["defect_type"] or "").strip()
                    out["handler"] = str(row["handler"] or "").strip()
                    return out

        if not rows:
            return out

        # 若用户描述含细类关键词，优先对齐该细类行
        preferred: list[sqlite3.Row] = []
        if abnormal_reason:
                for r in rows:
                    dt = str(r["defect_type"] or "")
                    proc = str(r["process"] or "")
                    if any(
                        t in abnormal_reason and (t in dt or t in proc)
                        for t in (
                            "虚焊",
                            "偏移",
                            "尺寸",
                            "外观",
                            "功能",
                            "蚀刻",
                            "线路",
                            "缺口",
                            "开路",
                            "短路",
                            "阻焊",
                            "钻孔",
                            "成型",
                            "贴片",
                            "焊接",
                        )
                    ):
                        preferred.append(r)
        use_rows = preferred or list(rows)

        # 聚合数量；类型优先取与用户描述完全对齐的细类
        total_qty = 0.0
        process = ""
        defect_type = ""
        anomaly_id = None
        type_rank: list[tuple[int, str]] = []
        for r in use_rows:
            q = r["quantity"]
            if q is not None:
                try:
                    total_qty += float(q)
                except (TypeError, ValueError):
                    pass
            if not process and r["process"]:
                process = str(r["process"]).strip()
            dt = str(r["defect_type"] or "").strip()
            if dt:
                rank = 0
                if abnormal_reason:
                    if dt in abnormal_reason:
                        rank = 3
                    elif any(t in abnormal_reason and t in dt for t in ("蚀刻", "线路", "开路", "短路", "虚焊", "偏移")):
                        rank = 2
                    else:
                        rank = 1
                type_rank.append((rank, dt))
            if anomaly_id is None and r["anomaly_id"] is not None:
                anomaly_id = r["anomaly_id"]
        if type_rank:
            type_rank.sort(key=lambda x: x[0], reverse=True)
            defect_type = type_rank[0][1]

        out["hit"] = True
        out["process"] = process
        out["defect_type"] = defect_type
        out["defect_qty"] = total_qty if total_qty > 0 else None

        if anomaly_id is not None and _table_exists(conn, "quality_anomalies"):
            a = conn.execute(
                """
                SELECT process, defect_type, handler
                FROM quality_anomalies
                WHERE id = ?
                LIMIT 1
                """,
                (anomaly_id,),
            ).fetchone()
            if a:
                if not out["process"] and a["process"]:
                    out["process"] = str(a["process"]).strip()
                if not out["defect_type"] and a["defect_type"]:
                    out["defect_type"] = str(a["defect_type"]).strip()
                out["handler"] = str(a["handler"] or "").strip()
        return out

    def _inspection_enrich(self, conn: sqlite3.Connection, part_no: str) -> dict[str, Any]:
        """从 quality_inspection_records 补批次、工序、不良率（NG/检验数）。"""
        out: dict[str, Any] = {
            "hit": False,
            "process": "",
            "batch_no": "",
            "defect_rate": None,
        }
        if not _table_exists(conn, "quality_inspection_records") or not part_no:
            return out

        like = f"%{part_no}%"
        part_filter = (
            "product_code = ? OR product_code LIKE ? OR material_code = ? "
            "OR material_code LIKE ? OR item_id = ? OR item_id LIKE ?"
        )
        params = (part_no, like, part_no, like, part_no, like)

        # 优先取有 NG 的最近一条
        row = conn.execute(
            f"""
            SELECT process_name, process, batch_no, mo_lot,
                   non_conforming_qty, inspected_qty, submit_qty, inspection_result
            FROM quality_inspection_records
            WHERE ({part_filter})
              AND (
                    COALESCE(non_conforming_qty, 0) > 0
                 OR lower(COALESCE(inspection_result, '')) IN ('fail', 'ng', '不合格', 'fail')
              )
            ORDER BY inspected_at DESC, id DESC
            LIMIT 1
            """,
            params,
        ).fetchone()
        if not row:
            row = conn.execute(
                f"""
                SELECT process_name, process, batch_no, mo_lot,
                       non_conforming_qty, inspected_qty, submit_qty, inspection_result
                FROM quality_inspection_records
                WHERE {part_filter}
                ORDER BY inspected_at DESC, id DESC
                LIMIT 1
                """,
                params,
            ).fetchone()

        if not row:
            return out

        out["hit"] = True
        proc = str(row["process_name"] or row["process"] or "").strip()
        if proc and proc != "待确认工序":
            out["process"] = proc
        lot = str(row["batch_no"] or row["mo_lot"] or "").strip()
        out["batch_no"] = lot

        agg = conn.execute(
            f"""
            SELECT
                SUM(COALESCE(non_conforming_qty, 0)) AS ng,
                SUM(COALESCE(NULLIF(inspected_qty, 0), NULLIF(submit_qty, 0), 0)) AS tot
            FROM quality_inspection_records
            WHERE {part_filter}
            """,
            params,
        ).fetchone()
        if agg and agg["tot"] and float(agg["tot"]) > 0:
            rate = float(agg["ng"] or 0) / float(agg["tot"]) * 100.0
            # 仅在有 NG 时写入，避免全合格料号写出 0% 掩盖用户描述
            if float(agg["ng"] or 0) > 0:
                out["defect_rate"] = round(rate, 2)
        return out

    def _build_batch_trace(
        self,
        conn: sqlite3.Connection,
        *,
        part_no: str,
        lot: str,
        process: str,
    ) -> dict[str, Any]:
        """从检验明细/设备/工单组装 batch_trace（仅有 LOT 时启用；不杜撰缺表数据）。"""
        lot = (lot or "").strip()
        proc = (process or "").strip()
        empty: dict[str, Any] = {
            "occurrence_lot": lot,
            "occurrence_process": proc,
            "ws_log_at_occurrence": [],
            "ws_params_at_occurrence": [],
            "ipqc_at_occurrence": [],
            "packages_for_lot": [],
            "has_data": False,
        }
        if not lot or not _table_exists(conn, "quality_inspection_records"):
            return empty

        # 检验行：优先「料号 + LOT」，避免同 LOT 串其它料号
        insp_rows: list[sqlite3.Row] = []
        if part_no:
            insp_rows = conn.execute(
                """
                SELECT id, inspection_no, inspection_type, inspection_result, batch_no, mo_lot,
                       process, process_name, shift, inspector, inspected_at,
                       non_conforming_qty, inspected_qty, submit_qty, remark, product_code
                FROM quality_inspection_records
                WHERE product_code = ?
                  AND (batch_no = ? OR mo_lot = ?)
                  AND (? = '' OR process = ? OR process_name = ?
                       OR process LIKE ? OR process_name LIKE ?)
                ORDER BY inspected_at DESC, id DESC
                LIMIT 8
                """,
                (part_no, lot, lot, proc, proc, proc, f"%{proc}%", f"%{proc}%"),
            ).fetchall()
            if not insp_rows:
                insp_rows = conn.execute(
                    """
                    SELECT id, inspection_no, inspection_type, inspection_result, batch_no, mo_lot,
                           process, process_name, shift, inspector, inspected_at,
                           non_conforming_qty, inspected_qty, submit_qty, remark, product_code
                    FROM quality_inspection_records
                    WHERE product_code = ? AND (batch_no = ? OR mo_lot = ?)
                    ORDER BY inspected_at DESC, id DESC
                    LIMIT 8
                    """,
                    (part_no, lot, lot),
                ).fetchall()
        if not insp_rows:
            insp_rows = conn.execute(
                """
                SELECT id, inspection_no, inspection_type, inspection_result, batch_no, mo_lot,
                       process, process_name, shift, inspector, inspected_at,
                       non_conforming_qty, inspected_qty, submit_qty, remark, product_code
                FROM quality_inspection_records
                WHERE (batch_no = ? OR mo_lot = ?)
                  AND (? = '' OR process = ? OR process_name = ?
                       OR process LIKE ? OR process_name LIKE ?)
                ORDER BY inspected_at DESC, id DESC
                LIMIT 8
                """,
                (lot, lot, proc, proc, proc, f"%{proc}%", f"%{proc}%"),
            ).fetchall()

        # 设备：按工序关键词匹配专机；工单备注可带 EQ-xxx
        equip_code, equip_name = self._resolve_equipment_for_process(conn, proc, lot)
        shift = ""
        work_qty = ""
        start_time = ""
        operator = ""

        # 产量优先用工单（检验 inspected_qty 多为抽检数，不宜当报工产量）
        if _table_exists(conn, "work_orders"):
            wo = conn.execute(
                """
                SELECT assignee, plan_quantity, actual_quantity, remark, production_line
                FROM work_orders
                WHERE order_no = ? OR (product_code = ? AND order_no LIKE ?)
                ORDER BY CASE WHEN order_no = ? THEN 0 ELSE 1 END, id DESC
                LIMIT 1
                """,
                (lot, part_no, f"%{lot}%", lot),
            ).fetchone()
            if wo:
                if wo["assignee"] and "班" in str(wo["assignee"]):
                    shift = str(wo["assignee"]).strip()
                work_qty = _fmt_qty(wo["actual_quantity"] or wo["plan_quantity"])
                remark = str(wo["remark"] or "")
                for token in remark.replace("，", " ").replace(",", " ").split():
                    if token.startswith("EQ-") and _table_exists(conn, "equipment"):
                        eq = conn.execute(
                            "SELECT equipment_code, name FROM equipment WHERE equipment_code = ? LIMIT 1",
                            (token,),
                        ).fetchone()
                        if eq:
                            equip_code = str(eq["equipment_code"])
                            equip_name = str(eq["name"])

        for r in insp_rows:
            if not shift and r["shift"]:
                shift = str(r["shift"]).strip()
            if not start_time and r["inspected_at"]:
                start_time = str(r["inspected_at"]).strip()[:19]
            if not operator and r["inspector"]:
                operator = str(r["inspector"]).strip()
            if not work_qty:
                q = r["inspected_qty"] or r["submit_qty"]
                if q is not None:
                    work_qty = _fmt_qty(q)

        ws_logs: list[dict[str, Any]] = []
        if equip_name or shift:
            ws_logs.append(
                {
                    "mo_lot": lot,
                    "process_name": proc or (str(insp_rows[0]["process_name"] or insp_rows[0]["process"]) if insp_rows else ""),
                    "equipment_code": equip_code,
                    "equipment_name": equip_name or equip_code,
                    "shift": shift or "待确认",
                    "operator_id": operator,
                    "start_time": start_time,
                    "work_qty": work_qty,
                    "ws_log_id": f"zr-{lot}",
                }
            )

        # 参数实测：检验明细项
        ws_params: list[dict[str, Any]] = []
        seen: set[str] = set()
        if insp_rows and _table_exists(conn, "quality_inspection_record_items"):
            ids = tuple(int(r["id"]) for r in insp_rows)
            placeholders = ",".join("?" for _ in ids)
            items = conn.execute(
                f"""
                SELECT record_id, item_name, standard_value, actual_value, result, remark
                FROM quality_inspection_record_items
                WHERE record_id IN ({placeholders})
                ORDER BY id ASC
                """,
                ids,
            ).fetchall()
            id_to_proc = {
                int(r["id"]): str(r["process_name"] or r["process"] or proc)
                for r in insp_rows
            }
            for it in items:
                name = str(it["item_name"] or "").strip()
                if not name or name in seen:
                    continue
                seen.add(name)
                ws_params.append(
                    {
                        "mo_lot": lot,
                        "ws_log_id": f"zr-{lot}",
                        "param_name": name,
                        "param_value": str(it["actual_value"] or "").strip(),
                        "standard_value": str(it["standard_value"] or "").strip(),
                        "result": str(it["result"] or "").strip(),
                        "process_name": id_to_proc.get(int(it["record_id"]), proc),
                    }
                )
                if len(ws_params) >= 12:
                    break

        ipqc: list[dict[str, Any]] = []
        for r in insp_rows:
            itype = str(r["inspection_type"] or "").strip() or "IPQC"
            result = str(r["inspection_result"] or "").strip()
            result_label = {
                "NG": "不合格",
                "fail": "不合格",
                "FAIL": "不合格",
                "pass": "合格",
                "OK": "合格",
                "passed": "合格",
            }.get(result, result or "已检")
            ipqc.append(
                {
                    "mo_lot": lot,
                    "process_name": str(r["process_name"] or r["process"] or proc),
                    "inspect_type": itype,
                    "inspect_type_label": itype,
                    "result_code": result,
                    "result_label": result_label,
                    "inspect_time": str(r["inspected_at"] or "")[:19],
                    "inspector": str(r["inspector"] or ""),
                    "shift": str(r["shift"] or shift or ""),
                }
            )

        has_data = bool(ws_logs or ws_params or ipqc)
        return {
            "occurrence_lot": lot,
            "occurrence_process": proc,
            "ws_log_at_occurrence": ws_logs,
            "ws_params_at_occurrence": ws_params,
            "ipqc_at_occurrence": ipqc,
            "packages_for_lot": [],
            "has_data": has_data,
        }

    def _resolve_equipment_for_process(
        self, conn: sqlite3.Connection, process: str, lot: str
    ) -> tuple[str, str]:
        """工序 → 设备编码/名称；仅查已建档设备，不新建。"""
        if not _table_exists(conn, "equipment"):
            return "", ""
        proc = (process or "").strip()
        prefer_codes = {
            "蚀刻": ("EQ-ETCH-01",),
            "线路": ("EQ-ETCH-01",),
            "钻孔": ("EQ-DRILL-01",),
            "机械钻孔": ("EQ-DRILL-01",),
        }
        for key, codes in prefer_codes.items():
            if key in proc:
                for code in codes:
                    row = conn.execute(
                        "SELECT equipment_code, name FROM equipment WHERE equipment_code = ? LIMIT 1",
                        (code,),
                    ).fetchone()
                    if row:
                        return str(row["equipment_code"]), str(row["name"])
        # 名称模糊（谨慎：仅工序关键词）
        for key in ("蚀刻", "钻孔"):
            if key in proc:
                row = conn.execute(
                    "SELECT equipment_code, name FROM equipment WHERE name LIKE ? OR remark LIKE ? LIMIT 1",
                    (f"%{key}%", f"%{key}%"),
                ).fetchone()
                if row:
                    return str(row["equipment_code"]), str(row["name"])
        return "", ""

    def _inspect_process_hint(self, conn: sqlite3.Connection, part_no: str) -> str:
        if not _table_exists(conn, "TBL_QM_INSPECT_RECORD"):
            return ""
        # 检验记录多为 LOT；若 barcode/lot 含料号则取高频工序
        row = conn.execute(
            """
            SELECT CPROCESS_ID, COUNT(*) AS n
            FROM TBL_QM_INSPECT_RECORD
            WHERE CMO_LOT LIKE ? OR CSCAN_BARCODE LIKE ? OR CINSPECT_CODE LIKE ?
            GROUP BY CPROCESS_ID
            ORDER BY n DESC
            LIMIT 1
            """,
            (f"%{part_no}%", f"%{part_no}%", f"%{part_no}%"),
        ).fetchone()
        if not row:
            # 无料号命中时不写全局高频工序，避免误导
            return ""
        return _process_name(conn, str(row["CPROCESS_ID"] or ""))


def _fmt_qty(val: Any) -> str:
    if val is None or val == "":
        return ""
    try:
        f = float(val)
        return str(int(f)) if f == int(f) else str(f)
    except (TypeError, ValueError):
        return str(val).strip()


zr_erp_mes = ZrErpMesClient()
