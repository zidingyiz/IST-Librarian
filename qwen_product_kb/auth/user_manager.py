"""User lifecycle and bcrypt password verification for the internal pilot."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import bcrypt

from auth.database import (
    DEFAULT_CONVERSATIONS_DB,
    DEFAULT_USERS_DB,
    delete_user_conversations,
    initialize_databases,
    users_connection,
    utc_now,
)


USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_BYTES = 72


class UserManagementError(ValueError):
    """A safe, user-facing account-management error."""


def _require_admin(connection: sqlite3.Connection, actor_user_id: int) -> None:
    actor = connection.execute(
        "SELECT role, enabled FROM users WHERE id = ?",
        (actor_user_id,),
    ).fetchone()
    if not actor or actor["role"] != "admin" or not bool(actor["enabled"]):
        raise UserManagementError("只有启用的管理员可以执行此操作。")


def _validate_username(username: str) -> str:
    normalized = username.strip()
    if not USERNAME_PATTERN.fullmatch(normalized):
        raise UserManagementError("用户名须为 3-32 位字母、数字、点、下划线或连字符。")
    return normalized


def _validate_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise UserManagementError(f"密码至少需要 {MIN_PASSWORD_LENGTH} 个字符。")
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise UserManagementError(f"密码的 UTF-8 编码不能超过 {MAX_PASSWORD_BYTES} 字节。")


def hash_password(password: str) -> str:
    _validate_password(password)
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(
            password.encode("utf-8"),
            password_hash.encode("ascii"),
        )
    except (ValueError, UnicodeError):
        return False


def count_enabled_users(users_db: Path = DEFAULT_USERS_DB) -> int:
    initialize_databases(users_db=users_db, conversations_db=None)
    with users_connection(users_db) as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS count FROM users WHERE enabled = 1"
        ).fetchone()
    return int(row["count"])


def create_user(
    username: str,
    password: str,
    *,
    role: str = "user",
    actor_user_id: int | None = None,
    users_db: Path = DEFAULT_USERS_DB,
) -> dict:
    normalized = _validate_username(username)
    if role not in {"admin", "user"}:
        raise UserManagementError("无效的用户角色。")
    password_hash = hash_password(password)
    initialize_databases(users_db=users_db, conversations_db=None)

    try:
        with users_connection(users_db) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            total_count = int(
                connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            )
            if total_count:
                if actor_user_id is None:
                    raise UserManagementError("创建用户需要管理员权限。")
                _require_admin(connection, actor_user_id)
            cursor = connection.execute(
                """
                INSERT INTO users
                    (username, password_hash, role, created_at, enabled)
                VALUES (?, ?, ?, ?, 1)
                """,
                (normalized, password_hash, role, utc_now()),
            )
            user_id = int(cursor.lastrowid)
    except sqlite3.IntegrityError as exc:
        raise UserManagementError("该用户名已存在。") from exc
    return get_user(user_id, users_db=users_db)


def get_user(user_id: int, users_db: Path = DEFAULT_USERS_DB) -> dict | None:
    initialize_databases(users_db=users_db, conversations_db=None)
    with users_connection(users_db) as connection:
        row = connection.execute(
            """
            SELECT id, username, role, created_at, enabled
                 , session_version
            FROM users WHERE id = ?
            """,
            (user_id,),
        ).fetchone()
    return dict(row) if row else None


def list_users(users_db: Path = DEFAULT_USERS_DB) -> list[dict]:
    initialize_databases(users_db=users_db, conversations_db=None)
    with users_connection(users_db) as connection:
        rows = connection.execute(
            """
            SELECT id, username, role, created_at, enabled
                 , session_version
            FROM users ORDER BY id
            """
        ).fetchall()
    return [dict(row) for row in rows]


def authenticate_user(
    username: str,
    password: str,
    users_db: Path = DEFAULT_USERS_DB,
) -> dict | None:
    initialize_databases(users_db=users_db, conversations_db=None)
    with users_connection(users_db) as connection:
        row = connection.execute(
            """
            SELECT id, username, password_hash, role, created_at, enabled,
                   session_version
            FROM users WHERE username = ? COLLATE NOCASE
            """,
            (username.strip(),),
        ).fetchone()
    if not row or not bool(row["enabled"]):
        return None
    if not verify_password(password, str(row["password_hash"])):
        return None
    return {
        "id": int(row["id"]),
        "username": str(row["username"]),
        "role": str(row["role"]),
        "created_at": str(row["created_at"]),
        "enabled": bool(row["enabled"]),
        "session_version": int(row["session_version"]),
    }


def set_user_enabled(
    user_id: int,
    enabled: bool,
    *,
    actor_user_id: int,
    users_db: Path = DEFAULT_USERS_DB,
) -> None:
    if user_id == actor_user_id and not enabled:
        raise UserManagementError("管理员不能禁用当前登录账号。")
    initialize_databases(users_db=users_db, conversations_db=None)
    with users_connection(users_db) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        _require_admin(connection, actor_user_id)
        target = connection.execute(
            "SELECT id, enabled FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if not target:
            raise UserManagementError("用户不存在。")
        connection.execute(
            "UPDATE users SET enabled = ? WHERE id = ?",
            (int(enabled), user_id),
        )


def reset_password(
    user_id: int,
    password: str,
    *,
    actor_user_id: int,
    users_db: Path = DEFAULT_USERS_DB,
) -> None:
    password_hash = hash_password(password)
    initialize_databases(users_db=users_db, conversations_db=None)
    with users_connection(users_db) as connection, connection:
        _require_admin(connection, actor_user_id)
        cursor = connection.execute(
            """
            UPDATE users
            SET password_hash = ?, session_version = session_version + 1
            WHERE id = ?
            """,
            (password_hash, user_id),
        )
        if cursor.rowcount != 1:
            raise UserManagementError("用户不存在。")


def delete_user(
    user_id: int,
    *,
    actor_user_id: int,
    users_db: Path = DEFAULT_USERS_DB,
    conversations_db: Path = DEFAULT_CONVERSATIONS_DB,
) -> None:
    if user_id == actor_user_id:
        raise UserManagementError("管理员不能删除当前登录账号。")
    initialize_databases(users_db=users_db, conversations_db=conversations_db)
    with users_connection(users_db) as connection, connection:
        _require_admin(connection, actor_user_id)
        cursor = connection.execute("DELETE FROM users WHERE id = ?", (user_id,))
        if cursor.rowcount != 1:
            raise UserManagementError("用户不存在。")
    delete_user_conversations(user_id, conversations_db)
