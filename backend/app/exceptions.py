"""统一异常响应，避免向客户端泄露内部堆栈。"""

from __future__ import annotations

import logging

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "")


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": exc.detail if isinstance(exc.detail, str) else "请求失败",
            "request_id": _request_id(request),
        },
    )


async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "error": "请求参数校验失败",
            "details": exc.errors(),
            "request_id": _request_id(request),
        },
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("未处理异常 request_id=%s", _request_id(request))
    return JSONResponse(
        status_code=500,
        content={
            "error": "服务器内部错误",
            "request_id": _request_id(request),
        },
    )


async def mes_unavailable_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.warning("MES 不可用 request_id=%s detail=%s", _request_id(request), exc)
    return JSONResponse(
        status_code=503,
        content={
            "error": "MES 数据服务暂时不可用",
            "request_id": _request_id(request),
        },
    )
