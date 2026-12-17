from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auth.database import (  # noqa: E402
    initialize_databases,
    list_user_conversations,
    save_conversation,
)
from auth.app_settings import (  # noqa: E402
    DEFAULT_GUEST_EMAIL_SUBJECTS,
    get_guest_email_subject_prefix,
    set_guest_email_subject_prefix,
)
from auth.user_manager import (  # noqa: E402
    UserManagementError,
    authenticate_user,
    create_user,
    delete_user,
    list_users,
    reset_password,
    set_user_enabled,
)


class AuthenticationIsolationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        self.users_db = root / "users.db"
        self.conversations_db = root / "conversations.db"
        initialize_databases(self.users_db, self.conversations_db)
        self.admin = create_user(
            "admin",
            "admin-password-123",
            role="admin",
            users_db=self.users_db,
        )

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def create_regular_user(self, username: str, password: str = "user-password-123") -> dict:
        return create_user(
            username,
            password,
            actor_user_id=self.admin["id"],
            users_db=self.users_db,
        )

    def test_password_is_hashed_and_login_is_generic(self) -> None:
        user = self.create_regular_user("alice")
        with closing(sqlite3.connect(self.users_db)) as connection:
            stored_hash = connection.execute(
                "SELECT password_hash FROM users WHERE id = ?", (user["id"],)
            ).fetchone()[0]
        self.assertNotEqual(stored_hash, "user-password-123")
        self.assertTrue(stored_hash.startswith("$2"))
        self.assertEqual(
            authenticate_user("ALICE", "user-password-123", self.users_db)["id"],
            user["id"],
        )
        self.assertIsNone(authenticate_user("alice", "wrong-password", self.users_db))
        self.assertIsNone(authenticate_user("missing", "wrong-password", self.users_db))

    def test_conversation_history_is_isolated_by_user(self) -> None:
        alice = self.create_regular_user("alice")
        bob = self.create_regular_user("bob")
        save_conversation(
            alice["id"], "找温度传感器", "温度结果", self.conversations_db
        )
        save_conversation(
            bob["id"], "找流量传感器", "流量结果", self.conversations_db
        )

        alice_history = list_user_conversations(
            alice["id"], conversations_db=self.conversations_db
        )
        bob_history = list_user_conversations(
            bob["id"], conversations_db=self.conversations_db
        )
        self.assertEqual([item["question"] for item in alice_history], ["找温度传感器"])
        self.assertEqual([item["question"] for item in bob_history], ["找流量传感器"])

    def test_disabled_user_cannot_login_and_can_be_reenabled(self) -> None:
        user = self.create_regular_user("alice")
        set_user_enabled(
            user["id"],
            False,
            actor_user_id=self.admin["id"],
            users_db=self.users_db,
        )
        self.assertIsNone(
            authenticate_user("alice", "user-password-123", self.users_db)
        )
        set_user_enabled(
            user["id"],
            True,
            actor_user_id=self.admin["id"],
            users_db=self.users_db,
        )
        self.assertIsNotNone(
            authenticate_user("alice", "user-password-123", self.users_db)
        )

    def test_password_reset_invalidates_old_password(self) -> None:
        user = self.create_regular_user("alice")
        reset_password(
            user["id"],
            "replacement-password-456",
            actor_user_id=self.admin["id"],
            users_db=self.users_db,
        )
        self.assertIsNone(
            authenticate_user("alice", "user-password-123", self.users_db)
        )
        self.assertIsNotNone(
            authenticate_user("alice", "replacement-password-456", self.users_db)
        )
        self.assertGreater(
            authenticate_user(
                "alice", "replacement-password-456", self.users_db
            )["session_version"],
            user["session_version"],
        )

    def test_delete_user_also_deletes_only_that_users_history(self) -> None:
        alice = self.create_regular_user("alice")
        bob = self.create_regular_user("bob")
        save_conversation(alice["id"], "A question", "A answer", self.conversations_db)
        save_conversation(bob["id"], "B question", "B answer", self.conversations_db)
        delete_user(
            alice["id"],
            actor_user_id=self.admin["id"],
            users_db=self.users_db,
            conversations_db=self.conversations_db,
        )
        self.assertIsNone(authenticate_user("alice", "user-password-123", self.users_db))
        self.assertEqual(
            list_user_conversations(
                alice["id"], conversations_db=self.conversations_db
            ),
            [],
        )
        self.assertEqual(
            len(
                list_user_conversations(
                    bob["id"], conversations_db=self.conversations_db
                )
            ),
            1,
        )

    def test_enabled_user_count_is_unlimited(self) -> None:
        for index in range(1, 25):
            self.create_regular_user(f"user{index}")
        self.assertEqual(len(list_users(self.users_db)), 25)

        user = list_users(self.users_db)[-1]
        set_user_enabled(
            user["id"], False, actor_user_id=self.admin["id"], users_db=self.users_db
        )
        set_user_enabled(
            user["id"], True, actor_user_id=self.admin["id"], users_db=self.users_db
        )
        self.assertTrue(list_users(self.users_db)[-1]["enabled"])

    def test_password_length_boundaries_are_enforced(self) -> None:
        with self.assertRaises(UserManagementError):
            create_user(
                "shortpass",
                "too-short",
                actor_user_id=self.admin["id"],
                users_db=self.users_db,
            )
        with self.assertRaises(UserManagementError):
            create_user(
                "longpass",
                "密" * 25,
                actor_user_id=self.admin["id"],
                users_db=self.users_db,
            )

    def test_non_admin_cannot_manage_accounts(self) -> None:
        alice = self.create_regular_user("alice")
        bob = self.create_regular_user("bob")
        with self.assertRaises(UserManagementError):
            set_user_enabled(
                bob["id"],
                False,
                actor_user_id=alice["id"],
                users_db=self.users_db,
            )
        with self.assertRaises(UserManagementError):
            reset_password(
                bob["id"],
                "another-password-789",
                actor_user_id=alice["id"],
                users_db=self.users_db,
            )

    def test_only_admin_can_change_guest_email_titles_and_empty_restores_default(self) -> None:
        alice = self.create_regular_user("alice")
        with self.assertRaises(PermissionError):
            set_guest_email_subject_prefix(
                "zh",
                "Unauthorized title",
                actor_user_id=alice["id"],
                users_db=self.users_db,
            )
        self.assertEqual(
            "明日展会咨询",
            set_guest_email_subject_prefix(
                "zh",
                "明日展会咨询",
                actor_user_id=self.admin["id"],
                users_db=self.users_db,
            ),
        )
        self.assertEqual(
            "明日展会咨询",
            get_guest_email_subject_prefix("zh", users_db=self.users_db),
        )
        set_guest_email_subject_prefix(
            "zh",
            "",
            actor_user_id=self.admin["id"],
            users_db=self.users_db,
        )
        self.assertEqual(
            DEFAULT_GUEST_EMAIL_SUBJECTS["zh"],
            get_guest_email_subject_prefix("zh", users_db=self.users_db),
        )
    def test_five_users_can_write_ten_isolated_turns_concurrently(self) -> None:
        credentials = [("admin", "admin-password-123")]
        for index in range(1, 5):
            username = f"user{index}"
            password = f"password-for-{username}"
            self.create_regular_user(username, password)
            credentials.append((username, password))

        def run_user(username: str, password: str) -> tuple[int, str]:
            user = authenticate_user(username, password, self.users_db)
            assert user is not None
            for turn in range(10):
                save_conversation(
                    user["id"],
                    f"{username}-question-{turn}",
                    f"{username}-answer-{turn}",
                    self.conversations_db,
                )
            return user["id"], username

        with ThreadPoolExecutor(max_workers=5) as executor:
            completed = list(executor.map(lambda item: run_user(*item), credentials))

        for user_id, username in completed:
            history = list_user_conversations(
                user_id,
                limit=20,
                conversations_db=self.conversations_db,
            )
            self.assertEqual(len(history), 10)
            self.assertTrue(
                all(item["question"].startswith(f"{username}-") for item in history)
            )


if __name__ == "__main__":
    unittest.main()
