import asyncio
import pymupdf as fitz
from django.test import TestCase
from properties.models import Property
from auctions.models import TargetRegion, AuctionCase
from auctions.crawler.session_manager import CourtAuctionSessionManager, encode_cp949_params, decode_cp949_bytes
from auctions.crawler.document_parsers import parse_appraisal_document
from auctions.crawler.collector import run_crawler_sync


class Phase2CrawlerAndParserTest(TestCase):
    def test_cp949_encoding_random_delay_and_session_retry(self):
        # 1) CP949 인코딩/디코딩 한글 무결성 확인
        encoded = encode_cp949_params({'jiwonNm': '대전지방법원 천안지원', 'search': '다가구주택'})
        self.assertIn('%', encoded)

        korean_html = '<div>매각물건명세서: 위반건축물(불법증축) 주의사항 확인</div>'
        cp949_raw = korean_html.encode('cp949')
        decoded = decode_cp949_bytes(cp949_raw)
        self.assertEqual(decoded, korean_html)

        # 2) 1.5~3.5초 랜덤 지연 범위 및 세션 만료 자동 재발급(Retry) 검증
        mgr = CourtAuctionSessionManager(min_delay=1.5, max_delay=3.5, use_live_site=False, fast_test_mode=True)

        async def fake_transport(endpoint, body, cookies, attempt):
            if attempt == 0:
                return '<html>세션이 만료되었습니다. 초기화면으로 이동합니다.</html>'.encode('cp949'), 200
            return '<html>정상 조회 완료: 토지 감정가액 920,000,000원</html>'.encode('cp949'), 200

        res_html = asyncio.run(mgr.post_cp949('/Retrieve.laf', {'jiwonNm': '서울중앙'}, transport_override=fake_transport))
        self.assertIn('정상 조회 완료', res_html)
        self.assertGreaterEqual(mgr.last_sleep_duration, 1.5)
        self.assertLessEqual(mgr.last_sleep_duration, 3.5)
        # 초기 발급 1회 + 만료 후 재발급 1회 = 총 2회
        self.assertEqual(mgr.refresh_count, 2)

    def test_appraisal_pdf_pymupdf_extraction(self):
        # PyMuPDF(fitz)로 실제 한글 텍스트가 포함된 감정평가서 PDF 생성 후 분리 추출 검증
        doc = fitz.open()
        page = doc.new_page()
        font = fitz.Font('korea')
        page.insert_font(fontname='F0', fontbuffer=font.buffer)
        text = (
            '총 감정가액: 1,500,000,000원\n'
            '토지 감정가액: 950,000,000원\n'
            '건물 감정가액: 550,000,000원\n'
            '본건은 노폭 8m 공도에 접하며 평지 정방형 토지임.\n'
            '201호 | 2층 | 원룸 | 26.4㎡'
        )
        page.insert_textbox(fitz.Rect(40, 40, 520, 400), text, fontname='F0', fontsize=11)
        pdf_bytes = doc.tobytes()
        doc.close()

        parsed = parse_appraisal_document(pdf_bytes=pdf_bytes)
        self.assertEqual(parsed['land_appraisal_price'], 950_000_000)
        self.assertEqual(parsed['bldg_appraisal_price'], 550_000_000)
        self.assertEqual(parsed['road_width_m'], 8.0)
        self.assertEqual(parsed['road_ownership'], 'PUBLIC')
        self.assertEqual(len(parsed['room_details']), 1)

    def test_single_region_crawl_and_duplicate_address_history_linking(self):
        region = TargetRegion.objects.create(
            court_code='2811',
            court_name='대전지방법원 천안지원',
            sido='충청남도',
            sigungu='천안시 서북구',
            lawd_cd='44133',
            is_active=True,
        )
        cases = run_crawler_sync(lawd_cd_filter='44133', fast_test_mode=True, use_live_site=False)
        self.assertEqual(len(cases), 5)

        # 동일 주소(1번 다가구 현재 사건 + 5번 2021년 과거 낙찰 사건)가 하나의 Property로 매핑되었는지 검증 (5건 사건 -> 4개 고유 Property)
        self.assertEqual(Property.objects.count(), 4)
        multi_prop = Property.objects.get(building_type='MULTI_HOUSE')
        self.assertEqual(multi_prop.auction_cases.count(), 2)

        # 토지/건물 감정가 분리 표기 및 명세서 주의사항 한글 무결성 검증
        active_multi = AuctionCase.objects.get(case_no='2026타경133101')
        self.assertEqual(active_multi.land_appraisal_price, 920_000_000)
        self.assertEqual(active_multi.bldg_appraisal_price, 580_000_000)
        self.assertEqual(active_multi.land_appraisal_eok, '9.2억')
        self.assertEqual(active_multi.bldg_appraisal_eok, '5.8억')
        self.assertTrue(any('제시외건물' in w for w in active_multi.spec_warnings))

        # 위반건축물 빌라 케이스 검증
        villa_case = AuctionCase.objects.get(category='VILLA')
        self.assertTrue(villa_case.property.is_violated)
        self.assertEqual(villa_case.property.road_ownership, 'PRIVATE')
        self.assertIsNotNone(region.refresh_from_db() or region.last_crawled_at)

    def test_pgj_live_websquare_payload_and_real_row_conversion(self):
        from auctions.crawler.pgj_live_client import build_property_search_payload, CourtAuctionPgjLiveClient, CourtAuctionBlockedError
        from auctions.crawler.collector import convert_pgj_row_to_bundle, CourtAuctionCollector
        from django.core.cache import cache

        cache.clear()
        region = TargetRegion.objects.create(
            court_code='B000250',
            court_name='수원지방법원',
            sido='경기도',
            sigungu='수원시 영통구',
            lawd_cd='41117',
            is_active=True,
        )

        # 1) lawd_cd 5자리 -> rprsAdongSdCd(2자리) + rprsAdongSggCd(3자리) 분해 및 cortStDvs='2' 검증
        payload = build_property_search_payload(lawd_cd='41117', page_size=50)
        info = payload['dma_srchGdsDtlSrchInfo']
        self.assertEqual(info['rprsAdongSdCd'], '41')
        self.assertEqual(info['rprsAdongSggCd'], '117')
        self.assertEqual(info['cortStDvs'], '2')
        self.assertEqual(info['pgmId'], 'PGJ151F01')

        # 2) 실제 대법원 WebSquare JSON 응답(수원 영통에듀파크 실측 구조) -> DB 적재 검증
        real_captured_row = {
            'docid': 'B0002502024013008779111',
            'boCd': 'B000250',
            'saNo': '20240130087791',
            'srnSaNo': '2024타경87791',
            'maemulSer': '1',
            'jiwonNm': '수원지방법원',
            'jpDeptNm': '경매12계',
            'gamevalAmt': '670000000',
            'minmaePrice': '469000000',
            'notifyMinmaePrice1': '469000000',
            'yuchalCnt': '1',
            'maeGiil': '20261224',
            'lclsUtilCd': '20000',
            'mclsUtilCd': '20100',
            'sclsUtilCd': '20104',
            'dspslUsgNm': '아파트',
            'hjguSido': '경기도',
            'hjguSigu': '수원시 영통구',
            'hjguDong': '영통동',
            'daepyoLotno': '957-6',
            'buldNm': '영통에듀파크',
            'buldList': '323동 1층101호',
            'printSt': '경기도 수원시 영통구 청명로 132 323동 1층101호 (영통동,영통에듀파크)',
            'pjbBuldList': '철근콘크리트조 20층 아파트 내 1층 101호 84.96㎡',
            'xCordi': '318087',
            'yCordi': '517685',
            'mulBigo': '대지권 등기 완료.',
        }
        real_case_detail = {
            'dlt_dstrtDemnLstprdDts': [{'dstrtDemnLstprdYmd': '20250315'}],
            'dlt_rletCsGdsDtsDxdyInf': [
                {'dspslGdsSeq': '1', 'dspslDxdyYmd': '20261119', 'lwsDspslPrc': '670000000', 'rsltCd': '유찰'},
                {'dspslGdsSeq': '1', 'dspslDxdyYmd': '20261224', 'lwsDspslPrc': '469000000', 'rsltCd': ''},
            ],
        }
        bundle = convert_pgj_row_to_bundle(region, real_captured_row, case_detail=real_case_detail)
        self.assertIsNotNone(bundle)
        self.assertEqual(bundle['source'], 'LIVE_COURTAUCTION')

        collector = CourtAuctionCollector(fast_test_mode=True, use_live_site=False)
        saved_case = collector.persist_bundle(region, bundle)
        self.assertEqual(saved_case.case_no, '2024타경87791')
        self.assertEqual(saved_case.category, 'APT')
        self.assertEqual(saved_case.appraisal_price, 670_000_000)
        self.assertEqual(saved_case.min_price, 469_000_000)
        self.assertEqual(saved_case.schedules.count(), 2)
        self.assertAlmostEqual(saved_case.property.bldg_area_m2, 84.96, places=2)

        # 3) data.ipcheck == false 감지 시 IP 1시간 차단 보호 검증
        live_client = CourtAuctionPgjLiveClient(fast_test_mode=True)
        with self.assertRaises(CourtAuctionBlockedError):
            live_client._validate_payload({'status': 200, 'data': {'ipcheck': False}}, '/pgj/test')
        cache.clear()

    def test_region_pagination_collects_over_50_items_and_stops_on_duplicate(self):
        import asyncio
        from unittest.mock import AsyncMock
        from auctions.crawler.collector import CourtAuctionCollector

        region = TargetRegion.objects.create(
            court_code='2110',
            court_name='서울중앙지방법원',
            sido='서울특별시',
            sigungu='관악구',
            lawd_cd='11620',
            is_active=True,
        )

        def make_row(idx: int) -> dict:
            return {
                'boCd': '2110',
                'saNo': f'202601300{idx:05d}',
                'srnSaNo': f'2026타경{idx:05d}',
                'maemulSer': '1',
                'jiwonNm': '서울중앙지방법원',
                'jpDeptNm': '경매1계',
                'gamevalAmt': '500000000',
                'minmaePrice': '400000000',
                'yuchalCnt': '1',
                'maeGiil': '20261224',
                'dspslUsgNm': '아파트',
                'hjguSido': '서울특별시',
                'hjguSigu': '관악구',
                'hjguDong': '봉천동',
                'daepyoLotno': f'{idx}-1',
                'buldNm': f'테스트아파트{idx}',
                'printSt': f'서울특별시 관악구 봉천로 {idx}',
                'pjbBuldList': '84.0㎡',
            }

        page1 = [make_row(i) for i in range(1, 51)]
        page2 = [make_row(i) for i in range(51, 76)]
        page_comm = [{**make_row(76), 'dspslUsgNm': '근린주택', 'sclsUtilCd': ''}]

        collector = CourtAuctionCollector(fast_test_mode=True, use_live_site=True, fetch_case_details=False)
        collector.pgj_client.search_region_properties = AsyncMock(side_effect=[page1, page2, page_comm])

        bundles = asyncio.run(collector.fetch_region_bundles(region))
        self.assertEqual(len(bundles), 76)
        self.assertEqual(collector.pgj_client.search_region_properties.await_count, 3)

        # 서버가 page_no를 무시하고 같은 1페이지를 반복 반환할 경우 2페이지에서 즉시 중단되는지 검증
        collector_dup = CourtAuctionCollector(fast_test_mode=True, use_live_site=True, fetch_case_details=False)
        collector_dup.pgj_client.search_region_properties = AsyncMock(side_effect=[page1, page1, []])
        bundles_dup = asyncio.run(collector_dup.fetch_region_bundles(region))
        self.assertEqual(len(bundles_dup), 50)
        self.assertEqual(collector_dup.pgj_client.search_region_properties.await_count, 3)

    def test_classify_target_category_multi_and_commercial_house(self):
        from auctions.crawler.pgj_live_client import classify_target_category

        # 비고(mulBigo)에 인근 아파트가 언급돼도 공식 용도명이 다가구주택이면 MULTI_HOUSE로 분류
        self.assertEqual(
            classify_target_category({'dspslUsgNm': '다가구주택', 'mulBigo': 'OO아파트 인근, 다세대 밀집지역'}),
            'MULTI_HOUSE',
        )
        # 근린생활시설이지만 표제부에 주택/원룸이 포함된 경우 COMMERCIAL_HOUSE로 분류
        self.assertEqual(
            classify_target_category({'dspslUsgNm': '근린생활시설', 'pjbBuldList': '1층 소매점, 2~3층 주택'}),
            'COMMERCIAL_HOUSE',
        )
        self.assertEqual(
            classify_target_category({'dspslUsgNm': '근린주택'}),
            'COMMERCIAL_HOUSE',
        )
        self.assertEqual(
            classify_target_category({'dspslUsgNm': '다중주택'}),
            'MULTI_HOUSE',
        )
        # 순수 상가/공장은 제외(None)
        self.assertIsNone(classify_target_category({'dspslUsgNm': '근린생활시설', 'pjbBuldList': '1층 사무실'}))
        self.assertIsNone(classify_target_category({'dspslUsgNm': '공장'}))
