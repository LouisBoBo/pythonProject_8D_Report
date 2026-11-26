from __future__ import annotations

import logging
import re
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any, Iterator

from app.config import get_settings
from app.errors import MesDataUnavailableError
from app.schemas.mes import (
    MesComplaintDetail,
    MesComplaintSummary,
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

settings = get_settings()
logger = logging.getLogger(__name__)

ProcessRow = dict[str, object]

_USER_CODE_RE = re.compile(r"^\d{4,}$")

_FORBIDDEN_SQL = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|EXEC|EXECUTE|MERGE|CREATE|GRANT|REVOKE)\b",
    re.IGNORECASE,
)


def _assert_readonly_sql(sql: str) -> None:
    """MES 库仅允许 SELECT 只读查询。"""
    if not settings.mes_readonly:
        return
    normalized = " ".join(sql.strip().split())
    upper = normalized.upper()
    if not (upper.startswith("SELECT") or upper.startswith("WITH")):
        raise ValueError("MES 只读模式：仅允许 SELECT 查询")
    if _FORBIDDEN_SQL.search(normalized):
        raise ValueError("MES 只读模式：检测到非查询语句，已拒绝执行")


def _mes_execute(cursor, sql: str, params: tuple | list | None = None) -> None:
    _assert_readonly_sql(sql)
    if _mes_driver_backend() == "pymssql":
        sql = sql.replace("?", "%s")
    cursor.execute(sql, params or ())


_mes_driver: str | None = None


def _mes_driver_backend() -> str:
    """Mac 开发机常无 Microsoft ODBC 驱动，自动回退 pymssql + FreeTDS。"""
    global _mes_driver
    if _mes_driver:
        return _mes_driver
    preferred = settings.mes_odbc_driver.replace("{", "").replace("}", "")
    try:
        import pyodbc

        if preferred in pyodbc.drivers():
            _mes_driver = "pyodbc"
            return _mes_driver
    except ImportError:
        pass
    logger.info("未检测到 ODBC 驱动 %s，MES 查询使用 pymssql (FreeTDS)", preferred)
    _mes_driver = "pymssql"
    return _mes_driver


@contextmanager
def _mes_connection() -> Iterator[Any]:
    if _mes_driver_backend() == "pyodbc":
        import pyodbc

        with pyodbc.connect(settings.mes_connection_string, autocommit=True) as conn:
            yield conn
        return

    import pymssql

    conn = pymssql.connect(
        server=settings.mes_db_host,
        port=settings.mes_db_port,
        user=settings.mes_db_user,
        password=settings.mes_db_password,
        database=settings.mes_db_name,
        login_timeout=10,
        timeout=30,
    )
    try:
        yield conn
    finally:
        conn.close()


def _format_qty_text(val: object) -> str:
    if val is None or val == "":
        return ""
    try:
        f = float(val)
        if f == int(f):
            return str(int(f))
        return str(f)
    except (TypeError, ValueError):
        return str(val).strip()


