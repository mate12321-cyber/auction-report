from datetime import date, timedelta
from django.conf import settings
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, render
from auctions.models import TargetRegion, AuctionCase
from analysis.services.rights_and_dividend import simulate_dividend_distribution
from analysis.services.roi_calculator import calculate_roi_metrics
from analysis.services.comprehensive_analysis import build_comprehensive_pros_cons


GRADE_FILTER_MAP = {
    'S': ['S'],
    'A': ['S', 'A'],
    'B': ['S', 'A', 'B'],
    'C': ['S', 'A', 'B', 'C'],
}


def _build_filtered_queryset(request):
    """
    다중 지역(TargetRegion 및 lawd_cd 기반), 시도/관할법원, 용도, 최소 유찰횟수, 입지등급,
    위험물건(인수권리·위반건축물·사도) 제외 필터를 처리한다.
    """
    active_lawd_cds = list(TargetRegion.objects.filter(is_active=True).values_list('lawd_cd', flat=True))
    qs = (
        AuctionCase.objects.select_related('property', 'region')
        .prefetch_related('tenants', 'schedules', 'registry_records', 'property__market_prices')
        .exclude(status='SOLD')
    )
    if active_lawd_cds:
        qs = qs.filter(property__lawd_cd__in=active_lawd_cds)

    region_lawd = request.GET.get('lawd_cd', '').strip()
    court_code = request.GET.get('court_code', '').strip()
    sido = request.GET.get('sido', '').strip()
    category = request.GET.get('category', '').strip()
    min_fail = request.GET.get('min_fail', '').strip()
    min_grade = request.GET.get('min_grade', '').strip()
    exclude_risk = request.GET.get('exclude_risk', '') in ('1', 'true', 'on')
    q_text = request.GET.get('q', '').strip()

    if region_lawd:
        qs = qs.filter(property__lawd_cd=region_lawd)
    if court_code:
        qs = qs.filter(region__court_code=court_code)
    if sido:
        qs = qs.filter(property__sido=sido)
    if category:
        qs = qs.filter(category=category)
    if min_fail.isdigit():
        qs = qs.filter(fail_count__gte=int(min_fail))
    if min_grade in GRADE_FILTER_MAP:
        qs = qs.filter(property__location_grade__in=GRADE_FILTER_MAP[min_grade])
    if exclude_risk:
        qs = qs.filter(
            has_assumed_right=False,
            property__is_violated=False,
            property__road_ownership='PUBLIC',
        )
    if q_text:
        qs = qs.filter(
            Q(case_no__icontains=q_text)
            | Q(property__road_addr__icontains=q_text)
            | Q(property__bldg_name__icontains=q_text)
        )

    return qs.order_by('next_auction_date', 'id')


def _build_case_report_context(case: AuctionCase) -> dict:
    prop = case.property
    market_sale = prop.market_prices.filter(trade_type='SALE').first()
    past_cases = (
        AuctionCase.objects.filter(property=prop)
        .exclude(pk=case.pk)
        .prefetch_related('schedules')
        .order_by('-next_auction_date')
    )
    dividend = simulate_dividend_distribution(case, case.min_price)

    # 방 타입별 기본 예상 임대료 초기값 (다가구/근린주택/아파트 현실적 기본값)
    rs = prop.room_summary or {}
    one_cnt = int(rs.get('one_room', 0))
    two_cnt = int(rs.get('two_room', 0))
    three_cnt = int(rs.get('three_room', 0))
    comm_cnt = int(rs.get('commercial', 0))

    default_rents = {
        'one_deposit_man': 1000,
        'one_rent_man': 48,
        'two_deposit_man': 3000,
        'two_rent_man': 75,
        'three_deposit_man': 5000 if prop.building_type != 'APT' else 10000,
        'three_rent_man': 110 if prop.building_type != 'APT' else 210,
        'comm_deposit_man': 5000,
        'comm_rent_man': 220,
    }
    est_deposit = (
        one_cnt * default_rents['one_deposit_man']
        + two_cnt * default_rents['two_deposit_man']
        + three_cnt * default_rents['three_deposit_man']
        + comm_cnt * default_rents['comm_deposit_man']
    ) * 10_000
    est_monthly = (
        one_cnt * default_rents['one_rent_man']
        + two_cnt * default_rents['two_rent_man']
        + three_cnt * default_rents['three_rent_man']
        + comm_cnt * default_rents['comm_rent_man']
    ) * 10_000

    initial_roi = calculate_roi_metrics(
        bid_price=case.min_price,
        assumed_deposit=dividend['total_assumed_amount'],
        ltv_pct=70.0,
        interest_rate_pct=4.5,
        acquisition_tax_pct=1.1 if case.category in ('APT', 'VILLA', 'MULTI_HOUSE') else 4.6,
        extra_costs=8_000_000,
        total_rental_deposit=est_deposit,
        total_monthly_rent=est_monthly,
    )

    # 권리분석 임차인 요약 (세대수, 총 보증금, 총 월세, 대항력 유무)
    tenants_list = list(case.tenants.all())
    senior_count = sum(1 for t in tenants_list if t.is_senior)
    tenant_summary = {
        'count': len(tenants_list),
        'total_deposit': sum(t.deposit for t in tenants_list),
        'total_monthly_rent': sum(t.monthly_rent for t in tenants_list),
        'senior_count': senior_count,
        'has_opposing_power': senior_count > 0,
    }

    # 종합분석 (감정가 적정성, 지형, 건물 노후도/방구성/승강기 장·단점)
    comprehensive_analysis = build_comprehensive_pros_cons(case, prop, market_sale)

    # 네이버 부동산(new.land.naver.com) 매물·호가 다이렉트 딥링크 생성 (건물 최대 확대 줌 19 및 단지번호 직결)
    lat_val = prop.lat or 37.4812
    lng_val = prop.lng or 126.9527
    if case.category == 'APT':
        if prop.naver_land_complex_no:
            naver_land_url = (
                f"https://new.land.naver.com/complexes/{prop.naver_land_complex_no}"
                f"?ms={lat_val},{lng_val},18&a=APT:ABYG:JGC&e=RETAIL"
            )
        else:
            naver_land_url = f"https://new.land.naver.com/complexes?ms={lat_val},{lng_val},19&a=APT:ABYG:JGC&e=RETAIL"
    elif case.category == 'VILLA':
        naver_land_url = f"https://new.land.naver.com/houses?ms={lat_val},{lng_val},19&a=VL:YR&e=RETAIL"
    elif case.category == 'MULTI_HOUSE':
        naver_land_url = f"https://new.land.naver.com/houses?ms={lat_val},{lng_val},19&a=DDDGG:JWJT:HOJT&e=RETAIL"
    else:
        naver_land_url = f"https://new.land.naver.com/offices?ms={lat_val},{lng_val},19&a=SGJT:SG:SMS&e=RETAIL"

    return {
        'case': case,
        'prop': prop,
        'market_sale': market_sale,
        'past_cases': past_cases,
        'tenants': tenants_list,
        'tenant_summary': tenant_summary,
        'comprehensive_analysis': comprehensive_analysis,
        'schedules': case.schedules.all(),
        'registry_records': case.registry_records.all(),
        'dividend': dividend,
        'default_rents': default_rents,
        'initial_roi': initial_roi,
        'ncp_map_client_id': getattr(settings, 'NCP_MAP_CLIENT_ID', ''),
        'naver_land_url': naver_land_url,
    }


