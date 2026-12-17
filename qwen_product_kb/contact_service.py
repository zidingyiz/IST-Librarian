"""Fixed-address SMTP delivery with no Reply-To and durable duplicate suppression."""
from __future__ import annotations

from dataclasses import dataclass, field
from contextlib import closing
from email.message import EmailMessage
from email import policy
from email.utils import formatdate, make_msgid
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import smtplib
import sqlite3
import ssl
import time


class ContactError(Exception):
    """A localizable error code, never a raw SMTP error or secret."""


def valid_email(value):
    return bool(isinstance(value, str) and len(value) <= 254 and
                re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}", value))


@dataclass(frozen=True)
class MailSettings:
    host: str
    port: int
    security: str
    username: str
    password: str = field(repr=False)
    sender: str = ""
    recipient: str = ""

    @classmethod
    def from_env(cls):
        try:
            config = cls(os.getenv("SMTP_HOST", "").strip(), int(os.getenv("SMTP_PORT", "465")),
                         os.getenv("SMTP_SECURITY", "ssl").strip().lower(),
                         os.getenv("SMTP_USERNAME", "").strip(), os.getenv("SMTP_PASSWORD", ""),
                         os.getenv("CONTACT_FROM_EMAIL", "").strip(), os.getenv("CONTACT_TO_EMAIL", "").strip())
        except ValueError:
            raise ContactError("unconfigured") from None
        if (not config.host or not config.username or not config.password or not 1 <= config.port <= 65535
                or config.security not in {"ssl", "starttls"}
                or not valid_email(config.sender) or not valid_email(config.recipient)):
            raise ContactError("unconfigured")
        return config


def validate_contact(name, organization, email, content, phone=""):
    values = [str(v or "").strip() for v in (name, organization, email, content, phone)]
    name, organization, email, content, phone = values
    if (not name or not organization or len(name) > 100 or len(organization) > 200
            or any(c in name + organization for c in "\r\n\x00") or len(content) > 5000
            or "\x00" in content or len(phone) > 50
            or any(c in phone for c in "\r\n\x00")):
        raise ContactError("invalid_fields")
    if not valid_email(email):
        raise ContactError("invalid_email")
    return {"name": name, "organization": organization, "email": email, "phone": phone, "content": content}


def compose_message(config, contact, report, language, recipient=None, subject_prefix=None):
    if language not in {"zh", "en"} or report["snapshot"]["language"] != language:
        raise ContactError("language_mismatch")
    pdf = report["pdf"]
    if not pdf.startswith(b"%PDF-") or len(pdf) > 15 * 1024 * 1024:
        raise ContactError("invalid_report")
    # SMTP policy applies RFC-compliant CRLF and encoded headers without
    # requiring the server to advertise SMTPUTF8 for a Chinese subject.
    msg = EmailMessage(policy=policy.SMTP)
    destination = recipient or config.recipient
    if not valid_email(destination):
        raise ContactError("invalid_email")
    msg["From"], msg["To"] = config.sender, destination
    message_domain = config.sender.rsplit("@", 1)[1]
    msg["Date"], msg["Message-ID"] = (
        formatdate(localtime=False),
        make_msgid(domain=message_domain),
    )
    report_id = report["snapshot"]["id"]
    default_subject = "展会选型咨询 / 报告" if language == "zh" else "Exhibition selection inquiry / Report"
    prefix = " ".join(str(subject_prefix or default_subject).split())
    if not prefix or len(prefix) > 120 or any(character in str(subject_prefix or "") for character in "\r\n\x00"):
        raise ContactError("invalid_fields")
    msg["Subject"] = f"{prefix} {report_id[:12]}"
    labels = (["姓名", "单位", "联系邮箱", "手机号码", "咨询内容"] if language == "zh"
              else ["Name", "Organization", "Contact email", "Phone number", "Inquiry"])
    keys = ("name", "organization", "email", "phone", "content")
    body = "\n\n".join(f"{label}: {contact[key]}" for label, key in zip(labels, keys))
    body += f"\n\nReport ID: {report_id}\nPDF: {report['filename']}\n"
    msg.set_content(body)
    msg.add_attachment(pdf, maintype="application", subtype="pdf", filename=report["filename"])
    return msg


def deliver(config, message):
    connection = None
    sending = False
    try:
        context = ssl.create_default_context()
        if config.security == "ssl":
            connection = smtplib.SMTP_SSL(config.host, config.port, timeout=30, context=context)
        else:
            connection = smtplib.SMTP(config.host, config.port, timeout=30)
            connection.ehlo()
            connection.starttls(context=context)
            connection.ehlo()
        connection.login(config.username, config.password)
        sending = True
        refused = connection.send_message(message, from_addr=config.sender, to_addrs=[config.recipient])
        if refused:
            raise ContactError("send_failed")
    except ContactError:
        raise
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError):
        raise ContactError("send_failed") from None
    except Exception:
        raise ContactError("delivery_unknown" if sending else "send_failed") from None
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass


