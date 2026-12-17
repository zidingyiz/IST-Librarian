"""Server-side guest sessions. Plaintext credentials are never persisted."""

from __future__ import annotations

from dataclasses import dataclass
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import os
from pathlib import Path
import secrets
import sqlite3
from uuid import uuid4

from auth.identity import CurrentIdentity, identity_from_guest_session


DEFAULT_GUEST_SESSIONS_DB = (
    Path(__file__).resolve().parents[1] / "data" / "guest_sessions.db"
)
DEFAULT_TTL_SECONDS = 8 * 60 * 60


@dataclass(frozen=True)
class CreatedGuestSession:
    identity: CurrentIdentity
    token: str
    expires_at: str


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _token_hash(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 5000")
    return connection


def initialize_guest_sessions(db_path: Path = DEFAULT_GUEST_SESSIONS_DB) -> None:
    with closing(_connect(db_path)) as connection, connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS guest_sessions (
                id TEXT PRIMARY KEY,
                token_hash TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                last_active_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('active', 'expired', 'revoked'))
            );
            CREATE INDEX IF NOT EXISTS idx_guest_sessions_token_status
            ON guest_sessions(token_hash, status);
            """
        )


def configured_ttl_seconds() -> int:
    raw = os.getenv("GUEST_SESSION_TTL_SECONDS", str(DEFAULT_TTL_SECONDS))
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError("GUEST_SESSION_TTL_SECONDS must be an integer") from exc
    if not 300 <= value <= 30 * 24 * 60 * 60:
        raise ValueError("GUEST_SESSION_TTL_SECONDS must be between 300 and 2592000")
    return value


def create_guest_session(
    *,
    db_path: Path = DEFAULT_GUEST_SESSIONS_DB,
    ttl_seconds: int | None = None,
) -> CreatedGuestSession:
    initialize_guest_sessions(db_path)
    ttl = configured_ttl_seconds() if ttl_seconds is None else int(ttl_seconds)
    if ttl <= 0:
        raise ValueError("ttl_seconds must be positive")
    now = _now()
    expires = now + timedelta(seconds=ttl)
    session_id = f"GUEST_{uuid4()}"
    token = secrets.token_urlsafe(32)
    with closing(_connect(db_path)) as connection, connection:
        connection.execute(
            """INSERT INTO guest_sessions
               (id, token_hash, created_at, last_active_at, expires_at, status)
               VALUES (?, ?, ?, ?, ?, 'active')""",
            (
                session_id,
                _token_hash(token),
                now.isoformat(timespec="seconds"),
                now.isoformat(timespec="seconds"),
                expires.isoformat(timespec="seconds"),
            ),
        )
    return CreatedGuestSession(
        identity_from_guest_session(session_id),
        token,
        expires.isoformat(timespec="seconds"),
    )


def resolve_guest_token(
    token: str | None, *, db_path: Path = DEFAULT_GUEST_SESSIONS_DB
) -> CurrentIdentity | None:
    if not token or not isinstance(token, str):
        return None
    initialize_guest_sessions(db_path)
    now = _now()
    with closing(_connect(db_path)) as connection, connection:
        row = connection.execute(
            "SELECT id, expires_at, status FROM guest_sessions WHERE token_hash = ?",
            (_token_hash(token),),
        ).fetchone()
        if not row or row["status"] != "active":
            return None
        expires_at = datetime.fromisoformat(row["expires_at"])
        if expires_at <= now:
            connection.execute(
                "UPDATE guest_sessions SET status = 'expired' WHERE id = ?",
                (row["id"],),
            )
            return None
        connection.execute(
            "UPDATE guest_sessions SET last_active_at = ? WHERE id = ?",
            (now.isoformat(timespec="seconds"), row["id"]),
        )
    return identity_from_guest_session(str(row["id"]))


def revoke_guest_session(
    session_id: str, *, db_path: Path = DEFAULT_GUEST_SESSIONS_DB
) -> None:
    initialize_guest_sessions(db_path)
    with closing(_connect(db_path)) as connection, connection:
        connection.execute(
            "UPDATE guest_sessions SET status = 'revoked' WHERE id = ?",
            (session_id,),
        )
