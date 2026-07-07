#!/usr/bin/env python3
"""RAGFlow 核心文档安全批量解析（品质 8D + 作业指导书，第一阶段）。

筛选范围（P0 核心）：
  - 12. FMEA（全部）
  - 11. 控制计划 CP（全部）
  - 3 三阶 作业指引（全部作业指导书）
  - 2. 二阶 程序文件中的品质/8D 相关（ZL-OP-16/17/18/35、纠正预防、不合格等）
  - 知识库中文件名含 8D / 改善报告 的文档（排除 UUID 随机名旧垃圾）

运行模式：
  - 默认每次只解析 1 个文档，完成后再解析下一个（--batch-size 1）
  - --continuous：24 小时不间断，无交互确认，遇错记录后继续
  - 每个文档实时输出解析状态（进度 / chunks / 最新日志行）
  - 状态断点续跑：docs/batch_results/ragflow_core_parse_state.json

用法：
  # 预览
  python3 scripts/ragflow_batch_parse_core.py

  # 单文档连续解析（推荐后台跑）
  python3 scripts/ragflow_batch_parse_core.py --execute --confirm PARSE --continuous --xlsx-chunk-128

  # 前台试跑 3 个
  python3 scripts/ragflow_batch_parse_core.py --execute --confirm PARSE --max-docs 3

环境变量：RAGFLOW_BASE_URL / RAGFLOW_API_KEY / RAGFLOW_DATASET_ID
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_UPLOAD_STATE = ROOT / "docs" / "batch_results" / "ragflow_upload_state.json"
DEFAULT_MANIFEST = ROOT / "docs" / "batch_results" / "ragflow_core_parse_manifest.json"
DEFAULT_PARSE_STATE = ROOT / "docs" / "batch_results" / "ragflow_core_parse_state.json"
DEFAULT_LOG = ROOT / "docs" / "batch_results" / "ragflow_core_parse.log"
DEFAULT_JOURNAL = ROOT / "docs" / "batch_results" / "ragflow_core_parse_journal.jsonl"
DEFAULT_EXTENDED_MANIFEST = ROOT / "docs/batch_results/ragflow_extended_parse_manifest.json"
DEFAULT_EXTENDED_PARSE_STATE = ROOT / "docs/batch_results/ragflow_extended_parse_state.json"
DEFAULT_EXTENDED_LOG = ROOT / "docs/batch_results/ragflow_extended_parse_daemon.log"
DEFAULT_EXTENDED_JOURNAL = ROOT / "docs/batch_results/ragflow_extended_parse_journal.jsonl"

CONFIRM_TOKEN = "PARSE"
MAX_BATCH_HARD_LIMIT = 10
QUEUE_MARKERS = ("ahead in the queue", "tasks are ahead")
QUEUE_AHEAD_RE = re.compile(r"(\d+)\s+tasks?\s+are\s+ahead", re.I)
QUEUE_DEADLOCK_AHEAD = 50
WARMUP_SEC = 90
UUID_NAME_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.",
    re.I,
)

CORE_TOP_DIRS = frozenset({"12. FMEA", "11. 控制计划 CP"})

# extended 范围：核心批次已完成的三阶/CP/FMEA 不再纳入
CORE_HANDLED_DIRS = frozenset({"3 三阶 作业指引", "11. 控制计划 CP", "12. FMEA"})
EXTENDED_DIR_ORDER = (
    "1. 一阶 管理手册",
    "2. 二阶 程序文件",
    "4.  外来文件 (外来文件、客户宝典、供应商MSDS、供应商环保资料）",
    "6.  公司简介",
    "7.  设备台帐",
    "8.  外校清单",
    "9.  合格供应商一览表",
    "10. 成品第三方检测报告",
)

ERJIE_QUALITY_KEYWORDS = (
    "ZL-OP-16", "ZL-OP-17", "ZL-OP-18", "ZL-OP-35",
    "ZL-QD", "ZL-RP", "不合格", "纠正", "预防", "FMEA", "8D", "8d", "改善报告",
)
KB_8D_NAME_KEYWORDS = ("8D", "8d", "改善报告", "8D改善")
OBSOLETE_PATH_KEYWORDS = ("作废", "/旧版", "\\旧版")
IMAGE_SUFFIXES = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".svg", ".ico",
})


@dataclass
class CoreDoc:
    doc_id: str
    name: str
    rel_hint: str
    category: str
    run: str = "UNSTART"
    chunk_count: int = 0


@dataclass
class ParseState:
    completed_doc_ids: list[str] = field(default_factory=list)
    failed_doc_ids: list[str] = field(default_factory=list)
    skipped_doc_ids: list[str] = field(default_factory=list)
    last_batch_at: str = ""
    batches_run: int = 0
    docs_processed: int = 0

    @classmethod
    def load(cls, path: Path) -> ParseState:
        if not path.is_file():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            completed_doc_ids=list(data.get("completed_doc_ids") or []),
            failed_doc_ids=list(data.get("failed_doc_ids") or []),
            skipped_doc_ids=list(data.get("skipped_doc_ids") or []),
            last_batch_at=data.get("last_batch_at") or "",
            batches_run=int(data.get("batches_run") or 0),
            docs_processed=int(data.get("docs_processed") or 0),
        )

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "completed_doc_ids": self.completed_doc_ids,
                    "failed_doc_ids": self.failed_doc_ids,
                    "skipped_doc_ids": self.skipped_doc_ids,
                    "last_batch_at": self.last_batch_at,
                    "batches_run": self.batches_run,
                    "docs_processed": self.docs_processed,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )


def _load_dotenv() -> None:
    env_path = ROOT / ".env"
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def _norm_path(path: str) -> str:
    return path.replace("\\", "/")


def is_obsolete_path(path: str) -> bool:
    return any(k in _norm_path(path) for k in OBSOLETE_PATH_KEYWORDS)


def is_image_file(name: str) -> bool:
    return Path(name).suffix.lower() in IMAGE_SUFFIXES


def classify_core(rel_or_name: str, *, include_obsolete: bool = False) -> tuple[bool, str]:
    p = _norm_path(rel_or_name)
    if not include_obsolete and is_obsolete_path(p):
        return False, ""
    top = p.split("/")[0] if "/" in p else p
    if top in CORE_TOP_DIRS:
        return True, "control_fmea"
    if top.startswith("3") and "三阶" in top and "作业指引" in top:
        return True, "zuoye_zhiyin"
    if top.startswith("2") and "二阶" in top and any(k in p for k in ERJIE_QUALITY_KEYWORDS):
        return True, "erjie_quality"
    if any(k in p for k in KB_8D_NAME_KEYWORDS) and not UUID_NAME_RE.match(Path(p).name):
        return True, "report_8d"
    if "作业指导书" in p or "作业指引" in p:
        return True, "zuoye_keyword"
    if "品质部" in p or "（QD）" in p:
        return True, "quality_dept"
    return False, ""


def is_kb_8d_standalone(name: str) -> bool:
    if UUID_NAME_RE.match(Path(name).name):
        return False
    return any(k in name for k in KB_8D_NAME_KEYWORDS)


def ask_yes_no(prompt: str, *, default: bool = False) -> bool:
    hint = "[Y/n]" if default else "[y/N]"
    while True:
        try:
            ans = input(f"{prompt} {hint} ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n已取消。")
            return False
        if not ans:
            return default
        if ans in {"y", "yes", "是", "继续"}:
            return True
        if ans in {"n", "no", "否", "停止"}:
            return False
        print("请输入 y/yes/是 或 n/no/否")


def tail_progress_msg(msg: str, n: int = 80) -> str:
    text = (msg or "").strip().replace("\n", " | ")
    return text[-n:] if len(text) > n else text


class RagflowParseClient:
    def __init__(self, base_url: str, api_key: str, timeout: float = 120.0) -> None:
        try:
            import httpx
        except ImportError as exc:
            raise SystemExit("缺少 httpx: pip install -r scripts/requirements-ragflow-upload.txt") from exc
        self._httpx = httpx
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self._headers = {"Authorization": f"Bearer {api_key}"}

    def _request_with_retry(
        self,
        method: str,
        url: str,
        *,
        retries: int = 8,
        retry_wait: float = 15.0,
        extra_headers: dict[str, str] | None = None,
        **kwargs: Any,
    ):
        headers = {**self._headers, **(extra_headers or {})}
        last_exc: Exception | None = None
        for attempt in range(1, retries + 1):
            try:
                with self._httpx.Client(timeout=self.timeout) as client:
                    resp = getattr(client, method)(url, headers=headers, **kwargs)
                    resp.raise_for_status()
                    return resp
            except (self._httpx.HTTPStatusError, self._httpx.TransportError) as exc:
                last_exc = exc
                retryable = isinstance(exc, self._httpx.TransportError)
                if isinstance(exc, self._httpx.HTTPStatusError):
                    retryable = exc.response.status_code in {502, 503, 504, 429}
                if not retryable or attempt >= retries:
                    raise
                time.sleep(retry_wait)
        raise last_exc  # pragma: no cover

    def _check_payload(self, payload: dict[str, Any], action: str) -> None:
        if payload.get("code") != 0:
            raise RuntimeError(f"{action} 失败: {payload.get('message')}")

    def list_all_documents(self, dataset_id: str) -> list[dict[str, Any]]:
        docs: list[dict[str, Any]] = []
        page = 1
        while True:
            resp = self._request_with_retry(
                "get",
                f"{self.base_url}/api/v1/datasets/{dataset_id}/documents",
                params={"page": page, "page_size": 100, "orderby": "create_time", "desc": True},
            )
            payload = resp.json()
            self._check_payload(payload, "list documents")
            data = payload.get("data") or {}
            batch = data.get("docs") or []
            if not batch:
                break
            docs.extend(batch)
            if page * 100 >= (data.get("total") or 0):
                break
            page += 1
        return docs

    def get_doc(self, dataset_id: str, doc_id: str, all_docs: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
        docs = all_docs if all_docs is not None else self.list_all_documents(dataset_id)
        return next((d for d in docs if d.get("id") == doc_id), None)

    def count_running(self, dataset_id: str, all_docs: list[dict[str, Any]] | None = None) -> int:
        docs = all_docs if all_docs is not None else self.list_all_documents(dataset_id)
        return sum(1 for d in docs if d.get("run") == "RUNNING")

    def trigger_parse(self, dataset_id: str, document_ids: list[str]) -> None:
        if not document_ids:
            return
        resp = self._request_with_retry(
            "post",
            f"{self.base_url}/api/v1/datasets/{dataset_id}/chunks",
            extra_headers={"Content-Type": "application/json"},
            json={"document_ids": document_ids},
        )
        self._check_payload(resp.json(), "trigger parse")

    def set_chunk_token_num(self, dataset_id: str, document_id: str, chunk: int) -> None:
        url = f"{self.base_url}/api/v1/datasets/{dataset_id}/documents/{document_id}"
        parser_config = {
            "chunk_token_num": chunk,
            "delimiter": "\n",
            "html4excel": False,
            "layout_recognize": "DeepDOC",
            "raptor": {"use_raptor": False},
            "graphrag": {"use_graphrag": False},
        }
        resp = self._request_with_retry(
            "put",
            url,
            extra_headers={"Content-Type": "application/json"},
            json={"chunk_method": "naive", "parser_config": parser_config},
        )
        self._check_payload(resp.json(), "update doc config")


def collect_core_id_hints(
    upload_state_path: Path,
    all_docs: list[dict[str, Any]],
    *,
    include_obsolete: bool,
) -> dict[str, tuple[str, str]]:
    """收集所有核心文档 id（含已 DONE 的），用于启动时与 RAGFlow 同步。"""
    id_to_hint: dict[str, tuple[str, str]] = {}
    if upload_state_path.is_file():
        state = json.loads(upload_state_path.read_text(encoding="utf-8"))
        for item in state.get("uploaded_files") or []:
            rel = item.get("rel_path") or item.get("name") or ""
            ok, cat = classify_core(rel, include_obsolete=include_obsolete)
            if not ok:
                continue
            for doc_id in item.get("doc_ids") or []:
                id_to_hint[doc_id] = (rel, cat)

    for doc in all_docs:
        doc_id = doc.get("id") or ""
        name = doc.get("name") or ""
        if doc_id and doc_id not in id_to_hint and is_kb_8d_standalone(name):
            id_to_hint[doc_id] = (name, "report_8d_kb")
    return id_to_hint


def is_doc_parsed(doc: dict[str, Any] | None) -> bool:
    return bool(doc) and doc.get("run") == "DONE" and int(doc.get("chunk_count") or 0) > 0


def build_core_candidates(
    *,
    all_docs: list[dict[str, Any]],
    upload_state_path: Path,
    include_cancel: bool,
    include_obsolete: bool,
) -> list[CoreDoc]:
    id_to_hint = collect_core_id_hints(
        upload_state_path, all_docs, include_obsolete=include_obsolete
    )

    allowed_runs = {"UNSTART", "CANCEL", "FAIL"}
    if not include_cancel:
        allowed_runs.discard("CANCEL")

    out: list[CoreDoc] = []
    for doc_id, (hint, cat) in id_to_hint.items():
        doc = next((d for d in all_docs if d.get("id") == doc_id), None)
        if not doc:
            continue
        run = doc.get("run") or "UNKNOWN"
        chunks = int(doc.get("chunk_count") or 0)
        # 已解析成功（有分块）一律跳过，避免重复解析
        if run == "DONE" and chunks > 0:
            continue
        if run not in allowed_runs:
            continue
        out.append(
            CoreDoc(
                doc_id=doc_id,
                name=doc.get("name") or hint,
                rel_hint=hint,
                category=cat,
                run=run,
                chunk_count=int(doc.get("chunk_count") or 0),
            )
        )

    cat_order = {
        "erjie_quality": 0, "report_8d": 1, "report_8d_kb": 1,
        "zuoye_zhiyin": 2, "zuoye_keyword": 2, "quality_dept": 3, "control_fmea": 4,
    }
    out.sort(key=lambda x: (cat_order.get(x.category, 9), x.name))
    return out


def _extended_dir_priority(dir_name: str) -> int:
    for i, d in enumerate(EXTENDED_DIR_ORDER):
        if dir_name == d:
            return i
    return 99


def _doc_top_dir(rel_or_name: str) -> str:
    p = _norm_path(rel_or_name)
    return p.split("/")[0] if "/" in p else p


def _extended_dir_category(dir_name: str) -> str:
    if dir_name.startswith("1."):
        return "yijie"
    if dir_name.startswith("2."):
        return "erjie_other"
    if dir_name.startswith("4."):
        return "wailai"
    if dir_name.startswith("10."):
        return "jiance"
    if dir_name.startswith("6."):
        return "gongsi"
    if dir_name.startswith("7."):
        return "shebei"
    if dir_name.startswith("8."):
        return "waixiao"
    if dir_name.startswith("9."):
        return "gongyingshang"
    return "other"


def build_extended_candidates(
    *,
    all_docs: list[dict[str, Any]],
    upload_state_path: Path,
    include_obsolete: bool,
    core_exclude_ids: set[str],
) -> list[CoreDoc]:
    """其它已上传文档（一阶/二阶非核心/外来/检测报告等），按目录优先级排序。"""
    if not upload_state_path.is_file():
        return []

    by_id = {d["id"]: d for d in all_docs}
    state = json.loads(upload_state_path.read_text(encoding="utf-8"))
    allowed_runs = {"UNSTART", "FAIL"}
    out: list[CoreDoc] = []

    for item in state.get("uploaded_files") or []:
        dir_name = item.get("dir") or ""
        rel = item.get("rel_path") or item.get("name") or ""
        if any(dir_name.startswith(d[:4]) for d in CORE_HANDLED_DIRS):
            continue
        if _extended_dir_priority(dir_name) > len(EXTENDED_DIR_ORDER):
            continue
        if not include_obsolete and is_obsolete_path(rel):
            continue
        if is_image_file(rel):
            continue

        cat = _extended_dir_category(dir_name)
        for doc_id in item.get("doc_ids") or []:
            if doc_id in core_exclude_ids:
                continue
            doc = by_id.get(doc_id)
            if not doc:
                continue
            run = doc.get("run") or "UNKNOWN"
            chunks = int(doc.get("chunk_count") or 0)
            if run == "DONE" and chunks > 0:
                continue
            if run not in allowed_runs:
                continue
            out.append(
                CoreDoc(
                    doc_id=doc_id,
                    name=doc.get("name") or rel,
                    rel_hint=rel,
                    category=cat,
                    run=run,
                    chunk_count=chunks,
                )
            )

    out.sort(key=lambda x: (_extended_dir_priority(_doc_top_dir(x.rel_hint)), x.name))
    return out


def queue_ahead_count(progress_msg: str) -> int:
    m = QUEUE_AHEAD_RE.search(progress_msg or "")
    return int(m.group(1)) if m else 0


def check_doc_stuck(
    doc: dict[str, Any],
    *,
    last_change: float,
    now: float,
    start: float,
    stuck_sec: int,
    stuck_progress_lt: float,
) -> str | None:
    if doc.get("run") != "RUNNING":
        return None
    prog = float(doc.get("progress") or 0)
    if prog >= stuck_progress_lt:
        return None
    idle = now - last_change
    if now - start < WARMUP_SEC:
        return None
    ahead = queue_ahead_count(doc.get("progress_msg") or "")
    msg_has_queue = any(m in (doc.get("progress_msg") or "").lower() for m in QUEUE_MARKERS)
    if ahead >= QUEUE_DEADLOCK_AHEAD and idle >= min(stuck_sec, 300):
        return f"队列死锁 ahead={ahead} idle={idle:.0f}s"
    if msg_has_queue and idle >= stuck_sec:
        return f"排队超时 idle={idle:.0f}s progress={prog:.2f}%"
    if idle >= stuck_sec:
        return f"进度卡住 idle={idle:.0f}s progress={prog:.2f}%"
    return None


def wait_until_idle(
    client: RagflowParseClient,
    dataset_id: str,
    *,
    poll_sec: float,
    max_wait_sec: int,
    log: Callable[[str], None],
    label: str = "全局",
) -> bool:
    """等待 RUNNING 归零。返回 True=已空闲，False=超时。"""
    start = time.time()
    while True:
        all_docs = client.list_all_documents(dataset_id)
        running = client.count_running(dataset_id, all_docs)
        if running == 0:
            return True
        elapsed = time.time() - start
        if elapsed > max_wait_sec:
            log(f"{label} RUNNING={running} 等待超时 {max_wait_sec}s")
            return False
        log(f"{label} 等待空闲 RUNNING={running} ({elapsed:.0f}s)")
        time.sleep(poll_sec)


def wait_doc_finish(
    client: RagflowParseClient,
    dataset_id: str,
    doc_id: str,
    doc_name: str,
    *,
    index: int,
    total: int,
    poll_sec: float,
    doc_timeout_sec: int,
    stuck_sec: int,
    stuck_progress_lt: float,
    log: Callable[[str], None],
) -> dict[str, Any]:
    """等待单个文档解析完成，持续输出状态。"""
    last_progress = -1.0
    last_change = time.time()
    start = time.time()
    last_status_line = ""

    while True:
        elapsed = time.time() - start
        if elapsed > doc_timeout_sec:
            raise RuntimeError(f"单文档超时 {doc_timeout_sec}s")

        all_docs = client.list_all_documents(dataset_id)
        doc = client.get_doc(dataset_id, doc_id, all_docs)
        if not doc:
            raise RuntimeError("文档在知识库中消失")

        run = doc.get("run") or "UNKNOWN"
        prog = float(doc.get("progress") or 0)
        chunks = int(doc.get("chunk_count") or 0)
        msg_tail = tail_progress_msg(doc.get("progress_msg") or "")

        if abs(prog - last_progress) > 0.02 or run != "RUNNING":
            last_progress = prog
            last_change = time.time()

        status_line = (
            f"[{index}/{total}] {run:8} {prog:5.1f}% chunks={chunks:4d} | "
            f"{doc_name[:55]} | {msg_tail}"
        )
        if status_line != last_status_line:
            log(status_line)
            last_status_line = status_line
        elif run == "RUNNING":
            log(f"[{index}/{total}] 解析中… 已等待 {elapsed:.0f}s chunks={chunks}")

        if run in {"DONE", "FAIL", "CANCEL"}:
            return doc

        now = time.time()
        stuck_reason = check_doc_stuck(
            doc,
            last_change=last_change,
            now=now,
            start=start,
            stuck_sec=stuck_sec,
            stuck_progress_lt=stuck_progress_lt,
        )
        if stuck_reason:
            raise RuntimeError(stuck_reason)

        time.sleep(poll_sec)


def append_journal(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    record["ts"] = datetime.now(timezone.utc).isoformat()
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="RAGFlow 核心文档安全批量解析（单文档串行）")
    p.add_argument("--ragflow-base-url", default=os.getenv("RAGFLOW_BASE_URL", ""))
    p.add_argument("--ragflow-api-key", default=os.getenv("RAGFLOW_API_KEY", ""))
    p.add_argument("--ragflow-dataset-id", default=os.getenv("RAGFLOW_DATASET_ID", ""))
    p.add_argument("--scope", choices=["core", "extended"], default="core",
                   help="core=品质核心(默认); extended=其它已上传文档")
    p.add_argument("--upload-state", type=Path, default=DEFAULT_UPLOAD_STATE)
    p.add_argument("--manifest", type=Path, default=None)
    p.add_argument("--parse-state", type=Path, default=None)
    p.add_argument("--log-file", type=Path, default=None)
    p.add_argument("--journal", type=Path, default=None)
    p.add_argument("--batch-size", type=int, default=1, help="每批文档数，默认 1（串行）")
    p.add_argument("--doc-timeout", type=int, default=7200, help="单文档最长等待秒数（默认 2h）")
    p.add_argument("--idle-wait", type=int, default=1800, help="开新文档前等待全局空闲最长时间")
    p.add_argument("--poll-sec", type=float, default=15.0, help="状态轮询间隔秒")
    p.add_argument("--stuck-sec", type=int, default=900, help="无进度卡住判定秒数（默认 15min）")
    p.add_argument("--include-cancel", action="store_true", help="包含 CANCEL（默认已包含）")
    p.add_argument("--no-cancel", action="store_true", help="排除 CANCEL 状态文档")
    p.add_argument("--no-retry-failed", action="store_true", help="不重试 state 中已失败的文档")
    p.add_argument("--include-obsolete", action="store_true")
    p.add_argument("--include-images", action="store_true", help="包含图片文件（默认跳过）")
    p.add_argument(
        "--xlsx-chunk-128",
        action="store_true",
        help="解析前将 xlsx/xls/pdf/doc/docx 的 chunk_token_num 设为 128（避免 embedding 超长）",
    )
    p.add_argument("--continuous", action="store_true", help="24h 不间断：无确认、遇错跳过继续")
    p.add_argument("--yes-continue", action="store_true", help="跳过交互确认（同 --continuous 的一部分）")
    p.add_argument("--max-docs", type=int, default=0, help="最多解析 N 个（0=全部）")
    p.add_argument("--max-batches", type=int, default=0, help="兼容旧参数，等同 max-docs")
    p.add_argument("--execute", action="store_true")
    p.add_argument("--confirm", default="")
    return p.parse_args()


def sync_done_from_ragflow(
    core_doc_ids: set[str],
    all_docs: list[dict[str, Any]],
    parse_state: ParseState,
) -> int:
    """把 RAGFlow 已是 DONE 的核心文档写入 completed，并从 failed 中移除。"""
    by_id = {d["id"]: d for d in all_docs}
    synced = 0
    for doc_id in core_doc_ids:
        doc = by_id.get(doc_id)
        if not is_doc_parsed(doc):
            continue
        if doc_id not in parse_state.completed_doc_ids:
            parse_state.completed_doc_ids.append(doc_id)
            synced += 1
        if doc_id in parse_state.failed_doc_ids:
            parse_state.failed_doc_ids.remove(doc_id)
    return synced


def main() -> int:
    _load_dotenv()
    args = parse_args()

    if args.scope == "extended":
        if args.parse_state is None:
            args.parse_state = DEFAULT_EXTENDED_PARSE_STATE
        if args.manifest is None:
            args.manifest = DEFAULT_EXTENDED_MANIFEST
        if args.log_file is None:
            args.log_file = DEFAULT_EXTENDED_LOG
        if args.journal is None:
            args.journal = DEFAULT_EXTENDED_JOURNAL
    else:
        if args.parse_state is None:
            args.parse_state = DEFAULT_PARSE_STATE
        if args.manifest is None:
            args.manifest = DEFAULT_MANIFEST
        if args.log_file is None:
            args.log_file = DEFAULT_LOG
        if args.journal is None:
            args.journal = DEFAULT_JOURNAL

    args.log_file.parent.mkdir(parents=True, exist_ok=True)

    batch_size = min(max(1, args.batch_size), MAX_BATCH_HARD_LIMIT)
    auto_continue = args.continuous or args.yes_continue
    max_docs = args.max_docs or args.max_batches or 0
    no_retry_failed = args.no_retry_failed or args.scope == "extended"

    def log(msg: str) -> None:
        line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}"
        print(line, flush=True)
        with args.log_file.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    if not args.ragflow_base_url or not args.ragflow_api_key or not args.ragflow_dataset_id:
        log("[ERROR] 缺少 RAGFLOW_BASE_URL / API_KEY / DATASET_ID")
        return 2

    client = RagflowParseClient(args.ragflow_base_url, args.ragflow_api_key)
    parse_state = ParseState.load(args.parse_state)

    include_cancel = not args.no_cancel and args.scope == "core"
    all_docs = client.list_all_documents(args.ragflow_dataset_id)

    core_exclude_ids: set[str] = set()
    if args.scope == "extended":
        core_state = ParseState.load(DEFAULT_PARSE_STATE)
        core_exclude_ids = set(core_state.completed_doc_ids) | set(core_state.skipped_doc_ids)
        candidates = build_extended_candidates(
            all_docs=all_docs,
            upload_state_path=args.upload_state,
            include_obsolete=args.include_obsolete,
            core_exclude_ids=core_exclude_ids,
        )
    else:
        candidates = build_core_candidates(
            all_docs=all_docs,
            upload_state_path=args.upload_state,
            include_cancel=include_cancel,
            include_obsolete=args.include_obsolete,
        )

    if not args.include_images:
        kept: list[CoreDoc] = []
        for c in candidates:
            if is_image_file(c.name):
                if c.doc_id not in parse_state.skipped_doc_ids:
                    parse_state.skipped_doc_ids.append(c.doc_id)
            else:
                kept.append(c)
        if len(kept) < len(candidates):
            parse_state.save(args.parse_state)
            log(f"[SKIP-IMAGE] 已过滤图片 {len(candidates) - len(kept)} 份，不解析")
        candidates = kept

    if args.scope == "extended":
        sync_ids = {c.doc_id for c in candidates}
    else:
        sync_ids = set(collect_core_id_hints(
            args.upload_state, all_docs, include_obsolete=args.include_obsolete
        ))
    synced = sync_done_from_ragflow(sync_ids, all_docs, parse_state)
    if synced:
        parse_state.save(args.parse_state)
        log(
            f"[SYNC-DONE] 从 RAGFlow 同步 {synced} 份已完成"
            f"（累计 {len(parse_state.completed_doc_ids)}）"
        )

    finished_set = set(parse_state.completed_doc_ids) | set(parse_state.skipped_doc_ids)
    if no_retry_failed:
        finished_set |= set(parse_state.failed_doc_ids)

    pending = [c for c in candidates if c.doc_id not in finished_set]
    total_pending = len(pending)

    from collections import Counter
    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_core_candidates": len(candidates),
        "pending": total_pending,
        "by_category": dict(Counter(c.category for c in candidates)),
        "mode": "continuous" if args.continuous else "interactive",
        "batch_size": batch_size,
        "candidates": [asdict(c) for c in candidates],
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    scope_title = "其它文档" if args.scope == "extended" else "核心文档"
    print(f"\n=== {scope_title}串行解析 ===")
    print(f"候选: {len(candidates)} | 待解析: {total_pending} | 每批: {batch_size}")
    print(f"已完成: {len(parse_state.completed_doc_ids)} | 已失败(可重试): {len(parse_state.failed_doc_ids)}")
    if synced:
        print(f"已从 RAGFlow 同步 DONE: {synced} 个")
    print("分类:", manifest["by_category"])
    if pending[:3]:
        print("下一个:", pending[0].name[:80])

    if not args.execute:
        print("\n[dry-run] 连续跑: --execute --confirm PARSE --continuous --xlsx-chunk-128")
        return 0

    if args.confirm != CONFIRM_TOKEN:
        log(f"[ERROR] --confirm 必须为 {CONFIRM_TOKEN}")
        return 2

    if not auto_continue and not ask_yes_no(f"开始串行解析 {total_pending} 个文档？"):
        return 0

    docs_done_this_run = 0
    run_total = total_pending

    while pending:
        if max_docs and docs_done_this_run >= max_docs:
            log(f"[STOP] 已达 max-docs={max_docs}")
            break

        batch = pending[:batch_size]
        for doc in batch:
            if max_docs and docs_done_this_run >= max_docs:
                break

            run_pos = docs_done_this_run + 1
            idx_label = f"{run_pos}/{run_total}"
            log(f"===== 开始 [{idx_label}] [{doc.category}] {doc.name}")

            try:
                all_docs = client.list_all_documents(args.ragflow_dataset_id)
            except Exception as exc:
                err = str(exc)
                log(f"[FAIL] [{idx_label}] list_documents | {doc.name[:60]} | {err}")
                if args.continuous:
                    log(f"[CONTINUE] 剩余 {len(pending)} 个，5s 后重试")
                    time.sleep(5)
                    continue
                return 1
            live = next((d for d in all_docs if d.get("id") == doc.doc_id), None)
            if is_doc_parsed(live):
                log(f"[SKIP] [{idx_label}] 已是 DONE chunks={live.get('chunk_count')}")
                if doc.doc_id not in parse_state.completed_doc_ids:
                    parse_state.completed_doc_ids.append(doc.doc_id)
                if doc.doc_id in parse_state.failed_doc_ids:
                    parse_state.failed_doc_ids.remove(doc.doc_id)
                parse_state.save(args.parse_state)
                docs_done_this_run += 1
                finished_set.add(doc.doc_id)
                pending = [c for c in candidates if c.doc_id not in finished_set]
                continue

            if not wait_until_idle(
                client, args.ragflow_dataset_id,
                poll_sec=args.poll_sec, max_wait_sec=args.idle_wait, log=log,
            ):
                if args.continuous:
                    log(f"[SKIP] [{idx_label}] 全局队列忙，跳过稍后重试: {doc.name[:60]}")
                    parse_state.skipped_doc_ids.append(doc.doc_id)
                    parse_state.save(args.parse_state)
                    append_journal(args.journal, {"doc_id": doc.doc_id, "name": doc.name, "result": "SKIP_BUSY"})
                    docs_done_this_run += 1
                    continue
                log("[ERROR] 全局队列忙，退出")
                return 1

            if args.xlsx_chunk_128 and doc.name.lower().endswith(
                (".xlsx", ".xls", ".pdf", ".doc", ".docx")
            ):
                client.set_chunk_token_num(args.ragflow_dataset_id, doc.doc_id, 128)
                log(f"[CONFIG] chunk_token_num=128")

            try:
                client.trigger_parse(args.ragflow_dataset_id, [doc.doc_id])
                log(f"[TRIGGER] 已提交解析")
                result_doc = wait_doc_finish(
                    client, args.ragflow_dataset_id, doc.doc_id, doc.name,
                    index=run_pos, total=run_total,
                    poll_sec=args.poll_sec,
                    doc_timeout_sec=args.doc_timeout,
                    stuck_sec=args.stuck_sec,
                    stuck_progress_lt=2.0,
                    log=log,
                )
            except Exception as exc:
                err = str(exc)
                log(f"[FAIL] [{idx_label}] {doc.name[:60]} | {err}")
                parse_state.failed_doc_ids.append(doc.doc_id)
                parse_state.docs_processed += 1
                parse_state.batches_run += 1
                parse_state.last_batch_at = datetime.now(timezone.utc).isoformat()
                parse_state.save(args.parse_state)
                append_journal(args.journal, {
                    "doc_id": doc.doc_id, "name": doc.name, "category": doc.category,
                    "result": "FAIL", "error": err,
                })
                docs_done_this_run += 1
                finished_set.add(doc.doc_id)
                pending = [c for c in candidates if c.doc_id not in finished_set]
                if args.continuous:
                    log(f"[CONTINUE] 剩余 {len(pending)} 个，继续下一个")
                    time.sleep(5)
                    continue
                return 1

            run = result_doc.get("run")
            chunks = int(result_doc.get("chunk_count") or 0)
            elapsed_note = tail_progress_msg(result_doc.get("progress_msg") or "", 120)

            if run == "DONE":
                log(f"[DONE] [{idx_label}] chunks={chunks} | {doc.name[:60]}")
                if doc.doc_id in parse_state.failed_doc_ids:
                    parse_state.failed_doc_ids.remove(doc.doc_id)
                parse_state.completed_doc_ids.append(doc.doc_id)
                journal_result = "DONE"
            elif run == "FAIL":
                log(f"[FAIL] [{idx_label}] | {doc.name[:60]} | {elapsed_note}")
                parse_state.failed_doc_ids.append(doc.doc_id)
                journal_result = "FAIL"
            else:
                log(f"[WARN] [{idx_label}] 最终状态={run} | {doc.name[:60]}")
                parse_state.skipped_doc_ids.append(doc.doc_id)
                journal_result = run

            parse_state.docs_processed += 1
            parse_state.batches_run += 1
            parse_state.last_batch_at = datetime.now(timezone.utc).isoformat()
            parse_state.save(args.parse_state)
            append_journal(args.journal, {
                "doc_id": doc.doc_id, "name": doc.name, "category": doc.category,
                "result": journal_result, "chunks": chunks, "run": run,
                "progress_msg_tail": elapsed_note,
            })
            docs_done_this_run += 1
            finished_set.add(doc.doc_id)
            pending = [c for c in candidates if c.doc_id not in finished_set]

            log(f"[PROGRESS] 本 run +{docs_done_this_run} | 累计成功 {len(parse_state.completed_doc_ids)} "
                f"失败 {len(parse_state.failed_doc_ids)} | 剩余 {len(pending)}")

            if not auto_continue and pending:
                if not ask_yes_no(f"继续下一个？剩余 {len(pending)}", default=True):
                    log("[PAUSE] 用户暂停")
                    break

        if not auto_continue and pending and docs_done_this_run > 0:
            break

    log(f"[FINISH] 成功 {len(parse_state.completed_doc_ids)} | 失败 {len(parse_state.failed_doc_ids)} "
        f"| 跳过 {len(parse_state.skipped_doc_ids)} | 状态 {args.parse_state}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
