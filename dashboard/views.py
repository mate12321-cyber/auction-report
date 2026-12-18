import re
from datetime import date, timedelta
from urllib.parse import quote
import httpx
from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, FloatField, Q
from django.db.models.functions import Cast, NullIf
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

PRICE_RANGE_MAP = {
    'under_1': (None, 100_000_000),
    '1_3': (100_000_000, 300_000_000),
    '3_5': (300_000_000, 500_000_000),
    '5_10': (500_000_000, 1_000_000_000),
    'over_10': (1_000_000_000, None),
}


def _parse_eok_to_won(raw_value: str) -> int | None:
    """억 단위 문자열(예: '1.5', '3')을 원 단위 정수로 변환한다."""
    val = (raw_value or '').strip()
    if not val:
        return None
    try:
        parsed = float(val)
    except ValueError:
        return None
    if parsed < 0:
        return None
    return int(round(parsed * 100_000_000))


def _resolve_selected_lawd_cd(request, active_lawd_cds: list[str]) -> str:
    """활성 지역 중 반드시 단일 지역(lawd_cd) 하나만 선택되도록 보정한다."""
    if not active_lawd_cds:
        return ''
    req_lawd = request.GET.get('lawd_cd', '').strip()
    if req_lawd in active_lawd_cds:
        return req_lawd
    case_id = request.GET.get('case_id', '').strip()
    if case_id.isdigit():
        case_lawd = (
            AuctionCase.objects.filter(id=int(case_id))
            .values_list('property__lawd_cd', flat=True)
            .first()
        )
        if case_lawd in active_lawd_cds:
            return case_lawd
    return active_lawd_cds[0]


