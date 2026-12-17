"""Independent Streamlit entry point for Query Schema V2 experiments."""

from __future__ import annotations

import re
from copy import deepcopy

import streamlit as st

from auth.conversation_repository import create_conversation, list_conversations
from auth.database import initialize_databases
from auth.identity import (
    CAN_ACCESS_ADMIN,
    CAN_EXPORT,
    CAN_VIEW_ALL_CONVERSATIONS,
    CAN_VIEW_OWN_HISTORY,
)
from auth.login import render_admin_panel, render_identity_controls, resolve_access_identity
from auth.query_access import run_authorized_v2_state, run_authorized_v2_turn
from admin_conversation_ui import render_admin_conversations
from kb import CONDUCTIVITY_INDEX_DIR, Settings, load_index
from catalog_scope import (
    CATALOG_SCOPE_REGISTRY,
    apply_scope_to_query_state,
    apply_user_scope_selections,
    build_scope_state,
    scope_state_from_dict,
)
from facet_registry import family_supports_facet, sanitize_state_for_family
from product_filter_v2 import additional_filter_options, execute_filter_query
from report_contact_ui import render_report_controls, reset_report_state
from query_schema_v2 import (
    FilterGroup,
    FilterOperation,
    QueryState,
    apply_adjustment_option,
    build_field_registry,
    canonical_field_key,
    clear_state_facet,
    field_display_label,
    remove_active_conditions,
    set_state_facet,
)


st.set_page_config(page_title="Sensor KB Query Schema V2", page_icon="🧪", layout="wide")
initialize_databases()
current_identity = resolve_access_identity()

UI_TEXT = {
    "zh": {
        "language": "界面语言 / Language",
        "title": "iST 传感器知识库",
        "subtitle": "根据应用需求快速筛选和比较合适的传感器产品",
        "state": "当前筛选",
        "sensor_type": "传感器类型",
        "subcategory": "产品形式",
        "measurement_medium": "测量介质",
        "scenario": "应用场景",
        "selected_count": "已选择条件",
        "facet_controls": "目录筛选",
        "facet_controls_help": "可在任一轮问答后直接调整产品形式；流量传感器还可调整测量介质。留空表示不限定。",
        "facet_apply": "应用目录筛选",
        "facet_choice": "调整目录筛选",
        "none": "尚未设置",
        "advanced": "高级信息",
        "clear": "清空筛选状态",
        "active": "当前筛选条件",
        "active_help": "可选择一个或多个现有条件并一次取消；未选择的条件保持不变。",
        "remove_select": "选择要取消的条件",
        "remove_apply": "取消选中的条件",
        "adjust": "调整筛选条件",
        "adjust_help": "放宽值来自现有产品资料中的邻近参数；调整后会继续校验其余条件。",
        "tighten": "筛选产品",
        "tighten_help": "选择一个或多个参数进一步缩小候选产品范围",
        "parameter_workspace": "基础参数",
        "parameter_workspace_help": "在这里组合结构化参数。参数卡片不会改变聊天问题，仅用于精确缩小当前产品候选。",
        "no_tighten": "当前缩紧条件组合没有匹配产品，请减少参数或增加同字段可接受值。",
        "tighten_apply": "应用所选缩紧条件",
        "other": "＋ 添加更多筛选条件",
        "other_help": "可同时选择多个未使用参数。不同参数按“并且”；同一参数的多个值按“或者”筛选。",
        "other_select": "选择其他筛选参数",
        "candidate_count": "当前候选中 {count} 款",
        "no_custom": "当前参数组合没有匹配产品，请减少条件或增加同字段可接受值。",
        "custom_apply": "应用所选其他参数",
        "inspector": "查询检查器",
        "inspector_help": "按需展开查看本轮查询的内部信息。",
        "debug_plan": "查看查询策略",
        "debug_state": "查看合并后的筛选状态",
        "debug_hits": "查看本轮产品候选与 Top-K 文本切片",
        "source": "资料 {index} · {label}",
        "results": "匹配产品",
        "result_count": "共 {count} 款符合当前条件",
        "shown_count": "当前展示 {count} 款",
        "order_code": "订货号",
        "model": "基础型号",
        "view_details": "查看详情",
        "current_need": "当前需求",
        "ai_summary": "AI 初步判断",
        "chat": "例如：找一款可在 0℃ 工作的温度传感器",
        "spinner": "生成查询策略、扫描完整产品资料...",
        "history": "我的历史记录",
        "no_history": "暂无历史记录。",
        "history_question": "问",
        "history_answer": "答",
        "combined_condition": "组合条件",
        "rerun_current": "按当前条件重新筛选",
        "remove_choice": "取消当前筛选条件：{labels}",
        "tightening_choice": "同时按以下参数缩小范围：{labels}",
        "custom_choice": "按其他参数筛选：{labels}",
        "save_failed": "回答已生成，但本轮历史记录保存失败。",
        "support_tip": "💡 点击右上角「寻求技术支持」，可联系技术人员并发送选型报告。",
    },
    "en": {
        "language": "Language / 界面语言",
        "title": "iST Sensor Knowledge Base",
        "subtitle": "Quickly filter and compare sensors for your application",
        "state": "Current filters",
        "sensor_type": "Sensor type",
        "subcategory": "Product form",
        "measurement_medium": "Measurement medium",
        "scenario": "Application",
        "selected_count": "Selected conditions",
        "facet_controls": "Catalog filters",
        "facet_controls_help": "Adjust product form after any turn. Flow sensors also support measurement medium. Empty means unrestricted.",
        "facet_apply": "Apply catalog filters",
        "facet_choice": "Adjust catalog filters",
        "none": "Not specified",
        "advanced": "Advanced information",
        "clear": "Clear filter state",
        "active": "Active filters",
        "active_help": "Select one or more active conditions to remove. Unselected conditions remain unchanged.",
        "remove_select": "Conditions to remove",
        "remove_apply": "Remove selected conditions",
        "adjust": "Adjust filters",
        "adjust_help": "Suggested values come from nearby catalog values and are revalidated against all remaining conditions.",
        "tighten": "Filter products",
        "tighten_help": "Select one or more parameters to narrow the candidate products",
        "parameter_workspace": "Basic parameters",
        "parameter_workspace_help": "Combine structured parameters here. These controls refine the current candidate set without changing the chat question.",
        "no_tighten": "This combination has no matching products. Remove a parameter or allow more values.",
        "tighten_apply": "Apply selected parameters",
        "other": "＋ Add more filter conditions",
        "other_help": "Select multiple unused parameters. Different parameters use AND; multiple values within one parameter use OR.",
        "other_select": "Choose additional parameters",
        "candidate_count": "{count} current candidates",
        "no_custom": "This combination has no matching products. Remove a condition or allow more values.",
        "custom_apply": "Apply additional parameters",
        "inspector": "Query inspector",
        "inspector_help": "Expand a section only when you need to inspect the current query.",
        "debug_plan": "View query strategy",
        "debug_state": "View merged filter state",
        "debug_hits": "View candidates and Top-K knowledge chunks",
        "source": "Source {index} · {label}",
        "results": "Matching products",
        "result_count": "{count} products match the current filters",
        "shown_count": "Showing {count}",
        "order_code": "Order code",
        "model": "Base model",
        "view_details": "View details",
        "current_need": "Current requirement",
        "ai_summary": "AI initial assessment",
        "chat": "Example: Find a temperature sensor that can operate at 0°C",
        "spinner": "Building the Query Schema, scanning the JSON catalog, and retrieving Top-K context...",
        "history": "My history",
        "no_history": "No history yet.",
        "history_question": "Question",
        "history_answer": "Answer",
        "combined_condition": "Combined condition",
        "rerun_current": "Re-run with the current filters",
        "remove_choice": "Remove active filters: {labels}",
        "tightening_choice": "Narrow by these parameters: {labels}",
        "custom_choice": "Filter by additional parameters: {labels}",
        "save_failed": "The answer was generated, but this conversation could not be saved.",
        "support_tip": "💡 Click “Need technical support?” in the top-right corner to contact our technical team and send your selection report.",
    },
}

