from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    environment: str = Field(default="development", validation_alias="APP_ENV")
    app_secret: str = Field(min_length=32, validation_alias="APP_SECRET")
    admin_username: str = Field(default="admin", validation_alias="ADMIN_USERNAME")
    admin_password: str = Field(default="", validation_alias="ADMIN_PASSWORD")
    atlas_readonly_token: str = Field(
        default="",
        validation_alias="ATLAS_READONLY_TOKEN",
    )
    atlas_gateway_url: str = Field(
        default="http://127.0.0.1:8773",
        validation_alias="ATLAS_GATEWAY_URL",
    )
    atlas_gateway_token: str = Field(
        default="",
        validation_alias="ATLAS_GATEWAY_TOKEN",
    )
    atlas_market_data_url: str = Field(
        default="http://127.0.0.1:8766/api/v1/market-data/events",
        validation_alias="ATLAS_MARKET_DATA_URL",
    )
    atlas_futures_overview_enabled: bool = Field(
        default=False,
        validation_alias="ATLAS_FUTURES_OVERVIEW_ENABLED",
    )
    atlas_clock_authority_url: str = Field(
        default="http://127.0.0.1:8766/api/v1/market-data/clock-authority",
        validation_alias="ATLAS_CLOCK_AUTHORITY_URL",
    )
    atlas_clock_ingestion_gate_url: str = Field(
        default="http://127.0.0.1:8766/api/v1/market-data/clock-authority/ingestion-gate",
        validation_alias="ATLAS_CLOCK_INGESTION_GATE_URL",
    )
    atlas_clock_authority_token: str = Field(
        default="",
        validation_alias="ATLAS_CLOCK_AUTHORITY_TOKEN",
    )
    session_ttl_seconds: int = Field(default=1800, ge=300, le=86400, validation_alias="SESSION_TTL_SECONDS")
    session_revocation_path: str = Field(default="", validation_alias="SESSION_REVOCATION_DB")
    market_data_provider: Literal["nobitex_spot", "bybit_spot", "atlas_gateway_spot"] = Field(
        default="nobitex_spot",
        validation_alias="MARKET_DATA_PROVIDER",
    )
    futures_market_data_provider: Literal["bybit_linear", "okx_linear"] = Field(
        default="okx_linear",
        validation_alias="FUTURES_MARKET_DATA_PROVIDER",
    )
    database_url: str | None = Field(default=None, validation_alias="DATABASE_URL")
    liquidation_retention_days: int = Field(default=90, ge=1, le=3650, validation_alias="LIQUIDATION_RETENTION_DAYS")

    @model_validator(mode="after")
    def validate_production_credentials(self):
        if self.environment == "production" and len(self.admin_password) < 16:
            raise ValueError("production ADMIN_PASSWORD must be at least 16 characters")
        if self.atlas_readonly_token and len(self.atlas_readonly_token) < 32:
            raise ValueError("ATLAS_READONLY_TOKEN must be at least 32 characters")
        if self.atlas_gateway_token and len(self.atlas_gateway_token) < 32:
            raise ValueError("ATLAS_GATEWAY_TOKEN must be at least 32 characters")
        if self.atlas_clock_authority_token and len(self.atlas_clock_authority_token) < 32:
            raise ValueError("ATLAS_CLOCK_AUTHORITY_TOKEN must be at least 32 characters")
        market_data_url = urlsplit(self.atlas_market_data_url)
        if (
            market_data_url.scheme != "http"
            or market_data_url.hostname not in {"127.0.0.1", "localhost", "::1"}
            or market_data_url.username is not None
            or market_data_url.password is not None
            or market_data_url.path != "/api/v1/market-data/events"
            or market_data_url.query
            or market_data_url.fragment
        ):
            raise ValueError("ATLAS_MARKET_DATA_URL must target the loopback Atlas market-events API")
        if self.market_data_provider == "atlas_gateway_spot" and len(self.atlas_gateway_token) < 32:
            raise ValueError("ATLAS_GATEWAY_TOKEN is required when using atlas_gateway_spot")
        return self

    model_config = SettingsConfigDict(extra="ignore")


settings = Settings()