def _build_filtered_queryset(request, selected_lawd_cd: str | None = None):
    """
    단일 선택 지역(TargetRegion 및 lawd_cd 기반), 시도/관할법원, 용도, 최소 유찰횟수, 입지등급,
    위험물건(인수권리·위반건축물·사도) 제외 필터를 처리한다.
    """
    active_lawd_cds = list(
        TargetRegion.objects.filter(is_active=True)
        .order_by('sido', 'sigungu')
        .values_list('lawd_cd', flat=True)
    )
    qs = (
        AuctionCase.objects.select_related('property', 'region')
        .prefetch_related('tenants', 'schedules', 'registry_records', 'property__market_prices')
        .exclude(status='SOLD')
    )
    if active_lawd_cds:
        qs = qs.filter(property__lawd_cd__in=active_lawd_cds)

    region_lawd = (
        selected_lawd_cd
        if selected_lawd_cd is not None
        else _resolve_selected_lawd_cd(request, active_lawd_cds)
    )
    court_code = request.GET.get('court_code', '').strip()
    sido = request.GET.get('sido', '').strip()
    category_list = [c.strip() for c in request.GET.getlist('category') if c.strip()]
    fail_list = [f.strip() for f in request.GET.getlist('fail') if f.strip()]
    min_fail = request.GET.get('min_fail', '').strip()
    grade_list = [g.strip() for g in request.GET.getlist('grade') if g.strip()]
    min_grade = request.GET.get('min_grade', '').strip()
    price_range = request.GET.get('price_range', '').strip()
    price_min_raw = request.GET.get('price_min', '').strip()
    price_max_raw = request.GET.get('price_max', '').strip()
    only_risk = request.GET.get('only_risk', '') in ('1', 'true', 'on')
    risk_mode = request.GET.get('risk_mode', '').strip()
    q_text = request.GET.get('q', '').strip()

    if region_lawd:
        qs = qs.filter(property__lawd_cd=region_lawd)
    if court_code:
        qs = qs.filter(region__court_code=court_code)
    if sido:
        qs = qs.filter(property__sido=sido)
    if category_list:
        qs = qs.filter(category__in=category_list)
    if fail_list:
        fail_q = Q()
        for f_val in fail_list:
            if f_val == '3+':
                fail_q |= Q(fail_count__gte=3)
            elif f_val.isdigit():
                fail_q |= Q(fail_count=int(f_val))
        if fail_q:
            qs = qs.filter(fail_q)
    elif min_fail.isdigit():
        qs = qs.filter(fail_count__gte=int(min_fail))
    if grade_list:
        qs = qs.filter(property__location_grade__in=grade_list)
    elif min_grade in GRADE_FILTER_MAP:
        qs = qs.filter(property__location_grade__in=GRADE_FILTER_MAP[min_grade])
    if price_range in PRICE_RANGE_MAP:
        p_min, p_max = PRICE_RANGE_MAP[price_range]
        if p_min is not None:
            qs = qs.filter(min_price__gte=p_min)
        if p_max is not None:
            qs = qs.filter(min_price__lte=p_max)
    elif price_range == 'custom' or (not price_range and (price_min_raw or price_max_raw)):
        p_min = _parse_eok_to_won(price_min_raw)
        p_max = _parse_eok_to_won(price_max_raw)
        if p_min is not None and p_max is not None and p_min > p_max:
            p_min, p_max = p_max, p_min
        if p_min is not None:
            qs = qs.filter(min_price__gte=p_min)
        if p_max is not None:
            qs = qs.filter(min_price__lte=p_max)
    if risk_mode != 'all':
        if only_risk:
            qs = qs.filter(
                Q(has_assumed_right=True)
                | Q(property__is_violated=True)
                | ~Q(property__road_ownership='PUBLIC')
                | ~Q(risk_flags=[])
            )
        else:
            qs = qs.filter(
                has_assumed_right=False,
                property__is_violated=False,
                property__road_ownership='PUBLIC',
                risk_flags=[],
            )
    if q_text:
        qs = qs.filter(
            Q(case_no__icontains=q_text)
            | Q(property__road_addr__icontains=q_text)
            | Q(property__bldg_name__icontains=q_text)
        )

    sort_by = request.GET.get('sort', '').strip()
    if sort_by == 'price_asc':
        return qs.order_by('min_price', 'next_auction_date', 'id')
    if sort_by == 'ratio_asc':
        return qs.annotate(
            calc_ratio=Cast('min_price', FloatField()) / NullIf(Cast('appraisal_price', FloatField()), 0.0)
        ).order_by('calc_ratio', 'next_auction_date', 'id')
    if sort_by == 'fail_desc':
        return qs.order_by('-fail_count', 'next_auction_date', 'id')
    if sort_by == 'grade_desc':
        return qs.order_by('-property__location_total_score', 'next_auction_date', 'id')

    return qs.order_by('next_auction_date', 'id')


def _normalize_complex_name(name: str) -> str:
    s = (name or '').lower()
    s = s.replace('에스씨', 'sc').replace('이편한세상', 'e편한세상')
    s = re.sub(r'(아파트|단지내상가|단지|주상복합|\s+)', '', s)
    return s


