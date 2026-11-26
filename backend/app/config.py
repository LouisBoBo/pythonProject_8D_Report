from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# 与 pythonProject_zr_aicoding 对齐的默认路径
# config.py → app → backend → pythonProject_8D_report → 中软项目
_ZR_ERP_TEST = (
    Path(__file__).resolve().parents[3]
    / "pythonProject_zr_aicoding"
    / "backend"
    / "erp.db"
)
_ZR_ERP_PROD = Path("/www/wwwroot/zr-aicoding/backend/erp.db")
_REPORT_DB_TEST = "sqlite:///./report8d_local.db"
_REPORT_DB_PROD = "sqlite:////www/wwwroot/zr-aicoding/data/report8d.db"
_DESKTOP_BRIDGE = Path("/Users/hebo/Desktop/中软项目/pythonProject_zr_aicoding/backend/erp.db")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "PCB 8D Report API"
    # 约定：测试=dev/test，正式=prod（兼容旧值 development / staging / production）
    app_env: Literal["dev", "test", "prod", "development", "staging", "production"] = "dev"
    # ★ 全局环境切换（对齐品质系统 QA_ENV）：test | prod — 决定 MES/ERP 与报告库路径
    eight_d_env: Literal["test", "prod"] | None = Field(
        default=None,
        validation_alias=AliasChoices("8D_ENV", "EIGHT_D_ENV"),
        description="test=测试库 / prod=生产库；空则按 APP_ENV 推断",
    )
    debug: bool = False
    api_prefix: str = "/api/v1"

    # 生产环境必填；Dify / 前端通过 X-API-Key 传递
    api_key: str = Field(default="", description="业务 API 密钥，生产环境必填")

    # —— 同机部署监听（与品质系统 QA 错开端口；禁止 80/443）——
    # 生产推荐：127.0.0.1:18801；Nginx 对外 :18880（见 deploy/ports.py）
    eight_d_api_host: str = Field(
        default="127.0.0.1",
        validation_alias=AliasChoices("8D_API_HOST", "API_HOST"),
        description="API 监听地址；生产必须 127.0.0.1，由 Nginx 对外",
    )
    eight_d_api_port: int = Field(
        default=18801,
        ge=1,
        le=65535,
        validation_alias=AliasChoices("8D_API_PORT", "API_PORT"),
        description="API 端口；生产默认 18801（避开 QA 18765 / 常见 8000·8001）",
    )
    eight_d_nginx_port: int = Field(
        default=18880,
        ge=1,
        le=65535,
        validation_alias=AliasChoices("8D_NGINX_PORT"),
        description="可选 Nginx 对外端口；默认 18880（避开 QA 18780 / 80·443）",
    )
    eight_d_enable_ui: bool | None = Field(
        default=None,
        validation_alias=AliasChoices("8D_ENABLE_UI"),
        description="是否开放 /ui 测试台；空=非生产开/生产关",
    )

    # 8D 报告库（与 zr 同机部署时走生产路径）
    database_url: str = _REPORT_DB_TEST
    db_pool_size: int = Field(5, ge=1, le=50)
    db_max_overflow: int = Field(10, ge=0, le=100)
    db_pool_recycle: int = Field(1800, ge=60)

    # —— MES/ERP 库路径（按 8D_ENV 切换；风格对齐品质系统 QA_*）——
    eight_d_zr_db: str = Field(
        default="",
        validation_alias=AliasChoices("8D_ZR_DB", "QA_ZR_DB"),
        description="默认桥接库路径；TEST/PROD 未单独指定时回退",
    )
    eight_d_test_erp_db: str = Field(
        default="",
        validation_alias=AliasChoices("8D_TEST_ERP_DB", "8D_TEST_MES_DB", "QA_TEST_ERP_DB", "QA_TEST_MES_DB"),
        description="测试环境 MES/ERP sqlite 路径",
    )
    eight_d_prod_erp_db: str = Field(
        default="",
        validation_alias=AliasChoices("8D_PROD_ERP_DB", "8D_PROD_MES_DB", "QA_PROD_ERP_DB", "QA_PROD_MES_DB"),
        description="生产环境 MES/ERP sqlite 路径",
    )
    eight_d_test_report_db: str = Field(
        default="",
        validation_alias=AliasChoices("8D_TEST_REPORT_DB"),
        description="测试环境 8D 报告库 DATABASE_URL；空则 sqlite:///./report8d_local.db",
    )
    eight_d_prod_report_db: str = Field(
        default="",
        validation_alias=AliasChoices("8D_PROD_REPORT_DB"),
        description="生产环境 8D 报告库 DATABASE_URL；空则 zr 同机默认路径",
    )
    eight_d_prod_allow_bridge: bool = Field(
        default=True,
        validation_alias=AliasChoices("8D_PROD_ALLOW_BRIDGE", "QA_PROD_ALLOW_BRIDGE"),
        description="生产库文件不存在时是否允许回退到桥接库（本机联调）",
    )

    # MES 数据源：zr_sqlite（对接 zr_aicoding erp.db）| cimom（厂内 SQL Server）| mock
    mes_source: Literal["zr_sqlite", "cimom", "mock"] = Field(
        default="zr_sqlite",
        validation_alias=AliasChoices("MES_SOURCE", "MES_DATA_SOURCE"),
        description="MES 数据源",
    )
    zr_erp_db_path: str = Field(
        default="",
        validation_alias=AliasChoices("ZR_ERP_DB_PATH", "ZR_AICODING_ERP_DB"),
        description="最高优先级显式覆盖 erp.db；空则按 8D_ENV + TEST/PROD/桥接路径解析",
    )

    mes_db_host: str = "192.168.49.10"
    mes_db_port: int = 1433
    mes_db_name: str = "CIMOM_TEST"
    mes_db_user: str = ""
    mes_db_password: str = ""
    mes_mock_mode: bool = False
    # 生产环境 MES 查询失败时禁止静默回退 Mock
    mes_allow_mock_fallback: bool | None = None
    mes_readonly: bool = True
    mes_odbc_driver: str = "ODBC Driver 18 for SQL Server"
    mes_trust_server_certificate: bool = True
    mes_api_base: str = "http://192.168.49.11:6682"
    mes_query_start: str = "2024-01-01"
    mes_query_end: str = "2026-12-31"
    mes_http_timeout_seconds: int = Field(30, ge=5, le=120)

    dify_base_url: str = "http://localhost/v1"
    dify_8d_api_key: str = ""
    dify_timeout_seconds: int = 120
    dify_max_retries: int = 2

    # 8D 生成引擎：langgraph（默认）| dify（回退）
    eight_d_engine: Literal["langgraph", "dify"] = Field(
        default="langgraph",
        validation_alias=AliasChoices("8D_ENGINE", "EIGHT_D_ENGINE"),
        description="8D 生成引擎",
    )
    # OpenAI-compatible：LangGraph Writer / Evaluator（DeepAgents）
    llm_api_base: str = Field(
        default="",
        validation_alias=AliasChoices("LLM_API_BASE", "OPENAI_BASE_URL", "OPENAI_API_BASE"),
        description="LLM API Base URL（OpenAI 兼容，可空则用官方默认）",
    )
    llm_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("LLM_API_KEY", "OPENAI_API_KEY"),
        description="LLM API Key；为空时 Writer/Evaluator 走 stub",
    )
    llm_model_writer: str = Field(
        default="gpt-4o",
        validation_alias=AliasChoices("LLM_MODEL_WRITER", "LLM_MODEL"),
        description="8D 生成模型名",
    )
    llm_model_evaluator: str = Field(
        default="gpt-4o",
        validation_alias=AliasChoices("LLM_MODEL_EVALUATOR", "LLM_MODEL"),
        description="8D 评估模型名",
    )
    llm_timeout_seconds: int = Field(180, ge=30, le=600)
    llm_max_retries: int = Field(2, ge=0, le=5)
    max_agent_rounds: int = Field(5, ge=1, le=10)

    # PCB 不良缺陷知识图谱（FMEA Graph）
    fmea_graph_base_url: str = "http://175.178.238.31"
    fmea_graph_enabled: bool = True
    fmea_graph_timeout_seconds: int = Field(15, ge=3, le=60)

    cors_origins: str = "http://localhost:5173,http://localhost:3000"
    enable_openapi: bool | None = None
    request_id_header: str = "X-Request-ID"
    rate_limit_generate_per_minute: int = Field(10, ge=0, le=1000)

    max_part_no_length: int = Field(64, ge=1, le=128)
    max_abnormal_reason_length: int = Field(2000, ge=1, le=8000)

    @field_validator("cors_origins")
    @classmethod
    def reject_wildcard_cors(cls, value: str) -> str:
        origins = [o.strip() for o in value.split(",") if o.strip()]
        if "*" in origins:
            raise ValueError("CORS_ORIGINS 不允许使用通配符 *")
        return value

    @model_validator(mode="after")
    def _align_test_prod_databases(self) -> "Settings":
        """按 8D_ENV 切换报告库；MES 路径见 resolved_zr_erp_db_path。

        生产服务器（APP_ENV=prod）强制 8D_ENV=prod，禁止误连测试库。
        本机仅改 8D_ENV=prod 且 APP_ENV 非 prod 时：报告库仍留本地。
        """
        # ★ APP_ENV=prod → 强制 8D_ENV=prod，并关闭桥接回退（覆盖 .env 误写）
        if self.app_env in ("prod", "production"):
            if self.eight_d_env != "prod":
                object.__setattr__(self, "eight_d_env", "prod")
            if self.eight_d_prod_allow_bridge:
                object.__setattr__(self, "eight_d_prod_allow_bridge", False)

        placeholder_urls = {
            "",
            _REPORT_DB_TEST,
            "postgresql://report:report@localhost:5432/report8d",
            "postgresql://report:report@localhost:5433/report8d",
        }
        if self.database_url in placeholder_urls:
            if self.runtime_env == "prod":
                explicit_prod = (self.eight_d_prod_report_db or "").strip()
                if explicit_prod:
                    object.__setattr__(self, "database_url", explicit_prod)
                elif self.app_env in ("prod", "production"):
                    object.__setattr__(self, "database_url", _REPORT_DB_PROD)
                else:
                    test_url = (self.eight_d_test_report_db or "").strip() or _REPORT_DB_TEST
                    object.__setattr__(self, "database_url", test_url)
            else:
                test_url = (self.eight_d_test_report_db or "").strip() or _REPORT_DB_TEST
                object.__setattr__(self, "database_url", test_url)
        # MES：mock 源时强制 mock_mode
        if self.mes_source == "mock":
            object.__setattr__(self, "mes_mock_mode", True)
        elif self.mes_source == "zr_sqlite":
            object.__setattr__(self, "mes_mock_mode", False)
        return self

    @property
    def runtime_env(self) -> Literal["test", "prod"]:
        """库环境：APP_ENV=prod 时强制 prod；否则优先 8D_ENV。"""
        if self.app_env in ("prod", "production"):
            return "prod"
        if self.eight_d_env in ("test", "prod"):
            return self.eight_d_env
        return "test"

    @property
    def is_production(self) -> bool:
        """安全/启动门禁：仅当 APP_ENV=prod 时为真（与 8D_ENV 切库解耦）。"""
        return self.app_env in ("prod", "production")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def openapi_enabled(self) -> bool:
        if self.enable_openapi is not None:
            return self.enable_openapi
        return not self.is_production

    @property
    def mes_mock_fallback_enabled(self) -> bool:
        if self.mes_allow_mock_fallback is not None:
            return self.mes_allow_mock_fallback
        # MES_MOCK_MODE=false 时禁止任何静默回退 Mock（即使开发环境）
        if not self.mes_mock_mode:
            return False
        return not self.is_production

    def _bridge_erp_path(self) -> Path:
        bridge = (self.eight_d_zr_db or "").strip()
        if bridge:
            return Path(bridge).expanduser()
        if _ZR_ERP_TEST.is_file():
            return _ZR_ERP_TEST
        if _DESKTOP_BRIDGE.is_file():
            return _DESKTOP_BRIDGE
        return _ZR_ERP_TEST

    @property
    def resolved_zr_erp_db_path(self) -> str:
        """解析当前环境的 MES/ERP sqlite 路径。

        优先级：
        1. ZR_ERP_DB_PATH（全局显式覆盖）
        2. 8D_TEST_ERP_DB / 8D_PROD_ERP_DB（按 8D_ENV）
        3. 8D_ZR_DB 桥接库
        4. 内置默认（本地 sibling / 服务器 /www/...）
        """
        explicit = (self.zr_erp_db_path or "").strip()
        if explicit:
            return str(Path(explicit).expanduser().resolve())

        if self.runtime_env == "prod":
            prod = (self.eight_d_prod_erp_db or "").strip()
            if prod:
                path = Path(prod).expanduser()
                if path.is_file() or not self.eight_d_prod_allow_bridge:
                    return str(path.resolve() if path.exists() else path)
            if self.eight_d_prod_allow_bridge:
                bridge = self._bridge_erp_path()
                if bridge.is_file():
                    return str(bridge.resolve())
            return str((_ZR_ERP_PROD if _ZR_ERP_PROD.is_file() else self._bridge_erp_path()).resolve())

        test = (self.eight_d_test_erp_db or "").strip()
        if test:
            return str(Path(test).expanduser().resolve())
        bridge = self._bridge_erp_path()
        return str(bridge.resolve() if bridge.exists() else bridge)

    @property
    def mes_connection_string(self) -> str:
        driver = self.mes_odbc_driver.replace("{", "").replace("}", "")
        trust = "yes" if self.mes_trust_server_certificate else "no"
        return (
            f"DRIVER={{{driver}}};"
            f"SERVER={self.mes_db_host},{self.mes_db_port};"
            f"DATABASE={self.mes_db_name};"
            f"UID={self.mes_db_user};"
            f"PWD={self.mes_db_password};"
            f"TrustServerCertificate={trust};"
        )

    def validate_production(self) -> None:
        if not self.is_production:
            return
        # 生产服务器强制走生产库（即使 .env 误写 8D_ENV=test 也会在加载时被纠正）
        if self.runtime_env != "prod" or self.eight_d_env != "prod":
            raise RuntimeError("生产环境必须 8D_ENV=prod，禁止连接测试库")
        if self.eight_d_prod_allow_bridge:
            raise RuntimeError("生产环境必须 8D_PROD_ALLOW_BRIDGE=0")
        if not self.api_key or len(self.api_key) < 16:
            raise RuntimeError("生产环境必须配置至少 16 位的 API_KEY")
        if self.debug:
            raise RuntimeError("生产环境禁止 DEBUG=true")
        if self.mes_mock_mode or self.mes_source == "mock":
            raise RuntimeError("生产环境禁止 MES_MOCK_MODE / MES_SOURCE=mock")
        if self.mes_source == "zr_sqlite":
            path = Path(self.resolved_zr_erp_db_path)
            if not path.is_file():
                raise RuntimeError(
                    f"生产环境 zr erp.db 不存在: {path}；"
                    "请配置 8D_PROD_ERP_DB=/www/wwwroot/zr-aicoding/backend/erp.db"
                )


@lru_cache
def get_settings() -> Settings:
    return Settings()
