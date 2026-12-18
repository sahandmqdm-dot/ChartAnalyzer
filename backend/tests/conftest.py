import os

# Provide a test-only secret when the environment does not define one.
# Production application settings remain unchanged.
os.environ.setdefault(
    "APP_SECRET",
    "test-only-chartanalyzer-secret-0123456789abcdef",
)


import pytest


@pytest.fixture(autouse=True)
def _isolated_session_revocation_store(tmp_path, monkeypatch):
    """Keep tests from touching the real runtime/ revocation database."""
    from app.settings import settings

    monkeypatch.setattr(settings, "session_revocation_path", str(tmp_path / "revocations.sqlite3"))