def dashboard_index_view(request):
    cases_qs = _build_filtered_queryset(request)
    cases_list = list(cases_qs)

    today = date.today()
    week_end = today + timedelta(days=7)
    this_week_count = sum(1 for c in cases_list if c.next_auction_date and today <= c.next_auction_date <= week_end)

    category_counts = {
        'APT': sum(1 for c in cases_list if c.category == 'APT'),
        'VILLA': sum(1 for c in cases_list if c.category == 'VILLA'),
        'MULTI_HOUSE': sum(1 for c in cases_list if c.category == 'MULTI_HOUSE'),
        'COMMERCIAL_HOUSE': sum(1 for c in cases_list if c.category == 'COMMERCIAL_HOUSE'),
    }
    clean_grade_a_count = sum(
        1
        for c in cases_list
        if not c.has_assumed_right and not c.property.is_violated and c.property.location_grade in ('S', 'A')
    )

    selected_id = request.GET.get('case_id')
    selected_case = None
    if selected_id and selected_id.isdigit():
        selected_case = next((c for c in cases_list if c.id == int(selected_id)), None)
    if selected_case is None and cases_list:
        selected_case = cases_list[0]

    active_regions = TargetRegion.objects.filter(is_active=True).order_by('sido', 'sigungu')

    context = {
        'cases': cases_list,
        'total_count': len(cases_list),
        'this_week_count': this_week_count,
        'clean_grade_a_count': clean_grade_a_count,
        'category_counts': category_counts,
        'active_regions': active_regions,
        'filters': {
            'lawd_cd': request.GET.get('lawd_cd', ''),
            'category': request.GET.get('category', ''),
            'min_fail': request.GET.get('min_fail', ''),
            'min_grade': request.GET.get('min_grade', ''),
            'exclude_risk': request.GET.get('exclude_risk', '') in ('1', 'true', 'on'),
            'q': request.GET.get('q', ''),
        },
        'ncp_map_client_id': getattr(settings, 'NCP_MAP_CLIENT_ID', ''),
    }
    if selected_case:
        context.update(_build_case_report_context(selected_case))

    # HTMX 필터 요청일 경우 좌측 리스트 파셜만 반환 가능
    if request.headers.get('HX-Target') == 'master-case-list-container':
        return render(request, 'dashboard/partials/case_list.html', context)

    return render(request, 'dashboard/index.html', context)


def case_report_partial_view(request, case_id: int):
    """좌측 리스트 클릭 시 페이지 새로고침 없이 우측 1페이지 종합 보고서만 비동기 렌더링(hx-get)"""
    case = get_object_or_404(
        AuctionCase.objects.select_related('property', 'region').prefetch_related(
            'tenants', 'schedules', 'registry_records', 'property__market_prices'
        ),
        pk=case_id,
    )
    context = _build_case_report_context(case)
    return render(request, 'dashboard/partials/report_detail.html', context)
