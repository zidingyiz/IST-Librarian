"""Interactively create the first administrator account."""

from __future__ import annotations

from getpass import getpass

from auth.database import initialize_databases
from auth.user_manager import UserManagementError, create_user, list_users


def main() -> None:
    initialize_databases()
    if any(user["role"] == "admin" for user in list_users()):
        raise SystemExit("An administrator account already exists.")
    username = input("username: ").strip()
    password = getpass("password: ")
    confirmation = getpass("confirm password: ")
    if password != confirmation:
        raise SystemExit("Passwords do not match.")
    try:
        user = create_user(username, password, role="admin")
    except UserManagementError as exc:
        raise SystemExit(str(exc)) from exc
    print(f"Administrator created: {user['username']} (id={user['id']})")


if __name__ == "__main__":
    main()
