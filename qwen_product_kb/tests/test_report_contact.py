from __future__ import annotations

import tempfile
import unittest
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch


import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from contact_service import (  # noqa: E402
    ContactError,
    MailSettings,
    compose_message,
    submit_contact,
    validate_contact,
)
from selection_report import build_report, capture_snapshot  # noqa: E402


MESSAGES = [
    {"role": "user", "content": "请推荐 Pt100。"},
    {"role": "assistant", "content": "可选择 **Class A** 型号。"},
]


def settings() -> MailSettings:
    return MailSettings(
        host="smtp.example.test",
        port=465,
        security="ssl",
        username="service@example.test",
        password="secret",
        sender="service@example.test",
        recipient="inquiries@example.test",
    )


def report(user_id: int = 7, language: str = "zh") -> dict:
    return build_report(capture_snapshot(user_id, language, MESSAGES))


class SelectionReportTests(unittest.TestCase):
    def test_snapshot_is_frozen_and_requires_completed_conversation(self) -> None:
        messages = [dict(item) for item in MESSAGES]
        snapshot = capture_snapshot(7, "zh", messages)
        messages[0]["content"] = "changed"
        self.assertEqual("请推荐 Pt100。", snapshot["messages"][0]["content"])
        with self.assertRaises(ValueError):
            capture_snapshot(7, "zh", [{"role": "user", "content": "only question"}])

    def test_bilingual_reports_are_real_pdfs(self) -> None:
        for language in ("zh", "en"):
            generated = report(language=language)
            self.assertTrue(generated["pdf"].startswith(b"%PDF-"))
            self.assertGreater(len(generated["pdf"]), 1000)
            self.assertIn(f"selection_report_{language}_", generated["filename"])


class ContactServiceTests(unittest.TestCase):
    def test_validation_and_language_ownership_guards(self) -> None:
        self.assertEqual(
            "person@example.com",
            validate_contact("Name", "Org", "person@example.com", "")["email"],
        )
        for email in ("invalid", "a@b", "a\r\n@example.com"):
            with self.assertRaisesRegex(ContactError, "invalid_email"):
                validate_contact("Name", "Org", email, "")
        generated = report(user_id=7, language="zh")
        with self.assertRaisesRegex(ContactError, "language_mismatch"):
            compose_message(settings(), validate_contact("N", "O", "n@example.com", ""), generated, "en")

    def test_optional_phone_is_validated_and_included(self) -> None:
        contact = validate_contact("N", "O", "n@example.com", "question", "+49 123 456")
        message = compose_message(settings(), contact, report(), "zh")
        self.assertEqual("+49 123 456", contact["phone"])
        self.assertIn("手机号码: +49 123 456", next(message.iter_parts()).get_content())

    def test_pdf_attachment_is_byte_identical(self) -> None:
        generated = report()
        message = compose_message(
            settings(), validate_contact("N", "O", "n@example.com", "question"), generated, "zh"
        )
        parsed = BytesParser(policy=policy.default).parsebytes(message.as_bytes())
        attachment = next(parsed.iter_attachments())
        self.assertEqual(generated["pdf"], attachment.get_payload(decode=True))
        self.assertNotIn("Reply-To", message)

    def test_duplicate_and_rate_limit_are_durable_without_second_send(self) -> None:
        generated = report()
        contact = validate_contact("N", "O", "n@example.com", "first")
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "contact.db"
            with patch("contact_service.deliver") as deliver:
                self.assertEqual("sent", submit_contact(7, contact, generated, "zh", settings(), database))
                self.assertEqual("already_sent", submit_contact(7, contact, generated, "zh", settings(), database))
                with self.assertRaisesRegex(ContactError, "rate_limit"):
                    submit_contact(
                        7, {**contact, "content": "different"}, generated, "zh", settings(), database
                    )
                deliver.assert_called_once()

    def test_uncertain_delivery_blocks_automatic_retry(self) -> None:
        generated = report()
        contact = validate_contact("N", "O", "n@example.com", "first")
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "contact.db"
            with patch("contact_service.deliver", side_effect=ContactError("delivery_unknown")) as deliver:
                with self.assertRaisesRegex(ContactError, "delivery_unknown"):
                    submit_contact(7, contact, generated, "zh", settings(), database)
                with self.assertRaisesRegex(ContactError, "delivery_unknown"):
                    submit_contact(7, contact, generated, "zh", settings(), database)
                deliver.assert_called_once()


if __name__ == "__main__":
    unittest.main()
