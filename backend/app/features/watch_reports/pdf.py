"""Render only the saved approval package, without reading live logs or remote assets."""

import re
from html import escape
from io import BytesIO
from pathlib import Path
from threading import Lock
from zoneinfo import ZoneInfo

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)

_FONTS = Path(__file__).parent / "fonts"
_NORMAL = "WNNanum"
_BOLD = "WNNanumBold"
_BUILD_LOCK = Lock()
_NAVY = "#1C2752"
_INK = "#202740"
_MUTED = "#59637A"
_LINE = "#D6DCE7"
_KST = ZoneInfo("Asia/Seoul")


def _style(name, size, leading, *, color=_INK, bold=False, **options):
    return ParagraphStyle(
        name, fontName=_BOLD if bold else _NORMAL, fontSize=size, leading=leading,
        textColor=HexColor(color), **options,
    )


_TITLE = _style("title", 19, 28, bold=True, color=_NAVY, spaceAfter=9)
_SECTION = _style("section", 13, 19, bold=True, color=_NAVY, spaceBefore=13, spaceAfter=5, keepWithNext=True)
_BODY = _style("body", 10.5, 17, spaceAfter=4)
_NOTE = _style("note", 9, 14, color=_MUTED, spaceAfter=5)
_REF = _style("reference", 9, 12, color=_MUTED, spaceBefore=6, spaceAfter=1, keepWithNext=True)
_EXCERPT = _style("excerpt", 10, 14)


def _markup(value: str) -> str:
    # Never pass report text to the paragraph parser as HTML, links or image tags.
    escaped = escape(re.sub(r"[\x00-\x08\x0b-\x1f]", "", value), quote=False)
    escaped = re.sub(r"\*\*([^*\n]+)\*\*", r"<b>\1</b>", escaped)
    return re.sub(r"\[(근거-\d+)\]", r'<font color="#344F91"><b>\1</b></font>', escaped)


def _paragraphs(markdown: str):
    for line in markdown.splitlines():
        line = line.strip()
        if not line:
            continue
        heading = re.match(r"^#{1,6}\s+(.+)", line)
        if heading:
            yield Paragraph(_markup(heading[1]), _SECTION)
        else:
            yield Paragraph(_markup(re.sub(r"^[-*]\s+", "• ", line)), _BODY)


def _citation_order(row):
    match = re.fullmatch(r"근거-(\d{1,9})", row["ref_label"])
    return (int(match[1]) if match else float("inf"), row["ref_label"])


def render_approved_pdf(report, citations, document_no: str) -> bytes:
    # ReportLab shares registered TrueType fonts between requests.
    with _BUILD_LOCK:
        if _NORMAL not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(_BOLD, str(_FONTS / "NanumGothic-Bold.ttf")))
            pdfmetrics.registerFont(TTFont(_NORMAL, str(_FONTS / "NanumGothic-Regular.ttf")))
            pdfmetrics.registerFontFamily(_NORMAL, normal=_NORMAL, bold=_BOLD)
        return _build_pdf(report, citations, document_no)


def _build_pdf(report, citations, document_no):
    daily = report["kind"] == "daily"
    kind = "일일 종합 보고서" if daily else "긴급 장애 조치 보고서  /  최종보"
    scope = f"기준일   {report['report_date']}" if daily else f"사건 번호   {report['report_no'].removeprefix('RPT-I-')}"
    approved = report["approved_at"].astimezone(_KST).strftime("%Y-%m-%d %H:%M")
    output = BytesIO()
    doc = SimpleDocTemplate(
        output, pagesize=A4, leftMargin=42, rightMargin=42, topMargin=65, bottomMargin=56,
        title=report["title"], author="와치냥", subject=document_no,
    )

    def frame(canvas, _doc):
        canvas.saveState()
        width, height = A4
        canvas.setFillColor(HexColor(_NAVY))
        canvas.setFont(_BOLD, 11)
        canvas.drawString(48, height - 42, f"와치냥    /    {kind}")
        canvas.setFont(_BOLD, 10)
        canvas.setFillColor(HexColor("#187052"))
        canvas.drawRightString(width - 48, height - 42, "결재 완료")
        canvas.setStrokeColor(HexColor(_LINE))
        canvas.line(48, height - 53, width - 48, height - 53)
        canvas.line(48, 47, width - 48, 47)
        canvas.setFont(_NORMAL, 9)
        canvas.setFillColor(HexColor(_MUTED))
        canvas.drawString(48, 30, document_no)
        canvas.drawRightString(width - 48, 30, f"{canvas.getPageNumber()} 쪽")
        canvas.restoreState()

    story = [
        Paragraph(escape(report["title"]), _TITLE),
        Paragraph(f"{escape(scope)} &nbsp; · &nbsp; 최종 승인 {approved} (KST)", _NOTE),
        Spacer(1, 6),
        HRFlowable(width="100%", thickness=1.3, color=HexColor(_NAVY)),
        *_paragraphs(report["body_markdown"]),
    ]
    appendix = (report["appendix_markdown"] or "").strip()
    if appendix or citations:
        story.append(PageBreak())
    if appendix:
        if not re.match(r"^#{1,6}\s+별첨", appendix):
            story.append(Paragraph("별첨", _SECTION))
        story.extend(_paragraphs(appendix))
    if citations:
        story.append(Paragraph(f"인용 근거  ·  {len(citations)}건", _SECTION))
        for ref in sorted(citations, key=_citation_order):
            source = escape(str(ref["source_id"]))
            if ref["source_revision"] is not None:
                source += "  /  " + escape(str(ref["source_revision"]))
            label = escape(ref["ref_label"])
            story.append(Paragraph(f'<font color="{_NAVY}"><b>{label}</b></font> &nbsp; · &nbsp; {source}', _REF))
            story.append(Paragraph(escape(ref["masked_excerpt"] or "저장된 발췌문 없음"), _EXCERPT))

    doc.build(story, onFirstPage=frame, onLaterPages=frame)
    return output.getvalue()
