"""Authorized report and email orchestration over the shared implementations."""

from __future__ import annotations

from pathlib import Path

from auth.app_settings import get_guest_email_subject_prefix
from auth.conversation_repository import require_existing_conversation
from auth.database import DEFAULT_CONVERSATIONS_DB, DEFAULT_USERS_DB
from auth.identity import CAN_EMAIL, CAN_EXPORT, CurrentIdentity
from contact_service import DEFAULT_DB, submit_identity_contact
from selection_report import build_report, capture_identity_snapshot


def _authorized_records(identity, conversation_ids, conversations_db):
    ids = tuple(dict.fromkeys(int(value) for value in conversation_ids))
    if not ids:
        raise ValueError("conversation_ids are required")
    return ids, [
        require_existing_conversation(identity, value, conversations_db=conversations_db)
        for value in ids
    ]


def export_conversation_report(
    identity: CurrentIdentity,
    conversation_ids,
    language: str,
    *,
    conversations_db: Path = DEFAULT_CONVERSATIONS_DB,
):
    if not identity.has(CAN_EXPORT):
        raise PermissionError("report export denied")
    ids, records = _authorized_records(identity, conversation_ids, conversations_db)
    messages = []
    for record in records:
        messages.extend(
            [
                {"role": "user", "content": record["question"]},
                {"role": "assistant", "content": record["answer"]},
            ]
        )
    snapshot = capture_identity_snapshot(identity, ids, language, messages)
    return build_report(snapshot)


def send_conversation_report_email(
    identity: CurrentIdentity,
    conversation_ids,
    contact: dict,
    language: str,
    config,
    *,
    conversations_db: Path = DEFAULT_CONVERSATIONS_DB,
    submissions_db: Path = DEFAULT_DB,
    settings_db: Path = DEFAULT_USERS_DB,
):
    if not identity.has(CAN_EMAIL):
        raise PermissionError("email delivery denied")
    # Authorization deliberately precedes report generation and SMTP work.
    report = export_conversation_report(
        identity, conversation_ids, language, conversations_db=conversations_db
    )
    ids = tuple(int(value) for value in conversation_ids)
    subject_prefix = (
        get_guest_email_subject_prefix(language, users_db=settings_db)
        if identity.identity_type == "guest"
        else None
    )
    result = submit_identity_contact(
        identity,
        ids,
        contact,
        report,
        language,
        config,
        submissions_db,
        subject_prefix=subject_prefix,
    )
    return result, report
