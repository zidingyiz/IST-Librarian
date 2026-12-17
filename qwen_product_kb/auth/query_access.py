"""Identity gate for the one shared Librarian runtime."""

from __future__ import annotations

from auth.identity import CAN_SEARCH, CurrentIdentity
from v2_pipeline import run_v2_state, run_v2_turn


def run_authorized_v2_turn(identity: CurrentIdentity, *args, **kwargs):
    if not identity.has(CAN_SEARCH):
        raise PermissionError("search access denied")
    return run_v2_turn(*args, **kwargs)


def run_authorized_v2_state(identity: CurrentIdentity, *args, **kwargs):
    if not identity.has(CAN_SEARCH):
        raise PermissionError("search access denied")
    return run_v2_state(*args, **kwargs)
