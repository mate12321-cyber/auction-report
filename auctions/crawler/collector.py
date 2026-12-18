import asyncio
import logging
import re
from django.utils import timezone
from properties.models import Property
from auctions.models import TargetRegion, AuctionCase, Tenant, ScheduleHistory, RegistryRecord
from .address_normalizer import build_unique_addr_hash, normalize_korean_address
from .session_manager import CourtAuctionSessionManager, decode_cp949_bytes
from .document_parsers import (
    extract_land_area_m2,
    parse_korean_date,
    parse_sale_specification_html,
    parse_appraisal_document,
    parse_status_survey_html,
    parse_delivery_documents_html,
)
from .mock_court_feed import generate_mock_case_bundles_for_region, get_region_geo_seed
from .pgj_live_client import (
    CourtAuctionPgjLiveClient,
    CourtAuctionBlockedError,
    CourtAuctionNetworkError,
    classify_target_category,
    katect_to_wgs84_approx,
    parse_case_schedules,
    parse_ymd_str,
    strip_html_tags,
)

logger = logging.getLogger(__name__)

TARGET_CATEGORIES = {'APT', 'VILLA', 'MULTI_HOUSE', 'COMMERCIAL_HOUSE'}


def convert_pgj_row_to_bundle(region: TargetRegion, row: dict, case_detail: dict | None = None) -> dict | None:
    """
    대법원 차세대 WebSquare(/pgj/pgjsearch/searchControllerMain.on) 실데이터 행(117컬럼)과
    사건 상세(/pgj/pgj15A/selectAuctnCsSrchRslt.on) 데이터를 결합하여 표준 적재 번들로 변환한다.
    """
    category = classify_target_category(row)
    if category not in TARGET_CATEGORIES:
        return None

    case_no = strip_html_tags(row.get('srnSaNo') or row.get('printCsNo') or row.get('saNo'))
    if not case_no:
        return None

    item_no_raw = str(row.get('maemulSer') or row.get('mokmulSer') or '1').strip()
    item_no = int(item_no_raw) if item_no_raw.isdigit() else 1

    # 주소 및 건물명 추출
    sido = strip_html_tags(row.get('hjguSido')) or region.sido
    sigungu = strip_html_tags(row.get('hjguSigu')) or region.sigungu
    dong = strip_html_tags(row.get('hjguDong'))
    lotno = strip_html_tags(row.get('daepyoLotno'))
    buld_nm = strip_html_tags(row.get('buldNm'))
    buld_list = strip_html_tags(row.get('buldList'))

    jibun_parts = [p for p in (sido, sigungu, dong, lotno, buld_nm, buld_list) if p]
    jibun_addr = ' '.join(jibun_parts)
    road_addr = strip_html_tags(row.get('printSt') or row.get('realSt') or row.get('convAddr')) or jibun_addr

    # 면적 추출 (pjbBuldList / areaList / minArea / maxArea)
    pjb_desc = strip_html_tags(row.get('pjbBuldList') or row.get('areaList'))
    mul_bigo = strip_html_tags(row.get('mulBigo'))
    area_matches = [float(x) for x in re.findall(r'(\d+(?:\.\d+)?)\s*(?:㎡|m2)', pjb_desc, flags=re.IGNORECASE)]
    bldg_area = max(area_matches) if area_matches else float(row.get('maxArea') or row.get('minArea') or 84.9)
    explicit_land_area = extract_land_area_m2(f"{pjb_desc} {mul_bigo}")
    land_area = explicit_land_area if explicit_land_area > 0 else round(
        bldg_area * (0.48 if category in ('APT', 'VILLA') else 0.55), 2
    )

    # 층수 추출
    m_floor = re.search(r'(\d+)\s*층', pjb_desc)
    total_floors = int(m_floor.group(1)) if m_floor else (15 if category == 'APT' else 4)

    # 감정가(토지/건물 배분 추정: 집합건물은 대지권 55%:건물 45%, 단독/다가구/근린은 토지 63%:건물 37%)
    total_appraisal = int(float(row.get('gamevalAmt') or 0))
    min_price = int(float(row.get('notifyMinmaePrice1') or row.get('minmaePrice') or 0))
    if min_price <= 0:
        min_price = total_appraisal
    land_ratio = 0.55 if category in ('APT', 'VILLA') else 0.63
    land_appraisal = int(round(total_appraisal * land_ratio, -5))
    bldg_appraisal = max(0, total_appraisal - land_appraisal)

    fail_count = int(float(row.get('yuchalCnt') or 0))
    sale_date = parse_ymd_str(row.get('maeGiil'))
    remarks_raw = strip_html_tags(row.get('mulBigo'))
    remarks = (
        [
            r.strip()
            for r in re.split(r'[\n;]+|(?<!\d)\.(?:\s+|$)', remarks_raw)
            if r.strip()
        ]
        if remarks_raw
        else ['대법원 법원경매정보 실시간 수집 물건 (입찰 전 원문 매각물건명세서 확인 필수)']
    )

    if row.get('dupSaNo'):
        dup_clean = strip_html_tags(row.get('dupSaNo'))
        remarks.append(f'중복/병합 사건 내역: {dup_clean}')

    # 좌표 계산 (KATEC -> WGS84 근사 변환)
    lat_seed, lng_seed, _, _, station_seed = get_region_geo_seed(region.lawd_cd, region.sigungu)
    try:
        x_k = float(row.get('xCordi') or 0)
        y_k = float(row.get('yCordi') or 0)
    except ValueError:
        x_k, y_k = 0.0, 0.0
    lat, lng = katect_to_wgs84_approx(x_k, y_k, lat_seed, lng_seed)

    # 기일내역 및 배당요구종기일 (case_detail 응답이 있으면 실제 회차 전체 반영)
    schedules = []
    dividend_deadline = None
    docs = []

    if isinstance(case_detail, dict):
        dl_rows = case_detail.get('dlt_dstrtDemnLstprdDts') or []
        if dl_rows and isinstance(dl_rows, list):
            dividend_deadline = parse_ymd_str(dl_rows[0].get('dstrtDemnLstprdYmd'))

        for round_idx, s_dt, s_min, s_res in parse_case_schedules(
            case_detail, item_no=item_no, fallback_min_price=min_price
        ):
            schedules.append((round_idx, s_dt, s_min, s_res, None))

        intrps = case_detail.get('dlt_rletCsIntrpsLst') or []
        for person in intrps[:6]:
            kind = strip_html_tags(
                person.get('auctnIntrpsDvsNm')
                or person.get('auctnIntrpsDvsNm1')
                or person.get('auctnIntrpsDvsNm2')
            )
            nm = strip_html_tags(
                person.get('intrpsNm')
                or person.get('intrpsNm1')
                or person.get('intrpsNm2')
            )
            if kind or nm:
                docs.append(('-', f'사건 이해관계인 등록 ({kind})', nm))

    if not schedules and sale_date:
        schedules.append((fail_count + 1, sale_date, min_price, '진행예정', None))

    category_kor_map = {
        'APT': '아파트',
        'VILLA': '빌라',
        'MULTI_HOUSE': '다가구주택',
        'COMMERCIAL_HOUSE': '근린주택',
    }
    fallback_bldg_name = f"{sigungu} {dong} {category_kor_map.get(category, category)}".strip()
    if re.fullmatch(r'(?:제?\d+동|[가-하A-Za-z]동)', buld_nm) or buld_nm in {'.', '-', '없음', '무명'}:
        buld_nm = ''

    meta = {
        'case_no': case_no,
        'item_no': item_no,
        'court_dept': strip_html_tags(row.get('jpDeptNm')) or '경매계',
        'category': category,
        'status': 'FAILED' if fail_count > 0 else 'NEW',
        'road_addr': road_addr,
        'jibun_addr': jibun_addr,
        'bldg_name': buld_nm or fallback_bldg_name,
        'land_area_m2': land_area,
        'bldg_area_m2': round(bldg_area, 2),
        'approval_year': None,
        'total_floors': total_floors,
        'land_appraisal': land_appraisal,
        'bldg_appraisal': bldg_appraisal,
        'min_price': min_price,
        'fail_count': fail_count,
        'next_auction_date': sale_date,
        'dividend_deadline': dividend_deadline,
        'lat': lat,
        'lng': lng,
        'station_name': station_seed,
        'schedules': schedules,
        'registry': [],
    }

    remarks_html = ''.join(f"<li class='spec-remark'>{r}</li>" for r in remarks)
    spec_html = f"<html><body><ul class='remarks'>{remarks_html}</ul></body></html>"
    appraisal_html = (
        f"<html><body>"
        f"<p>총 감정가액: {total_appraisal:,}원</p>"
        f"<p>토지 감정가액: {land_appraisal:,}원</p>"
        f"<p>건물 감정가액: {bldg_appraisal:,}원</p>"
        f"<p>표제부 및 구조 요약: {pjb_desc}</p>"
        f"</body></html>"
    )
    survey_html = f"<html><body><div data-field='occupancy'>대법원 실시간 공고 표제부 내역: {pjb_desc or road_addr}</div></body></html>"
    doc_rows = ''.join(f"<tr class='doc-row'><td>{d[0]}</td><td>{d[1]}</td><td>{d[2]}</td></tr>" for d in docs)
    docs_html = f"<html><body><table class='doc-table'><tbody>{doc_rows}</tbody></table></body></html>"

    return {
        'source': 'LIVE_COURTAUCTION',
        'meta': meta,
        'spec_cp949': spec_html.encode('cp949', errors='replace'),
        'appraisal_cp949': appraisal_html.encode('cp949', errors='replace'),
        'survey_cp949': survey_html.encode('cp949', errors='replace'),
        'docs_cp949': docs_html.encode('cp949', errors='replace'),
    }


