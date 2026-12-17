"""Optional SQLite storage for RAG conversations and retrieved sources."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


DEFAULT_CHAT_DB = Path(__file__).resolve().parent / "data" / "chat_history.db"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect(db_path: Path = DEFAULT_CHAT_DB) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_chat_store(db_path: Path = DEFAULT_CHAT_DB) -> None:
    """Create tables. Call this only after the user enables storage."""
    with closing(_connect(db_path)) as connection, connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                knowledge_base TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                model_name TEXT,
                knowledge_mode TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (conversation_id) REFERENCES conversations(id)
            );

            CREATE TABLE IF NOT EXISTS retrieved_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                assistant_message_id INTEGER NOT NULL,
                chunk_id INTEGER,
                category TEXT,
                model_name TEXT,
                product_name TEXT,
                order_code TEXT,
                score REAL,
                source_file TEXT,
                source_text TEXT,
                FOREIGN KEY (assistant_message_id) REFERENCES messages(id)
            );
            """
        )


def save_exchange(
    conversation_id: str,
    question: str,
    answer: str,
    retrieved_hits: Iterable[dict],
    *,
    knowledge_base: str,
    model_name: str,
    knowledge_mode: str,
    db_path: Path = DEFAULT_CHAT_DB,
) -> None:
    """Save one user question, one assistant answer, and retrieval evidence."""
    initialize_chat_store(db_path)
    timestamp = _utc_now()
    with closing(_connect(db_path)) as connection, connection:
        connection.execute(
            """
            INSERT INTO conversations (id, knowledge_base, created_at, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET updated_at = excluded.updated_at
            """,
            (conversation_id, knowledge_base, timestamp, timestamp),
        )
        connection.execute(
            """
            INSERT INTO messages
                (conversation_id, role, content, model_name, knowledge_mode, created_at)
            VALUES (?, 'user', ?, NULL, ?, ?)
            """,
            (conversation_id, question, knowledge_mode, timestamp),
        )
        cursor = connection.execute(
            """
            INSERT INTO messages
                (conversation_id, role, content, model_name, knowledge_mode, created_at)
            VALUES (?, 'assistant', ?, ?, ?, ?)
            """,
            (conversation_id, answer, model_name, knowledge_mode, timestamp),
        )
        assistant_message_id = int(cursor.lastrowid)
        connection.executemany(
            """
            INSERT INTO retrieved_sources (
                assistant_message_id, chunk_id, category, model_name,
                product_name, order_code, score, source_file, source_text
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    assistant_message_id,
                    hit.get("id"),
                    hit.get("category"),
                    hit.get("model_name"),
                    hit.get("product_name"),
                    hit.get("order_code"),
                    hit.get("score"),
                    hit.get("source"),
                    hit.get("text"),
                )
                for hit in retrieved_hits
            ],
        )


def load_recent_messages(
    conversation_id: str,
    turns: int = 4,
    db_path: Path = DEFAULT_CHAT_DB,
) -> list[dict]:
    """Load the latest N user/assistant turns in chronological order."""
    if turns <= 0 or not db_path.exists():
        return []
    with closing(_connect(db_path)) as connection, connection:
        rows = connection.execute(
            """
            SELECT role, content
            FROM messages
            WHERE conversation_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (conversation_id, turns * 2),
        ).fetchall()
    return [dict(row) for row in reversed(rows)]
