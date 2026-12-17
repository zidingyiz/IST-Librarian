from __future__ import annotations

from dataclasses import replace
from contextlib import closing
from datetime import datetime, timedelta, timezone
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auth.authorization import ConversationAccessDenied  # noqa: E402
from auth.conversation_repository import (  # noqa: E402
    create_conversation,
    get_conversation,
    list_conversations,
)
from auth.guest_sessions import (  # noqa: E402
    create_guest_session,
    initialize_guest_sessions,
    resolve_guest_token,
    revoke_guest_session,
)
from auth.identity import (  # noqa: E402
    CurrentIdentity,
    ROLE_PERMISSIONS,
    identity_from_guest_session,
    identity_from_user,
)
from auth.migrate_phase1_identity import migrate  # noqa: E402
from auth.query_access import run_authorized_v2_turn  # noqa: E402


class IdentityIsolationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.conversations_db = root / "conversations.db"
        self.guest_db = root / "guest_sessions.db"
        self.guest_a = identity_from_guest_session("GUEST_aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
        self.guest_b = identity_from_guest_session("GUEST_bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
        self.employee_a = identity_from_user({"id": 11, "username": "alice", "role": "user"})
        self.employee_b = identity_from_user({"id": 12, "username": "bob", "role": "user"})
        self.admin = identity_from_user({"id": 1, "username": "admin", "role": "admin"})
        self.records = {
            identity.identity_id: create_conversation(
                identity,
                f"question-{identity.identity_id}",
                "answer",
                conversations_db=self.conversations_db,
            )
            for identity in (self.guest_a, self.guest_b, self.employee_a, self.employee_b)
        }

    def tearDown(self) -> None:
        self.temp.cleanup()

    def assert_denied(self, actor: CurrentIdentity, owner: CurrentIdentity) -> None:
        with self.assertRaises(ConversationAccessDenied):
            get_conversation(
                actor,
                self.records[owner.identity_id],
                conversations_db=self.conversations_db,
            )

    def test_backend_fetch_enforces_complete_isolation_matrix(self) -> None:
        self.assertIsNotNone(get_conversation(self.guest_a, self.records[self.guest_a.identity_id], conversations_db=self.conversations_db))
        self.assert_denied(self.guest_a, self.guest_b)
        self.assert_denied(self.guest_a, self.employee_a)
        self.assert_denied(self.employee_a, self.guest_a)
        self.assert_denied(self.employee_a, self.employee_b)
        for owner in (self.guest_a, self.guest_b, self.employee_a, self.employee_b):
            self.assertIsNotNone(get_conversation(self.admin, self.records[owner.identity_id], conversations_db=self.conversations_db))

    def test_backend_list_is_owner_scoped_and_admin_is_global(self) -> None:
        self.assertEqual(1, len(list_conversations(self.guest_a, conversations_db=self.conversations_db)))
        self.assertEqual(1, len(list_conversations(self.employee_a, conversations_db=self.conversations_db)))
        self.assertEqual(4, len(list_conversations(self.admin, conversations_db=self.conversations_db)))

    def test_guest_tokens_valid_invalid_missing_expired_and_revoked(self) -> None:
        created = create_guest_session(db_path=self.guest_db, ttl_seconds=60)
        self.assertEqual(created.identity, resolve_guest_token(created.token, db_path=self.guest_db))
        self.assertIsNone(resolve_guest_token("invalid-token", db_path=self.guest_db))
        self.assertIsNone(resolve_guest_token(None, db_path=self.guest_db))

        revoke_guest_session(created.identity.identity_id, db_path=self.guest_db)
        self.assertIsNone(resolve_guest_token(created.token, db_path=self.guest_db))

        expired = create_guest_session(db_path=self.guest_db, ttl_seconds=60)
        initialize_guest_sessions(self.guest_db)
        past = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        with closing(sqlite3.connect(self.guest_db)) as connection, connection:
            connection.execute("UPDATE guest_sessions SET expires_at=? WHERE id=?", (past, expired.identity.identity_id))
        self.assertIsNone(resolve_guest_token(expired.token, db_path=self.guest_db))

    @patch("auth.query_access.run_v2_turn")
    def test_guest_internal_query_equivalence_uses_one_runtime(self, runtime) -> None:
        plan = {"planner": {"category": "Temperature"}, "filters": [{"field": "temperature", "operator": "<=", "value": 0}], "candidate_ids": ["V001", "V002"], "sort": ["variant_id"]}
        runtime.return_value = plan
        args = ("find a temperature sensor for 0 C", object(), {}, object(), object())
        guest_result = run_authorized_v2_turn(self.guest_a, *args)
        internal_result = run_authorized_v2_turn(self.employee_a, *args)
        self.assertEqual(guest_result, internal_result)
        self.assertEqual([call.args for call in runtime.call_args_list], [args, args])

    def test_search_capability_is_enforced(self) -> None:
        denied = replace(self.employee_a, permissions=frozenset())
        with self.assertRaises(PermissionError):
            run_authorized_v2_turn(denied, "query")

    def test_migration_maps_known_users_and_preserves_unresolved_rows(self) -> None:
        root = Path(self.temp.name) / "migration"
        root.mkdir()
        users_db = root / "users.db"
        conversations_db = root / "conversations.db"
        with closing(sqlite3.connect(users_db)) as connection, connection:
            connection.execute(
                """CREATE TABLE users (
                   id INTEGER PRIMARY KEY, username TEXT, password_hash TEXT,
                   role TEXT, created_at TEXT, enabled INTEGER, session_version INTEGER)"""
            )
            connection.execute(
                "INSERT INTO users VALUES (7, 'known', 'hash', 'user', 'now', 1, 1)"
            )
        with closing(sqlite3.connect(conversations_db)) as connection, connection:
            connection.execute(
                """CREATE TABLE conversations (
                   id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL,
                   question TEXT NOT NULL, answer TEXT NOT NULL, timestamp TEXT NOT NULL)"""
            )
            connection.executemany(
                "INSERT INTO conversations VALUES (?, ?, ?, ?, ?)",
                [(1, 7, "known", "a", "now"), (2, 9999999999, "unknown", "a", "now")],
            )
        audit = migrate(conversations_db, users_db, root / "backups")
        self.assertEqual({"user": 1, "legacy_unresolved": 1}, audit["owner_counts"])
        self.assertEqual(1, len(audit["unresolved_rows"]))
        self.assertTrue((Path(audit["backup_dir"]) / "conversations.db").is_file())
        guest = identity_from_guest_session("GUEST_cccccccc-cccc-cccc-cccc-cccccccccccc")
        created_id = create_conversation(
            guest, "guest after legacy migration", "answer", conversations_db=conversations_db
        )
        self.assertIsNotNone(
            get_conversation(guest, created_id, conversations_db=conversations_db)
        )
        with closing(sqlite3.connect(conversations_db)) as connection:
            user_id_column = next(
                row for row in connection.execute("PRAGMA table_info(conversations)") if row[1] == "user_id"
            )
        self.assertEqual(0, user_id_column[3])


if __name__ == "__main__":
    unittest.main()
