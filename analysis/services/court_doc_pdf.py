from datetime import datetime
import logging
import fitz
from django.template.loader import render_to_string
from auctions.models import AuctionCase

from analysis.services.court_original_fetcher import get_saved_original_pdf_path

logger = logging.getLogger(__name__)

COURT_DOC_TITLES = {
    'appraisal': '감 정 평 가 서',
    'spec': '매 각 물 건 명 세 서',
    'survey': '부 동 산 현 황 조 사 서',
    'delivery': '사 건 문 건 · 송 달 내 역',
}


def render_court_document_html(case: AuctionCase, doc_type: str) -> str:
    if doc_type not in COURT_DOC_TITLES:
        raise ValueError(f'Unsupported court doc_type: {doc_type}')

    context = {
        'case': case,
        'prop': case.property,
        'doc_type': doc_type,
        'doc_title': COURT_DOC_TITLES[doc_type],
        'tenants': case.tenants.all(),
        'schedules': case.schedules.all(),
        'registry_records': case.registry_records.all(),
        'generated_at': datetime.now().strftime('%Y-%m-%d %H:%M'),
    }
    return render_to_string('analysis/court_doc_pdf.html', context)


def _fallback_fitz_pdf(case: AuctionCase, doc_type: str) -> bytes:
    """Playwright Chromium 미설치 환경용 PyMuPDF 최소 PDF Fallback"""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    title = COURT_DOC_TITLES.get(doc_type, doc_type)
    lines = [
        f"{case.region.court_name} - {title}",
        f"Case No: {case.case_no} (Item {case.item_no})",
        f"Address: {case.property.road_addr}",
        f"Appraisal: {case.appraisal_price:,} KRW / Min Price: {case.min_price:,} KRW",
        f"Survey: {case.survey_summary[:200]}",
    ]
    y = 60
    for line in lines:
        page.insert_text((45, y), line, fontsize=11)
        y += 22
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def generate_court_document_pdf(case: AuctionCase, doc_type: str) -> bytes:
    """저장된 법원 원본 PDF가 있으면 우선 반환하고, 없으면 수집된 경매 데이터를 법원 표준 양식 HTML로 렌더링해 A4 PDF로 변환한다."""
    orig_path = get_saved_original_pdf_path(case.id, doc_type, case=case)
    if orig_path.exists() and orig_path.is_file():
        return orig_path.read_bytes()

    html_str = render_court_document_html(case, doc_type)

    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.set_content(html_str, wait_until='load')
                pdf_bytes = page.pdf(format='A4', print_background=True)
                return pdf_bytes
            finally:
                browser.close()
    except Exception as exc:
        logger.warning('Playwright PDF 변환 실패 -> PyMuPDF Fallback 사용 (%s): %s', doc_type, exc)
        return _fallback_fitz_pdf(case, doc_type)
