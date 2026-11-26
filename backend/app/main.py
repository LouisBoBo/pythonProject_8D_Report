from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import external_8d, kb, mes, reports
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
_STATIC_DIR = Path(__file__).resolve().parent / "static"
_UI_INDEX = _STATIC_DIR / "ui" / "index.html"


def _ui_enabled() -> bool:
    """生产默认关闭测试台；开发默认开。可用 8D_ENABLE_UI=0/1 覆盖。"""
    flag = (getattr(settings, "eight_d_enable_ui", None))
    if flag is not None:
        return bool(flag)
    return not settings.is_production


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
app.include_router(kb.router, prefix=settings.api_prefix)
app.include_router(external_8d.router, prefix=settings.api_prefix)

# 生产默认不挂载静态测试台，避免公网暴露联调页
if _STATIC_DIR.is_dir() and _ui_enabled():
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def root_redirect() -> RedirectResponse:
    """浏览器打开根路径：开发进测试台，生产仅返回健康提示。"""
    if _ui_enabled():
        return RedirectResponse(url="/ui/")
    return RedirectResponse(url="/health")


@app.get(
    "/ui",
    include_in_schema=False,
    summary="测试台（无尾斜杠）",
)
@app.get(
    "/ui/",
    include_in_schema=False,
    summary="8D 浏览器测试台",
    description="本地联调页：MES 预览、LangGraph 试跑、一键生成落库。生产默认关闭。",
)
def ui_index() -> FileResponse:
    if not _ui_enabled():
        raise HTTPException(status_code=404, detail="生产环境未开放测试台")
    if not _UI_INDEX.is_file():
        raise HTTPException(status_code=404, detail="测试台页面缺失")
    return FileResponse(_UI_INDEX)


@app.get(
    "/health",
    summary="存活探针",
    description="进程存活检查。生产不返回磁盘绝对路径；开发可返回解析后的 MES 路径。",
)
def health() -> dict:
    payload: dict = {
        "status": "ok",
        "env": settings.app_env,
        "eight_d_env": settings.runtime_env,
        "mes_source": settings.mes_source,
    }
    if settings.is_production:
        # 公网探针只暴露环境标签，避免路径/拓扑泄露
        payload["mes_bound"] = bool(
            settings.mes_source == "zr_sqlite" and Path(settings.resolved_zr_erp_db_path).is_file()
        )
    else:
        payload["api_listen"] = f"{settings.eight_d_api_host}:{settings.eight_d_api_port}"
        payload["nginx_port"] = settings.eight_d_nginx_port
        payload["zr_erp_db"] = (
            settings.resolved_zr_erp_db_path if settings.mes_source == "zr_sqlite" else None
        )
    return payload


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
