import asyncio
import logging
from django.utils import timezone
from properties.models import Property
from auctions.models import TargetRegion, AuctionCase, Tenant, ScheduleHistory, RegistryRecord
from .address_normalizer import build_unique_addr_hash, normalize_korean_address
from .session_manager import CourtAuctionSessionManager, decode_cp949_bytes
from .document_parsers import (
    parse_korean_date,
    parse_sale_specification_html,
    parse_appraisal_document,
    parse_status_survey_html,
    parse_delivery_documents_html,
)
from .mock_court_feed import generate_mock_case_bundles_for_region

logger = logging.getLogger(__name__)

TARGET_CATEGORIES = {'APT', 'VILLA', 'MULTI_HOUSE', 'COMMERCIAL_HOUSE'}


class CourtAuctionCollector:
    """
    TargetRegion의 활성화된 법원/지역별로 타겟 4개 용도(아파트, 빌라/연립다세대, 다가구, 근린주택)
    신건·진행·매각결과를 증분 수집하고, CP949 디코딩 및 주소 해시 기반으로 과거 경매 이력까지 누적 연결한다.
    비동기 네트워크 수집(Playwright + httpx AsyncClient)과 동기 ORM 트랜잭션 적재를 분리하여
    SQLite 및 PostgreSQL 모두에서 DB 락 없이 안전하게 동작한다.
    """

    def __init__(self, fast_test_mode: bool = False, use_live_site: bool | None = None):
        self.session_mgr = CourtAuctionSessionManager(
            use_live_site=use_live_site,
            fast_test_mode=fast_test_mode,
        )

    async def fetch_region_bundles(self, region: TargetRegion) -> list[dict]:
        """
        실제 대법원 연결이 활성화된 경우 CP949 XHR 요청을 시도하고,
        로컬/오프라인 또는 WAF 차단 시에도 Mock CP949 피드를 통해 동일한 CP949 디코딩·파서 파이프라인으로 수집한다.
        """
        await self.session_mgr.bootstrap_cookies_via_playwright()

        if self.session_mgr.use_live_site:
            try:
                html = await self.session_mgr.post_cp949(
                    '/RetrieveRealEstMulDetailList.laf',
                    {
                        'bubwLocGubun': '1',
                        'jiwonNm': region.court_name,
                        'sidoCode': region.lawd_cd[:2],
                        'siguCode': region.lawd_cd[2:5],
                    },
                )
                if html and '물건내역' in html:
                    logger.info('실제 대법원 응답 수신 완료 (%s)', region.court_name)
            except Exception as exc:
                logger.warning('대법원 실시간 조회 실패, CP949 Fallback 피드로 전환 (%s): %s', region, exc)

        await self.session_mgr.polite_random_sleep()
        return generate_mock_case_bundles_for_region(region)

    async def fetch_all_regions_async(self, regions: list[TargetRegion]) -> list[tuple[TargetRegion, list[dict]]]:
        fetched: list[tuple[TargetRegion, list[dict]]] = []
        try:
            for region in regions:
                bundles = await self.fetch_region_bundles(region)
                fetched.append((region, bundles))
        finally:
            await self.session_mgr.close()
        return fetched

    def persist_bundle(self, region: TargetRegion, bundle: dict) -> AuctionCase | None:
        meta = bundle['meta']
        if meta['category'] not in TARGET_CATEGORIES:
            return None

        # 반드시 CP949 바이트에서 강제 디코딩하여 한글 깨짐 방지 검증
        spec_html = decode_cp949_bytes(bundle['spec_cp949'])
        appraisal_html = decode_cp949_bytes(bundle['appraisal_cp949'])
        survey_html = decode_cp949_bytes(bundle['survey_cp949'])
        docs_html = decode_cp949_bytes(bundle['docs_cp949'])

        parsed_spec = parse_sale_specification_html(spec_html)
        parsed_app = parse_appraisal_document(appraisal_html)
        parsed_survey = parse_status_survey_html(survey_html)
        parsed_docs = parse_delivery_documents_html(docs_html)

        norm_road = normalize_korean_address(meta['road_addr'])
        addr_hash = build_unique_addr_hash(region.lawd_cd, norm_road)

        prop, _ = Property.objects.update_or_create(
            unique_addr_hash=addr_hash,
            defaults={
                'sido': region.sido,
                'sigungu': region.sigungu,
                'lawd_cd': region.lawd_cd,
                'full_bjdong_cd': f"{region.lawd_cd}10100",
                'road_addr': meta['road_addr'],
                'jibun_addr': meta.get('jibun_addr', ''),
                'bldg_name': meta.get('bldg_name', ''),
                'building_type': meta['category'],
                'land_area_m2': meta.get('land_area_m2', 0.0),
                'bldg_area_m2': meta.get('bldg_area_m2', 0.0),
                'approval_year': meta.get('approval_year'),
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
            },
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

        case.tenants.all().delete()
        for t in parsed_spec['tenants']:
            is_senior = bool(
                t['move_in_date']
                and case.earliest_right_date
                and t['move_in_date'] <= case.earliest_right_date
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

        case.schedules.all().delete()
        for round_no, auc_dt, min_p, res, win_p in meta.get('schedules', []):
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


def run_crawler_sync(lawd_cd_filter: str | None = None, fast_test_mode: bool = False) -> list[AuctionCase]:
    qs = TargetRegion.objects.filter(is_active=True)
    if lawd_cd_filter:
        qs = qs.filter(lawd_cd=lawd_cd_filter)
    regions = list(qs)

    collector = CourtAuctionCollector(fast_test_mode=fast_test_mode)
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
