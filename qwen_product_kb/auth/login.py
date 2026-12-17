"""Streamlit login, logout, and small admin panel components."""

from __future__ import annotations

import streamlit as st

from auth.app_settings import (
    get_guest_email_subject_prefix,
    set_guest_email_subject_prefix,
)
from auth.guest_sessions import (
    create_guest_session,
    resolve_guest_token,
    revoke_guest_session,
)
from auth.identity import CurrentIdentity, identity_from_user
from auth.user_manager import (
    UserManagementError,
    authenticate_user,
    create_user,
    delete_user,
    get_user,
    list_users,
    reset_password,
    set_user_enabled,
)


def clear_session() -> None:
    for key in list(st.session_state.keys()):
        del st.session_state[key]


def require_login() -> dict:
    user_id = st.session_state.get("user_id")
    if user_id:
        user = get_user(int(user_id))
        if (
            user
            and bool(user["enabled"])
            and int(st.session_state.get("session_version", 0))
            == int(user["session_version"])
        ):
            st.session_state["username"] = user["username"]
            st.session_state["role"] = user["role"]
            return user
        clear_session()

    st.title("传感器知识库")
    st.caption("内部测试版 · 请登录")
    with st.form("login_form", clear_on_submit=False):
        username = st.text_input("Username")
        password = st.text_input(
            "Password",
            type="password",
        )
        submitted = st.form_submit_button("Login", use_container_width=True)
    if submitted:
        user = authenticate_user(username, password)
        if user:
            st.session_state["user_id"] = user["id"]
            st.session_state["username"] = user["username"]
            st.session_state["role"] = user["role"]
            st.session_state["session_version"] = user["session_version"]
            st.rerun()
        st.error("Invalid username or password")
    st.stop()


def _valid_authenticated_identity() -> CurrentIdentity | None:
    user_id = st.session_state.get("user_id")
    if not user_id:
        return None
    user = get_user(int(user_id))
    if (
        user
        and bool(user["enabled"])
        and int(st.session_state.get("session_version", 0))
        == int(user["session_version"])
    ):
        st.session_state["username"] = user["username"]
        st.session_state["role"] = user["role"]
        return identity_from_user(user)
    clear_session()
    return None


def resolve_access_identity() -> CurrentIdentity:
    """Minimal Phase 1 entry that converges Guest and login into one identity."""
    authenticated = _valid_authenticated_identity()
    if authenticated:
        return authenticated

    guest_token = st.session_state.get("guest_session_token")
    guest = resolve_guest_token(guest_token)
    if guest:
        return guest
    st.session_state.pop("guest_session_token", None)

    st.title("Welcome to IST AI Librarian")
    st.caption("Choose access mode / 选择访问方式")
    if st.button("Continue as Guest", use_container_width=True):
        created = create_guest_session()
        # Streamlit has no application API for issuing an HttpOnly cookie. The
        # credential remains in this server-associated Streamlit session only;
        # it is never placed in the URL or persisted as plaintext.
        st.session_state["guest_session_token"] = created.token
        st.rerun()
    with st.form("login_form", clear_on_submit=False):
        st.markdown("#### Employee / Internal Login")
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Employee Login", use_container_width=True)
    if submitted:
        user = authenticate_user(username, password)
        if user:
            st.session_state["user_id"] = user["id"]
            st.session_state["username"] = user["username"]
            st.session_state["role"] = user["role"]
            st.session_state["session_version"] = user["session_version"]
            st.rerun()
        st.error("Invalid username or password")
    st.stop()


def render_identity_controls(identity: CurrentIdentity) -> None:
    st.sidebar.caption(f"Current identity: {identity.display_name or identity.identity_id}")
    label = "End guest session" if identity.identity_type == "guest" else "Logout"
    if st.sidebar.button(label, use_container_width=True):
        if identity.identity_type == "guest" and identity.session_id:
            revoke_guest_session(identity.session_id)
        clear_session()
        st.rerun()


