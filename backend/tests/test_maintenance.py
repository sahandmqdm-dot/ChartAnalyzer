import pytest

from app import maintenance


@pytest.mark.asyncio
async def test_prune_liquidations_closes_database_after_success(monkeypatch):
    closed = False
    called_with = None

    monkeypatch.setattr(
        maintenance.settings,
        "database_url",
        "postgresql+asyncpg://test:test@localhost/test",
    )

    async def fake_delete(retention_days):
        nonlocal called_with
        called_with = retention_days
        return 7

    async def fake_close():
        nonlocal closed
        closed = True

    monkeypatch.setattr(
        maintenance,
        "delete_expired_liquidation_events",
        fake_delete,
    )
    monkeypatch.setattr(maintenance, "close_database", fake_close)

    result = await maintenance.prune_liquidations()

    assert result == 7
    assert called_with == maintenance.settings.liquidation_retention_days
    assert closed is True


@pytest.mark.asyncio
async def test_prune_liquidations_closes_database_after_delete_failure(monkeypatch):
    closed = False

    monkeypatch.setattr(
        maintenance.settings,
        "database_url",
        "postgresql+asyncpg://test:test@localhost/test",
    )

    async def fake_delete(retention_days):
        raise RuntimeError("simulated database failure")

    async def fake_close():
        nonlocal closed
        closed = True

    monkeypatch.setattr(
        maintenance,
        "delete_expired_liquidation_events",
        fake_delete,
    )
    monkeypatch.setattr(maintenance, "close_database", fake_close)

    with pytest.raises(RuntimeError, match="simulated database failure"):
        await maintenance.prune_liquidations()

    assert closed is True


@pytest.mark.asyncio
async def test_prune_liquidations_without_database_does_not_close(monkeypatch):
    closed = False

    monkeypatch.setattr(maintenance.settings, "database_url", None)

    async def fake_close():
        nonlocal closed
        closed = True

    monkeypatch.setattr(maintenance, "close_database", fake_close)

    with pytest.raises(RuntimeError, match="DATABASE_URL is required"):
        await maintenance.prune_liquidations()

    assert closed is False