def _parse_defect_rate(value: object) -> float | None:
    if value is None:
        return None
    text = str(value).strip().replace("%", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _parse_datetime(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    normalized = text.replace("Z", "").replace("T", " ")
    for fmt, size in (("%Y-%m-%d %H:%M:%S", 19), ("%Y-%m-%d", 10)):
        try:
            return datetime.strptime(normalized[:size], fmt)
        except ValueError:
            continue
    return None


def _looks_like_user_code(name: str) -> bool:
    text = (name or "").strip()
    if not text:
        return False
    if text.isdigit():
        return True
    return bool(_USER_CODE_RE.match(text))


def _is_real_person_name(name: str) -> bool:
    text = (name or "").strip()
    return bool(text) and text not in ("待确认", "未知", "-", "N/A", "null") and not _looks_like_user_code(text)


def _row_to_complaint_detail(row: dict) -> MesComplaintDetail:
    qty = row.get("defect_quantity")
    if qty is not None:
        try:
            qty = float(qty)
        except (TypeError, ValueError):
            qty = None
    ship_qty = row.get("shipment_quantity")
    if ship_qty is not None:
        try:
            ship_qty = float(ship_qty)
        except (TypeError, ValueError):
            ship_qty = None
    return MesComplaintDetail(
        id=int(row["id"]),
        c8d_number=row.get("c8d_number") or row.get("excep_code") or "",
        part_no=row.get("part_no") or "",
        customer_code=row.get("customer_code") or "",
        customer_name=row.get("customer_name") or "",
        defect_rate=_parse_defect_rate(row.get("defect_rate")),
        defect_quantity=qty,
        defect_type=str(row.get("defect_type") or "").strip() or None,
        excep_process=row.get("excep_process") or row.get("occurrence_process") or "",
        occurrence_process=row.get("occurrence_process") or row.get("excep_process") or row.get("duty_process") or "",
        outflow_process=row.get("outflow_process") or "",
        duty_process=row.get("duty_process") or row.get("occurrence_process") or "",
        outflow_responsible=row.get("outflow_responsible") or "",
        problem_desc=row.get("problem_desc") or "",
        complaint_date=_parse_datetime(row.get("complaint_date")),
        handling_method=row.get("handling_method") or "",
        responsible_unit=row.get("responsible_unit") or row.get("responsible_person") or "",
        complaint_type=row.get("complaint_type") or "",
        affected_amount=_parse_defect_rate(row.get("affected_amount")),
        shipment_quantity=ship_qty,
        product_stage=str(row.get("product_stage") or "").strip() or None,
    )

MOCK_COMPLAINTS: list[dict] = [
    {
        "id": 10001,
        "c8d_number": "8D-2026-001",
        "part_no": "B60P02L18423A0",
        "customer_code": "CUST001",
        "customer_name": "示例客户A",
        "defect_rate": 0.0,
        "defect_quantity": 120.0,
        "occurrence_process": "成型检验",
        "outflow_process": "出货检验",
        "problem_desc": "线路缺口，疑似油墨粘度异常",
        "complaint_date": datetime(2026, 6, 15, 9, 30),
        "handling_method": "隔离返工",
        "responsible_unit": "品质部",
        "complaint_type": "内部品质",
        "affected_amount": 5000.0,
    },
    {
        "id": 10002,
        "c8d_number": "8D-2026-002",
        "part_no": "B70K11M99231B1",
        "customer_code": "CUST002",
        "customer_name": "示例客户B",
        "defect_rate": 1.25,
        "defect_quantity": 45.0,
        "occurrence_process": "蚀刻",
        "outflow_process": "AOI",
        "problem_desc": "蚀刻不净，线宽超差",
        "complaint_date": datetime(2026, 6, 10, 14, 0),
        "handling_method": "报废",
        "responsible_unit": "生产一部",
        "complaint_type": "客户投诉",
        "affected_amount": 12000.0,
    },
]


D1_TEAM_INTRO = "成立专项改善小组，由品质部牵头，生产、工艺、设备部门协同参与。"
D1_MAX_MEMBERS = 8
_EQUIPMENT_DEFECT_KEYWORDS = (
    "钉床",
    "压伤",
    "PIN",
    "治具",
    "模具",
    "机台",
    "气压",
    "压力",
    "设备",
    "曝光",
    "CCD",
    "对位机",
    "偏位",
    "PAD偏移",
    "PAD位偏移",
    "BGA偏",
    "图形偏移",
    "钻孔",
    "漏钻",
    "掉刀",
    "断刀",
    "钻咀",
    "主轴",
)
_DEVICE_ROLE_PATTERNS = (
    "%设备工程师%",
    "%设备%工程师%",
    "%ME工程师%",
    "%机台%维修%",
    "%设备%经理%",
)


def _needs_equipment_engineer(abnormal_reason: str | None) -> bool:
    blob = abnormal_reason or ""
    return any(k in blob for k in _EQUIPMENT_DEFECT_KEYWORDS)

MOCK_D1_TEAMS: dict[str, dict] = {
    "A36P04K18871A0": {
        "leader": {"name": "张伟", "title": "品质经理"},
        "members": [
            {"name": "李明", "process": "开料", "role": "开料工艺工程师"},
            {"name": "王芳", "process": "内层", "role": "内层工艺工程师"},
            {"name": "陈强", "process": "压合", "role": "压合工艺工程师"},
            {"name": "刘洋", "process": "钻孔", "role": "钻孔工艺工程师"},
            {"name": "赵敏", "process": "电镀", "role": "电镀工艺工程师"},
            {"name": "孙杰", "process": "线路", "role": "线路工艺工程师"},
            {"name": "许婷", "process": "阻焊", "role": "阻焊工艺工程师"},
            {"name": "周涛", "process": "成型", "role": "成型工艺工程师"},
            {"name": "吴静", "process": "检验", "role": "检验工艺工程师"},
        ],
    },
    "B60P02L18423A0": {
        "leader": {"name": "张伟", "title": "品质经理"},
        "members": [
            {"name": "李明", "process": "开料", "role": "开料工艺工程师"},
            {"name": "王芳", "process": "内层", "role": "内层工艺工程师"},
            {"name": "陈强", "process": "压合", "role": "压合工艺工程师"},
            {"name": "刘洋", "process": "钻孔", "role": "钻孔工艺工程师"},
            {"name": "赵敏", "process": "电镀", "role": "电镀工艺工程师"},
            {"name": "孙杰", "process": "线路", "role": "线路工艺工程师"},
            {"name": "周涛", "process": "成型", "role": "成型工艺工程师"},
            {"name": "吴静", "process": "检验", "role": "检验工艺工程师"},
        ],
    },
    "B70K11M99231B1": {
        "leader": {"name": "黄磊", "title": "品质经理"},
        "members": [
            {"name": "郑凯", "process": "开料", "role": "开料工艺工程师"},
            {"name": "冯莉", "process": "内层", "role": "内层工艺工程师"},
            {"name": "何军", "process": "蚀刻", "role": "蚀刻工艺工程师"},
            {"name": "许婷", "process": "阻焊", "role": "阻焊工艺工程师"},
            {"name": "马超", "process": "AOI", "role": "AOI工艺工程师"},
            {"name": "林雪", "process": "出货检验", "role": "出货检验工艺工程师"},
        ],
    },
}

MOCK_ITEMS: dict[str, dict] = {
    "B60P02L18423A0": {
        "item_no": "B60P02L18423A0",
        "item_name": "双层PCB主板",
        "customer_name": "示例客户A",
        "item_spec": "1.6mm FR4",
    },
    "B70K11M99231B1": {
        "item_no": "B70K11M99231B1",
        "item_name": "四层PCB通信板",
        "customer_name": "示例客户B",
        "item_spec": "1.2mm FR4",
    },
}


def _normalize_process_label(text: str) -> str:
    return (text or "").strip().replace("工序", "")


def _process_name_matches(focus: str, process_name: str) -> bool:
    f = _normalize_process_label(focus)
    p = _normalize_process_label(process_name)
    if not f or not p:
        return False
    return f in p or p in f


def _score_d1_member_process(process_name: str, focus_processes: list[str], route_index: int) -> int:
    score = 0
    for i, focus in enumerate(focus_processes):
        if _process_name_matches(focus, process_name):
            score = max(score, 100 - i * 5)
    if score == 0:
        score = max(1, 40 - route_index)
    return score


def _dedupe_focus_processes(processes: list[str]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for raw in processes:
        label = _normalize_process_label(raw)
        if not label or label in seen:
            continue
        seen.add(label)
        ordered.append(raw.strip())
    return ordered


def collect_d1_focus_processes(
    *,
    duty_process: str | None = None,
    occurrence_process: str | None = None,
    excep_process: str | None = None,
    outflow_process: str | None = None,
    wip_processes: list[str] | None = None,
) -> list[str]:
    """D1 组员优先工序：责任/发生 → 异常 → 流出 → WIP。"""
    candidates: list[str] = []
    for value in (
        duty_process,
        occurrence_process,
        excep_process,
        outflow_process,
    ):
        if value:
            candidates.append(value)
    if wip_processes:
        candidates.extend(wip_processes)
    return _dedupe_focus_processes(candidates)


def format_d1_team_content(
    leader: MesD1TeamLeader,
    members: list[MesD1TeamMember],
    intro: str = D1_TEAM_INTRO,
) -> str:
    lines = [intro]
    leader_title = leader.title or "品质经理"
    if _is_real_person_name(leader.name):
        lines.append(f"组长：{leader.name} {leader_title}")
    for member in members:
        if not _is_real_person_name(member.name):
            continue
        role = member.role or "各工序工程师"
        lines.append(f"组员：{member.name} {role}")
    return "\n".join(lines)


class MesAdapter:
    def __init__(self) -> None:
        self._source = (settings.mes_source or "zr_sqlite").strip().lower()
        self._mock_mode = (
            self._source == "mock"
            or settings.mes_mock_mode
            or (self._source == "cimom" and not settings.mes_db_user)
        )

    def _use_zr_sqlite(self) -> bool:
        return self._source == "zr_sqlite" and not self._mock_mode

    def fetch_d1_team(
        self,
        part_no: str,
        *,
        focus_processes: list[str] | None = None,
        responsible_person: str | None = None,
        abnormal_reason: str | None = None,
        max_members: int = D1_MAX_MEMBERS,
    ) -> MesD1TeamInfo:
        """按料号查询 D1 团队：组长（品质经理优先，其次生产经理）+ 核心工序负责人。

        - 组长：TBL_SYS_USER + TBL_SYS_ORGANIZATION（CIS_DEPT_MANAGER=Y）
        - 组员：MI 工序 × 工作中心负责人；优先 focus_processes（客诉责任/发生/WIP 工序）
        - 设备类异常：补充设备工程师（角色表）
        """
        part_no = part_no.strip()
        focus = _dedupe_focus_processes(focus_processes or [])
        if self._use_zr_sqlite():
            from app.services.zr_erp_mes import zr_erp_mes

            return zr_erp_mes.fetch_d1_team(
                part_no,
                focus_processes=focus,
                responsible_person=responsible_person,
                abnormal_reason=abnormal_reason,
                max_members=max_members,
            )
        if self._mock_mode:
            return self._mock_d1_team(
                part_no,
                focus_processes=focus,
                responsible_person=responsible_person,
                abnormal_reason=abnormal_reason,
            )
        try:
            return self._query_d1_team(
                part_no,
                focus_processes=focus,
                responsible_person=responsible_person,
                abnormal_reason=abnormal_reason,
                max_members=max_members,
            )
        except Exception as exc:
            logger.exception("MES D1 团队查询失败 part_no=%s", part_no)
            if settings.mes_mock_fallback_enabled:
                return self._mock_d1_team(part_no)
            raise MesDataUnavailableError(
                f"MES 数据库查询 D1 团队失败（料号 {part_no}），"
                "请确认 MES_DB_* 配置正确，macOS 可执行 brew install freetds",
            ) from exc

    def _append_device_engineer_member(
        self,
        cursor,
        members: list[MesD1TeamMember],
        *,
        abnormal_reason: str | None,
        max_members: int,
    ) -> list[MesD1TeamMember]:
        """设备/钉床类异常补充设备工程师（MES 角色表）。"""
        if not _needs_equipment_engineer(abnormal_reason):
            return members
        if any("设备" in (m.role or "") or "设备" in (m.process or "") for m in members):
            return members
        device = self._fetch_role_leader(
            cursor,
            title="设备工程师",
            role_patterns=_DEVICE_ROLE_PATTERNS,
        )
        if not device or not _is_real_person_name(device.name):
            return members
        if any(m.name == device.name for m in members):
            return members
        out = list(members)
        out.insert(min(1, len(out)), MesD1TeamMember(name=device.name, process="设备", role="设备工程师"))
        return out[: max_members + 1]

    def _mock_d1_team(
        self,
        part_no: str,
        *,
        focus_processes: list[str] | None = None,
        responsible_person: str | None = None,
        abnormal_reason: str | None = None,
    ) -> MesD1TeamInfo:
        row = MOCK_D1_TEAMS.get(part_no)
        if not row:
            row = {
                "leader": {"name": "待确认", "title": "品质经理"},
                "members": [],
            }
        leader = MesD1TeamLeader(**row["leader"])
        members = [MesD1TeamMember(**m) for m in row["members"]]
        if focus_processes or responsible_person:
            proc_rows = [{"process_name": m.process, "process_id": None} for m in members]
            owners = {i: m.name for i, m in enumerate(members)}
            members = self._select_d1_members(
                proc_rows,
                owners,
                focus_processes=focus_processes or [],
                responsible_person=responsible_person,
            )
        if _needs_equipment_engineer(abnormal_reason) and not any(
            "设备" in (m.role or "") for m in members
        ):
            members.insert(
                min(1, len(members)),
                MesD1TeamMember(name="黄磊", process="设备", role="设备工程师"),
            )
        return MesD1TeamInfo(
            part_no=part_no,
            intro=D1_TEAM_INTRO,
            leader=leader,
            members=members,
            content=format_d1_team_content(leader, members),
            data_sources=["MOCK"],
            is_mock=True,
        )

    def _query_d1_team(
        self,
        part_no: str,
        *,
        focus_processes: list[str] | None = None,
        responsible_person: str | None = None,
        abnormal_reason: str | None = None,
        max_members: int = D1_MAX_MEMBERS,
    ) -> MesD1TeamInfo:
        """CIMOM 按料号查询：组长（品质经理→生产经理）+ 核心工序负责人。"""
        sources: list[str] = []
        focus = _dedupe_focus_processes(focus_processes or [])
        with _mes_connection() as conn:
            cursor = conn.cursor()
            leader = self._fetch_team_leader(cursor)
            if _is_real_person_name(leader.name):
                dept = "品质" if leader.title == "品质经理" else "生产"
                sources.append(f"TBL_SYS_USER({dept})")

            resolved_responsible = ""
            if responsible_person:
                resolved_responsible = self._resolve_user_display_name(cursor, responsible_person)

            processes = self._fetch_item_processes(cursor, part_no)
            if processes:
                sources.append("VW_MI_PROCESS_GENERAL")

            process_ids = [
                int(p["process_id"])
                for p in processes
                if p.get("process_id") is not None
            ]
            wc_owners = self._fetch_wc_process_owners(cursor, process_ids)
            if wc_owners:
                sources.append("TBL_BD_WC_PROCESS_LINK+TBL_OUTSOURCE_SHIFT_EMPLOYEE")

            members = self._select_d1_members(
                processes,
                wc_owners,
                focus_processes=focus,
                responsible_person=resolved_responsible or None,
                max_members=max_members,
            )
            members = self._append_device_engineer_member(
                cursor,
                members,
                abnormal_reason=abnormal_reason,
                max_members=max_members,
            )
            if focus and members:
                sources.append("D1:focus_processes")
            if _needs_equipment_engineer(abnormal_reason) and any(
                "设备" in (m.role or "") for m in members
            ):
                sources.append("TBL_SYS_ROLE:设备工程师")

        if not sources:
            sources.append("MES")

        return MesD1TeamInfo(
            part_no=part_no,
            intro=D1_TEAM_INTRO,
            leader=leader,
            members=members,
            content=format_d1_team_content(leader, members),
            data_sources=sources,
            is_mock=False,
        )

    def _resolve_user_display_name(self, cursor, user_key: str) -> str:
        """工号/CUSER_NAME → CDISPLAY_NAME。"""
        key = (user_key or "").strip()
        if not key:
            return ""
        if _is_real_person_name(key):
            return key
        sql = """
        SELECT TOP 1 COALESCE(NULLIF(u.CDISPLAY_NAME, ''), u.CUSER_NAME) AS display_name
        FROM TBL_SYS_USER u
        WHERE u.CSTATE = 'A'
          AND (u.CUSER_NAME = ? OR CAST(u.CID AS VARCHAR(32)) = ?)
        ORDER BY u.CID
        """
        _mes_execute(cursor, sql, (key, key))
        row = cursor.fetchone()
        name = str(row[0]).strip() if row and row[0] else ""
        return name if _is_real_person_name(name) else ""

    def _fetch_role_leader(
        self,
        cursor,
        *,
        title: str,
        role_patterns: tuple[str, ...],
    ) -> MesD1TeamLeader | None:
        """按系统角色名查负责人（组织表无配置时的兜底）。"""
        if not role_patterns:
            return None
        conditions = " OR ".join(f"r.CROLE_NAME LIKE N'{pat}'" for pat in role_patterns)
        sql = f"""
        SELECT TOP 1 COALESCE(NULLIF(u.CDISPLAY_NAME, ''), u.CUSER_NAME) AS leader_name
        FROM TBL_SYS_USER u
        INNER JOIN TBL_SYS_USER_ROLE_MAP m ON m.CUSER_ID = u.CID
        INNER JOIN TBL_SYS_ROLE r ON r.CID = m.CROLE_ID AND r.CSTATE = 'A'
        WHERE u.CSTATE = 'A'
          AND ({conditions})
        ORDER BY u.CID
        """
        _mes_execute(cursor, sql)
        row = cursor.fetchone()
        name = str(row[0]).strip() if row and row[0] else ""
        if not _is_real_person_name(name):
            return None
        return MesD1TeamLeader(name=name, title=title)

    def _fetch_dept_leader(self, cursor, *, dept: str) -> MesD1TeamLeader | None:
        """按部门类型查部门负责人（CIS_DEPT_MANAGER=Y）。"""
        if dept == "quality":
            org_filter = """
              AND (
                o.CORG_NAME LIKE N'%品质%'
                OR o.CORG_NAME LIKE N'%品保%'
                OR o.CORG_NAME LIKE N'%质量%'
                OR o.CORG_NO LIKE '%QM%'
                OR o.CORG_NO LIKE '%QA%'
              )
            """
            title = "品质经理"
        else:
            org_filter = """
              AND (
                o.CORG_NAME LIKE N'%生产%'
                OR o.CORG_NAME LIKE N'%制造%'
                OR o.CORG_NO LIKE '%PD%'
                OR o.CORG_NO LIKE '%PRD%'
                OR o.CORG_NO LIKE '%MFG%'
              )
            """
            title = "生产经理"

        sql = f"""
        SELECT TOP 1
            COALESCE(NULLIF(u.CDISPLAY_NAME, ''), u.CUSER_NAME) AS leader_name
        FROM TBL_SYS_USER u
        INNER JOIN TBL_SYS_USER_ORG_MAP m ON m.CUSER_ID = u.CID
        INNER JOIN TBL_SYS_ORGANIZATION o ON o.CID = m.CORG_ID
        WHERE u.CSTATE = 'A'
          AND o.CSTATE = 'A'
          AND UPPER(LTRIM(RTRIM(ISNULL(m.CIS_DEPT_MANAGER, '')))) IN ('Y', '1', 'TRUE')
          {org_filter}
        ORDER BY o.CORG_NO, u.CID
        """
        _mes_execute(cursor, sql)
        row = cursor.fetchone()
        name = str(row[0]).strip() if row and row[0] else ""
        if not _is_real_person_name(name):
            return None
        return MesD1TeamLeader(name=name, title=title)

    def _fetch_team_leader(self, cursor) -> MesD1TeamLeader:
        """D1 组长：品质经理 → 生产经理 → 角色表兜底。"""
        for dept in ("quality", "production"):
            leader = self._fetch_dept_leader(cursor, dept=dept)
            if leader:
                return leader
        for title, patterns in (
            ("品质经理", ("%品质经理%", "%品质%经理%", "%品保%经理%")),
            ("生产经理", ("%生产经理%", "%生产%经理%", "%制造%经理%")),
        ):
            leader = self._fetch_role_leader(cursor, title=title, role_patterns=patterns)
            if leader:
                return leader
        return MesD1TeamLeader(name="待确认", title="品质经理")

    def _fetch_item_processes(self, cursor, part_no: str) -> list[ProcessRow]:
        sql_mi = """
        SELECT DISTINCT
            p.CID AS process_id,
            p.CPROCESS_NO AS process_no,
            p.CPROCESS_NAME AS process_name
        FROM VW_MI_PROCESS_GENERAL mi
        INNER JOIN TBL_BD_PROCESS p
            ON p.CPROCESS_NO = mi.CPROCESS_NO AND p.CSTATE = 'A'
        WHERE mi.CITEM_NO = ?
        ORDER BY p.CPROCESS_NO
        """
        _mes_execute(cursor, sql_mi, (part_no,))
        processes = self._rows_to_process_list(cursor)
        if processes:
            return processes

        sql_route = """
        SELECT DISTINCT
            p.CID AS process_id,
            p.CPROCESS_NO AS process_no,
            p.CPROCESS_NAME AS process_name,
            r.CSEQ AS route_seq
        FROM VW_MO_ROUTE r
        INNER JOIN TBL_BD_PROCESS p
            ON p.CPROCESS_NO = r.CPROCESS_NO AND p.CSTATE = 'A'
        WHERE r.CITEM_NO = ?
        ORDER BY r.CSEQ, p.CPROCESS_NO
        """
        _mes_execute(cursor, sql_route, (part_no,))
        return self._rows_to_process_list(cursor)

    def _rows_to_process_list(self, cursor) -> list[ProcessRow]:
        columns = [c[0] for c in cursor.description]
        seen: set[int | str] = set()
        processes: list[ProcessRow] = []
        for row in cursor.fetchall():
            item = dict(zip(columns, row))
            key = item.get("process_id") or item.get("process_no") or item.get("process_name")
            if key in seen:
                continue
            seen.add(key)
            processes.append(item)
        return processes

    def _fetch_wc_process_owners(self, cursor, process_ids: list[int]) -> dict[int, str]:
        if not process_ids:
            return {}
        placeholders = ",".join("?" for _ in process_ids)
        sql = f"""
        SELECT
            wpl.CPROCESS_ID,
            COALESCE(NULLIF(u.CDISPLAY_NAME, ''), u.CUSER_NAME) AS owner_name
        FROM TBL_BD_WC_PROCESS_LINK wpl
        INNER JOIN TBL_OUTSOURCE_SHIFT_EMPLOYEE ose
            ON ose.CWC_ID = wpl.CWC_ID
        INNER JOIN TBL_SYS_USER u
            ON u.CID = ose.USER_ID AND u.CSTATE = 'A'
        WHERE wpl.CPROCESS_ID IN ({placeholders})
        ORDER BY wpl.CPROCESS_ID, ose.ID
        """
        _mes_execute(cursor, sql, process_ids)
        owners: dict[int, str] = {}
        for process_id, owner_name in cursor.fetchall():
            pid = int(process_id)
            if pid not in owners and owner_name:
                owners[pid] = str(owner_name).strip()
        return owners

    def _select_d1_members(
        self,
        processes: list[ProcessRow],
        wc_owners: dict[int, str | int],
        *,
        focus_processes: list[str],
        responsible_person: str | None,
        max_members: int = D1_MAX_MEMBERS,
    ) -> list[MesD1TeamMember]:
        """工序负责人；优先问题相关工序，同人只保留一条，上限 max_members。"""
        scored: list[tuple[int, MesD1TeamMember, bool]] = []
        seen_process_owner: set[tuple[str, str]] = set()

        for idx, proc in enumerate(processes):
            process_name = str(proc.get("process_name") or proc.get("process_no") or "").strip()
            if not process_name:
                continue
            process_id = proc.get("process_id")
            owner = ""
            if process_id is not None:
                owner = str(wc_owners.get(int(process_id), "") or "").strip()
            elif idx in wc_owners:
                owner = str(wc_owners[idx] or "").strip()
            if not _is_real_person_name(owner):
                continue
            key = (process_name, owner)
            if key in seen_process_owner:
                continue
            seen_process_owner.add(key)
            score = _score_d1_member_process(process_name, focus_processes, idx)
            scored.append(
                (
                    score,
                    MesD1TeamMember(
                        name=owner,
                        process=process_name,
                        role=f"{process_name}工艺工程师",
                    ),
                    any(_process_name_matches(fp, process_name) for fp in focus_processes),
                ),
            )

        if focus_processes and _is_real_person_name(responsible_person or ""):
            primary_process = focus_processes[0]
            if not any(member.name == responsible_person for _, member, _ in scored):
                scored.append(
                    (
                        120,
                        MesD1TeamMember(
                            name=responsible_person or "",
                            process=primary_process,
                            role=f"{primary_process}责任人",
                        ),
                        True,
                    ),
                )

        by_name: dict[str, tuple[int, MesD1TeamMember, bool]] = {}
        for score, member, matched in scored:
            prev = by_name.get(member.name)
            if prev is None or score > prev[0]:
                by_name[member.name] = (score, member, matched)

        ranked = sorted(by_name.values(), key=lambda item: (-item[0], item[1].process or ""))
        focus_hits = [member for _, member, matched in ranked if matched]
        if focus_hits:
            selected = focus_hits[:max_members]
        else:
            selected = [member for _, member in ranked[:max_members]]

        return selected

    def _row_to_summary(self, row: dict) -> MesComplaintSummary:
        return MesComplaintSummary(**row)

    def _row_to_detail(self, row: dict) -> MesComplaintDetail:
        return MesComplaintDetail(**row)

    def list_complaints(
        self,
        part_no: str | None = None,
        c8d_no: str | None = None,
        date_from: str | None = None,
        limit: int = 50,
    ) -> list[MesComplaintSummary]:
        if self._mock_mode:
            rows = MOCK_COMPLAINTS
            if part_no:
                rows = [r for r in rows if part_no.lower() in (r.get("part_no") or "").lower()]
            if c8d_no:
                rows = [r for r in rows if c8d_no.lower() in (r.get("c8d_number") or "").lower()]
            if date_from:
                dt_from = datetime.fromisoformat(date_from)
                rows = [r for r in rows if r.get("complaint_date") and r["complaint_date"] >= dt_from]
            return [self._row_to_summary(r) for r in rows[:limit]]

        return self._query_complaints(part_no, c8d_no, date_from, limit)

    def get_complaint(self, complaint_id: int) -> MesComplaintDetail | None:
        if self._mock_mode:
            for row in MOCK_COMPLAINTS:
                if row["id"] == complaint_id:
                    return self._row_to_detail(row)
            return None
        return self._query_complaint_detail(complaint_id)

    def _query_complaints(
        self,
        part_no: str | None,
        c8d_no: str | None,
        date_from: str | None,
        limit: int,
    ) -> list[MesComplaintSummary]:
        conditions = ["qc.CSTATE = 'A'"]
        params: list = []
        if part_no:
            conditions.append("qc.CFABRIC_MODEL LIKE ?")
            params.append(f"%{part_no}%")
        if c8d_no:
            conditions.append("qc.C8D_NUMBER LIKE ?")
            params.append(f"%{c8d_no}%")
        if date_from:
            conditions.append("qc.CCOMPLAINT_DATE >= ?")
            params.append(date_from)

        where = " AND ".join(conditions)
        sql = f"""
        SELECT TOP {int(limit)}
            qc.CID AS id,
            qc.C8D_NUMBER AS c8d_number,
            qc.CFABRIC_MODEL AS part_no,
            qc.CCUSTOMER_CODE AS customer_code,
            cust.CUSTOMER_NAME AS customer_name,
            qc.CDEFECT_RATE AS defect_rate,
            qc.CDEFECT_QUANTITY AS defect_quantity,
            proc.CPROCESS_NAME AS occurrence_process,
            qc.CPROBLEM_DESC AS problem_desc,
            qc.CCOMPLAINT_DATE AS complaint_date
        FROM TBL_QM_COMPLAINT qc
        LEFT JOIN TBL_BD_CUSTOMER cust ON cust.CUSTOMER_NO = qc.CCUSTOMER_CODE
        LEFT JOIN TBL_BD_PROCESS proc ON proc.CPROCESS_NO = qc.COCCURRENCE_PROCESS
        WHERE {where}
        ORDER BY qc.CCOMPLAINT_DATE DESC
        """
        with _mes_connection() as conn:
            cursor = conn.cursor()
            _mes_execute(cursor, sql, params)
            columns = [c[0] for c in cursor.description]
            return [self._row_to_summary(dict(zip(columns, row))) for row in cursor.fetchall()]

    def _query_complaint_detail(self, complaint_id: int) -> MesComplaintDetail | None:
        sql = """
        SELECT
            qc.CID AS id,
            qc.C8D_NUMBER AS c8d_number,
            qc.CFABRIC_MODEL AS part_no,
            qc.CCUSTOMER_CODE AS customer_code,
            cust.CUSTOMER_NAME AS customer_name,
            qc.CDEFECT_RATE AS defect_rate,
            qc.CDEFECT_QUANTITY AS defect_quantity,
            proc_occ.CPROCESS_NAME AS occurrence_process,
            proc_out.CPROCESS_NAME AS outflow_process,
            qc.CPROBLEM_DESC AS problem_desc,
            qc.CCOMPLAINT_DATE AS complaint_date,
            qc.CHANDLING_METHOD AS handling_method,
            qc.CRESPONSIBLE_UNIT AS responsible_unit,
            qc.CCOMPLAINT_TYPE AS complaint_type,
            qc.CAFFECTED_AMOUNT AS affected_amount
        FROM TBL_QM_COMPLAINT qc
        LEFT JOIN TBL_BD_CUSTOMER cust ON cust.CUSTOMER_NO = qc.CCUSTOMER_CODE
        LEFT JOIN TBL_BD_PROCESS proc_occ ON proc_occ.CPROCESS_NO = qc.COCCURRENCE_PROCESS
        LEFT JOIN TBL_BD_PROCESS proc_out ON proc_out.CPROCESS_NO = qc.COUTFLOW_PROCESS
        WHERE qc.CID = ?
        """
        with _mes_connection() as conn:
            cursor = conn.cursor()
            _mes_execute(cursor, sql, (complaint_id,))
            row = cursor.fetchone()
            if not row:
                return None
            columns = [c[0] for c in cursor.description]
            return self._row_to_detail(dict(zip(columns, row)))

    def get_trace_summary(self, complaint_id: int) -> dict:
        complaint = self.get_complaint(complaint_id)
        if not complaint:
            return {"complaint_id": complaint_id, "trace": "未找到客诉记录"}
        return {
            "complaint_id": complaint_id,
            "part_no": complaint.part_no,
            "defect_quantity": complaint.defect_quantity,
            "occurrence_process": complaint.occurrence_process,
            "trace": f"料号 {complaint.part_no} 在 {complaint.occurrence_process} 发现异常，"
            f"不良数量 {complaint.defect_quantity or '见追溯报告'}，详见 MES 追溯模块。",
        }

    def _query_cc_exception_details(self, part_no: str, limit: int = 20) -> list[MesComplaintDetail]:
        """客诉异常报告 TBL_QM_CC_EXCEPTION（与 GetPageData 同源）。"""
        sql = f"""
        SELECT TOP {int(limit)}
            e.CID AS id,
            e.CEXCEP_CODE AS c8d_number,
            e.CITEM_NO AS part_no,
            e.CCUSTOMER_NO AS customer_code,
            cust.CUSTOMER_NAME AS customer_name,
            e.CBAD_RATIO AS defect_rate,
            e.CBAD_QTY AS defect_quantity,
            e.CBAD_TYPE AS defect_type,
            e.CSHIPMENT_QTY AS shipment_quantity,
            p_excep.CPROCESS_NAME AS excep_process,
            p_duty.CPROCESS_NAME AS duty_process,
            p_excep.CPROCESS_NAME AS occurrence_process,
            p_out.CPROCESS_NAME AS outflow_process,
            e.CEXCEP_DESC AS problem_desc,
            e.COCCUR_DATE AS complaint_date,
            COALESCE(
                NULLIF(u_duty.CDISPLAY_NAME, ''),
                NULLIF(u_recv.CDISPLAY_NAME, ''),
                e.CDUTY_PROCESS_USER
            ) AS responsible_person,
            e.COUT_PROCESS_USER AS outflow_responsible,
            e.CPRODUCT_STAGE AS product_stage
        FROM TBL_QM_CC_EXCEPTION e
        LEFT JOIN TBL_BD_CUSTOMER cust ON cust.CUSTOMER_NO = e.CCUSTOMER_NO
        LEFT JOIN TBL_BD_PROCESS p_excep ON p_excep.CID = e.CEXCEP_PROCESS_ID
        LEFT JOIN TBL_BD_PROCESS p_duty ON p_duty.CID = e.CDUTY_PROCESS_ID
        LEFT JOIN TBL_BD_PROCESS p_out ON p_out.CID = e.COUT_PROCESS_ID
        LEFT JOIN TBL_SYS_USER u_duty
            ON u_duty.CUSER_NAME = e.CDUTY_PROCESS_USER AND u_duty.CSTATE = 'A'
        LEFT JOIN TBL_SYS_USER u_recv
            ON u_recv.CUSER_NAME = e.CRECEIVE_USER AND u_recv.CSTATE = 'A'
        WHERE e.CSTATE = 'A' AND e.CITEM_NO = ?
        ORDER BY e.COCCUR_DATE DESC, e.CID DESC
        """
        with _mes_connection() as conn:
            cursor = conn.cursor()
            _mes_execute(cursor, sql, (part_no,))
            columns = [c[0] for c in cursor.description]
            return [_row_to_complaint_detail(dict(zip(columns, row))) for row in cursor.fetchall()]

    def _fetch_cc_exceptions_http(self, part_no: str, limit: int = 20) -> list[MesComplaintDetail]:
        """GetPageData HTTP fallback（SQL 不可用时）。"""
        import httpx

        url = f"{settings.mes_api_base.rstrip('/')}/api/QM/CC/Approval/GetPageData"
        params = {
            "itemNo": part_no,
            "dataType": 1,
            "status": 0,
            "pageIndex": 1,
            "pageSize": limit,
            "startTime": settings.mes_query_start,
            "endTime": settings.mes_query_end,
            "excepProcessId": 0,
            "dutyProcessId": 0,
        }
        resp = httpx.get(url, params=params, timeout=float(settings.mes_http_timeout_seconds))
        resp.raise_for_status()
        payload = resp.json()
        inner = payload.get("data") or {}
        rows = inner.get("Datas") or []
        results: list[MesComplaintDetail] = []
        for idx, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            item_no = str(row.get("CITEM_NO") or "").strip()
            if item_no and item_no.upper() != part_no.upper():
                continue
            results.append(
                _row_to_complaint_detail(
                    {
                        "id": idx + 1,
                        "c8d_number": row.get("CEXCEP_CODE") or "",
                        "part_no": item_no or part_no,
                        "customer_code": row.get("CCUSTOMER_NO") or "",
                        "customer_name": row.get("CCUSTOMER_NAME") or "",
                        "defect_rate": row.get("CBAD_RATIO"),
                        "defect_quantity": row.get("CBAD_QTY"),
                        "defect_type": row.get("CBAD_TYPE"),
                        "shipment_quantity": row.get("CSHIPMENT_QTY"),
                        "excep_process": row.get("CEXCEP_PROCESS_NAME") or "",
                        "occurrence_process": row.get("CEXCEP_PROCESS_NAME")
                        or row.get("CDUTY_PROCESS_NAME")
                        or "",
                        "duty_process": row.get("CDUTY_PROCESS_NAME") or "",
                        "outflow_process": row.get("COUT_PROCESS_NAME") or "",
                        "problem_desc": row.get("CEXCEP_DESC") or "",
                        "complaint_date": row.get("COCCUR_DATE"),
                        "responsible_person": row.get("CDUTY_PROCESS_USER_NAME")
                        or row.get("CRECEIVE_USER_NAME")
                        or "",
                        "outflow_responsible": row.get("COUT_PROCESS_USER_NAME") or "",
                        "product_stage": row.get("CPRODUCT_STAGE"),
                    }
                )
            )
        return results

    def _query_wip_status(self, part_no: str, limit: int = 10) -> MesWipStatus:
        """按料号查 TBL_SFC_WIP（经 TBL_BD_ITEM.CITEM_ID 关联）。"""
        sql = f"""
        SELECT TOP {int(limit)}
            w.CWIP_NO AS wip_no,
            w.CQTY AS qty,
            p.CPROCESS_NAME AS process_name
        FROM TBL_SFC_WIP w
        INNER JOIN TBL_BD_ITEM i ON i.CID = w.CITEM_ID AND i.CSTATE = 'A'
        LEFT JOIN TBL_BD_PROCESS p ON p.CID = w.CPROCESS_ID
        WHERE i.CITEM_NO = ?
          AND w.CSTATE = 'A'
          AND w.CQTY > 0
        ORDER BY w.CDATETIME_MODIFIED DESC
        """
        with _mes_connection() as conn:
            cursor = conn.cursor()
            _mes_execute(cursor, sql, (part_no,))
            columns = [c[0] for c in cursor.description]
            lines: list[MesWipLine] = []
            for row in cursor.fetchall():
                data = dict(zip(columns, row))
                qty = data.get("qty")
                try:
                    qty_f = float(qty) if qty is not None else 0.0
                except (TypeError, ValueError):
                    qty_f = 0.0
                if qty_f <= 0:
                    continue
                qty_text = str(int(qty_f)) if qty_f == int(qty_f) else str(qty_f)
                lines.append(
                    MesWipLine(
                        wip_no=str(data.get("wip_no") or "").strip(),
                        process=str(data.get("process_name") or "").strip(),
                        qty=qty_text,
                    )
                )
        return MesWipStatus(has_wip=bool(lines), lines=lines)

    def _fetch_wip_status(self, part_no: str) -> MesWipStatus:
        if self._mock_mode:
            from app.services.batch30_mock import get_batch30_mock

            batch = get_batch30_mock(part_no)
            if batch and batch.get("has_wip"):
                procs = batch.get("wip_processes") or ["相关工序"]
                lines = [
                    MesWipLine(wip_no=f"WIP-{i + 1}", process=str(p), qty="")
                    for i, p in enumerate(procs[:10])
                    if p
                ]
                return MesWipStatus(has_wip=bool(lines), lines=lines)
            return MesWipStatus(has_wip=False, lines=[])
        try:
            return self._query_wip_status(part_no)
        except Exception as exc:
            logger.warning("MES TBL_SFC_WIP 查询失败 part_no=%s: %s", part_no, exc)
            return MesWipStatus(has_wip=False, lines=[])

    def _list_part_complaint_details(
        self,
        part_no: str,
        limit: int = 20,
    ) -> tuple[list[MesComplaintDetail], list[str]]:
        sources: list[str] = []
        if self._mock_mode:
            mock_rows = [
                self._row_to_detail(r)
                for r in MOCK_COMPLAINTS
                if part_no.lower() in (r.get("part_no") or "").lower()
            ]
            if not mock_rows:
                from app.services.batch30_mock import get_batch30_mock

                batch = get_batch30_mock(part_no)
                if batch:
                    row = {
                        "id": batch.get("id") or abs(hash(part_no)) % 900000 + 100000,
                        "part_no": part_no,
                        **{k: v for k, v in batch.items() if k not in ("has_wip", "wip_processes")},
                    }
                    mock_rows = [self._row_to_detail(row)]
            return mock_rows[:limit], ["MOCK"]

        records: list[MesComplaintDetail] = []
        try:
            records = self._query_cc_exception_details(part_no, limit)
            if records:
                sources.append("TBL_QM_CC_EXCEPTION")
        except Exception as exc:
            logger.warning("MES TBL_QM_CC_EXCEPTION 查询失败 part_no=%s: %s", part_no, exc)

        if not records:
            try:
                summaries = self._query_complaints(part_no, None, None, limit)
                if summaries:
                    sources.append("TBL_QM_COMPLAINT")
                    for summary in summaries:
                        detail = self._query_complaint_detail(summary.id)
                        records.append(detail or MesComplaintDetail(**summary.model_dump()))
            except Exception as exc:
                logger.warning("MES TBL_QM_COMPLAINT 查询失败 part_no=%s: %s", part_no, exc)

        if not records:
            try:
                records = self._fetch_cc_exceptions_http(part_no, limit)
                if records:
                    sources.append("GetPageData HTTP")
            except Exception as exc:
                logger.warning("MES GetPageData HTTP 失败 part_no=%s: %s", part_no, exc)

        return records, sources

    def fetch_part_data_bundle(self, part_no: str, abnormal_reason: str) -> MesPartDataBundle:
        """按料号聚合 MES/数据库数据，作为 D1-D8 各步生成的数据支撑。"""
        part_no = part_no.strip()
        abnormal_reason = abnormal_reason.strip()
        if self._use_zr_sqlite():
            from app.services.zr_erp_mes import zr_erp_mes

            return zr_erp_mes.fetch_part_data_bundle(part_no, abnormal_reason)

        sources: list[str] = []

        records, record_sources = self._list_part_complaint_details(part_no, limit=20)
        sources.extend(record_sources)

        summaries = [MesComplaintSummary(**r.model_dump()) for r in records]
        primary = self._pick_primary_complaint(summaries, abnormal_reason)
        primary_detail = None
        if primary:
            primary_detail = next((r for r in records if r.id == primary.id), None)
            if not primary_detail:
                primary_detail = MesComplaintDetail(**primary.model_dump())

        historical = [
            MesHistoricalCase(
                c8d_number=c.c8d_number or "",
                problem_desc=c.problem_desc or "",
                occurrence_process=c.occurrence_process or "",
                defect_rate=f"{c.defect_rate:.2f}%" if c.defect_rate is not None else "",
                complaint_date=c.complaint_date.date().isoformat() if c.complaint_date else "",
            )
            for c in summaries[:10]
        ]

        try:
            item_info = self._fetch_item_info(part_no)
            if item_info and item_info.item_name:
                sources.append("TBL_BD_ITEM")
                sources.append("TBL_BD_CUSTOMER")
        except Exception as exc:
            logger.warning("MES 物料信息查询失败 part_no=%s: %s", part_no, exc)
            item_info = None

        if not item_info:
            item_info = MesItemInfo(item_no=part_no)

        defect_stats = self._calc_defect_stats(summaries, primary_detail)

        if not sources:
            sources.append("用户输入")

        wip_status = self._fetch_wip_status(part_no)
        if wip_status.has_wip and "TBL_SFC_WIP" not in sources:
            sources.append("TBL_SFC_WIP")

        focus_processes = collect_d1_focus_processes(
            duty_process=primary_detail.duty_process if primary_detail else None,
            occurrence_process=primary_detail.occurrence_process if primary_detail else None,
            excep_process=primary_detail.excep_process if primary_detail else None,
            outflow_process=primary_detail.outflow_process if primary_detail else None,
            wip_processes=[ln.process for ln in wip_status.lines if ln.process],
        )
        responsible_person = primary_detail.responsible_unit if primary_detail else None

        try:
            d1_team = self.fetch_d1_team(
                part_no,
                focus_processes=focus_processes,
                responsible_person=responsible_person,
                abnormal_reason=abnormal_reason,
            )
            if d1_team.data_sources:
                for src in d1_team.data_sources:
                    if src not in sources:
                        sources.append(src)
        except MesDataUnavailableError as exc:
            logger.warning("D1 团队查询跳过 part_no=%s: %s", part_no, exc)
            d1_team = None
            sources.append("D1团队:SQL不可用")

        shipment_qty_text = _format_qty_text(
            primary_detail.shipment_quantity if primary_detail else None
        )

        return MesPartDataBundle(
            part_no=part_no,
            abnormal_reason=abnormal_reason,
            primary_complaint=primary_detail,
            historical_complaints=historical,
            item_info=item_info,
            defect_stats=defect_stats,
            d1_team=d1_team,
            wip_status=wip_status,
            shipment_quantity=shipment_qty_text,
            data_sources=sources,
        )

    def _pick_primary_complaint(
        self,
        complaints: list[MesComplaintSummary],
        abnormal_reason: str,
    ) -> MesComplaintSummary | None:
        if not complaints:
            return None
        reason_lower = abnormal_reason.lower()
        scored: list[tuple[int, MesComplaintSummary]] = []
        for c in complaints:
            score = 0
            desc = (c.problem_desc or "").lower()
            if reason_lower and reason_lower in desc:
                score += 12
            for token in re.split(r"[/、，,\s]+", reason_lower):
                if len(token) >= 2 and token in desc:
                    score += 3
            proc = c.occurrence_process or c.excep_process or c.duty_process or ""
            if proc and proc in abnormal_reason:
                score += 8
            if c.complaint_date:
                score += 1
            scored.append((score, c))
        scored.sort(key=lambda x: x[0], reverse=True)
        return scored[0][1]

    def _fetch_item_info(self, part_no: str) -> MesItemInfo | None:
        if self._mock_mode:
            row = MOCK_ITEMS.get(part_no)
            if row:
                return MesItemInfo(**row)
            from app.services.batch30_mock import get_batch30_mock

            batch = get_batch30_mock(part_no)
            if batch and batch.get("customer_name"):
                return MesItemInfo(
                    item_no=part_no,
                    item_name="PCB产品",
                    customer_name=str(batch["customer_name"]),
                    item_spec="",
                )
            return MesItemInfo(item_no=part_no, item_name="PCB产品", customer_name="", item_spec="")
        return self._query_item_info(part_no)

    def _query_item_info(self, part_no: str) -> MesItemInfo | None:
        sql = """
        SELECT TOP 1
            i.CITEM_NO AS item_no,
            i.CITEM_NAME AS item_name,
            i.CITEM_SPEC AS item_spec,
            c.CUSTOMER_NAME AS customer_name
        FROM TBL_BD_ITEM i
        LEFT JOIN TBL_BD_CUSTOMER c ON c.CUSTOMER_NO = i.CUSTOMER_CODE
        WHERE i.CITEM_NO = ?
        """
        with _mes_connection() as conn:
            cursor = conn.cursor()
            _mes_execute(cursor, sql, (part_no,))
            row = cursor.fetchone()
            if not row:
                return MesItemInfo(item_no=part_no)
            columns = [c[0] for c in cursor.description]
            return MesItemInfo(**dict(zip(columns, row)))

    def _calc_defect_stats(
        self,
        complaints: list[MesComplaintSummary],
        primary: MesComplaintDetail | None,
    ) -> MesDefectStats:
        if not complaints:
            rate = primary.defect_rate if primary and primary.defect_rate is not None else None
            return MesDefectStats(
                avg_defect_rate=f"{rate:.2f}%" if rate is not None else "0.00%",
                total_defect_qty=str(int(primary.defect_quantity)) if primary and primary.defect_quantity else "",
                recent_process=primary.occurrence_process if primary else "",
                complaint_count=1 if primary else 0,
            )
        rates = [c.defect_rate for c in complaints if c.defect_rate is not None]
        qtys = [c.defect_quantity for c in complaints if c.defect_quantity is not None]
        avg_rate = sum(rates) / len(rates) if rates else 0.0
        total_qty = sum(qtys) if qtys else 0
        recent = ""
        if primary:
            recent = primary.occurrence_process or primary.excep_process or primary.duty_process or ""
        if not recent and complaints:
            recent = complaints[0].occurrence_process or ""
        return MesDefectStats(
            avg_defect_rate=f"{avg_rate:.2f}%",
            total_defect_qty=str(int(total_qty)) if total_qty else "",
            recent_process=recent or "",
            complaint_count=len(complaints),
        )


mes_adapter = MesAdapter()