def _resolve_naver_land_complex_no(prop) -> str:
    """네이버 부동산 단지번호가 비어 있는 아파트에 대해 좌표 반경 내 단지를 조회해 매핑한다."""
    if prop.naver_land_complex_no:
        return prop.naver_land_complex_no
    if not (prop.lat and prop.lng):
        return ''
    miss_key = f"naver_land_miss:{prop.unique_addr_hash}"
    if cache.get(miss_key):
        return ''
    try:
        lat, lng = float(prop.lat), float(prop.lng)
        resp = httpx.get(
            'https://m.land.naver.com/cluster/ajax/complexList',
            headers={'User-Agent': 'Mozilla/5.0'},
            params={
                'rletTpCd': 'APT:ABYG:JGC',
                'tradTpCd': 'A1:B1:B2',
                'z': '17',
                'lat': f'{lat:.6f}',
                'lon': f'{lng:.6f}',
                'btm': f'{lat - 0.004:.6f}',
                'lft': f'{lng - 0.005:.6f}',
                'top': f'{lat + 0.004:.6f}',
                'rgt': f'{lng + 0.005:.6f}',
            },
            timeout=2.0,
        )
        if resp.status_code != 200:
            return ''
        items = resp.json().get('result') or []
        if not items:
            cache.set(miss_key, True, 60 * 60 * 24 * 7)
            return ''
        target_norm = _normalize_complex_name(prop.bldg_name)
        matched = None
        if target_norm:
            for item in items:
                cand_norm = _normalize_complex_name(item.get('hscpNm') or '')
                if cand_norm and (cand_norm in target_norm or target_norm in cand_norm):
                    matched = str(item.get('hscpNo') or '').strip()
                    break
        if not matched and len(items) == 1:
            matched = str(items[0].get('hscpNo') or '').strip()
        if matched:
            prop.naver_land_complex_no = matched
            prop.save(update_fields=['naver_land_complex_no'])
            return matched
        cache.set(miss_key, True, 60 * 60 * 24 * 7)
    except Exception:
        pass
    return ''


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

    # 주소에서 호수/층/동 부가표기를 제거해 네이버 지도·부동산 검색에 최적화된 지번/도로명 주소 추출
    raw_addr = (prop.road_addr or prop.jibun_addr or '').strip()
    m_addr = re.match(r'^(.+?(?:로|길|동|읍|면|리|가)\s+(?:산\s*)?\d+(?:-\d+)?)(?=\s|$)', raw_addr)
    if m_addr:
        clean_search_addr = m_addr.group(1).strip()
    else:
        clean_search_addr = re.sub(r'\s+(?:[가-힣A-Za-z0-9]+동\s*)?(?:지하|지)?\d+층.*$', '', raw_addr).strip()
        clean_search_addr = re.sub(r'\s+\d+호.*$', '', clean_search_addr).strip()

    # 네이버 부동산 매물·호가 다이렉트 딥링크 생성
    # - 아파트 단지번호가 있으면 단지 상세 직결
    # - 그 외는 건물명/도로명 검색 실패("검색결과가 없습니다") 방지를 위해 정확한 좌표 지도(줌 19)로 직결
    lat_val = prop.lat or 37.4812
    lng_val = prop.lng or 126.9527
    if case.category == 'APT':
        complex_no = prop.naver_land_complex_no or _resolve_naver_land_complex_no(prop)
        if complex_no:
            naver_land_url = f"https://fin.land.naver.com/complexes/{complex_no}"
        elif '상가' in (prop.bldg_name or ''):
            naver_land_url = f"https://m.land.naver.com/map/{lat_val}:{lng_val}:19/APT:ABYG:JGC:SG:SMS/A1:B1:B2"
        else:
            naver_land_url = f"https://m.land.naver.com/map/{lat_val}:{lng_val}:19/APT:ABYG:JGC/A1:B1:B2"
    elif case.category == 'VILLA':
        naver_land_url = f"https://m.land.naver.com/map/{lat_val}:{lng_val}:19/VL:YR/A1:B1:B2"
    elif case.category == 'MULTI_HOUSE':
        naver_land_url = f"https://m.land.naver.com/map/{lat_val}:{lng_val}:19/DDDGG:JWJT:HOJT/A1:B1:B2"
    else:
        naver_land_url = f"https://m.land.naver.com/map/{lat_val}:{lng_val}:19/SGJT:SG:SMS/A1:B1:B2"

    sibling_cases = list(
        AuctionCase.objects.filter(region=case.region, case_no=case.case_no)
        .select_related('property')
        .order_by('item_no', 'id')
    )
    prev_sibling = None
    next_sibling = None
    for idx, sib in enumerate(sibling_cases):
        if sib.id == case.id:
            if idx > 0:
                prev_sibling = sibling_cases[idx - 1]
            if idx + 1 < len(sibling_cases):
                next_sibling = sibling_cases[idx + 1]
            break

    # 현실적인 생활권 거리 기준에 맞춘 인접 편의시설(POI) 필터링
    poi_raw = prop.poi_summary or {}
    poi_rules = [
        ('school', '🏫', '초등학교', '', 600, 1200),
        ('mart', '🛒', '마트', '', 800, 1500),
        ('market', '🏪', '전통시장', '', 800, 1500),
        ('convenience', '🏪', '편의점', '편의점 ', 500, 800),
        ('bus_stop', '🚌', '버스정류장', '', 300, 600),
    ]
    nearby_pois = []
    map_pois = []

    subway_info = poi_raw.get('subway')
    if isinstance(subway_info, dict) and subway_info.get('lat') and subway_info.get('lng'):
        sw_dist = int(subway_info.get('distance_m') or prop.subway_distance_m or 0)
        sw_walk = int(subway_info.get('walk_min') or prop.subway_walk_min or 0)
        sw_dist_str = f"{sw_dist}m" if sw_dist < 1000 else f"{sw_dist / 1000.0:.1f}km"
        map_pois.append({
            'key': 'subway',
            'category': '지하철역',
            'icon': '🚇',
            'name': (subway_info.get('name') or prop.nearest_subway_name or '').strip(),
            'dist_str': f"{sw_dist_str} (도보 {sw_walk}분)" if sw_walk else sw_dist_str,
            'lat': float(subway_info['lat']),
            'lng': float(subway_info['lng']),
        })

    for key, icon, category_label, prefix, safe_limit, max_limit in poi_rules:
        info = poi_raw.get(key)
        if not isinstance(info, dict):
            continue
        dist_m = info.get('distance_m')
        name = (info.get('name') or '').strip()
        if not name or dist_m is None:
            continue
        dist_int = int(dist_m)
        if dist_int > max_limit:
            continue
        dist_str = f"{dist_int}m" if dist_int < 1000 else f"{dist_int / 1000.0:.1f}km"
        tone = 'safe' if dist_int <= safe_limit else 'info'
        label = f"{prefix}{name}"
        if key == 'convenience' and dist_int <= 500 and info.get('score'):
            extra = f" · {info['score']}점"
        else:
            extra = ''
        nearby_pois.append({
            'key': key,
            'icon': icon,
            'label': label,
            'dist_str': dist_str,
            'extra': extra,
            'tone': tone,
            'distance_m': dist_int,
        })
        if info.get('lat') and info.get('lng'):
            map_pois.append({
                'key': key,
                'category': category_label,
                'icon': icon,
                'name': name,
                'dist_str': dist_str,
                'lat': float(info['lat']),
                'lng': float(info['lng']),
            })

    nearby_keys = {item['key'] for item in nearby_pois}
    poi_tags = []
    for raw_tag in (poi_raw.get('tags') or []):
        tag_str = str(raw_tag)
        if '버스정류장' in tag_str:
            tag_key = 'bus_stop'
        elif '편의점' in tag_str:
            tag_key = 'convenience'
        elif '초·중교' in tag_str:
            tag_key = 'school'
        elif '대형마트' in tag_str:
            tag_key = 'mart'
        elif '전통시장' in tag_str:
            tag_key = 'market'
        elif '역세권' in tag_str or '도보' in tag_str:
            tag_key = 'subway'
        else:
            tag_key = ''
        if tag_key and tag_key in nearby_keys:
            continue
        poi_tags.append({'text': tag_str, 'key': tag_key})

    subway_dist = int(prop.subway_distance_m or 0)
    subway_walk = int(prop.subway_walk_min or 0)
    if subway_dist <= 1350:
        subway_access_desc = f"도보 {subway_walk}분 ({subway_dist}m)"
    elif subway_dist <= 3000:
        subway_access_desc = f"{subway_dist / 1000.0:.1f}km (도보 약 {subway_walk}분 · 차량 5~10분)"
    else:
        subway_access_desc = f"비역세권 · {subway_dist / 1000.0:.1f}km (차량 이동)"

    return {
        'case': case,
        'prop': prop,
        'sibling_cases': sibling_cases,
        'prev_sibling': prev_sibling,
        'next_sibling': next_sibling,
        'market_sale': market_sale,
        'past_cases': past_cases,
        'tenants': tenants_list,
        'tenant_summary': tenant_summary,
        'comprehensive_analysis': comprehensive_analysis,
        'nearby_pois': nearby_pois,
        'poi_tags': poi_tags,
        'map_pois': map_pois,
        'subway_access_desc': subway_access_desc,
        'schedules': case.schedules.all(),
        'registry_records': case.registry_records.all(),
        'dividend': dividend,
        'default_rents': default_rents,
        'initial_roi': initial_roi,
        'ncp_map_client_id': getattr(settings, 'NCP_MAP_CLIENT_ID', ''),
        'naver_land_url': naver_land_url,
        'clean_search_addr': clean_search_addr,
    }


