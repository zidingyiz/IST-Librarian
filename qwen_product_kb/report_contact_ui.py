"""Bilingual report/contact controls for the authenticated V2 page."""
from __future__ import annotations

import streamlit as st

from auth.conversation_delivery import (
    export_conversation_report,
    send_conversation_report_email,
)
from contact_service import ContactError, MailSettings, validate_contact
from selection_report import conversation_fingerprint


TEXT = {
    "zh": {
        "export": "导出报告", "contact": "寻求技术支持？", "contact_hover": "发送当前问答给技术支持", "download": "下载 PDF",
        "generate": "导出当前问答", "update": "更新为当前问答报告", "generating": "正在将当前问答排版为 PDF…",
        "empty": "请先完成至少一轮问答，再生成选型报告。", "ready": "报告已生成，可下载或通过联系我们提交。",
        "failed": "报告导出失败，未替换已有报告。请检查 PDF 依赖和中文字体配置后重试。",
        "name": "用户姓名", "organization": "单位", "email": "联系邮箱", "phone": "手机号码（选填）", "content": "咨询内容（选填）",
        "attachment": "附件", "time": "生成时间（UTC）", "submit": "提交咨询", "sending": "正在提交咨询…",
        "intro": "请输入收件邮箱。提交后，表单内容和下方 PDF 将发送至该地址。",
        "required": "姓名、单位、联系邮箱和选型报告为必填项。",
        "stale": "此报告包含较早的问答快照。可以保留这份报告提交，也可以先更新。",
        "language_mismatch": "现有报告与当前语言不同，请先生成当前语言的报告。",
        "unconfigured": "官方邮件服务暂未配置，请先下载报告；管理员配置邮件服务后即可提交咨询。",
        "invalid_fields": "请填写姓名和单位，并检查内容长度。", "invalid_email": "请输入有效的联系邮箱地址。",
        "invalid_report": "报告无效或超过 15 MB，请重新生成较小的报告。",
        "send_failed": "咨询未发送成功。信息和报告已保留，请稍后重试或联系管理员。",
        "delivery_unknown": "邮件提交状态暂无法确认，请联系管理员核实。系统已阻止重复发送同一咨询。",
        "rate_limit": "提交较频繁，请至少间隔 60 秒后重试。",
        "sent": "报告邮件已发送。", "already_sent": "这份报告邮件已发送，无需重复发送。",
        "close": "关闭", "report_language": "报告语言", "report_help": "直接导出本次会话截至点击时的全部问答，保留页面原文，不调用模型。",
    },
    "en": {
        "export": "Export Report", "contact": "Need technical support?", "contact_hover": "Send this Q&A to technical support", "download": "Download PDF",
        "generate": "Export current conversation", "update": "Update report to current conversation", "generating": "Formatting the current conversation as a PDF…",
        "empty": "Complete at least one question and answer before generating a report.", "ready": "Your report is ready to download or attach to an inquiry.",
        "failed": "Report export failed. Any existing report is preserved. Check the PDF dependency and Chinese font configuration and retry.",
        "name": "Name", "organization": "Organization", "email": "Contact email", "phone": "Phone number (optional)", "content": "Inquiry (optional)",
        "attachment": "Attachment", "time": "Created (UTC)", "submit": "Submit inquiry", "sending": "Submitting your inquiry…",
        "intro": "Enter the destination email. This form and the PDF shown below will be sent to that address.",
        "required": "Name, organization, contact email and a selection report are required.",
        "stale": "This report contains an earlier conversation snapshot. You can submit it as shown or update it first.",
        "language_mismatch": "The existing report uses a different language. Generate a report in the current language first.",
        "unconfigured": "The official mail service is not configured yet. You can download your report; inquiries will become available after an administrator configures email.",
        "invalid_fields": "Enter your name and organization and check the content length.", "invalid_email": "Enter a valid contact email address.",
        "invalid_report": "The report is invalid or exceeds 15 MB. Generate a smaller report.",
        "send_failed": "Your inquiry could not be sent. Your details and report have been retained. Retry later or contact an administrator.",
        "delivery_unknown": "The submission status is uncertain. Contact an administrator to verify it. Duplicate sending of this inquiry has been blocked.",
        "rate_limit": "Please wait at least 60 seconds between submissions.",
        "sent": "The report email was sent.", "already_sent": "This report email was already sent and was not sent again.",
        "close": "Close", "report_language": "Report language", "report_help": "Directly export all questions and answers in this session at click time, preserving their original text without calling a model.",
    },
}


