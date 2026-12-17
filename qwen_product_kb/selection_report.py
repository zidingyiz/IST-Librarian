"""Export a frozen copy of the visible conversation directly to PDF."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
from html import escape
from io import BytesIO
import json
import os
from pathlib import Path
import re
from uuid import uuid4


LABELS = {
    "zh": {
        "title": "选型问答报告", "created": "导出时间（UTC）",
        "report_id": "报告 ID", "guest_id": "访客 ID",
        "question": "用户提问", "answer": "知识库回答",
        "note": "本报告直接导出点击时本次会话中已有的全部问答，按原有顺序保留内容，不重新分析、总结或翻译。",
    },
    "en": {
        "title": "Selection Conversation Report", "created": "Exported (UTC)",
        "report_id": "Report ID", "guest_id": "Guest ID",
        "question": "User question", "answer": "Knowledge base answer",
        "note": "This report directly exports all existing questions and answers in this session at the time of export, in their original order. Content is not reanalyzed, summarized or translated.",
    },
}


def capture_snapshot(user_id, language, messages):
    if language not in LABELS or not messages or not any(m.get("role") == "assistant" for m in messages):
        raise ValueError("A completed conversation and supported language are required")
    return {
        "messages": deepcopy(messages), "user_id": int(user_id), "language": language,
        "id": uuid4().hex, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def capture_identity_snapshot(identity, conversation_ids, language, messages):
    """Capture an owner-aware snapshot without changing the shared renderer."""
    if language not in LABELS or not messages or not any(m.get("role") == "assistant" for m in messages):
        raise ValueError("A completed conversation and supported language are required")
    ids = tuple(int(value) for value in conversation_ids)
    if not ids:
        raise ValueError("At least one authorized conversation is required")
    return {
        "messages": deepcopy(messages),
        "identity_type": identity.identity_type,
        "identity_id": identity.identity_id,
        "conversation_ids": ids,
        "language": language,
        "id": uuid4().hex,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def conversation_fingerprint(messages):
    return sha256(json.dumps(messages, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def report_sections(snapshot):
    labels = LABELS[snapshot["language"]]
    return [
        (f"{i}. {labels['question'] if message['role'] == 'user' else labels['answer']}", message["content"])
        for i, message in enumerate(snapshot["messages"], 1)
    ]


def _font():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    font_path = os.getenv("REPORT_FONT_PATH", "").strip()
    paths = [font_path] if font_path else [
        "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simsun.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ]
    for path in paths:
        if not Path(path).is_file():
            continue
        name = "ReportCJK_" + sha256(path.encode()).hexdigest()[:12]
        try:
            if name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(name, path, subfontIndex=0))
                pdfmetrics.registerFontFamily(name, normal=name, bold=name, italic=name, boldItalic=name)
            return name
        except Exception:
            continue
    raise RuntimeError("Configure REPORT_FONT_PATH with a Chinese TrueType font (.ttf/.ttc)")


def render_pdf(snapshot, sections):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, LongTable, TableStyle
    font = _font()
    labels = LABELS[snapshot["language"]]
    body = ParagraphStyle("Body", fontName=font, fontSize=9, leading=15, spaceAfter=5,
                          wordWrap="CJK", splitLongWords=True, alignment=TA_LEFT)
    heading = ParagraphStyle("Heading", parent=body, fontSize=13, leading=20, spaceBefore=14,
                             spaceAfter=7, textColor=colors.HexColor("#173B6D"), keepWithNext=True)
    title = ParagraphStyle("Title", parent=heading, fontSize=24, leading=32, spaceAfter=15)
    cell = ParagraphStyle("Cell", parent=body, fontSize=8, leading=12, spaceAfter=0)
    def paragraph(value, style=body):
        # Never evaluate HTML or external resources from a question/model answer.
        safe = escape(str(value)).replace("\n", "<br/>")
        safe = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", safe)
        safe = re.sub(r"`([^`]+)`", r"\1", safe)
        return Paragraph(safe, style)
    def markdown(text):
        items, lines, index = [], str(text).splitlines(), 0
        while index < len(lines):
            line = lines[index]
            if line.strip().startswith("|") and index + 1 < len(lines) and re.fullmatch(r"[\s|:\-]+", lines[index + 1]):
                rows = []
                while index < len(lines) and lines[index].strip().startswith("|"):
                    raw = lines[index]
                    index += 1
                    if re.fullmatch(r"[\s|:\-]+", raw):
                        continue
                    rows.append([part.strip() for part in raw.strip().strip("|").split("|")])
                columns = max(map(len, rows))
                # Very wide tables become labeled records for readable narrow pages.
                if columns > 6:
                    for row in rows[1:]:
                        for n, value in enumerate(row):
                            items.append(paragraph(f"{rows[0][n] if n < len(rows[0]) else n}: {value}"))
                        items.append(Spacer(1, 6))
                else:
                    data = [[paragraph(value, cell) for value in row + [""] * (columns-len(row))] for row in rows]
                    table = LongTable(data, colWidths=[487 / columns] * columns, repeatRows=1, splitInRow=1,
                                      hAlign="LEFT", spaceAfter=9)
                    table.setStyle(TableStyle([
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E0F2FE")),
                        ("GRID", (0, 0), (-1, -1), .3, colors.HexColor("#D6E3ED")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ]))
                    items.append(table)
                continue
            if line.strip():
                if line.startswith("#"):
                    items.append(paragraph(line.lstrip("# "), heading))
                else:
                    items.append(paragraph(line))
            else:
                items.append(Spacer(1, 4))
            index += 1
        return items
    output = BytesIO()
    story = [
        paragraph("iST  /  SENSOR KNOWLEDGE BASE"),
        paragraph(labels["title"], title),
        paragraph(labels["report_id"] + ": " + snapshot["id"]),
    ]
    if snapshot.get("identity_type") == "guest" and snapshot.get("identity_id"):
        # This is a public identity label, never the Guest credential or its hash.
        story.append(paragraph(labels["guest_id"] + ": " + snapshot["identity_id"]))
    story.extend(
        [
            paragraph(labels["created"] + ": " + snapshot["created_at"]),
            paragraph(labels["note"]),
            Spacer(1, 10),
        ]
    )
    for section_title, text in sections:
        story.append(paragraph(section_title, heading))
        story.extend(markdown(text))
    def footer(canvas, doc):
        canvas.setFont(font, 8)
        canvas.setFillColor(colors.HexColor("#667085"))
        canvas.drawString(54, 30, "iST  |  " + snapshot["id"][:12])
        canvas.drawRightString(A4[0] - 54, 30, str(doc.page))
    SimpleDocTemplate(output, pagesize=A4, rightMargin=54, leftMargin=54, topMargin=42,
                      bottomMargin=48, title=labels["title"], author="iST").build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()


def build_report(snapshot):
    return {"snapshot": snapshot, "pdf": render_pdf(snapshot, report_sections(snapshot)),
            "filename": f"selection_report_{snapshot['language']}_{snapshot['id'][:12]}.pdf",
            "fingerprint": conversation_fingerprint(snapshot["messages"])}
