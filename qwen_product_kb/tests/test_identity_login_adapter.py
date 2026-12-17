from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auth import login  # noqa: E402


class IdentityLoginAdapterTests(unittest.TestCase):
    def test_valid_main_session_becomes_employee_identity(self) -> None:
        state = {"user_id": 7, "session_version": 3}
        user = {"id": 7, "username": "alice", "role": "user", "enabled": 1, "session_version": 3}
        with patch.object(login.st, "session_state", state), patch.object(login, "get_user", return_value=user):
            identity = login._valid_authenticated_identity()
        self.assertEqual("USER_7", identity.identity_id)
        self.assertEqual("employee", identity.role)

    def test_disabled_or_stale_session_is_cleared(self) -> None:
        for user in (
            {"id": 7, "username": "alice", "role": "user", "enabled": 0, "session_version": 3},
            {"id": 7, "username": "alice", "role": "user", "enabled": 1, "session_version": 4},
        ):
            state = {"user_id": 7, "session_version": 3, "other": "value"}
            with patch.object(login.st, "session_state", state), patch.object(login, "get_user", return_value=user):
                self.assertIsNone(login._valid_authenticated_identity())
            self.assertEqual({}, state)

    def test_logout_clear_session_preserves_no_credentials(self) -> None:
        state = {"user_id": 7, "session_version": 3, "guest_session_token": "secret"}
        with patch.object(login.st, "session_state", state):
            login.clear_session()
        self.assertEqual({}, state)


if __name__ == "__main__":
    unittest.main()
