"""Render approved text and citations with separately labeled, masked reference details."""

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
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)

from app.features.watch_reports.sanitization import safe_text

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
_DETAIL = _style("detail", 9, 14, leftIndent=12, spaceBefore=2)
_DETAIL_TITLE = _style("detail-title", 9, 14, color=_NAVY, bold=True, leftIndent=12, spaceBefore=5, keepWithNext=True)
_AREAS = {"security": "보안", "infrastructure": "인프라", "application": "서비스", "audit": "감사"}
_STATES = {
    "investigating": "조사 중", "mitigating": "조치 중", "resolved": "복구 완료", "closed": "종결", "unknown": "확인 필요",
}
_METRICS = {
    "event_count": "이벤트 수", "request_count": "전체 요청", "http_5xx_count": "5xx 오류",
    "http_5xx_rate": "5xx 오류율", "login_failure_count": "로그인 실패", "login_success_count": "로그인 성공",
}
_MISSING = {
    "unavailable": "근거 제공처에 연결할 수 없어 저장된 요약만 표시합니다.",
    "not_found": "연결된 원본을 찾을 수 없어 저장된 요약만 표시합니다.",
    "not_supported": "이 제공처의 상세 조회는 아직 연결되지 않았습니다.",
}


def _kst(value):
    return value.astimezone(_KST).strftime("%Y-%m-%d %H:%M KST") if value else None


def _detail_fields(kind, detail):
    # Only fields displayed in the report's evidence panel may appear in the PDF.
    if kind == "incident":
        domain, status = detail.get("domain"), detail.get("status")
        return (
            ("제목", detail.get("title")), ("영역", _AREAS.get(domain, domain)),
            ("상태", _STATES.get(status, status)), ("등급", detail.get("severity")),
            ("탐지 시각", _kst(detail.get("detected_at"))), ("영향", detail.get("impact_summary")),
        )
    if kind in ("event", "security_event"):
        category = detail.get("category")
        return (
            ("이벤트", detail.get("event_name")), ("영역", _AREAS.get(category, category)),
            ("발생 시각", _kst(detail.get("timestamp"))), ("수준", detail.get("level")),
            ("결과", detail.get("outcome")), ("결과 대상", detail.get("outcome_subject")),
            ("요약", detail.get("summary")),
        )
    if kind == "metric_aggregate":
        name = detail.get("metric_name")
        value = "확인 불가"
        if detail.get("status") == "available" and detail.get("value") is not None:
            value = f'{detail["value"]:,.2f}'.rstrip("0").rstrip(".") + (detail.get("unit") or "")
        num, den = detail.get("numerator"), detail.get("denominator")
        return (
            ("지표", _METRICS.get(name, name)), ("기준 날짜", detail.get("report_date")), ("값", value),
            ("분자 / 분모", f"{num} / {den}" if num is not None and den is not None else None),
            ("집계 기준", detail.get("method")),
        )
    return ()


def _reference(ref, details_at):
    source = escape(str(ref["source_id"]))
    if ref["source_revision"] is not None:
        source += "  /  " + escape(str(ref["source_revision"]))
    label = escape(ref["ref_label"])
    yield Paragraph(f'<font color="{_NAVY}"><b>{label}</b></font> &nbsp; · &nbsp; {source}', _REF)
    yield Paragraph(escape(ref["masked_excerpt"] or "저장된 발췌문 없음"), _EXCERPT)
    if not details_at:
        return
    if not ref.get("detail"):
        yield Paragraph(_MISSING.get(ref.get("source_status"), "조회 가능한 상세 정보가 없습니다."), _DETAIL)
        return
    yield Paragraph(f"근거 상세  ·  {_kst(details_at)} 조회", _DETAIL_TITLE)
    for field, value in _detail_fields(ref["source_type"], ref["detail"]):
        if value is not None and value != "":
            text = escape(safe_text(str(value)))
            yield Paragraph(f'<font color="{_MUTED}">{field}</font> &nbsp; {text}', _DETAIL)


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
    if appendix:
        story.append(PageBreak())
        if not re.match(r"^#{1,6}\s+별첨", appendix):
            story.append(Paragraph("별첨", _SECTION))
        story.extend(_paragraphs(appendix))
    if citations:
        story.append(PageBreak())
        story.append(Paragraph(f"인용 근거  ·  {len(citations)}건", _SECTION))
        details_at = report.get("details_at")
        if details_at and any(ref.get("detail") for ref in citations):
            story.append(Paragraph("근거 상세는 PDF 생성 시점에 조회한 참고 정보로, 승인 당시와 다를 수 있습니다.", _NOTE))
        for ref in sorted(citations, key=_citation_order):
            story.append(KeepTogether(list(_reference(ref, details_at))))

    doc.build(story, onFirstPage=frame, onLaterPages=frame)
    return output.getvalue()