def render_report_controls(identity, conversation_ids, language):
    """Read the completed conversation only; no catalog or model requests."""
    text = TEXT[language]
    owner_key = (identity.identity_type, identity.identity_id)
    if st.session_state.get("report_owner") != owner_key:
        reset_report_state()
        st.session_state.report_owner = owner_key

    def generate():
        try:
            with st.spinner(text["generating"]):
                report = export_conversation_report(identity, conversation_ids, language)
            st.session_state.selection_report = report
            st.session_state.pop("contact_result", None)
            st.success(text["ready"])
            return True
        except Exception:
            st.error(text["failed"])
            return False

    def report_details():
        report = st.session_state.get("selection_report")
        if not report:
            return None
        snapshot = report["snapshot"]
        st.caption(f"{text['attachment']}: {report['filename']}")
        st.caption(f"{text['time']}: {snapshot['created_at']}")
        st.caption(f"{text['report_language']}: {'中文' if snapshot['language'] == 'zh' else 'English'}")
        st.download_button(text["download"], report["pdf"], file_name=report["filename"], mime="application/pdf", key="report_pdf_download")
        if snapshot["language"] != language:
            st.warning(text["language_mismatch"])
        messages = st.session_state.get("query_schema_v2_messages", [])
        if conversation_fingerprint(messages) != report["fingerprint"]:
            st.info(text["stale"])
        return report

    has_conversation = any(m.get("role") == "assistant" for m in st.session_state.get("query_schema_v2_messages", []))

    def dismiss_dialog():
        st.session_state.pop("report_panel", None)

    @st.dialog(text["export"], width="large", on_dismiss=dismiss_dialog)
    def export_dialog():
        st.caption(text["report_help"])
        report_details()
        if not has_conversation:
            st.info(text["empty"])
        elif st.button(text["update"] if st.session_state.get("selection_report") else text["generate"], key="report_regenerate"):
            if generate():
                st.session_state.report_panel = "export"
                st.rerun()

    @st.dialog(text["contact"], width="large", on_dismiss=dismiss_dialog)
    def contact_dialog():
        st.write(text["intro"])
        st.caption(text["required"])
        report = report_details()
        if not has_conversation:
            st.info(text["empty"])
        elif st.button(text["update"] if report else text["generate"], key="contact_generate_report"):
            if generate():
                st.session_state.report_panel = "contact"
                st.rerun()
        try:
            config = MailSettings.from_env()
        except ContactError:
            config = None
            st.info(text["unconfigured"])
        compatible = report is not None and report["snapshot"]["language"] == language
        with st.form("contact_form", clear_on_submit=False):
            name = st.text_input(text["name"], max_chars=100, key="contact_name")
            organization = st.text_input(text["organization"], max_chars=200, key="contact_organization")
            email = st.text_input(text["email"], max_chars=254, key="contact_email")
            phone = st.text_input(text["phone"], max_chars=50, key="contact_phone")
            content = st.text_area(text["content"], max_chars=5000, key="contact_content")
            submitted = st.form_submit_button(text["submit"], disabled=not (compatible and config), type="primary")
        if submitted:
            try:
                values = validate_contact(name, organization, email, content, phone)
                with st.spinner(text["sending"]):
                    result, delivered_report = send_conversation_report_email(
                        identity, conversation_ids, values, language, config
                    )
                    st.session_state.selection_report = delivered_report
                st.success(text[result])
            except ContactError as exc:
                st.error(text.get(str(exc), text["send_failed"]))
            except Exception:
                st.error(text["delivery_unknown"])

    button_css = """<style>
        .st-key-report_export_entry button {border-color:#7DD3FC; color:#075985; border-radius:24px; min-height:48px;}

        .st-key-contact_entry {position:fixed !important;top:78px !important;right:24px !important;
          z-index:9999 !important;width:auto !important;min-width:0 !important;display:flex !important;
          justify-content:flex-end !important;align-items:center !important;overflow:visible !important;}

        .st-key-contact_entry button {position:relative !important;display:inline-flex !important;align-items:center !important;
          justify-content:flex-start !important;gap:8px !important;width:170px !important;min-width:170px !important;
          height:48px !important;min-height:48px !important;padding:0 16px !important;background:#E0F5FE !important;
          color:#075985 !important;border:1px solid #7DD3FC !important;border-radius:999px !important;
          white-space:nowrap !important;overflow:hidden !important;cursor:pointer !important;
          transition:width .32s cubic-bezier(.2,.8,.2,1),min-width .32s cubic-bezier(.2,.8,.2,1),
          background-color .2s ease,border-color .2s ease,box-shadow .2s ease,transform .2s ease !important;}
        .st-key-contact_entry button p {display:block !important;margin:0 !important;padding:0 !important;color:#075985 !important;
          font-size:14px !important;font-weight:600 !important;line-height:1 !important;white-space:nowrap !important;flex-shrink:0 !important;}
        .st-key-contact_entry button span[data-testid="stIconMaterial"] {position:static !important;transform:none !important;
          margin:0 !important;padding:0 !important;color:#0284C7 !important;line-height:1 !important;flex-shrink:0 !important;
          transition:transform .2s ease !important;}
        .st-key-contact_entry button::after {content:" · __CONTACT_HOVER__";display:inline-block;max-width:0;margin-left:0;
          overflow:hidden;opacity:0;color:#0C4A6E;font-size:14px;font-weight:400;white-space:nowrap;flex-shrink:0;
          transition:max-width .3s cubic-bezier(.2,.8,.2,1),opacity .16s ease,margin-left .3s ease;}
        .st-key-contact_entry button:hover {width:390px !important;min-width:390px !important;background:#F0F9FF !important;
          border-color:#38BDF8 !important;box-shadow:0 5px 16px rgba(14,165,233,.15) !important;transform:translateY(-1px);}
        .st-key-contact_entry button:hover::after {max-width:270px;opacity:1;margin-left:2px;}
        .st-key-contact_entry button:hover span[data-testid="stIconMaterial"] {transform:translateY(-1px) rotate(-3deg) !important;}
        .st-key-contact_entry button:focus-visible {outline:3px solid #7DD3FC !important;outline-offset:3px !important;}
        @media (hover:none) {.st-key-contact_entry button:hover {width:170px !important;min-width:170px !important;transform:none !important;}
          .st-key-contact_entry button:hover::after {max-width:0;opacity:0;margin-left:0;}}
    </style>"""
    st.markdown(button_css.replace("__CONTACT_HOVER__", text["contact_hover"]), unsafe_allow_html=True)
    left, right = st.columns([3, 1])
    with left:
        if st.button(text["export"], key="report_export_entry", help=text["report_help"], icon=":material/download:"):
            st.session_state.report_panel = "export"
            if has_conversation:
                generate()
    with right:
        if st.button(text["contact"], key="contact_entry", help=text["contact"], icon=":material/mail:"):
            st.session_state.report_panel = "contact"
    # Dialog reruns are isolated. Preserve the chosen panel across full reruns after generation.
    panel = st.session_state.get("report_panel")
    if panel == "export":
        export_dialog()
    elif panel == "contact":
        contact_dialog()


def reset_report_state():
    for key in list(st.session_state):
        if key.startswith("contact_") or key in {"selection_report", "report_panel", "report_owner"}:
            del st.session_state[key]