if "query_schema_v2_language" not in st.session_state:
    st.session_state.query_schema_v2_language = "zh"

with st.sidebar:
    language_label = st.selectbox(
        "Language / 语言",
        options=["zh", "en"],
        format_func=lambda value: "中文" if value == "zh" else "English",
        key="query_schema_v2_language",
    )

language = language_label


def t(key: str, **kwargs: object) -> str:
    return UI_TEXT[language][key].format(**kwargs)


def display_field(field: str, source_label: str | None = None) -> str:
    if language == "zh":
        return field_display_label(field, source_label)
    label = str(source_label or field).strip()
    if re.search(r"[\u4e00-\u9fff]", label):
        label = field.replace("_", " ").capitalize()
    return label if label.casefold() == field.casefold() else f"{label} ({field})"


DETAIL_SECTIONS = {
    "Common model specifications": ("通用型号参数", "Common model specifications"),
    "Variant specifications": ("产品变体参数", "Variant specifications"),
    "Dimensions": ("尺寸", "Dimensions"),
    "Pin assignment": ("引脚定义", "Pin assignment"),
}

DETAIL_LABELS = {
    "product_family": ("产品系列", "Product family"),
    "base_model": ("基础型号", "Base model"),
    "product_name": ("产品名称", "Product name"),
    "aliases": ("别名", "Aliases"),
    "variant_id": ("变体 ID", "Variant ID"),
    "order_code": ("订货号", "Order code"),
}


def join_labels(labels: list[str]) -> str:
    return (", " if language == "en" else "、").join(labels)


def detail_label(source_label: str) -> str:
    key = canonical_field_key(source_label)
    if key in DETAIL_LABELS:
        return DETAIL_LABELS[key][0 if language == "zh" else 1]
    if language == "en":
        return source_label
    if source_label.casefold().startswith("pin "):
        return "引脚 " + source_label[4:]
    return field_display_label(key, source_label)