class CourtAuctionCollector:
    """
    서버단(Django Backend / Scheduler) 법원경매 수집 오케스트레이터.
    - use_live_site=True 일 때 대법원 차세대 WebSquare API(/pgj/*)에 실시간 연결하여 진짜 경매 물건과 사건 상세를 수집한다.
    - 대법원 심야/새벽 정기점검(23:00~06:00경) 또는 일시 장애 시:
      * allow_mock_fallback=True 이면 Mock 피드로 폴백,
      * strict_live=True(--live-only) 이면 가짜 데이터를 절대 섞지 않고 정확한 점검/네트워크 사유를 반환한다.
    """

    def __init__(
        self,
        fast_test_mode: bool = False,
        use_live_site: bool | None = None,
        strict_live: bool = False,
        fetch_case_details: bool = True,
    ):
        self.fast_test_mode = fast_test_mode
        self.strict_live = strict_live
        self.fetch_case_details = fetch_case_details
        self.session_mgr = CourtAuctionSessionManager(
            use_live_site=use_live_site,
            fast_test_mode=fast_test_mode,
        )
        self.pgj_client = CourtAuctionPgjLiveClient(fast_test_mode=fast_test_mode)
        self.last_run_source = 'MOCK_FALLBACK'
        self.last_error_message = ''

    async def _search_all_region_pages(
        self,
        region: TargetRegion,
        page_size: int = 50,
        max_pages: int = 30,
    ) -> list[dict]:
        """대법원 검색 API를 주거용(20000)·근린/상가용(30000) 대분류별로 1페이지부터 순회해 누락 없이 수집한다."""
        all_rows: list[dict] = []
        seen_keys: set[tuple[str, str]] = set()

        for usage_large in ('20000', '30000'):
            for page_no in range(1, max_pages + 1):
                if page_no > 1 and self.pgj_client.calls_count >= self.pgj_client.max_calls:
                    logger.warning(
                        '세션 호출 예산(%d회) 도달로 %s %s(%s) 페이지네이션을 %d페이지에서 중단합니다.',
                        self.pgj_client.max_calls,
                        region.sido,
                        region.sigungu,
                        usage_large,
                        page_no - 1,
                    )
                    break

                page_rows = await self.pgj_client.search_region_properties(
                    lawd_cd=region.lawd_cd,
                    court_code=region.court_code,
                    page_no=page_no,
                    page_size=page_size,
                    usage_large=usage_large,
                )
                if not page_rows:
                    break

                new_count = 0
                for row in page_rows:
                    key = (
                        strip_html_tags(row.get('srnSaNo') or row.get('printCsNo') or row.get('saNo') or ''),
                        str(row.get('maemulSer') or row.get('dspslGdsSeq') or '1'),
                    )
                    if key[0] and key in seen_keys:
                        continue
                    if key[0]:
                        seen_keys.add(key)
                    all_rows.append(row)
                    new_count += 1

                # 서버가 page_no를 무시하고 동일 페이지를 반복 반환하거나, 마지막 페이지(page_size 미만)면 종료
                if new_count == 0 or len(page_rows) < page_size:
                    break

        return all_rows

    async def fetch_region_bundles(self, region: TargetRegion) -> list[dict]:
        if self.session_mgr.use_live_site or self.strict_live:
            try:
                rows = await self._search_all_region_pages(region, page_size=50, max_pages=30)
                live_bundles: list[dict] = []
                detail_budget = 6  # IP 차단 방지를 위해 지역당 사건 상세 추가 조회는 상위 6건으로 제한
                for row in rows:
                    if classify_target_category(row) not in TARGET_CATEGORIES:
                        continue
                    case_detail = None
                    if (
                        self.fetch_case_details
                        and detail_budget > 0
                        and self.pgj_client.calls_count < self.pgj_client.max_calls
                    ):
                        c_no = strip_html_tags(row.get('srnSaNo') or row.get('printCsNo'))
                        bo_cd = str(row.get('boCd') or region.court_code)
                        case_detail = await self.pgj_client.fetch_case_detail(bo_cd, c_no)
                        detail_budget -= 1

                    bundle = convert_pgj_row_to_bundle(region, row, case_detail=case_detail)
                    if bundle:
                        live_bundles.append(bundle)

                self.last_run_source = 'LIVE_COURTAUCTION'
                logger.info(
                    '대법원 실시간 크롤링 성공 (%s %s, 원시 %d건 -> 4대 타겟용도 %d건)',
                    region.sido,
                    region.sigungu,
                    len(rows),
                    len(live_bundles),
                )
                return live_bundles

            except (CourtAuctionBlockedError, CourtAuctionNetworkError) as exc:
                self.last_error_message = str(exc)
                if self.strict_live:
                    raise
                logger.warning(
                    '대법원 실시간 서버 응답 불가(%s) -> 안전 Mock Fallback 피드로 전환합니다.',
                    exc,
                )

        await self.session_mgr.polite_random_sleep()
        self.last_run_source = 'MOCK_FALLBACK'
        return generate_mock_case_bundles_for_region(region)

    async def fetch_all_regions_async(self, regions: list[TargetRegion]) -> list[tuple[TargetRegion, list[dict]]]:
        fetched: list[tuple[TargetRegion, list[dict]]] = []
        try:
            for region in regions:
                bundles = await self.fetch_region_bundles(region)
                fetched.append((region, bundles))
        finally:
            await self.pgj_client.close()
            await self.session_mgr.close()
        return fetched

    def persist_bundle(self, region: TargetRegion, bundle: dict) -> AuctionCase | None:
        meta = bundle['meta']
        if meta['category'] not in TARGET_CATEGORIES:
            return None

        spec_html = decode_cp949_bytes(bundle['spec_cp949'])
        appraisal_html = decode_cp949_bytes(bundle['appraisal_cp949'])
        survey_html = decode_cp949_bytes(bundle['survey_cp949'])
        docs_html = decode_cp949_bytes(bundle['docs_cp949'])

        parsed_spec = parse_sale_specification_html(spec_html)
        parsed_app = parse_appraisal_document(appraisal_html)
        parsed_survey = parse_status_survey_html(survey_html)
        parsed_docs = parse_delivery_documents_html(docs_html)

        resolved_land_area = parsed_app.get('land_area_m2') or meta.get('land_area_m2', 0.0)

        norm_road = normalize_korean_address(meta['road_addr'])
        addr_hash = build_unique_addr_hash(region.lawd_cd, norm_road)

        prop_defaults = {
            'sido': region.sido,
            'sigungu': region.sigungu,
            'lawd_cd': region.lawd_cd,
            'full_bjdong_cd': '',
            'road_addr': meta['road_addr'],
            'jibun_addr': meta.get('jibun_addr', ''),
            'bldg_name': meta.get('bldg_name', ''),
            'building_type': meta['category'],
            'land_area_m2': resolved_land_area,
            'bldg_area_m2': meta.get('bldg_area_m2', 0.0),
            'total_floors': meta.get('total_floors', 1),
            'is_violated': parsed_spec['is_violated'],
            'violation_detail': (
                next((w for w in parsed_spec['spec_warnings'] if '위반건축물' in w or '불법증축' in w), '')
                if parsed_spec['is_violated']
                else ''
            ),
            'terrain_slope': parsed_app['terrain_slope'],
            'land_shape': parsed_app['land_shape'],
            'road_width_m': parsed_app['road_width_m'],
            'road_ownership': parsed_app['road_ownership'],
            'nearest_subway_name': meta.get('station_name', ''),
            'lat': meta.get('lat'),
            'lng': meta.get('lng'),
        }
        if meta.get('approval_year'):
            prop_defaults['approval_year'] = meta['approval_year']

        prop, _ = Property.objects.update_or_create(
            unique_addr_hash=addr_hash,
            defaults=prop_defaults,
        )

        if parsed_survey['room_summary'].get('total', 0) > 0:
            prop.room_summary = parsed_survey['room_summary']
        if parsed_app['room_details']:
            prop.room_details = parsed_app['room_details']
        prop.save()

        case, _ = AuctionCase.objects.update_or_create(
            region=region,
            case_no=meta['case_no'],
            item_no=meta.get('item_no', 1),
            defaults={
                'property': prop,
                'court_dept': meta.get('court_dept', '경매1계'),
                'category': meta['category'],
                'appraisal_price': parsed_app['total_appraisal_price'],
                'land_appraisal_price': parsed_app['land_appraisal_price'],
                'bldg_appraisal_price': parsed_app['bldg_appraisal_price'],
                'min_price': meta['min_price'],
                'bid_deposit': int(meta['min_price'] * 0.1),
                'fail_count': meta.get('fail_count', 0),
                'next_auction_date': meta.get('next_auction_date'),
                'dividend_req_deadline': meta.get('dividend_deadline'),
                'earliest_right_date': parsed_spec['earliest_right_date'],
                'earliest_right_desc': parsed_spec['earliest_right_desc'],
                'spec_warnings': parsed_spec['spec_warnings'],
                'survey_summary': parsed_survey['survey_summary'],
                'appraisal_summary': parsed_app['summary_text'],
                'recent_documents': parsed_docs,
                'status': meta.get('status', 'IN_PROGRESS'),
            },
        )

        if parsed_spec['tenants']:
            case.tenants.all().delete()
            for t in parsed_spec['tenants']:
                is_senior = bool(
                    t['move_in_date']
                    and case.earliest_right_date
                    and t['move_in_date'] < case.earliest_right_date
                )
                Tenant.objects.create(
                    case=case,
                    name=t['name'],
                    occupied_part=t['occupied_part'],
                    usage=t['usage'],
                    move_in_date=t['move_in_date'],
                    fixed_date=t['fixed_date'],
                    dividend_req_date=t['dividend_req_date'],
                    deposit=t['deposit'],
                    monthly_rent=t['monthly_rent'],
                    is_senior=is_senior,
                )

        if meta.get('schedules'):
            case.schedules.all().delete()
            for round_no, auc_dt, min_p, res, win_p in meta['schedules']:
                ScheduleHistory.objects.create(
                    case=case,
                    round_no=round_no,
                    auction_date=auc_dt,
                    min_price=min_p,
                    result=res,
                    winning_price=win_p,
                )

        if meta.get('registry') and not case.registry_records.exists():
            for sec, rank, r_dt, r_type, holder, amt, ext, is_base in meta['registry']:
                RegistryRecord.objects.create(
                    case=case,
                    section=sec,
                    rank_no=rank,
                    receipt_date=parse_korean_date(r_dt),
                    right_type=r_type,
                    holder=holder,
                    claim_amount=amt,
                    is_extinguished=ext,
                    is_base_right=is_base,
                )

        return case


def run_crawler_sync(
    lawd_cd_filter: str | None = None,
    fast_test_mode: bool = False,
    use_live_site: bool | None = None,
    strict_live: bool = False,
) -> list[AuctionCase]:
    qs = TargetRegion.objects.filter(is_active=True)
    if lawd_cd_filter:
        qs = qs.filter(lawd_cd=lawd_cd_filter)
    regions = list(qs)

    collector = CourtAuctionCollector(
        fast_test_mode=fast_test_mode,
        use_live_site=use_live_site,
        strict_live=strict_live,
    )
    fetched_payloads = asyncio.run(collector.fetch_all_regions_async(regions))

    collected_cases: list[AuctionCase] = []
    for region, bundles in fetched_payloads:
        for bundle in bundles:
            case = collector.persist_bundle(region, bundle)
            if case:
                collected_cases.append(case)
        region.last_crawled_at = timezone.now()
        region.save(update_fields=['last_crawled_at'])

    return collected_cases
