#!/usr/bin/env python3
"""从 SMB 共享（只读）扫描文档，批量上传到 RAGFlow 知识库。

安全设计：
  - 默认 dry-run，仅生成清单，不上传
  - 对 SMB 仅 list/read，不写入、不删除、不重命名
  - 只上传 RAGFlow 官方支持解析的扩展名（保守白名单）
  - 跳过临时文件、隐藏文件、0 字节、超大文件
  - 上传前与知识库已有文档名去重（可用 --force 覆盖上传）
  - 全程写 manifest / log 便于审计

环境变量（也可命令行传入）：
  RAGFLOW_BASE_URL      例 http://192.168.x.x:9380
  RAGFLOW_API_KEY       RAGFlow API Key
  RAGFLOW_DATASET_ID    目标知识库 dataset id
  SMB_HOST              默认 192.168.8.8
  SMB_SHARE             默认 体系
  SMB_USER / SMB_PASSWORD  （auto-mount 时需要；无账号时用 --smb-guest）

用法：
  # 1) 无账号 guest 直连（推荐，支持中文共享名）
  python3 scripts/upload_smb_to_ragflow.py --smb-guest

  # 2) 手动挂载后扫描
  mount_smbfs //user@192.168.8.8/体系 /Volumes/体系
  python3 scripts/upload_smb_to_ragflow.py --source-dir /Volumes/体系

  # 3) 试传 1 个文件
  python3 scripts/upload_smb_to_ragflow.py --smb-guest --limit 1 \\
    --execute --confirm UPLOAD

  # 4) 上传（默认不自动解析，请在 RAGFlow 界面手动点解析）
  python3 scripts/upload_smb_to_ragflow.py --smb-guest --by-dir \\
    --execute --confirm UPLOAD

依赖：pip install -r scripts/requirements-ragflow-upload.txt

【只读铁律】对 \\\\192.168.8.8\\体系 仅 scandir / stat / open(rb)，绝不写入、删除、重命名。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]

# RAGFlow 知识库可解析格式（保守白名单，见 https://ragflow.io/docs/）
# 排除 .ppt：旧版 PowerPoint 解析不稳定
RAGFLOW_PARSEABLE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".pdf",
        ".doc",
        ".docx",
        ".txt",
        ".md",
        ".mdx",
        ".html",
        ".htm",
        ".json",
        ".csv",
        ".xlsx",
        ".xls",
        ".pptx",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".tif",
        ".tiff",
        ".eml",
    }
)

# 明确不支持 / 不建议上传
EXCLUDED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".ppt",  # RAGFlow 对 .ppt 支持差
        ".exe",
        ".dll",
        ".msi",
        ".zip",
        ".rar",
        ".7z",
        ".tar",
        ".gz",
        ".mp4",
        ".avi",
        ".mkv",
        ".mp3",
        ".wav",
        ".db",
        ".tmp",
        ".bak",
    }
)

SKIP_BASENAMES: frozenset[str] = frozenset(
    {".ds_store", "thumbs.db", "desktop.ini", ".gitkeep"}
)

DEFAULT_MAX_FILE_BYTES = 100 * 1024 * 1024  # 100 MiB
DEFAULT_UPLOAD_BATCH = 1  # 交互模式下逐文件上传，便于精确计数
DEFAULT_NEW_DOC_CHUNK = 256  # 仅作用于本脚本新上传的文档，不修改知识库旧文档
CONFIRM_EVERY_DEFAULT = 100
CONFIRM_TOKEN = "UPLOAD"
SMB_READONLY_OPS = frozenset({"list", "stat", "read"})


@dataclass
class FileCandidate:
    rel_path: str
    abs_path: str
    size: int
    mtime: float
    extension: str
    sha256: str = ""


@dataclass
class ScanReport:
    scanned_at: str
    source_root: str
    candidates: list[FileCandidate] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)


def _load_dotenv() -> None:
    env_path = ROOT / ".env"
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        os.environ.setdefault(key, val)


def _setup_logging(log_path: Path, verbose: bool) -> logging.Logger:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("upload_smb_to_ragflow")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.handlers.clear()

    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(fmt)
    fh.setLevel(logging.DEBUG)
    logger.addHandler(fh)

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    sh.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.addHandler(sh)
    return logger


def _is_temp_or_hidden(name: str) -> bool:
    if name.startswith(".") or name.startswith("~$"):
        return True
    if name.lower() in SKIP_BASENAMES:
        return True
    return False


def _sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _init_smb_session(host: str, username: str, password: str) -> None:
    try:
        from smbclient import register_session
    except ImportError as exc:
        raise SystemExit(
            "缺少 smbprotocol，请先执行: pip install -r scripts/requirements-ragflow-upload.txt"
        ) from exc
    register_session(host, username=username or "guest", password=password or "")


@dataclass
class UploadState:
    completed_dirs: list[str] = field(default_factory=list)
    uploaded_files: list[dict[str, str]] = field(default_factory=list)
    last_updated: str = ""

    @classmethod
    def load(cls, path: Path) -> UploadState:
        if not path.is_file():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            completed_dirs=list(data.get("completed_dirs") or []),
            uploaded_files=list(data.get("uploaded_files") or []),
            last_updated=data.get("last_updated") or "",
        )

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.last_updated = datetime.now(timezone.utc).isoformat()
        path.write_text(
            json.dumps(
                {
                    "completed_dirs": self.completed_dirs,
                    "uploaded_files": self.uploaded_files,
                    "last_updated": self.last_updated,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )


def _assert_smb_readonly(path: str, operation: str) -> None:
    """对 SMB UNC 路径只允许 list / stat / read，禁止任何写操作。"""
    if path.startswith("\\\\") and operation not in SMB_READONLY_OPS:
        raise RuntimeError(f"禁止修改 SMB 文件: operation={operation} path={path}")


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


def _read_bytes(path: str | Path, *, retries: int = 5, retry_delay: float = 2.0) -> bytes:
    path_str = str(path)
    _assert_smb_readonly(path_str, "read")
    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            if path_str.startswith("\\\\"):
                from smbclient import open_file

                with open_file(path_str, mode="rb") as fh:
                    return fh.read()
            with Path(path).open("rb") as fh:
                return fh.read()
        except Exception as exc:
            last_exc = exc
            if attempt < retries and path_str.startswith("\\\\"):
                time.sleep(retry_delay)
                continue
            raise
    raise last_exc  # type: ignore[misc]


def list_smb_top_dirs(unc_root: str, logger: logging.Logger) -> list[str]:
    from smbclient import scandir

    _assert_smb_readonly(unc_root, "list")
    dirs: list[str] = []
    for entry in scandir(unc_root.rstrip("\\")):
        if entry.is_dir() and not _is_temp_or_hidden(entry.name):
            dirs.append(entry.name)
    dirs.sort()
    logger.info("顶层目录 %d 个", len(dirs))
    return dirs


def scan_smb_tree(
    unc_root: str,
    *,
    max_file_bytes: int,
    compute_hash: bool,
    max_depth: int = 20,
    rel_subdir: str | None = None,
    logger: logging.Logger,
) -> ScanReport:
    from smbclient import scandir

    walk_root = unc_root.rstrip("\\")
    if rel_subdir:
        walk_root = walk_root + "\\" + rel_subdir.replace("/", "\\").strip("\\")
    _assert_smb_readonly(walk_root, "list")

    report = ScanReport(scanned_at=datetime.now(timezone.utc).isoformat(), source_root=walk_root)

    def walk(unc_dir: str, depth: int) -> None:
        if depth > max_depth:
            return
        _assert_smb_readonly(unc_dir, "list")
        try:
            entries = list(scandir(unc_dir))
        except OSError as exc:
            report.skipped.append({"path": unc_dir, "reason": f"scandir_error:{exc}"})
            return

        for entry in entries:
            name = entry.name
            if _is_temp_or_hidden(name):
                continue
            child = unc_dir.rstrip("\\") + "\\" + name
            if entry.is_dir():
                walk(child, depth + 1)
                continue

            ext = Path(name).suffix.lower()
            prefix = unc_root.rstrip("\\") + "\\"
            rel_path = child[len(prefix) :] if child.startswith(prefix) else child

            if ext in EXCLUDED_EXTENSIONS:
                report.skipped.append({"path": rel_path, "reason": f"excluded_ext:{ext}"})
                continue
            if ext not in RAGFLOW_PARSEABLE_EXTENSIONS:
                report.skipped.append({"path": rel_path, "reason": f"unsupported_ext:{ext or '(none)'}"})
                continue

            _assert_smb_readonly(child, "stat")
            try:
                st = entry.stat()
            except OSError as exc:
                report.skipped.append({"path": rel_path, "reason": f"stat_error:{exc}"})
                continue
            if st.st_size <= 0:
                report.skipped.append({"path": rel_path, "reason": "empty_file"})
                continue
            if st.st_size > max_file_bytes:
                report.skipped.append({"path": rel_path, "reason": f"too_large:{st.st_size}>{max_file_bytes}"})
                continue

            digest = ""
            if compute_hash:
                digest = hashlib.sha256(_read_bytes(child)).hexdigest()
            report.candidates.append(
                FileCandidate(
                    rel_path=rel_path,
                    abs_path=child,
                    size=st.st_size,
                    mtime=st.st_mtime,
                    extension=ext,
                    sha256=digest,
                )
            )

    walk(walk_root, 0)
    report.candidates.sort(key=lambda c: c.rel_path)
    logger.info(
        "SMB 扫描完成 [%s]: 可上传 %d 个，跳过 %d 个",
        rel_subdir or "全部",
        len(report.candidates),
        len(report.skipped),
    )
    return report


def scan_local_tree(
    root: Path,
    *,
    max_file_bytes: int,
    compute_hash: bool,
    logger: logging.Logger,
) -> ScanReport:
    if not root.is_dir():
        raise FileNotFoundError(f"源目录不存在或不可读: {root}")

    report = ScanReport(
        scanned_at=datetime.now(timezone.utc).isoformat(),
        source_root=str(root.resolve()),
    )

    for dirpath, dirnames, filenames in os.walk(root):
        # 不进入隐藏目录
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]

        for filename in filenames:
            if _is_temp_or_hidden(filename):
                report.skipped.append(
                    {"path": str(Path(dirpath) / filename), "reason": "temp_or_hidden"}
                )
                continue

            abs_path = Path(dirpath) / filename
            try:
                stat = abs_path.stat()
            except OSError as exc:
                report.skipped.append({"path": str(abs_path), "reason": f"stat_error:{exc}"})
                continue

            ext = abs_path.suffix.lower()
            rel_path = str(abs_path.relative_to(root))

            if ext in EXCLUDED_EXTENSIONS:
                report.skipped.append({"path": rel_path, "reason": f"excluded_ext:{ext}"})
                continue

            if ext not in RAGFLOW_PARSEABLE_EXTENSIONS:
                report.skipped.append({"path": rel_path, "reason": f"unsupported_ext:{ext or '(none)'}"})
                continue

            if stat.st_size <= 0:
                report.skipped.append({"path": rel_path, "reason": "empty_file"})
                continue

            if stat.st_size > max_file_bytes:
                report.skipped.append(
                    {
                        "path": rel_path,
                        "reason": f"too_large:{stat.st_size}>{max_file_bytes}",
                    }
                )
                continue

            digest = _sha256_file(abs_path) if compute_hash else ""
            report.candidates.append(
                FileCandidate(
                    rel_path=rel_path,
                    abs_path=str(abs_path),
                    size=stat.st_size,
                    mtime=stat.st_mtime,
                    extension=ext,
                    sha256=digest,
                )
            )

    report.candidates.sort(key=lambda c: c.rel_path)
    logger.info(
        "扫描完成: 可上传 %d 个，跳过 %d 个",
        len(report.candidates),
        len(report.skipped),
    )
    return report


def mount_smb_share(
    *,
    host: str,
    share: str,
    mount_point: Path,
    username: str,
    password: str,
    logger: logging.Logger,
) -> None:
    if shutil.which("mount_smbfs") is None:
        raise RuntimeError("未找到 mount_smbfs（macOS 自带），请改用手动 --source-dir")

    mount_point.mkdir(parents=True, exist_ok=True)
    if any(mount_point.iterdir()):
        raise RuntimeError(f"挂载点非空: {mount_point}")

    user_q = quote(username, safe="")
    pass_q = quote(password, safe="")
    share_q = quote(share, safe="")
    smb_url = f"//{user_q}:{pass_q}@{host}/{share_q}"

    logger.info("挂载 SMB（只读访问由脚本保证，不写共享）: %s -> %s", host, mount_point)
    subprocess.run(
        ["mount_smbfs", smb_url, str(mount_point)],
        check=True,
        capture_output=True,
        text=True,
    )


def unmount_smb_share(mount_point: Path, logger: logging.Logger) -> None:
    if not mount_point.is_dir():
        return
    logger.info("卸载 SMB: %s", mount_point)
    subprocess.run(["umount", str(mount_point)], check=False, capture_output=True, text=True)
    try:
        mount_point.rmdir()
    except OSError:
        pass


class RagflowClient:
    """RAGFlow HTTP API 轻量客户端（只读 list + 上传 + 触发解析）。"""

    def __init__(self, base_url: str, api_key: str, timeout: float = 120.0) -> None:
        try:
            import httpx
        except ImportError as exc:
            raise SystemExit(
                "缺少 httpx，请先执行: pip install -r scripts/requirements-ragflow-upload.txt"
            ) from exc

        self._httpx = httpx
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self._headers = {"Authorization": f"Bearer {api_key}"}

    def health_check(self) -> None:
        with self._httpx.Client(timeout=self.timeout) as client:
            resp = client.get(f"{self.base_url}/v1/system/healthz", headers=self._headers)
            if resp.status_code == 404:
                resp = client.get(f"{self.base_url}/api/v1/system/healthz", headers=self._headers)
            resp.raise_for_status()

    def list_existing_document_names(self, dataset_id: str) -> set[str]:
        names: set[str] = set()
        page = 1
        page_size = 100

        with self._httpx.Client(timeout=self.timeout) as client:
            while True:
                url = f"{self.base_url}/api/v1/datasets/{dataset_id}/documents"
                resp = client.get(
                    url,
                    headers=self._headers,
                    params={"page": page, "page_size": page_size, "orderby": "create_time", "desc": True},
                )
                resp.raise_for_status()
                payload = resp.json()
                if payload.get("code") != 0:
                    raise RuntimeError(f"list documents 失败: {payload.get('message')}")

                data = payload.get("data") or {}
                docs = data.get("docs") or []
                if not docs:
                    break

                for doc in docs:
                    name = doc.get("name") or doc.get("location") or ""
                    if name:
                        names.add(Path(name).name)

                total = data.get("total") or 0
                if page * page_size >= total:
                    break
                page += 1

        return names

    def apply_new_document_parser_config(
        self,
        dataset_id: str,
        document_id: str,
        *,
        chunk_token_num: int,
    ) -> None:
        """仅对新上传文档设置解析配置，不影响知识库已有文档。"""
        url = f"{self.base_url}/api/v1/datasets/{dataset_id}/documents/{document_id}"
        parser_config = {
            "chunk_token_num": chunk_token_num,
            "delimiter": "\n",
            "html4excel": False,
            "layout_recognize": "DeepDOC",
            "raptor": {"use_raptor": False},
            "graphrag": {"use_graphrag": False},
        }
        with self._httpx.Client(timeout=self.timeout) as client:
            resp = client.put(
                url,
                headers={**self._headers, "Content-Type": "application/json"},
                json={"chunk_method": "naive", "parser_config": parser_config},
            )
            resp.raise_for_status()
            payload = resp.json()
            if payload.get("code") != 0:
                raise RuntimeError(f"设置新文档配置失败: {payload.get('message')}")

    def upload_documents(
        self,
        dataset_id: str,
        files: list[tuple[str, str | Path]],
        logger: logging.Logger,
        *,
        chunk_token_num: int = DEFAULT_NEW_DOC_CHUNK,
    ) -> list[dict[str, Any]]:
        uploaded: list[dict[str, Any]] = []
        url = f"{self.base_url}/api/v1/datasets/{dataset_id}/documents"

        with self._httpx.Client(timeout=self.timeout) as client:
            for display_name, file_path in files:
                blob = _read_bytes(file_path)
                logger.info("上传: %s (%d bytes)", display_name, len(blob))
                resp = client.post(
                    url,
                    headers=self._headers,
                    files={"file": (display_name, blob)},
                )
                resp.raise_for_status()
                payload = resp.json()
                if payload.get("code") != 0:
                    raise RuntimeError(f"上传失败 {display_name}: {payload.get('message')}")
                data = payload.get("data") or []
                if isinstance(data, list):
                    uploaded.extend(data)
                else:
                    uploaded.append(data)
                for item in (data if isinstance(data, list) else [data]):
                    doc_id = item.get("id") if isinstance(item, dict) else None
                    if doc_id:
                        self.apply_new_document_parser_config(
                            dataset_id, doc_id, chunk_token_num=chunk_token_num
                        )

        return uploaded

    def async_parse_documents(self, dataset_id: str, document_ids: list[str]) -> None:
        if not document_ids:
            return
        url = f"{self.base_url}/api/v1/datasets/{dataset_id}/chunks"
        body = {"document_ids": document_ids}
        with self._httpx.Client(timeout=self.timeout) as client:
            resp = client.post(url, headers={**self._headers, "Content-Type": "application/json"}, json=body)
            resp.raise_for_status()
            payload = resp.json()
            if payload.get("code") != 0:
                raise RuntimeError(f"触发解析失败: {payload.get('message')}")


def _chunked(items: list[Any], size: int) -> Iterator[list[Any]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def save_manifest(report: ScanReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "scanned_at": report.scanned_at,
        "source_root": report.source_root,
        "candidates": [asdict(c) for c in report.candidates],
        "skipped": report.skipped,
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _norm_rel_path(path: str) -> str:
    return path.replace("\\", "/")


def uploaded_rel_paths_from_state(state: UploadState) -> set[str]:
    return {_norm_rel_path(item["rel_path"]) for item in state.uploaded_files if item.get("rel_path")}


def filter_to_upload(
    candidates: list[FileCandidate],
    existing_names: set[str],
    *,
    force: bool,
    skipped_sink: list[dict[str, str]],
    uploaded_rel_paths: set[str] | None = None,
) -> list[FileCandidate]:
    out: list[FileCandidate] = []
    for c in candidates:
        if uploaded_rel_paths and _norm_rel_path(c.rel_path) in uploaded_rel_paths:
            skipped_sink.append({"path": c.rel_path, "reason": "already_uploaded_session"})
            continue
        basename = Path(c.rel_path).name
        if basename in existing_names and not force:
            skipped_sink.append({"path": c.rel_path, "reason": "already_in_ragflow"})
            continue
        out.append(c)
    return out


def upload_with_checkpoints(
    client: RagflowClient,
    dataset_id: str,
    to_upload: list[FileCandidate],
    *,
    confirm_every: int,
    no_parse: bool,
    state: UploadState,
    state_path: Path,
    dir_label: str,
    existing_names: set[str],
    session_uploaded: set[str],
    logger: logging.Logger,
) -> tuple[list[str], bool]:
    """逐文件上传，每 confirm_every 个暂停询问。返回 (doc_ids, completed_all)。"""
    uploaded_ids: list[str] = []
    session_count = 0

    for i, cand in enumerate(to_upload, start=1):
        display = Path(cand.rel_path).name
        try:
            results = client.upload_documents(
                dataset_id,
                [(display, cand.abs_path)],
                logger,
            )
        except Exception as exc:
            logger.warning("[%s] 跳过（读取/上传失败）: %s — %s", dir_label, cand.rel_path, exc)
            continue
        doc_ids: list[str] = []
        for item in results:
            doc_id = item.get("id") if isinstance(item, dict) else None
            if doc_id:
                doc_ids.append(doc_id)
                uploaded_ids.append(doc_id)

        if doc_ids and not no_parse:
            client.async_parse_documents(dataset_id, doc_ids)

        session_count += 1
        state.uploaded_files.append(
            {
                "dir": dir_label,
                "rel_path": cand.rel_path,
                "name": display,
                "doc_ids": doc_ids,
            }
        )
        existing_names.add(display)
        session_uploaded.add(_norm_rel_path(cand.rel_path))
        state.save(state_path)
        logger.info("[%s] 已上传 %d/%d: %s", dir_label, i, len(to_upload), cand.rel_path)
        time.sleep(0.3)

        if confirm_every > 0 and session_count >= confirm_every and i < len(to_upload):
            print(f"\n--- 本段已上传 {session_count} 个文档（目录: {dir_label}）---")
            if not ask_yes_no("是否继续上传？"):
                logger.info("用户选择暂停，进度已写入 %s", state_path)
                return uploaded_ids, False
            session_count = 0

    return uploaded_ids, True


def run_by_dir_upload(
    *,
    unc_root: str,
    dirs: list[str],
    args: argparse.Namespace,
    client: RagflowClient,
    existing_names: set[str],
    logger: logging.Logger,
) -> int:
    state_path: Path = args.state_file
    state = UploadState.load(state_path)
    session_uploaded = uploaded_rel_paths_from_state(state)
    all_uploaded_ids: list[str] = []
    max_file_bytes = args.max_file_mb * 1024 * 1024

    pending_dirs = [d for d in dirs if d not in state.completed_dirs]
    if state.completed_dirs:
        logger.info("已跳过 %d 个已完成目录（见 %s）", len(state.completed_dirs), state_path)

    if not pending_dirs:
        logger.info("所有目录均已上传完成")
        return 0

    print("\n=== 按目录分批上传（SMB 只读）===")
    print(f"待处理目录: {len(pending_dirs)} 个")
    print(f"每上传 {args.confirm_every} 个文档将暂停等待确认")
    for d in pending_dirs:
        print(f"  - {d}")

    for dir_name in pending_dirs:
        print(f"\n>>> 目录: {dir_name}")
        report = scan_smb_tree(
            unc_root,
            max_file_bytes=max_file_bytes,
            compute_hash=not args.skip_hash,
            rel_subdir=dir_name,
            logger=logger,
        )
        to_upload = filter_to_upload(
            report.candidates,
            existing_names,
            force=args.force,
            skipped_sink=report.skipped,
            uploaded_rel_paths=session_uploaded,
        )
        if args.limit > 0:
            to_upload = to_upload[: args.limit]

        print(f"  可上传: {len(to_upload)} 个（跳过 {len(report.skipped)} 个）")
        if not to_upload:
            if ask_yes_no(f"目录「{dir_name}」无新文件，标记完成并继续下一目录？", default=True):
                state.completed_dirs.append(dir_name)
                state.save(state_path)
            continue

        if not args.yes_start and not ask_yes_no(f"开始上传目录「{dir_name}」的 {len(to_upload)} 个文件？"):
            logger.info("用户跳过目录: %s", dir_name)
            break

        ids, finished = upload_with_checkpoints(
            client,
            args.ragflow_dataset_id,
            to_upload,
            confirm_every=args.confirm_every,
            no_parse=not args.parse,
            state=state,
            state_path=state_path,
            dir_label=dir_name,
            existing_names=existing_names,
            session_uploaded=session_uploaded,
            logger=logger,
        )
        all_uploaded_ids.extend(ids)

        if finished:
            state.completed_dirs.append(dir_name)
            state.save(state_path)
            logger.info("目录完成: %s", dir_name)
            if dir_name != pending_dirs[-1]:
                if not ask_yes_no("是否继续下一目录？"):
                    break
        else:
            logger.info("目录未完成，可稍后重新运行继续: %s", dir_name)
            break

    result_path = args.manifest.with_name("ragflow_upload_result.json")
    result_path.write_text(
        json.dumps(
            {
                "uploaded_at": datetime.now(timezone.utc).isoformat(),
                "uploaded_count": len(all_uploaded_ids),
                "document_ids": all_uploaded_ids,
                "completed_dirs": state.completed_dirs,
                "state_file": str(state_path),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    logger.info("本次上传 %d 个文档，结果: %s", len(all_uploaded_ids), result_path)
    return 0


def run_by_dir_dry_run(
    *,
    unc_root: str,
    dirs: list[str],
    args: argparse.Namespace,
    existing_names: set[str],
    logger: logging.Logger,
) -> int:
    max_file_bytes = args.max_file_mb * 1024 * 1024
    total = 0
    print("\n=== 按目录预览（dry-run，SMB 只读）===")
    for dir_name in dirs:
        report = scan_smb_tree(
            unc_root,
            max_file_bytes=max_file_bytes,
            compute_hash=False,
            rel_subdir=dir_name,
            logger=logger,
        )
        to_upload = filter_to_upload(
            report.candidates,
            existing_names,
            force=args.force,
            skipped_sink=report.skipped,
        )
        total += len(to_upload)
        size_mb = sum(c.size for c in to_upload) / (1024 * 1024)
        print(f"  [{dir_name}] 可上传 {len(to_upload)} 个，{size_mb:.2f} MiB，跳过 {len(report.skipped)} 个")
    print(f"\n合计可上传: {total} 个")
    print("确认后执行: --execute --confirm UPLOAD")
    return 0


def print_summary(report: ScanReport, to_upload: list[FileCandidate], existing: set[str]) -> None:
    ext_counts: dict[str, int] = {}
    total_bytes = 0
    for c in to_upload:
        ext_counts[c.extension] = ext_counts.get(c.extension, 0) + 1
        total_bytes += c.size

    print("\n=== 扫描摘要 ===")
    print(f"源目录: {report.source_root}")
    print(f"可解析候选: {len(report.candidates)}")
    print(f"跳过: {len(report.skipped)}")
    print(f"知识库已存在（将跳过）: {len(existing)}")
    print(f"计划上传: {len(to_upload)} 个，合计 {total_bytes / (1024 * 1024):.2f} MiB")
    if ext_counts:
        print("扩展名分布:")
        for ext, cnt in sorted(ext_counts.items(), key=lambda x: (-x[1], x[0])):
            print(f"  {ext}: {cnt}")

    if to_upload:
        print("\n前 20 个待上传文件:")
        for c in to_upload[:20]:
            print(f"  - {c.rel_path} ({c.size} B)")
        if len(to_upload) > 20:
            print(f"  ... 另有 {len(to_upload) - 20} 个")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="SMB 只读扫描 → RAGFlow 批量上传")
    src = p.add_mutually_exclusive_group(required=False)
    src.add_argument(
        "--source-dir",
        type=Path,
        help="已挂载的 SMB 本地路径，例如 /Volumes/体系",
    )
    src.add_argument(
        "--auto-mount",
        action="store_true",
        help="脚本内 mount_smbfs 挂载（需 SMB 账号密码）",
    )
    src.add_argument(
        "--smb-guest",
        action="store_true",
        help="guest 匿名直连 SMB（无账号场景，支持中文共享名）",
    )

    p.add_argument("--smb-host", default=os.getenv("SMB_HOST", "192.168.8.8"))
    p.add_argument("--smb-share", default=os.getenv("SMB_SHARE", "体系"))
    p.add_argument("--smb-user", default=os.getenv("SMB_USER", ""))
    p.add_argument("--smb-password", default=os.getenv("SMB_PASSWORD", ""))
    p.add_argument("--mount-dir", type=Path, help="auto-mount 挂载点，默认系统临时目录")

    p.add_argument("--ragflow-base-url", default=os.getenv("RAGFLOW_BASE_URL", ""))
    p.add_argument("--ragflow-api-key", default=os.getenv("RAGFLOW_API_KEY", ""))
    p.add_argument("--ragflow-dataset-id", default=os.getenv("RAGFLOW_DATASET_ID", ""))

    p.add_argument("--max-file-mb", type=int, default=100, help="单文件大小上限 MiB")
    p.add_argument("--batch-size", type=int, default=DEFAULT_UPLOAD_BATCH)
    p.add_argument("--force", action="store_true", help="即使知识库已有同名文件也上传")
    p.add_argument(
        "--parse",
        action="store_true",
        help="上传后自动触发解析（默认关闭，请在 RAGFlow 界面手动解析）",
    )
    p.add_argument("--skip-hash", action="store_true", help="扫描时不计算 sha256（更快）")
    p.add_argument("--limit", type=int, default=0, help="最多上传 N 个（0=不限，试传可用 1）")

    p.add_argument(
        "--by-dir",
        action="store_true",
        help="按顶层子目录分批扫描/上传（推荐大共享）",
    )
    p.add_argument(
        "--subdir",
        default="",
        help="仅处理指定顶层子目录（与 --by-dir 联用）",
    )
    p.add_argument(
        "--exclude-dir",
        action="append",
        default=[],
        metavar="NAME",
        help="跳过指定顶层子目录（可重复，如检测报告目录）",
    )
    p.add_argument(
        "--yes-start",
        action="store_true",
        help="跳过「开始上传本目录」确认（每批 confirm-every 仍会暂停）",
    )
    p.add_argument(
        "--list-dirs",
        action="store_true",
        help="仅列出 SMB 顶层目录名称后退出",
    )
    p.add_argument(
        "--confirm-every",
        type=int,
        default=CONFIRM_EVERY_DEFAULT,
        help=f"每上传 N 个文档暂停确认（默认 {CONFIRM_EVERY_DEFAULT}，0=不暂停）",
    )
    p.add_argument(
        "--state-file",
        type=Path,
        default=ROOT / "docs" / "batch_results" / "ragflow_upload_state.json",
        help="本地上传进度（仅写本地，不写 SMB）",
    )

    p.add_argument(
        "--execute",
        action="store_true",
        help="实际上传（默认仅 dry-run）",
    )
    p.add_argument(
        "--confirm",
        default="",
        help=f"与 --execute 联用，必须等于 {CONFIRM_TOKEN} 才会上传",
    )
    p.add_argument(
        "--manifest",
        type=Path,
        default=ROOT / "docs" / "batch_results" / "ragflow_upload_manifest.json",
    )
    p.add_argument(
        "--log-file",
        type=Path,
        default=ROOT / "docs" / "batch_results" / "ragflow_upload.log",
    )
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args()


def main() -> int:
    _load_dotenv()
    args = parse_args()
    logger = _setup_logging(args.log_file, args.verbose)

    max_file_bytes = args.max_file_mb * 1024 * 1024
    mounted = False
    mount_point: Path | None = None
    source_dir: Path | None = args.source_dir
    smb_guest_root: str | None = None

    try:
        if args.smb_guest:
            user = args.smb_user or "guest"
            _init_smb_session(args.smb_host, user, args.smb_password)
            smb_guest_root = f"\\\\{args.smb_host}\\{args.smb_share}"
            logger.info("SMB guest 直连（只读）: %s", smb_guest_root)
        elif args.auto_mount:
            if not args.smb_user or not args.smb_password:
                logger.error("auto-mount 需要 --smb-user 与 --smb-password（或环境变量）")
                return 2
            mount_point = args.mount_dir or Path(tempfile.mkdtemp(prefix="smb_tixi_"))
            mount_smb_share(
                host=args.smb_host,
                share=args.smb_share,
                mount_point=mount_point,
                username=args.smb_user,
                password=args.smb_password,
                logger=logger,
            )
            mounted = True
            source_dir = mount_point
        elif source_dir is None and not args.by_dir and not args.list_dirs:
            logger.error("请指定 --source-dir、--smb-guest 或 --auto-mount")
            return 2

        # --- 仅列目录 ---
        if args.list_dirs:
            if smb_guest_root is None:
                logger.error("--list-dirs 需要 --smb-guest")
                return 2
            top_dirs = list_smb_top_dirs(smb_guest_root, logger)
            print("\n=== SMB 顶层目录（只读列举）===")
            for d in top_dirs:
                print(f"  - {d}")
            return 0

        # --- 按目录模式 ---
        if args.by_dir:
            if smb_guest_root is None:
                logger.error("--by-dir 当前仅支持 --smb-guest（保证 UNC 只读）")
                return 2
            top_dirs = list_smb_top_dirs(smb_guest_root, logger)
            if args.subdir:
                if args.subdir not in top_dirs:
                    logger.error("子目录不存在: %s（可用 --list-dirs 查看）", args.subdir)
                    return 2
                target_dirs = [args.subdir]
            else:
                target_dirs = top_dirs
            if args.exclude_dir:
                excluded = set(args.exclude_dir)
                target_dirs = [d for d in target_dirs if d not in excluded]
                logger.info("已排除 %d 个目录: %s", len(excluded), ", ".join(sorted(excluded)))

            existing_names: set[str] = set()
            client: RagflowClient | None = None
            if args.ragflow_base_url and args.ragflow_api_key and args.ragflow_dataset_id:
                client = RagflowClient(args.ragflow_base_url, args.ragflow_api_key)
                try:
                    client.health_check()
                    existing_names = client.list_existing_document_names(args.ragflow_dataset_id)
                    logger.info("RAGFlow 已有文档 %d 个", len(existing_names))
                except Exception as exc:
                    logger.warning("无法连接 RAGFlow: %s", exc)
                    if args.execute:
                        return 1

            if not args.execute:
                return run_by_dir_dry_run(
                    unc_root=smb_guest_root,
                    dirs=target_dirs,
                    args=args,
                    existing_names=existing_names,
                    logger=logger,
                )

            if args.confirm != CONFIRM_TOKEN:
                logger.error("拒绝上传：--confirm 必须为 %s", CONFIRM_TOKEN)
                return 2
            if client is None:
                logger.error("缺少 RAGFlow 配置，无法上传")
                return 2

            return run_by_dir_upload(
                unc_root=smb_guest_root,
                dirs=target_dirs,
                args=args,
                client=client,
                existing_names=existing_names,
                logger=logger,
            )

        # --- 全量模式（原逻辑）---
        if args.smb_guest:
            report = scan_smb_tree(
                smb_guest_root,
                max_file_bytes=max_file_bytes,
                compute_hash=not args.skip_hash,
                logger=logger,
            )
        elif source_dir is not None:
            report = scan_local_tree(
                source_dir.resolve(),
                max_file_bytes=max_file_bytes,
                compute_hash=not args.skip_hash,
                logger=logger,
            )
        else:
            logger.error("未指定数据源")
            return 2
        save_manifest(report, args.manifest)
        logger.info("清单已保存: %s", args.manifest)

        existing_names: set[str] = set()
        if args.ragflow_base_url and args.ragflow_api_key and args.ragflow_dataset_id:
            client = RagflowClient(args.ragflow_base_url, args.ragflow_api_key)
            try:
                client.health_check()
                existing_names = client.list_existing_document_names(args.ragflow_dataset_id)
                logger.info("RAGFlow 已有文档 %d 个", len(existing_names))
            except Exception as exc:
                logger.warning("无法连接 RAGFlow（dry-run 仍继续）: %s", exc)
                client = None
        else:
            client = None
            logger.warning("未配置 RAGFlow（RAGFLOW_BASE_URL / API_KEY / DATASET_ID），仅生成本地清单")

        to_upload: list[FileCandidate] = []
        for c in report.candidates:
            basename = Path(c.rel_path).name
            if basename in existing_names and not args.force:
                report.skipped.append({"path": c.rel_path, "reason": "already_in_ragflow"})
                continue
            to_upload.append(c)

        if args.limit > 0:
            to_upload = to_upload[: args.limit]
            logger.info("--limit %d，仅处理前 %d 个待上传文件", args.limit, len(to_upload))

        print_summary(report, to_upload, existing_names)

        if not args.execute:
            print("\n[dry-run] 未上传。确认无误后加: --execute --confirm UPLOAD")
            return 0

        if args.confirm != CONFIRM_TOKEN:
            logger.error("拒绝上传：--confirm 必须为 %s", CONFIRM_TOKEN)
            return 2

        if client is None:
            logger.error("缺少 RAGFlow 配置，无法上传")
            return 2

        if not to_upload:
            logger.info("没有需要上传的文件")
            return 0

        uploaded_ids: list[str] = []
        for batch in _chunked(to_upload, max(1, args.batch_size)):
            files = [(Path(c.rel_path).name, c.abs_path) for c in batch]
            results = client.upload_documents(args.ragflow_dataset_id, files, logger)
            for item in results:
                doc_id = item.get("id") if isinstance(item, dict) else None
                if doc_id:
                    uploaded_ids.append(doc_id)
            time.sleep(0.5)

        logger.info("上传完成: %d 个文件", len(to_upload))

        if args.parse and uploaded_ids:
            client.async_parse_documents(args.ragflow_dataset_id, uploaded_ids)
            logger.info("已触发异步解析: %d 个文档", len(uploaded_ids))
        elif uploaded_ids:
            logger.info("未自动解析（默认）。请在 RAGFlow 文件列表手动点解析。")

        result_path = args.manifest.with_name("ragflow_upload_result.json")
        result_path.write_text(
            json.dumps(
                {
                    "uploaded_at": datetime.now(timezone.utc).isoformat(),
                    "uploaded_count": len(to_upload),
                    "document_ids": uploaded_ids,
                    "manifest": str(args.manifest),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        logger.info("结果已保存: %s", result_path)
        return 0

    except subprocess.CalledProcessError as exc:
        logger.error("SMB 挂载/卸载失败: %s", exc.stderr or exc)
        return 1
    except Exception as exc:
        logger.exception("执行失败: %s", exc)
        return 1
    finally:
        if mounted and mount_point is not None:
            unmount_smb_share(mount_point, logger)


if __name__ == "__main__":
    raise SystemExit(main())
