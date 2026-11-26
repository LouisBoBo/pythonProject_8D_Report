#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生产启动预检：环境 / 库文件 / 端口黑名单 / 本机环回。
退出码：0=通过；1=失败（systemd ExecStartPre 会阻止启动）。
"""

from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

os.chdir(ROOT)

# 让 pydantic Settings 读到项目根 .env
os.environ.setdefault("PWD", str(ROOT))


def _ok(msg: str) -> None:
    print(f"[OK] {msg}")


def _warn(msg: str) -> None:
    print(f"[WARN] {msg}")


def _fail(msg: str) -> None:
    print(f"[FAIL] {msg}", file=sys.stderr)


def _port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def main() -> int:
    # 先加载根 .env 到环境，再 import Settings
    env_path = ROOT / ".env"
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k, v = k.strip(), v.strip().strip("'").strip('"')
            if k and k not in os.environ:
                os.environ[k] = v

    from deploy.ports import (  # noqa: WPS433
        EIGHT_D_DEFAULT_API_PORT,
        EIGHT_D_DEFAULT_NGINX_PORT,
        is_forbidden_api_port,
        is_forbidden_nginx_port,
        suggest_high_port,
    )
    from app.config import Settings  # noqa: WPS433

    # 避免 lru_cache 粘住旧值
    from app import config as config_mod

    config_mod.get_settings.cache_clear()
    settings = Settings()

    errors: list[str] = []
    host = (settings.eight_d_api_host or "127.0.0.1").strip()
    port = int(settings.eight_d_api_port or EIGHT_D_DEFAULT_API_PORT)
    nginx_port = int(settings.eight_d_nginx_port or EIGHT_D_DEFAULT_NGINX_PORT)

    print("=" * 56)
    print(" PCB 8D 报告 — 生产预检")
    print("=" * 56)
    print(f"APP_ENV / 8D_ENV: {settings.app_env} / {settings.runtime_env}")
    print(f"监听: {host}:{port}  Nginx文档口: {nginx_port}")
    print(f"MES: {settings.mes_source} → {settings.resolved_zr_erp_db_path}")
    print(f"报告库: {settings.database_url}")
    print()

    if settings.app_env not in ("prod", "production"):
        _warn(f"当前 APP_ENV={settings.app_env}，非 prod；预检以宽松模式继续")

    # 生产强制项
    if settings.app_env in ("prod", "production"):
        if settings.runtime_env != "prod":
            errors.append("生产必须 8D_ENV=prod")
        if settings.eight_d_prod_allow_bridge:
            errors.append("生产必须 8D_PROD_ALLOW_BRIDGE=0")
        if not settings.api_key or len(settings.api_key) < 16:
            errors.append("生产必须配置 ≥16 位 API_KEY")
        if settings.debug:
            errors.append("生产禁止 DEBUG=true")
        if host not in ("127.0.0.1", "::1"):
            errors.append(
                f"生产 API 必须监听 127.0.0.1（当前 {host}），禁止直接 0.0.0.0 暴露"
            )

    reason = is_forbidden_api_port(port)
    if reason:
        errors.append(reason)
    else:
        _ok(f"API 端口 {port} 不在黑名单")
    tip = suggest_high_port(port)
    if tip:
        _warn(tip)

    ng_reason = is_forbidden_nginx_port(nginx_port)
    if ng_reason:
        errors.append(f"Nginx: {ng_reason}")
    else:
        _ok(f"Nginx 端口 {nginx_port} 不在黑名单")

    # 本服务重启时端口可能仍被旧进程占用：允许复用提示，不因「已监听」失败
    allow_reuse = os.environ.get("8D_ALLOW_PORT_REUSE", "1").strip() in ("1", "true", "yes")
    if _port_in_use(host if host not in ("0.0.0.0", "") else "127.0.0.1", port):
        if allow_reuse:
            _warn(f"{host}:{port} 当前已有监听（可能是本服务旧进程）；允许复用启动")
        else:
            errors.append(f"{host}:{port} 已被占用；确认不是其它服务后再设 8D_ALLOW_PORT_REUSE=1")

    # MES 库
    if settings.mes_source == "zr_sqlite":
        erp = Path(settings.resolved_zr_erp_db_path)
        if not erp.is_file():
            errors.append(f"MES erp.db 不存在: {erp}")
        elif erp.stat().st_size < 1024:
            errors.append(f"MES erp.db 过小: {erp}")
        else:
            _ok(f"MES erp.db 存在 ({erp.stat().st_size // 1024} KB)")

    # 报告库目录可写（sqlite）
    db_url = settings.database_url or ""
    if db_url.startswith("sqlite:///"):
        raw = db_url.replace("sqlite:///", "", 1)
        db_path = Path(raw)
        try:
            db_path.parent.mkdir(parents=True, exist_ok=True)
            _ok(f"报告库目录可写: {db_path.parent}")
        except OSError as exc:
            errors.append(f"报告库目录不可写: {db_path.parent} ({exc})")

    data_dir = ROOT / "data"
    logs_dir = ROOT / "logs"
    for d in (data_dir, logs_dir):
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            errors.append(f"无法创建 {d}: {exc}")

    print()
    if errors:
        for e in errors:
            _fail(e)
        print()
        print("预检失败，拒绝启动。请修正 .env 后重试。")
        return 1

    _ok("预检通过")
    print()
    print("提醒：品质分析系统请设置")
    print(f"  QA_8D_API_BASE=http://127.0.0.1:{port}")
    return 0


if __name__ == "__main__":
    # 保证 deploy 包可被 import
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    raise SystemExit(main())
