import json
from django.http import JsonResponse, HttpResponseBadRequest, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST
from auctions.models import AuctionCase
from analysis.services.rights_and_dividend import (
    simulate_dividend_distribution,
    parse_registry_pdf_and_save,
)
from analysis.services.roi_calculator import calculate_roi_metrics
from analysis.services.court_doc_pdf import COURT_DOC_TITLES, generate_court_document_pdf
from analysis.services.court_original_fetcher import fetch_and_update_court_original


def _parse_int_param(raw_val, default: int = 0) -> int:
    if raw_val is None:
        return default
    cleaned = str(raw_val).replace(',', '').replace('_', '').strip()
    if not cleaned:
        return default
    try:
        return int(float(cleaned))
    except ValueError:
        return default


@require_GET
def simulate_dividend_view(request, case_id: int):
    """
    예상 입찰금액 입력 시 법정 배당순위에 따른 배당 수령자/미수령자 및 인수금을 계산해
    HTMX HTML 파셜 또는 JSON으로 반환한다.
    """
    case = get_object_or_404(
        AuctionCase.objects.select_related('property', 'region').prefetch_related('tenants', 'registry_records'),
        pk=case_id,
    )
    if request.GET.get('bid_price_man') is not None:
        bid_price = _parse_int_param(request.GET.get('bid_price_man'), default=case.min_price // 10_000) * 10_000
    else:
        bid_price = _parse_int_param(request.GET.get('bid_price'), default=case.min_price)
    result = simulate_dividend_distribution(case, bid_price)

    if request.headers.get('HX-Request') or request.GET.get('format') == 'html':
        return render(request, 'dashboard/partials/dividend_table.html', {'case': case, 'dividend': result})
    return JsonResponse(result)


@require_POST
def upload_registry_pdf_view(request, case_id: int):
    """
    드래그 앤 드롭 업로드된 등기부등본 PDF를 PyMuPDF로 파싱하여 RegistryRecord에 적재하고,
    갱신된 권리분석·등기내역·배당시뮬레이션 파셜(또는 JSON)을 즉시 반환한다.
    """
    case = get_object_or_404(
        AuctionCase.objects.select_related('property', 'region').prefetch_related('tenants', 'registry_records'),
        pk=case_id,
    )
    uploaded = request.FILES.get('registry_pdf')
    if not uploaded:
        return HttpResponseBadRequest('등기부등본 PDF 파일(registry_pdf)이 필요합니다.')

    pdf_bytes = uploaded.read()
    records = parse_registry_pdf_and_save(case, pdf_bytes, replace_existing=True)
    case.refresh_from_db()
    bid_price = _parse_int_param(request.POST.get('bid_price'), default=case.min_price)
    dividend = simulate_dividend_distribution(case, bid_price)

    if request.headers.get('HX-Request') or request.POST.get('format') == 'html':
        return render(
            request,
            'dashboard/partials/registry_and_dividend_block.html',
            {
                'case': case,
                'registry_records': case.registry_records.all(),
                'dividend': dividend,
                'upload_count': len(records),
            },
        )

    return JsonResponse(
        {
            'parsed_count': len(records),
            'has_assumed_right': case.has_assumed_right,
            'assumed_deposit': case.assumed_deposit,
            'risk_flags': case.risk_flags,
            'dividend': dividend,
        }
    )


@require_POST
def simulate_roi_api_view(request, case_id: int):
    case = get_object_or_404(AuctionCase, pk=case_id)
    try:
        payload = json.loads(request.body.decode('utf-8')) if request.body else {}
    except json.JSONDecodeError:
        payload = request.POST.dict()

    bid_price = _parse_int_param(payload.get('bid_price'), default=case.min_price)
    div_res = simulate_dividend_distribution(case, bid_price)
    metrics = calculate_roi_metrics(
        bid_price=bid_price,
        assumed_deposit=div_res['total_assumed_amount'],
        ltv_pct=float(payload.get('ltv_pct', 70.0)),
        interest_rate_pct=float(payload.get('interest_rate_pct', 4.5)),
        acquisition_tax_pct=float(payload.get('acquisition_tax_pct', 1.1)),
        extra_costs=_parse_int_param(payload.get('extra_costs'), default=8_000_000),
        total_rental_deposit=_parse_int_param(payload.get('total_rental_deposit'), default=0),
        total_monthly_rent=_parse_int_param(payload.get('total_monthly_rent'), default=0),
    )
    return JsonResponse(metrics)


@require_GET
def court_document_pdf_view(request, case_id: int, doc_type: str):
    """감정평가서/물건명세서/현황조사서/송달내역 수집 데이터 기반 표준 양식 PDF 열람"""
    if doc_type not in COURT_DOC_TITLES:
        return HttpResponseBadRequest('지원하지 않는 문서 유형입니다.')

    case = get_object_or_404(
        AuctionCase.objects.select_related('property', 'region').prefetch_related(
            'tenants', 'schedules', 'registry_records'
        ),
        pk=case_id,
    )
    pdf_bytes = generate_court_document_pdf(case, doc_type)
    filename = f"{case.case_no}_{doc_type}.pdf"
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    return response


@require_POST
def fetch_court_original_view(request, case_id: int):
    """단일 사건에 대해 대법원 법원경매정보(/pgj/*) 실시간 상세·문건 내역을 온디맨드로 가져온다."""
    case = get_object_or_404(
        AuctionCase.objects.select_related('property', 'region'),
        pk=case_id,
    )
    meta = fetch_and_update_court_original(case)
    if request.headers.get('HX-Request'):
        resp = HttpResponse('')
        resp['HX-Trigger'] = json.dumps(
            {
                'courtOriginalSynced': {
                    'caseId': case.id,
                    'reportUrl': reverse('dashboard:case_report_partial', args=[case.id]),
                }
            }
        )
        return resp
    return JsonResponse(meta)
