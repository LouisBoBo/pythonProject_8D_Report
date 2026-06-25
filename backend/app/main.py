from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import mes, reports
from app.config import get_settings
from app.database import engine, init_db
from app.errors import MesDataUnavailableError
from app.exceptions import (
    http_exception_handler,
    mes_unavailable_handler,
    unhandled_exception_handler,
    validation_exception_handler,
)
from app.middleware import RequestContextMiddleware

settings = get_settings()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate_production()
    init_db()
    yield


app = FastAPI(
    title=settings.app_name,
    debug=settings.debug,
    lifespan=lifespan,
    docs_url="/docs" if settings.openapi_enabled else None,
    redoc_url="/redoc" if settings.openapi_enabled else None,
    openapi_url="/openapi.json" if settings.openapi_enabled else None,
    description=(
        "PCB 品质 8D 报告中台。生产环境需 X-API-Key 鉴权。"
        "完整说明见 docs/API.md、docs/企业级开发规范.md"
    ),
)

app.add_middleware(RequestContextMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.add_exception_handler(StarletteHTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(MesDataUnavailableError, mes_unavailable_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)

app.include_router(reports.router, prefix=settings.api_prefix)
app.include_router(mes.router, prefix=settings.api_prefix)


@app.get("/health", summary="存活探针", description="进程存活检查，不访问数据库。")
def health() -> dict:
    return {"status": "ok", "env": settings.app_env}


@app.get("/ready", summary="就绪探针", description="检查 PostgreSQL 是否可连接。")
def ready() -> JSONResponse:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        logger.warning("readiness check failed: %s", exc)
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "database": "down"},
        )
    return JSONResponse(content={"status": "ready", "database": "up"})
