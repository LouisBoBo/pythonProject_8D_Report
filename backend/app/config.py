from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "PCB 8D Report API"
    app_env: Literal["development", "staging", "production"] = "development"
    debug: bool = False
    api_prefix: str = "/api/v1"

    # 生产环境必填；Dify / 前端通过 X-API-Key 传递
    api_key: str = Field(default="", description="业务 API 密钥，生产环境必填")

    database_url: str = "postgresql://report:report@localhost:5432/report8d"
    db_pool_size: int = Field(5, ge=1, le=50)
    db_max_overflow: int = Field(10, ge=0, le=100)
    db_pool_recycle: int = Field(1800, ge=60)

    mes_db_host: str = "192.168.49.10"
    mes_db_port: int = 1433
    mes_db_name: str = "CIMOM_TEST"
    mes_db_user: str = ""
    mes_db_password: str = ""
    mes_mock_mode: bool = True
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

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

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
        if not self.api_key or len(self.api_key) < 16:
            raise RuntimeError("生产环境必须配置至少 16 位的 API_KEY")
        if self.debug:
            raise RuntimeError("生产环境禁止 DEBUG=true")
        if self.mes_mock_mode:
            raise RuntimeError("生产环境禁止 MES_MOCK_MODE=true")


@lru_cache
def get_settings() -> Settings:
    return Settings()
