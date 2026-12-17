"""Unified identities and capabilities for application authorization."""

from __future__ import annotations

from dataclasses import dataclass
from typing import FrozenSet, Literal


IdentityType = Literal["guest", "user"]
IdentityRole = Literal["guest", "employee", "admin"]

CAN_SEARCH = "can_search"
CAN_VIEW_CURRENT_CONVERSATION = "can_view_current_conversation"
CAN_VIEW_OWN_HISTORY = "can_view_own_history"
CAN_EXPORT = "can_export"
CAN_EMAIL = "can_email"
CAN_VIEW_ALL_CONVERSATIONS = "can_view_all_conversations"
CAN_ACCESS_ADMIN = "can_access_admin"

ROLE_PERMISSIONS: dict[IdentityRole, FrozenSet[str]] = {
    "guest": frozenset(
        {CAN_SEARCH, CAN_VIEW_CURRENT_CONVERSATION, CAN_EXPORT, CAN_EMAIL}
    ),
    "employee": frozenset(
        {
            CAN_SEARCH,
            CAN_VIEW_CURRENT_CONVERSATION,
            CAN_VIEW_OWN_HISTORY,
            CAN_EXPORT,
            CAN_EMAIL,
        }
    ),
    "admin": frozenset(
        {
            CAN_SEARCH,
            CAN_VIEW_CURRENT_CONVERSATION,
            CAN_VIEW_OWN_HISTORY,
            CAN_EXPORT,
            CAN_EMAIL,
            CAN_VIEW_ALL_CONVERSATIONS,
            CAN_ACCESS_ADMIN,
        }
    ),
}


@dataclass(frozen=True)
class CurrentIdentity:
    identity_type: IdentityType
    identity_id: str
    role: IdentityRole
    permissions: FrozenSet[str]
    session_id: str | None = None
    database_user_id: int | None = None
    display_name: str | None = None

    def has(self, permission: str) -> bool:
        return permission in self.permissions


def identity_from_user(user: dict) -> CurrentIdentity:
    user_id = int(user["id"])
    role: IdentityRole = "admin" if user.get("role") == "admin" else "employee"
    return CurrentIdentity(
        identity_type="user",
        identity_id=f"USER_{user_id}",
        role=role,
        permissions=ROLE_PERMISSIONS[role],
        database_user_id=user_id,
        display_name=str(user.get("username") or f"User {user_id}"),
    )


def identity_from_guest_session(session_id: str) -> CurrentIdentity:
    if not session_id.startswith("GUEST_"):
        raise ValueError("invalid guest session id")
    return CurrentIdentity(
        identity_type="guest",
        identity_id=session_id,
        role="guest",
        permissions=ROLE_PERMISSIONS["guest"],
        session_id=session_id,
        display_name=f"Visitor {session_id[-4:].upper()}",
    )
