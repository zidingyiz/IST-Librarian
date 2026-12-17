"""Central authorization rules; UI visibility is never the security boundary."""

from __future__ import annotations

from auth.identity import CAN_VIEW_ALL_CONVERSATIONS, CurrentIdentity


class ConversationAccessDenied(PermissionError):
    """Raised when an identity attempts to cross an ownership boundary."""


def can_access_conversation(identity: CurrentIdentity, conversation: dict) -> bool:
    if identity.has(CAN_VIEW_ALL_CONVERSATIONS):
        return True
    return (
        conversation.get("owner_type") == identity.identity_type
        and conversation.get("owner_id") == identity.identity_id
    )


def require_conversation_access(
    identity: CurrentIdentity, conversation: dict
) -> None:
    if not can_access_conversation(identity, conversation):
        raise ConversationAccessDenied("conversation access denied")