def _group_cases_by_case_no(cases_list: list[AuctionCase], selected_case: AuctionCase | None = None) -> list[dict]:
    """동일 (region_id, case_no) 물건들을 하나의 아코디언 그룹으로 묶어 반환한다."""
    buckets: dict[tuple[int, str], list[AuctionCase]] = {}
    for item in cases_list:
        key = (item.region_id, item.case_no)
        buckets.setdefault(key, []).append(item)

    groups: list[dict] = []
    for (region_id, case_no), items in buckets.items():
        items_sorted = sorted(items, key=lambda x: (x.item_no, x.id))
        rep = items_sorted[0]
        dates = [x.next_auction_date for x in items_sorted if x.next_auction_date]
        groups.append(
            {
                'key': f'{region_id}-{case_no}',
                'case_no': case_no,
                'court_name': rep.region.court_name,
                'items': items_sorted,
                'count': len(items_sorted),
                'is_multi': len(items_sorted) > 1,
                'rep': rep,
                'min_price_low': min(x.min_price for x in items_sorted),
                'min_price_high': max(x.min_price for x in items_sorted),
                'next_auction_date': min(dates) if dates else None,
                'has_active': selected_case is not None and any(x.id == selected_case.id for x in items_sorted),
            }
        )
    return groups


def dashboard_index_view(request):
    active_regions = list(TargetRegion.objects.filter(is_active=True).order_by('sido', 'sigungu'))
    active_lawd_cds = [reg.lawd_cd for reg in active_regions]
    selected_lawd_cd = _resolve_selected_lawd_cd(request, active_lawd_cds)

    cases_qs = _build_filtered_queryset(request, selected_lawd_cd=selected_lawd_cd)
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

    sort_labels = {
        '': '매각기일 임박순',
        'price_asc': '최저가 낮은 순',
        'ratio_asc': '감정가 대비 할인순',
        'fail_desc': '유찰 많은 순',
        'grade_desc': '입지점수 높은 순',
    }
    sort_val = request.GET.get('sort', '').strip()

    context = {
        'cases': cases_list,
        'case_groups': _group_cases_by_case_no(cases_list, selected_case),
        'total_count': len(cases_list),
        'this_week_count': this_week_count,
        'clean_grade_a_count': clean_grade_a_count,
        'category_counts': category_counts,
        'active_regions': active_regions,
        'sort_label': sort_labels.get(sort_val, '매각기일 임박순'),
        'filters': {
            'lawd_cd': selected_lawd_cd,
            'categories': [c.strip() for c in request.GET.getlist('category') if c.strip()],
            'fails': [f.strip() for f in request.GET.getlist('fail') if f.strip()],
            'min_fail': request.GET.get('min_fail', ''),
            'grades': [g.strip() for g in request.GET.getlist('grade') if g.strip()],
            'min_grade': request.GET.get('min_grade', ''),
            'price_range': request.GET.get('price_range', ''),
            'price_min': request.GET.get('price_min', ''),
            'price_max': request.GET.get('price_max', ''),
            'only_risk': request.GET.get('only_risk', '') in ('1', 'true', 'on'),
            'q': request.GET.get('q', ''),
            'sort': sort_val,
        },
        'is_htmx_list': request.headers.get('HX-Target') == 'master-case-list-container',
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
