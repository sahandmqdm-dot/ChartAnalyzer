"""Durable session revocation store.

Revoked session ids survive process restarts until the session would have expired
anyway (TTL is enforced separately in ``auth._verify``). Only an HMAC of the session
id is persisted, never the id or the signed cookie token, and nothing sensitive is
logged. Backed by stdlib SQLite so no new dependency, DATABASE_URL or Alembic
migration is required.

Fail-closed: if the store cannot be read, the session is treated as revoked.
"""
import hashlib
import hmac
import logging
import sqlite3
import threading
import time
from pathlib import Path

from app.settings import settings

_logger = logging.getLogger(__name__)
_lock = threading.Lock()
_EXPIRY_MARGIN_SECONDS = 60


def _db_path() -> Path:
    configured = settings.session_revocation_path.strip()
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[2] / "runtime" / "session_revocations.sqlite3"


def _connect() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5)
    connection.execute(
        "CREATE TABLE IF NOT EXISTS revoked_sessions ("
        "sid_hash TEXT PRIMARY KEY, expires_at INTEGER NOT NULL)"
    )
    return connection


def _sid_hash(session_id: str) -> str:
    return hmac.new(
        settings.app_secret.encode(), b"session-revocation:" + session_id.encode(), hashlib.sha256
    ).hexdigest()


def persist_revocation(session_id: str, issued_at: int) -> bool:
    """Persist a revocation. Returns False (and logs without secrets) on storage failure."""
    expires_at = issued_at + settings.session_ttl_seconds + _EXPIRY_MARGIN_SECONDS
    try:
        with _lock:
            connection = _connect()
            try:
                with connection:
                    connection.execute(
                        "DELETE FROM revoked_sessions WHERE expires_at < ?", (int(time.time()),)
                    )
                    connection.execute(
                        "INSERT OR REPLACE INTO revoked_sessions (sid_hash, expires_at) VALUES (?, ?)",
                        (_sid_hash(session_id), expires_at),
                    )
            finally:
                connection.close()
        return True
    except (sqlite3.Error, OSError) as exc:
        _logger.error("Session revocation could not be persisted (%s)", type(exc).__name__)
        return False


def is_persistently_revoked(session_id: str) -> bool:
    """True if revoked. Any storage error returns True (fail closed)."""
    try:
        with _lock:
            connection = _connect()
            try:
                row = connection.execute(
                    "SELECT 1 FROM revoked_sessions WHERE sid_hash = ? AND expires_at >= ?",
                    (_sid_hash(session_id), int(time.time())),
                ).fetchone()
            finally:
                connection.close()
        return row is not None
    except (sqlite3.Error, OSError) as exc:
        _logger.error("Session revocation store unreadable; rejecting session (%s)", type(exc).__name__)
        return True
