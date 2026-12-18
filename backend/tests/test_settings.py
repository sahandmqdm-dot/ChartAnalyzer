import pytest
from pydantic import ValidationError

from app.settings import Settings


def test_secret_is_required(monkeypatch):
    monkeypatch.delenv("APP_SECRET", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_secret_minimum_length():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_secret="too-short")


def test_secret_is_accepted():
    value = "test-secret-with-more-than-32-characters"
    assert Settings(_env_file=None, app_secret=value).app_secret == value


def test_market_data_provider_defaults_to_nobitex():
    value = Settings(_env_file=None, app_secret="test-secret-with-more-than-32-characters")
    assert value.market_data_provider == "nobitex_spot"


def test_futures_market_data_provider_defaults_to_okx():
    value = Settings(_env_file=None, app_secret="test-secret-with-more-than-32-characters")
    assert value.futures_market_data_provider == "okx_linear"


def test_market_data_provider_can_be_configured():
    value = Settings(
        _env_file=None,
        app_secret="test-secret-with-more-than-32-characters",
        market_data_provider="bybit_spot",
    )
    assert value.market_data_provider == "bybit_spot"


def test_production_requires_strong_admin_password():
    with pytest.raises(ValidationError, match="at least 16"):
        Settings(
            _env_file=None,
            app_secret="test-secret-with-more-than-32-characters",
            APP_ENV="production",
            ADMIN_PASSWORD="short-password",
        )


def test_production_accepts_long_admin_password():
    value = Settings(
        _env_file=None,
        app_secret="test-secret-with-more-than-32-characters",
        APP_ENV="production",
        ADMIN_PASSWORD="long-unique-production-password",
    )
    assert value.admin_password == "long-unique-production-password"


def test_provider_setting_rejects_unknown_values():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_secret="test-secret-with-more-than-32-characters",
            market_data_provider="not-an-exchange",
        )


def test_futures_provider_setting_rejects_unknown_values():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_secret="test-secret-with-more-than-32-characters",
            futures_market_data_provider="not-a-futures-provider",
        )


def test_bybit_linear_remains_an_explicit_futures_provider_option():
    value = Settings(
        _env_file=None,
        app_secret="test-secret-with-more-than-32-characters",
        futures_market_data_provider="bybit_linear",
    )
    assert value.futures_market_data_provider == "bybit_linear"



def test_atlas_gateway_spot_is_an_explicit_optional_provider():
    value = Settings(
        _env_file=None,
        app_secret="test-secret-with-more-than-32-characters",
        market_data_provider="atlas_gateway_spot",
        ATLAS_GATEWAY_URL="http://127.0.0.1:8773",
        ATLAS_GATEWAY_TOKEN="t" * 40,
    )
    assert value.market_data_provider == "atlas_gateway_spot"
    assert value.atlas_gateway_url == "http://127.0.0.1:8773"
    assert value.atlas_gateway_token == "t" * 40
