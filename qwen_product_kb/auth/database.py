"""SQLite connections and schemas for pilot users and conversations."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DEFAULT_USERS_DB = DATA_DIR / "users.db"
DEFAULT_CONVERSATIONS_DB = DATA_DIR / "conversations.db"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


@contextmanager
def users_connection(path: Path = DEFAULT_USERS_DB) -> Iterator[sqlite3.Connection]:
    connection = _connect(path)
    try:
        yield connection
    finally:
        connection.close()


@contextmanager
def conversations_connection(
    path: Path = DEFAULT_CONVERSATIONS_DB,
) -> Iterator[sqlite3.Connection]:
    connection = _connect(path)
    try:
        yield connection
    finally:
        connection.close()


def initialize_databases(
    users_db: Path | None = DEFAULT_USERS_DB,
    conversations_db: Path | None = DEFAULT_CONVERSATIONS_DB,
) -> None:
    if users_db is not None:
        with users_connection(users_db) as connection, connection:
            connection.executescript(
                """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
                created_at TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
                session_version INTEGER NOT NULL DEFAULT 1
            );

            CREATE INDEX IF NOT EXISTS idx_users_enabled
            ON users(enabled);

            CREATE TABLE IF NOT EXISTS app_settings (
                setting_key TEXT PRIMARY KEY,
                setting_value TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                updated_by INTEGER,
                FOREIGN KEY(updated_by) REFERENCES users(id) ON DELETE SET NULL
            );
                """
            )
            columns = {
                str(row["name"])
                for row in connection.execute("PRAGMA table_info(users)").fetchall()
            }
            if "session_version" not in columns:
                connection.execute(
                    "ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 1"
                )

    if conversations_db is not None:
        with conversations_connection(conversations_db) as connection, connection:
            connection.executescript(
                """
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                owner_type TEXT NOT NULL CHECK (owner_type IN ('guest', 'user', 'legacy_unresolved')),
                owner_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived', 'deleted'))
            );

                """
            )
            columns = {
                str(row["name"])
                for row in connection.execute("PRAGMA table_info(conversations)")
            }
            additions = {
                "owner_type": "TEXT",
                "owner_id": "TEXT",
                "created_at": "TEXT",
                "updated_at": "TEXT",
                "status": "TEXT NOT NULL DEFAULT 'active'",
            }
            for name, sql_type in additions.items():
                if name not in columns:
                    connection.execute(
                        f"ALTER TABLE conversations ADD COLUMN {name} {sql_type}"
                    )
            known_user_ids: set[int] = set()
            if users_db is not None and Path(users_db).exists():
                with users_connection(users_db) as users_connection_value:
                    known_user_ids = {
                        int(row["id"])
                        for row in users_connection_value.execute("SELECT id FROM users")
                    }
            for row in connection.execute(
                "SELECT id, user_id, timestamp FROM conversations WHERE owner_type IS NULL OR owner_id IS NULL"
            ).fetchall():
                legacy_user_id = int(row["user_id"])
                owner_type = "user" if legacy_user_id in known_user_ids else "legacy_unresolved"
                owner_id = (
                    f"USER_{legacy_user_id}"
                    if owner_type == "user"
                    else f"LEGACY_{legacy_user_id}"
                )
                timestamp = str(row["timestamp"])
                connection.execute(
                    """UPDATE conversations
                       SET owner_type=?, owner_id=?, created_at=?, updated_at=?
                       WHERE id=?""",
                    (owner_type, owner_id, timestamp, timestamp, int(row["id"])),
                )
            user_id_column = next(
                row
                for row in connection.execute("PRAGMA table_info(conversations)")
                if row["name"] == "user_id"
            )
            if bool(user_id_column["notnull"]):
                connection.executescript(
                    """
                    CREATE TABLE conversations_phase1_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER,
                        question TEXT NOT NULL,
                        answer TEXT NOT NULL,
                        timestamp TEXT NOT NULL,
                        owner_type TEXT NOT NULL CHECK (owner_type IN ('guest', 'user', 'legacy_unresolved')),
                        owner_id TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived', 'deleted'))
                    );
                    INSERT INTO conversations_phase1_new
                        (id, user_id, question, answer, timestamp, owner_type,
                         owner_id, created_at, updated_at, status)
                    SELECT id, user_id, question, answer, timestamp, owner_type,
                           owner_id, created_at, updated_at, status
                    FROM conversations;
                    DROP TABLE conversations;
                    ALTER TABLE conversations_phase1_new RENAME TO conversations;
                    """
                )
            connection.execute(
                """CREATE INDEX IF NOT EXISTS idx_conversations_owner_time
                   ON conversations(owner_type, owner_id, id DESC)"""
            )


def save_conversation(
    user_id: int,
    question: str,
    answer: str,
    conversations_db: Path = DEFAULT_CONVERSATIONS_DB,
) -> int:
    if user_id <= 0:
        raise ValueError("user_id must be a positive integer")
    initialize_databases(conversations_db=conversations_db)
    with conversations_connection(conversations_db) as connection, connection:
        cursor = connection.execute(
            """
            INSERT INTO conversations
                (user_id, question, answer, timestamp, owner_type, owner_id,
                 created_at, updated_at, status)
            VALUES (?, ?, ?, ?, 'user', ?, ?, ?, 'active')
            """,
            (user_id, question, answer, utc_now(), f"USER_{user_id}", utc_now(), utc_now()),
        )
        return int(cursor.lastrowid)


def list_user_conversations(
    user_id: int,
    *,
    limit: int = 20,
    conversations_db: Path = DEFAULT_CONVERSATIONS_DB,
) -> list[dict]:
    safe_limit = max(1, min(int(limit), 100))
    initialize_databases(conversations_db=conversations_db)
    with conversations_connection(conversations_db) as connection:
        rows = connection.execute(
            """
            SELECT id, question, answer, timestamp
            FROM conversations
            WHERE owner_type = 'user' AND owner_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (f"USER_{user_id}", safe_limit),
        ).fetchall()
    return [dict(row) for row in rows]


def delete_user_conversations(
    user_id: int,
    conversations_db: Path = DEFAULT_CONVERSATIONS_DB,
) -> None:
    initialize_databases(conversations_db=conversations_db)
    with conversations_connection(conversations_db) as connection, connection:
        connection.execute(
            "DELETE FROM conversations WHERE owner_type = 'user' AND owner_id = ?",
            (f"USER_{user_id}",),
        )
