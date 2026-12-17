from __future__ import annotations

from contextlib import closing
from email import policy
from email.parser import BytesParser
from io import BytesIO
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auth.authorization import ConversationAccessDenied  # noqa: E402
from auth.conversation_delivery import (  # noqa: E402
    export_conversation_report,
    send_conversation_report_email,
)
from auth.conversation_repository import (  # noqa: E402
    create_conversation,
    search_conversations_for_admin,
)
from auth.guest_sessions import create_guest_session, resolve_guest_token, revoke_guest_session  # noqa: E402
from auth.identity import (  # noqa: E402
    CAN_EMAIL,
    CAN_EXPORT,
    CAN_VIEW_OWN_HISTORY,
    identity_from_guest_session,
    identity_from_user,
)
from contact_service import MailSettings, submit_identity_contact  # noqa: E402
from selection_report import report_sections  # noqa: E402


class Phase2ProductIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.conversations_db = root / "conversations.db"
        self.submissions_db = root / "submissions.db"
        self.guest_a = identity_from_guest_session("GUEST_aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
        self.guest_b = identity_from_guest_session("GUEST_bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
        self.employee_a = identity_from_user({"id": 11, "username": "alice", "role": "user"})
        self.employee_b = identity_from_user({"id": 12, "username": "bob", "role": "user"})
        self.admin = identity_from_user({"id": 1, "username": "admin", "role": "admin"})
        self.ids = {
            identity.identity_id: create_conversation(
                identity,
                f"question {identity.identity_id}",
                f"answer {identity.identity_id}",
                conversations_db=self.conversations_db,
            )
            for identity in (self.guest_a, self.guest_b, self.employee_a, self.employee_b)
        }
        self.config = MailSettings(
            "smtp.example.com", 465, "ssl", "sender@example.com", "secret",
            "sender@example.com", "office@example.com",
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_phase2_guest_capabilities_exclude_history(self):
        self.assertTrue(self.guest_a.has(CAN_EXPORT))
        self.assertTrue(self.guest_a.has(CAN_EMAIL))
        self.assertFalse(self.guest_a.has(CAN_VIEW_OWN_HISTORY))

    def test_report_export_allows_owner_and_denies_cross_owner(self):
        own = export_conversation_report(
            self.guest_a,
            [self.ids[self.guest_a.identity_id]],
            "en",
            conversations_db=self.conversations_db,
        )
        self.assertTrue(own["pdf"].startswith(b"%PDF-"))
        self.assertEqual(self.guest_a.identity_id, own["snapshot"]["identity_id"])
        pdf_text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(own["pdf"])).pages)
        self.assertIn("Guest ID", pdf_text)
        self.assertIn(self.guest_a.identity_id, pdf_text)
        self.assertNotIn("token_hash", pdf_text)
        for target in (self.guest_b, self.employee_a):
            with self.assertRaises(ConversationAccessDenied):
                export_conversation_report(
                    self.guest_a,
                    [self.ids[target.identity_id]],
                    "en",
                    conversations_db=self.conversations_db,
                )
        with self.assertRaises(ConversationAccessDenied):
            export_conversation_report(
                self.employee_a,
                [self.ids[self.employee_b.identity_id]],
                "en",
                conversations_db=self.conversations_db,
            )

    def test_email_authorizes_before_delivery_and_uses_recipient_as_destination(self):
        contact = {"name": "Guest", "organization": "Org", "email": "guest@example.com", "content": ""}
        delivered = []

        def capture(_config, message):
            delivered.append(BytesParser(policy=policy.default).parsebytes(message.as_bytes()))

        with (
            patch("contact_service.deliver", side_effect=capture),
            patch(
                "auth.conversation_delivery.get_guest_email_subject_prefix",
                return_value="Tomorrow Expo Guest Inquiry",
            ),
        ):
            result, report = send_conversation_report_email(
                self.guest_a,
                [self.ids[self.guest_a.identity_id]],
                contact,
                "en",
                self.config,
                conversations_db=self.conversations_db,
                submissions_db=self.submissions_db,
            )
        self.assertEqual("sent", result)
        self.assertEqual("guest@example.com", delivered[0]["To"])
        self.assertTrue(delivered[0]["Subject"].startswith("Tomorrow Expo Guest Inquiry "))
        self.assertTrue(report["pdf"].startswith(b"%PDF-"))

        with patch("contact_service.deliver") as sender:
            with self.assertRaises(ConversationAccessDenied):
                send_conversation_report_email(
                    self.guest_a,
                    [self.ids[self.guest_b.identity_id]],
                    contact,
                    "en",
                    self.config,
                    conversations_db=self.conversations_db,
                    submissions_db=self.submissions_db,
                )
            sender.assert_not_called()

    def test_identity_submission_store_has_no_fake_guest_user_id(self):
        report = export_conversation_report(
            self.guest_a, [self.ids[self.guest_a.identity_id]], "en", conversations_db=self.conversations_db
        )
        contact = {"name": "Guest", "organization": "Org", "email": "guest@example.com", "content": ""}
        with patch("contact_service.deliver"):
            submit_identity_contact(
                self.guest_a,
                [self.ids[self.guest_a.identity_id]],
                contact,
                report,
                "en",
                self.config,
                self.submissions_db,
            )
        with closing(sqlite3.connect(self.submissions_db)) as db:
            row = db.execute(
                "SELECT identity_type, identity_id, recipient, status FROM identity_submissions"
            ).fetchone()
        self.assertEqual(("guest", self.guest_a.identity_id, "guest@example.com", "sent"), row)

    def test_admin_filters_are_backend_protected_and_paged(self):
        with self.assertRaises(ConversationAccessDenied):
            search_conversations_for_admin(self.employee_a, conversations_db=self.conversations_db)
        guests = search_conversations_for_admin(
            self.admin, owner_type="guest", limit=1, conversations_db=self.conversations_db
        )
        self.assertEqual(1, len(guests))
        self.assertEqual("guest", guests[0]["owner_type"])
        internals = search_conversations_for_admin(
            self.admin, owner_type="user", keyword="USER_11", conversations_db=self.conversations_db
        )
        self.assertEqual([self.employee_a.identity_id], [row["owner_id"] for row in internals])

    def test_guest_employee_use_identical_report_renderer_and_email_template(self):
        guest_report = export_conversation_report(
            self.guest_a, [self.ids[self.guest_a.identity_id]], "en", conversations_db=self.conversations_db
        )
        employee_report = export_conversation_report(
            self.employee_a, [self.ids[self.employee_a.identity_id]], "en", conversations_db=self.conversations_db
        )
        self.assertEqual(
            [heading for heading, _ in report_sections(guest_report["snapshot"])],
            [heading for heading, _ in report_sections(employee_report["snapshot"])],
        )

    def test_end_session_revokes_credential_without_deleting_conversation(self):
        guest_db = Path(self.temp.name) / "guest_sessions.db"
        created = create_guest_session(db_path=guest_db, ttl_seconds=60)
        conversation_id = create_conversation(
            created.identity, "keep for admin", "answer", conversations_db=self.conversations_db
        )
        revoke_guest_session(created.identity.identity_id, db_path=guest_db)
        self.assertIsNone(resolve_guest_token(created.token, db_path=guest_db))
        rows = search_conversations_for_admin(self.admin, conversations_db=self.conversations_db)
        self.assertIn(conversation_id, [row["id"] for row in rows])


if __name__ == "__main__":
    unittest.main()
