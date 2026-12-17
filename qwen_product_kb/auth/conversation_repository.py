"""Conversation persistence with mandatory identity-aware authorization."""

from __future__ import annotations

from pathlib import Path

from auth.authorization import ConversationAccessDenied, require_conversation_access
from auth.database import (
    DEFAULT_CONVERSATIONS_DB,
    conversations_connection,
    initialize_databases,
    utc_now,
)
from auth.identity import CAN_VIEW_ALL_CONVERSATIONS, CurrentIdentity


def _record(row) -> dict:
    return dict(row)


def create_conversation(
    identity: CurrentIdentity,
    question: str,
    answer: str,
    *,
    conversations_db: Path = DEFAULT_CONVERSATIONS_DB,
) -> int:
    initialize_databases(conversations_db=conversations_db)
    timestamp = utc_now()
    with conversations_connection(conversations_db) as connection, connection:
        cursor = connection.execute(
            """INSERT INTO conversations
               (user_id, question, answer, timestamp, owner_type, owner_id,
                created_at, updated_at, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active')""",
            (
                identity.database_user_id,
                question,
                answer,
                timestamp,
                identity.identity_type,
                identity.identity_id,
                timestamp,
                timestamp,
            ),
        )
    return int(cursor.lastrowid)


def get_conversation(
    identity: CurrentIdentity,
    conversation_id: int,
    *,
    conversations_db: Path = DEFAULT_CONVERSATIONS_DB,
) -> dict | None:
    initialize_databases(conversations_db=conversations_db)
    with conversations_connection(conversations_db) as connection:
        row = connection.execute(
            """SELECT id, owner_type, owner_id, question, answer, timestamp,
                      created_at, updated_at, status
               FROM conversations WHERE id = ?""",
            (int(conversation_id),),
        ).fetchone()
    if row is None:
        return None
    record = _record(row)
    require_conversation_access(identity, record)
    return record


def list_conversations(
    identity: CurrentIdentity,
    *,
    limit: int = 20,
    owner_only: bool = False,
    conversations_db: Path = DEFAULT_CONVERSATIONS_DB,
) -> list[dict]:
    initialize_databases(conversations_db=conversations_db)
    safe_limit = max(1, min(int(limit), 5000))
    params: tuple = (safe_limit,)
    where = ""
    if owner_only or not identity.has(CAN_VIEW_ALL_CONVERSATIONS):
        where = "WHERE owner_type = ? AND owner_id = ?"
        params = (identity.identity_type, identity.identity_id, safe_limit)
    with conversations_connection(conversations_db) as connection:
        rows = connection.execute(
            f"""SELECT id, owner_type, owner_id, question, answer, timestamp,
                       created_at, updated_at, status
                FROM conversations {where}
                ORDER BY id DESC LIMIT ?""",
            params,
        ).fetchall()
    records = [_record(row) for row in rows]
    for record in records:
        require_conversation_access(identity, record)
    return records


def search_conversations_for_admin(
    identity: CurrentIdentity,
    *,
    owner_type: str | None = None,
    owner_id: str | None = None,
    keyword: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = 50,
    offset: int = 0,
    conversations_db: Path = DEFAULT_CONVERSATIONS_DB,
) -> list[dict]:
    if not identity.has(CAN_VIEW_ALL_CONVERSATIONS):
        raise ConversationAccessDenied("admin conversation view denied")
    initialize_databases(conversations_db=conversations_db)
    clauses, params = [], []
    if owner_type:
        if owner_type not in {"guest", "user", "legacy_unresolved"}:
            raise ValueError("invalid owner_type")
        clauses.append("owner_type = ?")
        params.append(owner_type)
    if owner_id:
        clauses.append("owner_id = ?")
        params.append(owner_id)
    if keyword:
        clauses.append("(question LIKE ? OR answer LIKE ?)")
        escaped = f"%{str(keyword)[:200]}%"
        params.extend([escaped, escaped])
    if date_from:
        clauses.append("timestamp >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("timestamp <= ?")
        params.append(date_to)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    safe_limit = max(1, min(int(limit), 100))
    safe_offset = max(0, int(offset))
    params.extend([safe_limit, safe_offset])
    with conversations_connection(conversations_db) as connection:
        rows = connection.execute(
            f"""SELECT id, owner_type, owner_id, timestamp,
                       question, substr(answer, 1, 240) AS answer_summary, status
                FROM conversations {where}
                ORDER BY id DESC LIMIT ? OFFSET ?""",
            tuple(params),
        ).fetchall()
    return [_record(row) for row in rows]


def require_existing_conversation(
    identity: CurrentIdentity,
    conversation_id: int,
    *,
    conversations_db: Path = DEFAULT_CONVERSATIONS_DB,
) -> dict:
    record = get_conversation(
        identity, conversation_id, conversations_db=conversations_db
    )
    if record is None:
        raise ConversationAccessDenied("conversation not found")
    return record