DEFAULT_DB = Path(__file__).resolve().parent / "data" / "contact_submissions.db"


def submit_contact(user_id, contact, report, language, config, db_path=DEFAULT_DB):
    if report["snapshot"]["user_id"] != int(user_id):
        raise ContactError("invalid_report")
    contact = validate_contact(**contact)
    message = compose_message(config, contact, report, language)
    digest = sha256(json.dumps([int(user_id), contact, sha256(report["pdf"]).hexdigest()], sort_keys=True).encode()).hexdigest()
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path, timeout=10)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS submissions (digest TEXT PRIMARY KEY, user_id INTEGER NOT NULL, status TEXT NOT NULL, updated REAL NOT NULL)")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT status FROM submissions WHERE digest=?", (digest,)).fetchone()
        if row and row[0] == "sent":
            return "already_sent"
        if row and row[0] in {"sending", "unknown"}:
            raise ContactError("delivery_unknown")
        recent = db.execute("SELECT 1 FROM submissions WHERE user_id=? AND updated>?", (int(user_id), time.time() - 60)).fetchone()
        if recent:
            raise ContactError("rate_limit")
        db.execute("INSERT OR REPLACE INTO submissions VALUES (?, ?, 'sending', ?)", (digest, int(user_id), time.time()))
    try:
        deliver(config, message)
    except ContactError as exc:
        status = "unknown" if str(exc) == "delivery_unknown" else "failed"
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute("UPDATE submissions SET status=?, updated=? WHERE digest=?", (status, time.time(), digest))
        raise
    # If this write fails, 'sending' remains durable: a retry must not send twice.
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("UPDATE submissions SET status='sent', updated=? WHERE digest=?", (time.time(), digest))
    return "sent"


def _initialize_identity_submissions(db_path=DEFAULT_DB):
    """Keep legacy submissions intact while adding the owner-aware Phase 2 store."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path, timeout=10)) as db, db:
        db.execute(
            """CREATE TABLE IF NOT EXISTS identity_submissions (
               digest TEXT PRIMARY KEY,
               identity_type TEXT NOT NULL,
               identity_id TEXT NOT NULL,
               conversation_ids TEXT NOT NULL,
               recipient TEXT NOT NULL,
               status TEXT NOT NULL,
               updated REAL NOT NULL)"""
        )
        db.execute(
            """CREATE INDEX IF NOT EXISTS idx_identity_submissions_owner_time
               ON identity_submissions(identity_type, identity_id, updated DESC)"""
        )


def submit_identity_contact(
    identity,
    conversation_ids,
    contact,
    report,
    language,
    config,
    db_path=DEFAULT_DB,
    *,
    subject_prefix=None,
):
    """Shared SMTP delivery with identity-aware rate and duplicate protection."""
    snapshot = report.get("snapshot") or {}
    ids = tuple(int(value) for value in conversation_ids)
    if (
        snapshot.get("identity_type") != identity.identity_type
        or snapshot.get("identity_id") != identity.identity_id
        or tuple(snapshot.get("conversation_ids") or ()) != ids
    ):
        raise ContactError("invalid_report")
    contact = validate_contact(**contact)
    recipient = contact["email"]
    message = compose_message(
        config,
        contact,
        report,
        language,
        recipient=recipient,
        subject_prefix=subject_prefix,
    )
    digest = sha256(
        json.dumps(
            [identity.identity_type, identity.identity_id, ids, recipient, sha256(report["pdf"]).hexdigest()],
            sort_keys=True,
        ).encode()
    ).hexdigest()
    _initialize_identity_submissions(db_path)
    encoded_ids = json.dumps(ids)
    with closing(sqlite3.connect(db_path, timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT status FROM identity_submissions WHERE digest=?", (digest,)).fetchone()
        if row and row[0] == "sent":
            return "already_sent"
        if row and row[0] in {"sending", "unknown"}:
            raise ContactError("delivery_unknown")
        recent = db.execute(
            """SELECT 1 FROM identity_submissions
               WHERE identity_type=? AND identity_id=? AND updated>?""",
            (identity.identity_type, identity.identity_id, time.time() - 60),
        ).fetchone()
        if recent:
            raise ContactError("rate_limit")
        db.execute(
            """INSERT OR REPLACE INTO identity_submissions
               VALUES (?, ?, ?, ?, ?, 'sending', ?)""",
            (digest, identity.identity_type, identity.identity_id, encoded_ids, recipient, time.time()),
        )
    try:
        deliver(config, message)
    except ContactError as exc:
        status = "unknown" if str(exc) == "delivery_unknown" else "failed"
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute("UPDATE identity_submissions SET status=?, updated=? WHERE digest=?", (status, time.time(), digest))
        raise
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("UPDATE identity_submissions SET status='sent', updated=? WHERE digest=?", (time.time(), digest))
    return "sent"
