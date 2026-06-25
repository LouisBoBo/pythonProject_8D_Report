"""企业级安全：API Key 鉴权、简易限流。"""

from __future__ import annotations

import time
from collections import defaultdict
from threading import Lock

from fastapi import Header, HTTPException, Request

from app.config import get_settings


def verify_api_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
    """业务接口鉴权。未配置 API_KEY 时仅开发环境放行。"""
    settings = get_settings()
    if not settings.api_key:
        if settings.is_production:
            raise HTTPException(status_code=503, detail="服务未配置 API_KEY，拒绝访问")
        return
    if not x_api_key or x_api_key != settings.api_key:
        raise HTTPException(status_code=401, detail="无效或缺少 API Key（请求头 X-API-Key）")


class _RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, list[float]] = defaultdict(list)
        self._lock = Lock()

    def check(self, key: str, *, max_calls: int, window_seconds: int) -> None:
        if max_calls <= 0:
            return
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = [t for t in self._hits[key] if t > cutoff]
            if len(bucket) >= max_calls:
                raise HTTPException(status_code=429, detail="请求过于频繁，请稍后重试")
            bucket.append(now)
            self._hits[key] = bucket


_rate_limiter = _RateLimiter()


def rate_limit_generate(request: Request) -> None:
    """限制生成类接口调用频率（按客户端 IP）。"""
    settings = get_settings()
    client = request.client.host if request.client else "unknown"
    _rate_limiter.check(
        f"generate:{client}",
        max_calls=settings.rate_limit_generate_per_minute,
        window_seconds=60,
    )
