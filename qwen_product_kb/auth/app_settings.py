"""Small administrator-controlled runtime settings stored with the user database."""
from __future__ import annotations

from pathlib import Path

from auth.database import DEFAULT_USERS_DB, initialize_databases, users_connection, utc_now


DEFAULT_GUEST_EMAIL_SUBJECTS = {
    "zh": "展会选型咨询 / 报告",
    "en": "Exhibition selection inquiry / Report",
}


def _key(language: str) -> str:
    if language not in DEFAULT_GUEST_EMAIL_SUBJECTS:
        raise ValueError("language must be zh or en")
    return f"guest_email_subject_prefix_{language}"


def validate_email_subject_prefix(value: object) -> str:
    normalized = " ".join(str(value or "").split())
    if len(normalized) > 120 or any(character in str(value or "") for character in "\r\n\x00"):
        raise ValueError("email subject prefix must be one line and at most 120 characters")
    return normalized


def get_guest_email_subject_prefix(
    language: str,
    *,
    users_db: Path = DEFAULT_USERS_DB,
) -> str:
    initialize_databases(users_db=users_db, conversations_db=None)
    with users_connection(users_db) as connection:
        row = connection.execute(
            "SELECT setting_value FROM app_settings WHERE setting_key=?",
            (_key(language),),
        ).fetchone()
    value = validate_email_subject_prefix(row["setting_value"] if row else "")
    return value or DEFAULT_GUEST_EMAIL_SUBJECTS[language]


def set_guest_email_subject_prefix(
    language: str,
    value: object,
    *,
    actor_user_id: int,
    users_db: Path = DEFAULT_USERS_DB,
) -> str:
    normalized = validate_email_subject_prefix(value)
    initialize_databases(users_db=users_db, conversations_db=None)
    with users_connection(users_db) as connection, connection:
        actor = connection.execute(
            "SELECT role, enabled FROM users WHERE id=?",
            (int(actor_user_id),),
        ).fetchone()
        if actor is None or actor["role"] != "admin" or not bool(actor["enabled"]):
            raise PermissionError("administrator access required")
        if normalized:
            connection.execute(
                """INSERT INTO app_settings(setting_key, setting_value, updated_at, updated_by)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(setting_key) DO UPDATE SET
                     setting_value=excluded.setting_value,
                     updated_at=excluded.updated_at,
                     updated_by=excluded.updated_by""",
                (_key(language), normalized, utc_now(), int(actor_user_id)),
            )
        else:
            connection.execute("DELETE FROM app_settings WHERE setting_key=?", (_key(language),))
    return normalized or DEFAULT_GUEST_EMAIL_SUBJECTS[language]
