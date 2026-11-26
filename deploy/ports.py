# -*- coding: utf-8 -*-
"""
同机部署端口策略（与品质分析 / MES/ERP 共用服务器时强制遵守）
============================================================
本系统只使用「专用高位端口」，禁止占用 Web/DB/中间件及同机其它业务端口。
"""

from __future__ import annotations

# 本系统推荐端口（生产默认）
EIGHT_D_DEFAULT_API_PORT = 18801  # API 仅监听 127.0.0.1
EIGHT_D_DEFAULT_NGINX_PORT = 18880  # 对外 HTTP（不用 80）

# 同机已占用 / 预留给其它系统（勿抢）
# 品质分析：18765 / 18780；Dify 常 28080；GraphRAG/Docker 常 8080；zr-gateway 8787
FORBIDDEN_PORTS = frozenset(
    {
        # Web
        80,
        81,
        443,
        8000,
        8001,
        8080,
        8081,
        8443,
        8888,
        9000,
        9090,
        # 同机业务
        8765,  # 品质分析开发口
        8787,  # zr-gateway
        18765,  # 品质分析 API
        18780,  # 品质分析 Nginx
        28080,  # Dify Web/API 常见
        # 数据库
        1433,
        1434,
        1521,
        3306,
        3307,
        5432,
        5433,
        27017,
        # 缓存/消息
        6379,
        11211,
        5672,
        15672,
        9092,
        # 远程管理
        22,
        3389,
        5900,
    }
)

MIN_SAFE_PROD_PORT = 10000


def is_forbidden_api_port(port: int) -> str | None:
    """若端口在黑名单则返回原因，否则 None。"""
    try:
        p = int(port)
    except Exception:
        return "端口不是有效整数"
    if p <= 0 or p > 65535:
        return f"端口越界: {p}"
    if p in FORBIDDEN_PORTS:
        return (
            f"端口 {p} 属于保留/同机已用端口，禁止占用"
            f"（勿抢 MES/ERP/品质分析/Dify/DB/Web）。请改用 {EIGHT_D_DEFAULT_API_PORT}"
        )
    return None


def suggest_high_port(port: int) -> str | None:
    try:
        p = int(port)
    except Exception:
        return None
    if p < MIN_SAFE_PROD_PORT:
        return (
            f"当前 API 端口 {p} < {MIN_SAFE_PROD_PORT}；"
            f"同机生产建议改用 {EIGHT_D_DEFAULT_API_PORT}"
        )
    return None


def is_forbidden_nginx_port(port: int) -> str | None:
    return is_forbidden_api_port(port)