def format_product_details(raw_text: str) -> str:
    """Turn the catalog text block into readable, localized Markdown."""
    rendered: list[str] = []
    for raw_line in str(raw_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        section_name = line[:-1] if line.endswith(":") else ""
        if section_name in DETAIL_SECTIONS:
            localized = DETAIL_SECTIONS[section_name][0 if language == "zh" else 1]
            rendered.extend(["", f"#### {localized}", ""])
            continue
        if ": " in line:
            label, value = line.split(": ", 1)
            rendered.append(f"- **{detail_label(label)}**：{value}")
        else:
            rendered.append(f"- {line}")
    return "\n".join(rendered).strip()


def sanitize_markdown_ranges(content: str) -> str:
    """Prevent numeric ranges such as -80~20 from becoming Markdown strikeout."""
    return re.sub(r"(?<=\d)\s*~\s*(?=[+-]?\d)", "–", str(content or ""))


def localize_answer(answer: str) -> str:
    """Translate generated Markdown for the English UI without changing product facts."""
    if language != "en" or not answer.strip():
        return sanitize_markdown_ranges(answer)
    response = settings.client().chat.completions.create(
        model=getattr(settings, "answer_model", settings.chat_model),
        temperature=0,
        messages=[
            {
                "role": "system",
                "content": (
                    "Translate the supplied Chinese Markdown into concise professional English. "
                    "Preserve every model name, order code, number, unit, condition, table row, "
                    "uncertainty statement, and Markdown structure exactly in meaning. Do not add, "
                    "remove, recommend, infer, or correct any technical content. Return Markdown only."
                ),
            },
            {"role": "user", "content": answer},
        ],
    )
    translated = response.choices[0].message.content
    return sanitize_markdown_ranges(str(translated or answer).strip())


st.markdown(
    """
    <style>
    :root {
        --ist-navy: #173B6D;
        --ist-blue: #2563EB;
        --ist-blue-soft: #EFF6FF;
        --ist-text: #101828;
        --ist-muted: #667085;
        --ist-border: #E4E7EC;
        --ist-bg: #F8FAFC;
        --ist-success: #12B76A;
    }
    .stApp { background: var(--ist-bg); color: var(--ist-text); }
    .main .block-container {
        max-width: 1280px;
        padding: 2rem 2.25rem 4rem;
        margin: 0 auto;
    }
    h1, h2, h3 { color: var(--ist-text); letter-spacing: -.015em; }
    h2 { font-size: 1.4rem !important; font-weight: 600 !important; margin-top: 1.75rem !important; }
    h3 { font-size: 1.08rem !important; font-weight: 600 !important; }
    .ist-page-header { margin: .25rem 0 1.75rem; }
    .ist-page-title { color: var(--ist-navy); font-size: 2rem; line-height: 1.2; font-weight: 700; }
    .ist-page-subtitle { color: var(--ist-muted); font-size: .93rem; margin-top: .45rem; }
    .parameter-workspace {
        padding: 0 0 .75rem;
        margin: 0;
        border: 0;
        background: transparent;
    }
    .parameter-workspace-title {font-size: 1.08rem; font-weight: 600; color: var(--ist-navy); margin-bottom: .25rem;}
    .parameter-workspace-help {color: var(--ist-muted); font-size: .84rem; line-height: 1.45;}
    div[data-testid="stVerticalBlockBorderWrapper"] {
        background: #FFFFFF;
        border: 1px solid var(--ist-border) !important;
        border-radius: 12px !important;
        box-shadow: 0 1px 3px rgba(16,24,40,.04);
        padding: .2rem;
    }
    div[data-testid="stMultiSelect"] > label {font-weight: 650;}
    div[data-testid="stMultiSelect"] [data-baseweb="select"] {
        min-height: 44px;
        border: 1px solid #D0D5DD;
        border-radius: 8px;
        background: #FFFFFF;
        transition: border-color .15s ease, box-shadow .15s ease;
    }
    div[data-testid="stMultiSelect"] [data-baseweb="select"]:hover { border-color: #84ADFF; }
    div[data-testid="stMultiSelect"] [data-baseweb="select"]:focus-within {
        border-color: #3978F6;
        box-shadow: 0 0 0 3px rgba(57,120,246,.12);
    }
    div[data-testid="stChatMessage"] {
        background: #FFFFFF;
        border: 1px solid var(--ist-border);
        border-radius: 10px;
        padding: .55rem .75rem;
        box-shadow: 0 1px 2px rgba(16,24,40,.025);
        margin-bottom: 1rem;
    }
    div[data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]) {
        background: #F7F9FC;
        border-color: #E5EAF0;
    }
    div[data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-assistant"]) {
        border-left: 4px solid var(--ist-blue);
    }
    div[data-testid="stExpander"] {
        border-radius: 10px !important;
        border-color: #98A2B3 !important;
        background: #F8FAFC;
    }
    div[data-testid="stExpander"]:hover {
        background: #F0F6FF;
        border-color: var(--ist-blue) !important;
    }
    div[data-testid="stExpander"]:has(.st-key-custom_filter_fields) {
        border: 1px dashed #98A2B3 !important;
        background: #F8FAFC;
        padding: .2rem .35rem;
        box-shadow: none;
    }
    div[data-testid="stExpander"]:has(.st-key-custom_filter_fields):hover {
        background: #F0F6FF;
        border-color: #3978F6 !important;
    }
    div[data-testid="stButton"] button[kind="primary"],
    div[data-testid="stButton"] button:hover {
        border-color: var(--ist-blue);
    }
    section[data-testid="stSidebar"] {
        background: #FFFFFF;
        border-right: 1px solid var(--ist-border);
    }
    .sidebar-stat {
        padding: .55rem 0;
        border-bottom: 1px solid #F0F2F5;
    }
    .sidebar-stat-label { color: var(--ist-muted); font-size: .75rem; }
    .sidebar-stat-value { color: var(--ist-text); font-size: .9rem; font-weight: 600; margin-top: .12rem; }
    .result-heading {
        display: flex; align-items: baseline; justify-content: space-between;
        margin-top: 1.75rem; margin-bottom: .75rem;
    }
    .result-heading strong {font-size: 1.35rem; font-weight: 600;}
    .result-heading span {font-size: .82rem; color: var(--ist-muted);}
    @media (max-width: 900px) {
        .main .block-container { padding: 1.25rem 1rem 3rem; }
        .ist-page-title { font-size: 1.75rem; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

settings = Settings.from_env()
if "query_schema_v2_state" not in st.session_state:
    st.session_state.query_schema_v2_state = QueryState()
if "query_schema_v2_messages" not in st.session_state:
    st.session_state.query_schema_v2_messages = []
if "query_schema_v2_options" not in st.session_state:
    st.session_state.query_schema_v2_options = {
        "adjustment_options": [],
        "tightening_options": [],
    }
if "query_schema_v2_debug" not in st.session_state:
    st.session_state.query_schema_v2_debug = None
if "query_schema_v2_pending_scope" not in st.session_state:
    st.session_state.query_schema_v2_pending_scope = None
if "query_schema_v2_conversation_ids" not in st.session_state:
    st.session_state.query_schema_v2_conversation_ids = []


def apply_sidebar_facet_choice(new_state: QueryState) -> None:
    manifest, vectors = load_index(CONDUCTIVITY_INDEX_DIR)
    choice_label = t("facet_choice")
    result, hits, metadata = run_authorized_v2_state(
        current_identity,
        choice_label,
        new_state,
        manifest,
        vectors,
        settings,
    )
    result = localize_answer(result)
    if "applied_filters" in metadata:
        new_state.filters = [FilterOperation(**item) for item in metadata["applied_filters"]]
        new_state.filter_groups = [
            FilterGroup(**{**group, "conditions": [FilterOperation(**item) for item in group["conditions"]]})
            for group in metadata["applied_filter_groups"]
        ]
    if metadata.get("status") not in {"FILTER_EXECUTION_UNAVAILABLE", "INVALID_FILTER_UPDATE"}:
        st.session_state.query_schema_v2_state = new_state
    st.session_state.query_schema_v2_options = {**metadata}
    st.session_state.query_schema_v2_debug = {
        "plan": {"deterministic_adjustment": choice_label},
        "state": new_state.to_dict(),
        "hits": hits,
    }
    st.session_state.query_schema_v2_messages.extend(
        [
            {"role": "user", "content": choice_label},
            {"role": "assistant", "content": result},
        ]
    )
    st.rerun()


header_title, header_actions = st.columns([3, 2])
with header_title:
    st.markdown(
        f'<header class="ist-page-header"><div class="ist-page-title">{t("title")}</div>'
        f'<div class="ist-page-subtitle">{t("subtitle")}</div></header>',
        unsafe_allow_html=True,
    )
with header_actions:
    if current_identity.has(CAN_EXPORT):
        render_report_controls(
            current_identity,
            st.session_state.query_schema_v2_conversation_ids,
            language,
        )

with st.sidebar:
    render_identity_controls(current_identity)
    if current_identity.has(CAN_ACCESS_ADMIN):
        render_admin_panel(
            {
                "id": current_identity.database_user_id,
                "username": current_identity.display_name,
                "role": "admin",
            }
        )
    if current_identity.has(CAN_VIEW_OWN_HISTORY):
        with st.expander(t("history")):
            history = list_conversations(current_identity, limit=20, owner_only=True)
            if not history:
                st.caption(t("no_history"))
            for item in history:
                st.caption(item["timestamp"])
                st.markdown(f"**{t('history_question')}:** {item['question']}")
                st.markdown(f"**{t('history_answer')}:** {item['answer']}")
                st.divider()
    render_admin_conversations(current_identity)
    sidebar_state = st.session_state.query_schema_v2_state
    sanitize_state_for_family(sidebar_state)
    selected_count = len(sidebar_state.structured_facets) + len(sidebar_state.filters) + len(sidebar_state.filter_groups)
    sidebar_subcategory = sidebar_state.structured_facets.get("subcategory")
    if isinstance(sidebar_subcategory, (list, tuple, set)):
        sidebar_subcategory = ", ".join(str(item) for item in sidebar_subcategory)
    st.subheader(t("state"))
    sidebar_rows = (
        f'<div class="sidebar-stat"><div class="sidebar-stat-label">{t("sensor_type")}</div>'
        f'<div class="sidebar-stat-value">{sidebar_state.category or t("none")}</div></div>'
        f'<div class="sidebar-stat"><div class="sidebar-stat-label">{t("subcategory")}</div>'
        f'<div class="sidebar-stat-value">{sidebar_subcategory or t("none")}</div></div>'
    )
    if family_supports_facet(sidebar_state.category, "measurement_medium"):
        sidebar_rows += (
            f'<div class="sidebar-stat"><div class="sidebar-stat-label">{t("measurement_medium")}</div>'
            f'<div class="sidebar-stat-value">{sidebar_state.structured_facets.get("measurement_medium") or t("none")}</div></div>'
        )
    sidebar_rows += (
        f'<div class="sidebar-stat"><div class="sidebar-stat-label">{t("scenario")}</div>'
        f'<div class="sidebar-stat-value">{sidebar_state.scenario or t("none")}</div></div>'
        f'<div class="sidebar-stat"><div class="sidebar-stat-label">{t("selected_count")}</div>'
        f'<div class="sidebar-stat-value">{selected_count}</div></div>'
    )
    st.markdown(sidebar_rows, unsafe_allow_html=True)

    family_config = CATALOG_SCOPE_REGISTRY.get(sidebar_state.category)
    if family_config and family_config.ready:
        with st.expander(t("facet_controls"), expanded=True):
            st.caption(t("facet_controls_help"))
            current_subcategories = sidebar_state.structured_facets.get("subcategory") or []
            if not isinstance(current_subcategories, (list, tuple, set)):
                current_subcategories = [current_subcategories]
            selected_subcategories = st.multiselect(
                t("subcategory"),
                options=list(family_config.subcategories.canonical_values),
                default=[value for value in current_subcategories if value in family_config.subcategories.canonical_values],
                format_func=lambda value: family_config.subcategories.display_labels.get(value, value),
                key=(
                    f"sidebar_subcategory_{sidebar_state.category}_"
                    f"{'|'.join(str(value) for value in current_subcategories)}"
                ),
            )
            selected_medium = None
            if family_supports_facet(sidebar_state.category, "measurement_medium"):
                medium_config = family_config.facets["medium"]
                current_medium = sidebar_state.structured_facets.get("measurement_medium") or []
                if not isinstance(current_medium, (list, tuple, set)):
                    current_medium = [current_medium]
                selected_medium = st.multiselect(
                    t("measurement_medium"),
                    options=list(medium_config.canonical_values),
                    default=[value for value in current_medium if value in medium_config.canonical_values],
                    format_func=lambda value: medium_config.display_labels.get(value, value),
                    key=(
                        "sidebar_measurement_medium_flow_sensor_"
                        f"{'|'.join(str(value) for value in current_medium)}"
                    ),
                )
            if st.button(t("facet_apply"), use_container_width=True, key="sidebar_facet_apply"):
                new_state = deepcopy(sidebar_state)
                if sidebar_state.scope_state is not None:
                    scope = build_scope_state("", sidebar_state.category)
                    selections = {"subcategory": {"mode": "selected" if selected_subcategories else "all",
                                                    "values": selected_subcategories}}
                    if selected_medium is not None:
                        selections["medium"] = {"mode": "selected" if selected_medium else "all",
                                                "values": selected_medium}
                    scope = apply_user_scope_selections(scope, selections)
                    apply_sidebar_facet_choice(apply_scope_to_query_state(new_state, scope))
                if selected_subcategories:
                    set_state_facet(new_state, "subcategory", selected_subcategories)
                else:
                    clear_state_facet(new_state, "subcategory")
                if selected_medium is not None:
                    if selected_medium:
                        set_state_facet(new_state, "measurement_medium", selected_medium)
                    else:
                        clear_state_facet(new_state, "measurement_medium")
                apply_sidebar_facet_choice(new_state)

    if st.button(t("clear"), use_container_width=True):
        reset_report_state()
        st.session_state.query_schema_v2_state = QueryState()
        st.session_state.query_schema_v2_messages = []
        st.session_state.query_schema_v2_conversation_ids = []
        st.session_state.query_schema_v2_options = {
            "adjustment_options": [],
            "tightening_options": [],
        }
        st.session_state.query_schema_v2_debug = None
        st.session_state.query_schema_v2_pending_scope = None
        st.rerun()
    st.divider()
    if current_identity.has(CAN_ACCESS_ADMIN):
        st.caption(t("advanced"))
        with st.expander(t("debug_state"), expanded=False):
            st.json(sidebar_state.to_dict())
        sidebar_debug = st.session_state.query_schema_v2_debug
        if sidebar_debug:
            with st.expander(t("debug_plan"), expanded=False):
                st.json(sidebar_debug.get("plan") or {})
            with st.expander(t("debug_hits"), expanded=False):
                for index, item in enumerate(sidebar_debug.get("hits") or [], start=1):
                    label = item.get("product_name") or item.get("section_title") or item.get("source")
                    st.markdown(f"**{t('source', index=index, label=label)}**")
                    st.write(item.get("text", ""))


for message in st.session_state.query_schema_v2_messages:
    with st.chat_message(message["role"]):
        st.caption(t("current_need") if message["role"] == "user" else t("ai_summary"))
        if message["role"] == "assistant":
            st.info(t("support_tip"))
            st.write(sanitize_markdown_ranges(message["content"]))
        else:
            st.write(message["content"])


def preview_filter_count(manifest: dict, state: QueryState) -> int | None:
    execution = execute_filter_query(manifest, state)
    if execution.status != "OK":
        st.warning("部分筛选条件无法应用，请核对输入或调整目录范围。")
        return None
    if execution.unverified_product_ids:
        st.info(f"{len(execution.unverified_product_ids)} 个产品的规格证据不足，未计入预览候选。")
    return len(execution.products)


def apply_state_choice(
    new_state: QueryState,
    choice_label: str,
) -> None:
    manifest, vectors = load_index(CONDUCTIVITY_INDEX_DIR)
    query = "；".join(
        item
        for item in (new_state.scenario or "", choice_label)
        if item
    )
    result, hits, metadata = run_authorized_v2_state(
        current_identity,
        query or t("rerun_current"),
        new_state,
        manifest,
        vectors,
        settings,
    )
    debug_plan = {"deterministic_adjustment": choice_label}
    result = localize_answer(result)
    if metadata.get("status") not in {"FILTER_EXECUTION_UNAVAILABLE", "INVALID_FILTER_UPDATE", "PARTIAL_FILTER_UPDATE"}:
        st.session_state.query_schema_v2_state = new_state
    st.session_state.query_schema_v2_options = {
        **metadata,
    }
    st.session_state.query_schema_v2_debug = {
        "plan": debug_plan,
        "state": new_state.to_dict(),
        "hits": hits,
    }
    st.session_state.query_schema_v2_messages.extend(
        [
            {"role": "user", "content": choice_label},
            {"role": "assistant", "content": result},
        ]
    )
    st.rerun()


def condition_display_text(operation: FilterOperation, registry: dict) -> str:
    label = display_field(
        operation.field,
        registry.get(operation.field, {}).get("label"),
    )
    source = str(operation.source_text or "").strip()
    if source and language == "zh":
        return f"{label}：{source}"
    operators = {
        "zh": {
            "=": "等于", "!=": "不等于", "in": "可为", "contains": "包含",
            "covers": "覆盖", "<=": "不超过", ">=": "不低于", "<": "小于", ">": "大于",
        },
        "en": {
            "=": "equals", "!=": "does not equal", "in": "is one of", "contains": "contains",
            "covers": "covers", "<=": "at most", ">=": "at least", "<": "less than", ">": "greater than",
        },
    }
    operator = operators[language].get(operation.operator, operation.operator)
    return f"{label} {operator} {operation.value}{operation.unit or ''}"


active_state = st.session_state.query_schema_v2_state
if active_state.structured_facets or active_state.filters or active_state.filter_groups:
    manifest_for_conditions, _ = load_index(CONDUCTIVITY_INDEX_DIR)
    condition_registry = build_field_registry(
        manifest_for_conditions,
        active_state.category,
    )
    condition_entries: list[dict] = []
    for facet_name, facet_value in active_state.structured_facets.items():
        values = facet_value if isinstance(facet_value, list) else [facet_value]
        rendered_value = join_labels([str(value) for value in values if str(value).strip()])
        condition_entries.append(
            {
                "key": f"facet:{facet_name}",
                "scope": "facet",
                "facet_name": facet_name,
                "label": f"{t(facet_name)}：{rendered_value}",
            }
        )
    for index, operation in enumerate(active_state.filters):
        condition_entries.append(
            {
                "key": f"filter:{index}",
                "scope": "filter",
                "index": index,
                "label": condition_display_text(operation, condition_registry),
            }
        )
    for group in active_state.filter_groups:
        source_labels = list(
            dict.fromkeys(
                str(item.source_text or "").strip()
                for item in group.conditions
                if str(item.source_text or "").strip()
            )
        )
        fields = list(dict.fromkeys(item.field for item in group.conditions))
        if len(fields) == 1:
            field_label = display_field(
                fields[0],
                condition_registry.get(fields[0], {}).get("label"),
            )
        else:
            field_label = t("combined_condition")
        if len(source_labels) == 1 and language == "zh":
            group_label = f"{field_label}：{source_labels[0]}"
        else:
            rendered_conditions = (" OR " if language == "en" else " 或 ").join(
                condition_display_text(item, condition_registry)
                for item in group.conditions
            )
            group_label = f"{field_label}：{rendered_conditions}"
        condition_entries.append(
            {
                "key": f"group:{group.group_id}",
                "scope": "group",
                "group_id": group.group_id,
                "label": group_label,
            }
        )
    entry_by_key = {item["key"]: item for item in condition_entries}
    with st.expander(t("active"), expanded=True):
        st.caption(t("active_help"))
        selected_condition_keys = st.multiselect(
            t("remove_select"),
            options=list(entry_by_key),
            format_func=lambda key: entry_by_key[key]["label"],
            key="active_condition_removals",
        )
        if st.button(
            t("remove_apply"),
            disabled=not selected_condition_keys,
            use_container_width=True,
            key="active_condition_remove_apply",
        ):
            selected_entries = [entry_by_key[key] for key in selected_condition_keys]
            new_state = remove_active_conditions(
                active_state,
                filter_indices={
                    item["index"]
                    for item in selected_entries
                    if item["scope"] == "filter"
                },
                group_ids={
                    item["group_id"]
                    for item in selected_entries
                    if item["scope"] == "group"
                },
                facet_names={
                    item["facet_name"]
                    for item in selected_entries
                    if item["scope"] == "facet"
                },
            )
            apply_state_choice(
                new_state,
                t("remove_choice", labels=join_labels([item["label"] for item in selected_entries])),
            )


options = st.session_state.query_schema_v2_options
pending_payload = st.session_state.query_schema_v2_pending_scope
if pending_payload:
    pending = scope_state_from_dict(pending_payload)
    st.subheader("Confirm catalog scope" if language == "en" else "确认目录范围")
    st.caption("Select one or more options, or choose No restriction." if language == "en" else "可多选；“不限定”与具体选项互斥。")
    submitted: dict[str, dict] = {}
    valid = True
    for field_name in pending.unresolved_fields:
        field_options = pending.option_snapshot.get(field_name) or []
        labels = {item["value"]: item["label"] for item in field_options}
        all_selected = st.checkbox(
            f"No restriction: {field_name}" if language == "en" else f"不限定 {field_name}",
            key=f"scope_all_{pending.request_id}_{field_name}",
        )
        selected = st.multiselect(
            field_name,
            options=list(labels),
            format_func=lambda value, labels=labels: labels.get(value, value),
            disabled=all_selected,
            key=f"scope_values_{pending.request_id}_{field_name}",
        )
        if all_selected:
            submitted[field_name] = {"mode": "all", "values": []}
        elif selected:
            submitted[field_name] = {"mode": "selected", "values": selected}
        else:
            valid = False
    if st.button("Apply Catalog Scope", disabled=not valid, use_container_width=True):
        locked_scope = apply_user_scope_selections(pending, submitted)
        manifest, vectors = load_index(CONDUCTIVITY_INDEX_DIR)
        with st.spinner(t("spinner")):
            result, new_state, plan, hits = run_authorized_v2_turn(
                current_identity,
                pending.original_query,
                st.session_state.query_schema_v2_state,
                manifest,
                vectors,
                settings,
                validated_scope=locked_scope,
            )
        st.session_state.query_schema_v2_state = new_state
        st.session_state.query_schema_v2_pending_scope = None
        st.session_state.query_schema_v2_options = {
            "adjustment_options": plan.raw.get("adjustment_options", []),
            "tightening_options": plan.raw.get("tightening_options", []),
        }
        st.session_state.query_schema_v2_debug = {"plan": plan.to_dict(), "state": new_state.to_dict(), "hits": hits}
        st.session_state.query_schema_v2_messages.extend([
            {"role": "user", "content": "Apply Catalog Scope"},
            {"role": "assistant", "content": localize_answer(result)},
        ])
        st.rerun()

adjustments = options.get("adjustment_options") or []
if adjustments:
    st.subheader(t("adjust"))
    st.caption(t("adjust_help"))
    for index, option in enumerate(adjustments[:8]):
        label = str((option.get("label_en") if language == "en" else option.get("label")) or option.get("label") or "")
        if st.button(label, key=f"adjustment_{index}", use_container_width=True):
            new_state = apply_adjustment_option(
                st.session_state.query_schema_v2_state,
                option,
            )
            apply_state_choice(new_state, option["label"])

tightening = options.get("tightening_options") or []
if tightening:
    st.subheader(t("tighten"))
    st.markdown(
        f'<div class="parameter-workspace"><div class="parameter-workspace-title">⚙ {t("parameter_workspace")}</div>'
        f'<div class="parameter-workspace-help">{t("tighten_help")}</div></div>',
        unsafe_allow_html=True,
    )
    tightening_selections: dict[str, tuple[dict, list[int]]] = {}
    with st.container(border=True):
        for index, item in enumerate(tightening):
            values = item.get("values") or []
            display_label = display_field(item["field"], item.get("label"))
            labels = [
                f"{value['value']} ({value['candidate_count']})"
                if language == "en"
                else f"{value['value']}（{value['candidate_count']}款）"
                for value in values
            ]
            selected = st.multiselect(
                display_label,
                options=list(range(len(labels))),
                format_func=lambda position, current=labels: current[position],
                key=f"tightening_values_{index}",
            )
            if selected:
                tightening_selections[item["field"]] = (item, selected)
    tightening_state = QueryState(
        ai_suggested_fields=list(st.session_state.query_schema_v2_state.ai_suggested_fields),
        dismissed_ai_suggestions=list(st.session_state.query_schema_v2_state.dismissed_ai_suggestions),
        temperature_accuracy_request=st.session_state.query_schema_v2_state.temperature_accuracy_request,
        category=st.session_state.query_schema_v2_state.category,
        structured_facets=dict(
            st.session_state.query_schema_v2_state.structured_facets
        ),
        filters=list(st.session_state.query_schema_v2_state.filters),
        filter_groups=list(st.session_state.query_schema_v2_state.filter_groups),
        select_fields=list(st.session_state.query_schema_v2_state.select_fields),
        sort=list(st.session_state.query_schema_v2_state.sort),
        scenario=st.session_state.query_schema_v2_state.scenario,
        search_mode=st.session_state.query_schema_v2_state.search_mode,
        reference_product=(
            dict(st.session_state.query_schema_v2_state.reference_product)
            if st.session_state.query_schema_v2_state.reference_product else None
        ),
        limit=st.session_state.query_schema_v2_state.limit,
        scope_state=st.session_state.query_schema_v2_state.scope_state,
        compatibility_warnings=list(
            st.session_state.query_schema_v2_state.compatibility_warnings
        ),
    )
    selected_tightening_fields = set(tightening_selections)
    tightening_state.filter_groups = [
        group
        for group in tightening_state.filter_groups
        if group.group_id not in {
            f"tighten_{field}" for field in selected_tightening_fields
        }
    ]
    tightening_labels = []
    for field, (item, selected) in tightening_selections.items():
        values = item.get("values") or []
        display_label = display_field(field, item.get("label"))
        tightening_labels.append(display_label)
        conditions = [
            FilterOperation(
                field=field,
                operator="=",
                value=values[position]["raw_value"],
                unit=values[position].get("unit"),
                action="add",
                source_text=f"用户选择 {values[position]['value']}",
            )
            for position in selected
        ]
        tightening_state.filter_groups.append(
            FilterGroup(
                group_id=f"tighten_{field}",
                conditions=conditions,
                logic="or",
            )
        )
    manifest_for_tightening, _ = load_index(CONDUCTIVITY_INDEX_DIR)
    tightening_preview_count = preview_filter_count(
        manifest_for_tightening,
        tightening_state if tightening_selections else st.session_state.query_schema_v2_state,
    )
    if tightening_selections and tightening_preview_count == 0:
        st.warning(t("no_tighten"))
    if st.button(
        t("tighten_apply"),
        key="tightening_apply_combined",
        disabled=not tightening_selections or not tightening_preview_count,
        use_container_width=True,
    ):
        apply_state_choice(
            tightening_state,
            t("tightening_choice", labels=join_labels(tightening_labels)),
        )

current_state = st.session_state.query_schema_v2_state
if current_state.category:
    manifest_for_custom, _ = load_index(CONDUCTIVITY_INDEX_DIR)
    current_preview = execute_filter_query(manifest_for_custom, current_state)
    current_products = current_preview.products
    custom_options = []
    if current_preview.status == "OK":
        scope_state = current_preview.state
        registry = current_preview.catalog
        custom_options = additional_filter_options(current_preview.scope_products, scope_state, catalog=registry)
    else:
        st.warning("当前筛选含未能应用的条件。")
    from suggested_filters import adjust_suggestion, reference_values, without_suggestion
    for field in current_state.ai_suggested_fields:
        active = next((op for op in current_state.filters if op.field == field), None)
        if active is None:
            continue
        hard_products = execute_filter_query(manifest_for_custom, without_suggestion(current_state, field)).products
        options = reference_values(hard_products)
        if active.value not in options:
            options.insert(0, active.value)
        with st.expander("AI 暂定参考条件" if language != "en" else "AI suggested filter"):
            value = st.selectbox("量程上限（mS/cm）" if language != "en" else "Range upper limit (mS/cm)",
                                 options, index=options.index(active.value), key=f"reference-value-{field}")
            change, remove = st.columns(2)
            if change.button("采用所选值" if language != "en" else "Apply value", key=f"reference-apply-{field}"):
                updated = adjust_suggestion(manifest_for_custom, current_state, field, value)
                if updated is None:
                    st.info("仍保留当前条件；所选值下未确认有候选。")
                else:
                    apply_state_choice(updated, "调整参考量程")
            if remove.button("撤销参考条件" if language != "en" else "Remove suggestion", key=f"reference-remove-{field}"):
                apply_state_choice(without_suggestion(current_state, field), "撤销参考量程")
    if current_products and (current_state.filters or current_state.filter_groups or current_state.temperature_accuracy_request):
        with st.expander("查看全部候选" if language != "en" else "View all candidates"):
            st.dataframe([{
                t("model"): item.get("model_name"),
                ("产品" if language != "en" else "Product"): item.get("product_name"),
                t("order_code"): item.get("order_code"),
            } for item in current_products], use_container_width=True, hide_index=True)

    if len(current_products) > 1 and custom_options:
        option_by_field = {item["field"]: item for item in custom_options}
        with st.expander(t("other"), expanded=False):
            st.markdown(
                f'<div class="parameter-workspace"><div class="parameter-workspace-title">⚙ {t("parameter_workspace")}</div>'
                f'<div class="parameter-workspace-help">{t("parameter_workspace_help")}</div></div>',
                unsafe_allow_html=True,
            )
            selected_fields = st.multiselect(
                t("other_select"),
                options=list(option_by_field),
                format_func=lambda field: display_field(
                    field,
                    registry.get(field, {}).get("label")
                    or option_by_field[field].get("label"),
                ),
                key="custom_filter_fields",
            )
            selected_conditions: dict[str, list[FilterOperation]] = {}
            for field in selected_fields:
                item = option_by_field[field]
                values = item.get("values") or []
                value_labels = [
                    f"{value['value']} ({t('candidate_count', count=value['candidate_count'])})"
                    if language == "en"
                    else f"{value['value']}（{t('candidate_count', count=value['candidate_count'])}）"
                    for value in values
                ]
                selected_positions = st.multiselect(
                    display_field(field, item.get("label")),
                    options=list(range(len(values))),
                    format_func=lambda position, labels=value_labels: labels[position],
                    key=f"custom_filter_values_{field}",
                )
                if selected_positions:
                    selected_conditions[field] = [
                        FilterOperation(
                            field=field,
                            operator="=",
                            value=values[position]["raw_value"],
                            unit=values[position].get("unit"),
                            action="add",
                            source_text=(
                                f"用户选择{display_field(field, item.get('label'))}："
                                f"{values[position]['value']}"
                            ),
                        )
                        for position in selected_positions
                    ]
            preview_state = QueryState(
                ai_suggested_fields=list(current_state.ai_suggested_fields),
                dismissed_ai_suggestions=list(current_state.dismissed_ai_suggestions),
                temperature_accuracy_request=current_state.temperature_accuracy_request,
                category=current_state.category,
                structured_facets=dict(current_state.structured_facets),
                filters=list(current_state.filters),
                filter_groups=list(current_state.filter_groups),
                select_fields=list(current_state.select_fields),
                sort=list(current_state.sort),
                scenario=current_state.scenario,
                search_mode=current_state.search_mode,
                reference_product=(
                    dict(current_state.reference_product)
                    if current_state.reference_product else None
                ),
                limit=current_state.limit,
                scope_state=current_state.scope_state,
                compatibility_warnings=list(current_state.compatibility_warnings),
            )
            selected_field_set = set(selected_conditions)
            preview_state.filter_groups = [
                group
                for group in preview_state.filter_groups
                if group.group_id not in {f"custom_{field}" for field in selected_field_set}
            ]
            preview_state.filter_groups.extend(
                FilterGroup(
                    group_id=f"custom_{field}",
                    conditions=conditions,
                    logic="or",
                )
                for field, conditions in selected_conditions.items()
            )
            preview_count = (
                preview_filter_count(manifest_for_custom, preview_state)
                if selected_conditions
                else len(current_products)
            )
            if selected_conditions and preview_count == 0:
                st.warning(t("no_custom"))
            if st.button(
                t("custom_apply"),
                disabled=not selected_conditions or not preview_count,
                use_container_width=True,
                key="custom_filter_apply",
            ):
                selected_labels = "、".join(
                    display_field(field, option_by_field[field].get("label"))
                    for field in selected_conditions
                )
                apply_state_choice(preview_state, t("custom_choice", labels=selected_labels))

debug = st.session_state.query_schema_v2_debug
product_hits = []
seen_products = set()
for hit in (debug or {}).get("hits") or []:
    product_name = str(hit.get("product_name") or "").strip()
    product_key = hit.get("variant_id") or (product_name, hit.get("order_code"))
    if not product_name or product_key in seen_products:
        continue
    seen_products.add(product_key)
    product_hits.append(hit)

if product_hits:
    total_matching_count = (
        len(current_products)
        if current_state.category
        else len(product_hits)
    )
    visible_product_count = min(len(product_hits), 8)
    count_text = t("result_count", count=total_matching_count)
    if visible_product_count < total_matching_count:
        count_text += f" · {t('shown_count', count=visible_product_count)}"
    st.markdown(
        f'<div class="result-heading"><strong>{t("results")}</strong>'
        f'<span>{count_text}</span></div>',
        unsafe_allow_html=True,
    )
    for row_start in range(0, min(len(product_hits), 8), 2):
        result_columns = st.columns(2, gap="medium")
        for column, item in zip(result_columns, product_hits[row_start : row_start + 2]):
            with column:
                with st.container(border=True):
                    st.markdown(f"### {item.get('product_name')}")
                    model_name = item.get("model_name") or "-"
                    order_code = item.get("order_code") or "-"
                    st.caption(
                        f"{t('model')}: {model_name}  ·  {t('order_code')}: {order_code}"
                    )
                    with st.expander(t("view_details"), expanded=False):
                        st.markdown(format_product_details(item.get("text", "")))

confirm_scope = st.checkbox(
    "Confirm catalog scope for the next question" if language == "en" else "下一条查询先确认目录范围",
    key="confirm_scope_next_query",
)
scope_family = None
if confirm_scope:
    scope_family = st.selectbox(
        t("sensor_type"),
        options=[family for family, config in CATALOG_SCOPE_REGISTRY.items() if config.ready],
        index=None,
        format_func=lambda family: CATALOG_SCOPE_REGISTRY[family].display_label,
    )
question = st.chat_input(t("chat"))
if question:
    with st.chat_message("user"):
        st.caption(t("current_need"))
        st.write(question)
    with st.chat_message("assistant"):
        st.caption(t("ai_summary"))
        try:
            manifest, vectors = load_index(CONDUCTIVITY_INDEX_DIR)
            with st.spinner(t("spinner")):
                result, state, plan, hits = run_authorized_v2_turn(
                    current_identity,
                    question,
                    st.session_state.query_schema_v2_state,
                    manifest,
                    vectors,
                    settings,
                    confirm_scope=confirm_scope,
                    scope_family=scope_family,
                )
                result = localize_answer(result)
            st.session_state.query_schema_v2_state = state
            st.session_state.query_schema_v2_options = {
                "adjustment_options": plan.raw.get("adjustment_options", []),
                "tightening_options": plan.raw.get("tightening_options", []),
            }
            st.session_state.query_schema_v2_debug = {
                "plan": plan.to_dict(),
                "state": state.to_dict(),
                "hits": hits,
            }
            st.session_state.query_schema_v2_pending_scope = plan.raw.get("pending_scope_request")
            st.session_state.query_schema_v2_messages.extend(
                [
                    {"role": "user", "content": question},
                    {"role": "assistant", "content": result},
                ]
            )
            st.write(result)
            try:
                conversation_id = create_conversation(current_identity, question, result)
                st.session_state.query_schema_v2_conversation_ids.append(conversation_id)
            except Exception:
                st.warning(t("save_failed"))
            st.rerun()
        except Exception as exc:
            st.error(str(exc))