def render_account_controls(user: dict) -> None:
    st.sidebar.caption(f"Logged in as: {user['username']}")
    if st.sidebar.button("Logout", use_container_width=True):
        clear_session()
        st.rerun()


def render_admin_panel(user: dict) -> None:
    if user.get("role") != "admin":
        return

    with st.sidebar.expander("Admin Panel"):
        st.markdown("#### Guest email title")
        st.caption("Temporary event setting. Leave a field empty to restore its default title.")
        with st.form("guest_email_subject_form", clear_on_submit=False):
            guest_subject_zh = st.text_input(
                "Guest email title (中文)",
                value=get_guest_email_subject_prefix("zh"),
                max_chars=120,
            )
            guest_subject_en = st.text_input(
                "Guest email title (English)",
                value=get_guest_email_subject_prefix("en"),
                max_chars=120,
            )
            subject_submitted = st.form_submit_button("Save guest email titles", use_container_width=True)
        if subject_submitted:
            try:
                set_guest_email_subject_prefix("zh", guest_subject_zh, actor_user_id=int(user["id"]))
                set_guest_email_subject_prefix("en", guest_subject_en, actor_user_id=int(user["id"]))
                st.success("Guest email titles updated.")
            except (PermissionError, ValueError) as exc:
                st.error(str(exc))

        st.markdown("#### User Management")
        with st.form("create_user_form", clear_on_submit=True):
            username = st.text_input("New username")
            password = st.text_input("Initial password", type="password")
            role = st.selectbox("Role", ("user", "admin"))
            create_submitted = st.form_submit_button(
                "Create user", use_container_width=True
            )
        if create_submitted:
            try:
                create_user(
                    username,
                    password,
                    role=role,
                    actor_user_id=int(user["id"]),
                )
                st.success("User created.")
            except UserManagementError as exc:
                st.error(str(exc))

        users = list_users()
        st.dataframe(
            [
                {
                    "id": item["id"],
                    "username": item["username"],
                    "role": item["role"],
                    "enabled": bool(item["enabled"]),
                }
                for item in users
            ],
            hide_index=True,
            use_container_width=True,
        )
        manageable = [item for item in users if item["id"] != user["id"]]
        if not manageable:
            st.caption("No other users to manage.")
            return
        labels = {
            item["id"]: f"{item['username']} ({item['role']})" for item in manageable
        }
        selected_id = st.selectbox(
            "Select user",
            options=list(labels),
            format_func=labels.get,
        )
        selected = next(item for item in manageable if item["id"] == selected_id)
        enabled_label = "Disable user" if selected["enabled"] else "Enable user"
        if st.button(enabled_label, use_container_width=True):
            try:
                set_user_enabled(
                    selected_id,
                    not bool(selected["enabled"]),
                    actor_user_id=int(user["id"]),
                )
                st.success("User status updated.")
                st.rerun()
            except UserManagementError as exc:
                st.error(str(exc))

        with st.form("reset_password_form", clear_on_submit=True):
            new_password = st.text_input("New password", type="password")
            reset_submitted = st.form_submit_button(
                "Reset password", use_container_width=True
            )
        if reset_submitted:
            try:
                reset_password(
                    selected_id,
                    new_password,
                    actor_user_id=int(user["id"]),
                )
                st.success("Password reset.")
            except UserManagementError as exc:
                st.error(str(exc))

        confirm_delete = st.checkbox(
            f"Confirm deletion of {selected['username']}",
            key=f"confirm_delete_{selected_id}",
        )
        if st.button(
            "Delete user",
            disabled=not confirm_delete,
            use_container_width=True,
        ):
            try:
                delete_user(
                    selected_id,
                    actor_user_id=int(user["id"]),
                )
                st.success("User and conversation history deleted.")
                st.rerun()
            except UserManagementError as exc:
                st.error(str(exc))
