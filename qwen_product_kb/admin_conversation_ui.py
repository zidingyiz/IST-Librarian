"""Capability-protected, paged administrator conversation view."""

from __future__ import annotations

import csv
from io import StringIO
import json

import streamlit as st

from auth.conversation_repository import (
    get_conversation,
    search_conversations_for_admin,
)
from auth.identity import CAN_VIEW_ALL_CONVERSATIONS
from auth.user_manager import list_users


def _download_bytes(rows):
    json_bytes = json.dumps(rows, ensure_ascii=False, indent=2).encode("utf-8")
    output = StringIO(newline="")
    fields = list(rows[0]) if rows else ["id", "owner_type", "owner_id", "timestamp"]
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    return ("\ufeff" + output.getvalue()).encode("utf-8"), json_bytes


def render_admin_conversations(identity) -> None:
    if not identity.has(CAN_VIEW_ALL_CONVERSATIONS):
        return
    users = {f"USER_{row['id']}": row["username"] for row in list_users()}
    with st.sidebar.expander("Admin Conversations"):
        owner_mode = st.selectbox("Owner type", ("All", "Guest", "Internal"), key="admin_owner_type")
        keyword = st.text_input("Keyword", max_chars=200, key="admin_keyword")
        owner = st.text_input("Owner ID (optional)", max_chars=80, key="admin_owner")
        date_from = st.date_input("From", value=None, key="admin_date_from")
        date_to = st.date_input("To", value=None, key="admin_date_to")
        page = st.number_input("Page", min_value=1, step=1, value=1, key="admin_page")
        page_size = 25
        owner_type = {"Guest": "guest", "Internal": "user"}.get(owner_mode)
        rows = search_conversations_for_admin(
            identity,
            owner_type=owner_type,
            owner_id=owner.strip() or None,
            keyword=keyword.strip() or None,
            date_from=date_from.isoformat() if date_from else None,
            date_to=(date_to.isoformat() + "T23:59:59+00:00") if date_to else None,
            limit=page_size,
            offset=(int(page) - 1) * page_size,
        )
        display = []
        for row in rows:
            owner_id = row["owner_id"]
            display_name = (
                users.get(owner_id, owner_id)
                if row["owner_type"] == "user"
                else f"Visitor {owner_id[-4:].upper()}"
            )
            display.append({**row, "display_name": display_name})
        st.caption(f"Page {int(page)} · {len(display)} records · newest first")
        st.dataframe(display, hide_index=True, use_container_width=True)
        if display:
            selected = st.selectbox(
                "View conversation",
                options=[row["id"] for row in display],
                format_func=lambda value: f"#{value}",
                key="admin_conversation_detail",
            )
            detail = get_conversation(identity, selected)
            st.markdown(f"**Question:** {detail['question']}")
            st.markdown(f"**Answer:** {detail['answer']}")
        csv_bytes, json_bytes = _download_bytes(display)
        left, right = st.columns(2)
        left.download_button("CSV current page", csv_bytes, "admin_conversations.csv", "text/csv", disabled=not display)
        right.download_button("JSON current page", json_bytes, "admin_conversations.json", "application/json", disabled=not display)
