from datetime import date
from django.test import TestCase, override_settings
from django.contrib import admin
from properties.models import Property, MarketPrice
from auctions.models import TargetRegion, AuctionCase, Tenant, ScheduleHistory, RegistryRecord
from analysis.models import AlertRule


class Phase1SchemaAndAdminTest(TestCase):
    def test_crud_all_models_and_admin_registration(self):
        # 1. Django Admin 등록 여부 검증
        for model in [TargetRegion, AlertRule, Property, MarketPrice, AuctionCase, Tenant, ScheduleHistory, RegistryRecord]:
            self.assertIn(model, admin.site._registry)

        # 2. TargetRegion & AlertRule 생성
        region = TargetRegion.objects.create(
            court_code='2110',
            court_name='서울중앙지방법원',
            sido='서울특별시',
            sigungu='관악구',
            lawd_cd='11620',
            is_active=True,
        )
        rule = AlertRule.objects.create(
            name='우량 다가구/아파트 알림',
            categories=['APT', 'MULTI_HOUSE'],
            max_price_ratio=75.0,
            allow_senior_tenant=False,
            allow_violated=False,
            min_location_grade='A',
            is_active=True,
        )
        self.assertEqual(rule.min_location_grade, 'A')

        # 3. Property & MarketPrice 생성
        prop = Property.objects.create(
            unique_addr_hash='hash_phase1_test_001',
            sido='서울특별시',
            sigungu='관악구',
            lawd_cd='11620',
            road_addr='서울특별시 관악구 봉천로 123',
            jibun_addr='서울특별시 관악구 봉천동 456-7',
            bldg_name='관악스테이빌',
            building_type='MULTI_HOUSE',
            land_area_m2=165.3,
            bldg_area_m2=330.6,
            approval_year=2018,
            total_floors=4,
            room_summary={'total': 10, 'one_room': 6, 'two_room': 3, 'three_room': 1},
            room_details=[{'unit': '201호', 'room_type': '원룸', 'area_m2': 23.1, 'area_pyeong': 6.99}],
            is_violated=False,
            official_land_price=680_000_000,
            terrain_slope='평지',
            land_shape='정방형',
            road_width_m=8.0,
            road_ownership='PUBLIC',
            redevelopment_zone='모아타운 관리지역',
            nearby_aging_rate=64.5,
            subway_distance_m=380,
            subway_walk_min=6,
            location_grade='A',
            lat=37.4812,
            lng=126.9527,
        )
        mp = MarketPrice.objects.create(
            property=prop,
            trade_type='SALE',
            search_radius_m=300,
            search_months=12,
            avg_price=1_450_000_000,
            min_price=1_320_000_000,
            max_price=1_580_000_000,
            unit_price_pyeong=29_000_000,
            sample_count=5,
        )
        self.assertAlmostEqual(prop.land_area_pyeong, 50.0, places=1)
        self.assertEqual(mp.sample_count, 5)

        # 4. AuctionCase, Tenant, ScheduleHistory, RegistryRecord CRUD 검증
        case = AuctionCase.objects.create(
            property=prop,
            region=region,
            case_no='2026타경101234',
            item_no=1,
            category='MULTI_HOUSE',
            appraisal_price=1_500_000_000,
            land_appraisal_price=950_000_000,
            bldg_appraisal_price=550_000_000,
            min_price=960_000_000,
            fail_count=2,
            earliest_right_date=date(2021, 5, 10),
            has_assumed_right=False,
            assumed_deposit=0,
            spec_warnings=['옥탑 일부 경량철골조 증축 여부 현장 확인 요망'],
            risk_flags=[],
            status='IN_PROGRESS',
        )
        tenant = Tenant.objects.create(
            case=case,
            name='김철수',
            occupied_part='201호',
            move_in_date=date(2022, 3, 15),
            fixed_date=date(2022, 3, 15),
            dividend_req_date=date(2026, 2, 10),
            deposit=80_000_000,
            monthly_rent=300_000,
            is_senior=False,
        )
        # 마스킹 동작 확인
        self.assertEqual(tenant.name, '김*수')

        sched = ScheduleHistory.objects.create(
            case=case,
            round_no=1,
            auction_date=date(2026, 10, 15),
            min_price=1_500_000_000,
            result='유찰',
        )
        reg = RegistryRecord.objects.create(
            case=case,
            section='EUL',
            receipt_date=date(2021, 5, 10),
            right_type='근저당권',
            holder='주식회사국민은행',
            claim_amount=840_000_000,
            is_extinguished=True,
        )
        self.assertEqual(case.land_appraisal_eok, '9.5억')
        self.assertEqual(case.bldg_appraisal_eok, '5.5억')
        self.assertEqual(sched.result, '유찰')
        self.assertEqual(reg.holder, '주식회사국민은행')

        # Update & Delete 테스트
        case.fail_count = 3
        case.save()
        self.assertEqual(AuctionCase.objects.get(pk=case.pk).fail_count, 3)
        sched.delete()
        self.assertEqual(case.schedules.count(), 0)


class Phase3EnrichmentServicesTest(TestCase):
    @override_settings(MOLIT_REAL_TRADE_API_KEY='', MOLIT_BUILDING_LEDGER_API_KEY='')
    def test_dynamic_market_expansion_aging_road_and_room_analysis(self):
        from auctions.crawler.collector import run_crawler_sync
        from properties.services.enrichment import RealTradeMarketService, enrich_property_full

        TargetRegion.objects.create(
            court_code='2110',
            court_name='서울중앙지방법원',
            sido='서울특별시',
            sigungu='관악구',
            lawd_cd='11620',
            is_active=True,
        )
        run_crawler_sync(lawd_cd_filter='11620', fast_test_mode=True, use_live_site=False)

        for prop in Property.objects.all():
            case = prop.auction_cases.first()
            enrich_property_full(
                prop,
                land_appraisal_hint=case.land_appraisal_price if case else 0,
                total_appraisal_hint=case.appraisal_price if case else 0,
                appraisal_text_hint=case.appraisal_summary if case else '',
            )

        # 1) 다가구주택: 300m/12개월 표본 부족으로 500m/24개월 자동 확장되었는지 확인
        multi = Property.objects.get(building_type='MULTI_HOUSE')
        mp_multi = multi.market_prices.get(trade_type='SALE')
        self.assertTrue(mp_multi.is_expanded_search)
        self.assertEqual(mp_multi.search_radius_m, 500)
        self.assertEqual(mp_multi.search_months, 24)
        self.assertGreaterEqual(mp_multi.sample_count, 3)

        # 2) 극단적 희소 표본(1km / 36개월 확장) 시뮬레이션 검증
        sparse_tx = [
            {'name': '희소사례1', 'distance_m': 780, 'months_ago': 26, 'deal_date': '2024-10-01', 'price': 1_200_000_000, 'area_m2': 300},
            {'name': '희소사례2', 'distance_m': 890, 'months_ago': 31, 'deal_date': '2024-05-01', 'price': 1_300_000_000, 'area_m2': 300},
            {'name': '희소사례3', 'distance_m': 950, 'months_ago': 35, 'deal_date': '2024-01-01', 'price': 1_400_000_000, 'area_m2': 300},
        ]
        mp_sparse = RealTradeMarketService().compute_and_save_market_price(
            multi, appraisal_hint=1_500_000_000, simulated_transactions=sparse_tx
        )
        self.assertEqual(mp_sparse.search_radius_m, 1000)
        self.assertEqual(mp_sparse.search_months, 36)
        self.assertEqual(mp_sparse.avg_price, 1_300_000_000)

        # 3) 공시지가 비율, 반경 500m 노후도, 도로 폭/공도·사도, 방 개수/평수 병기 및 입지 100점 등급 검증
        self.assertGreater(multi.official_land_price, 0)
        self.assertGreater(multi.nearby_aging_rate, 0.0)
        self.assertEqual(multi.road_width_m, 8.0)
        self.assertEqual(multi.road_ownership, 'PUBLIC')
        self.assertEqual(multi.room_summary['total'], 10)
        self.assertEqual(multi.room_summary['one_room'], 6)
        self.assertEqual(multi.room_summary['two_room'], 3)
        self.assertEqual(multi.room_summary['three_room'], 1)
        self.assertIn('area_pyeong', multi.room_details[0])
        self.assertIn(multi.location_grade, ['S', 'A', 'B', 'C'])
        self.assertEqual(set(multi.location_scores.keys()), {'traffic', 'education', 'commercial', 'road_terrain'})

        # 사도 접면 빌라 검증
        villa = Property.objects.get(building_type='VILLA')
        self.assertEqual(villa.road_ownership, 'PRIVATE')
        self.assertLess(villa.road_width_m, 4.0)


class ApiCallReductionTest(TestCase):
    @override_settings(
        VWORLD_API_KEY='test-vworld-key-1234',
        MOLIT_LAND_PRICE_API_KEY='test-vworld-key-1234',
        NAVER_SEARCH_CLIENT_ID='test-naver-id-1234',
        NAVER_SEARCH_CLIENT_SECRET='test-naver-sec-1234',
        NCP_MAP_CLIENT_ID='test-ncp-id-1234',
        NCP_MAP_CLIENT_SECRET='test-ncp-sec-1234',
    )
    def test_pnu_local_first_poi_region_cache_and_db_reuse(self):
        from unittest.mock import patch, MagicMock
        from django.core.cache import cache
        from properties.services.enrichment import (
            resolve_pnu_via_vworld,
            SpatialAndUrbanPlanService,
            enrich_property_full,
        )

        cache.clear()
        prop1 = Property.objects.create(
            unique_addr_hash='api_opt_test_001',
            sido='서울특별시',
            sigungu='관악구',
            eupmyeondong='봉천동',
            lawd_cd='11620',
            full_bjdong_cd='1162010100',
            road_addr='서울특별시 관악구 봉천로 10',
            jibun_addr='서울특별시 관악구 봉천동 100-1',
            building_type='APT',
            lat=37.4812,
            lng=126.9527,
        )
        prop2 = Property.objects.create(
            unique_addr_hash='api_opt_test_002',
            sido='서울특별시',
            sigungu='관악구',
            eupmyeondong='봉천동',
            lawd_cd='11620',
            full_bjdong_cd='1162010100',
            road_addr='서울특별시 관악구 봉천로 20',
            jibun_addr='서울특별시 관악구 봉천동 101-2',
            building_type='APT',
            lat=37.4820,
            lng=126.9535,
        )

        # 1) PNU는 full_bjdong_cd + jibun_addr가 있으면 V-World API 호출 없이 로컬 조합
        with patch('properties.services.enrichment.httpx.get') as mock_get:
            pnu = resolve_pnu_via_vworld(prop1)
            self.assertEqual(pnu, '1162010100101000001')
            mock_get.assert_not_called()

        # 2) 같은 동네(관악구 봉천동) 2개 물건의 네이버 POI 조회 시 API는 최초 6회만 호출
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {
            'items': [{'title': '<b>봉천역</b>', 'mapx': '1269527000', 'mapy': '374812000'}]
        }
        svc = SpatialAndUrbanPlanService()
        with patch('properties.services.enrichment.httpx.get', return_value=fake_resp) as mock_get:
            res1 = svc.analyze_naver_poi(prop1)
            res2 = svc.analyze_naver_poi(prop2)
            self.assertEqual(res1['poi_summary']['source'], 'LIVE_NAVER')
            self.assertEqual(res2['poi_summary']['source'], 'LIVE_NAVER')
            self.assertAlmostEqual(res1['poi_summary']['subway']['lat'], 37.4812, places=4)
            self.assertAlmostEqual(res1['poi_summary']['subway']['lng'], 126.9527, places=4)
            self.assertAlmostEqual(res1['poi_summary']['bus_stop']['lat'], 37.4812, places=4)
            self.assertEqual(mock_get.call_count, 6)

        # 3) DB에 LIVE 출처가 이미 저장된 물건은 enrich_property_full 재호출 시 외부 API 호출 0회
        prop1.official_land_price = 500_000_000
        prop1.room_details = [{'unit': '101호', 'floor': '1층', 'room_type': '쓰리룸', 'area_m2': 84.9, 'area_pyeong': 25.68}]
        prop1.nearest_subway_name = '봉천역'
        prop1.poi_summary = res1['poi_summary']
        prop1.data_sources = {'land_price': 'LIVE_API', 'building': 'LIVE_API', 'geocode': 'LIVE_NCP', 'market_price': 'LIVE_API'}
        prop1.save()
        MarketPrice.objects.create(property=prop1, trade_type='SALE', avg_price=800_000_000, sample_count=3)

        with patch('properties.services.enrichment.httpx.get') as mock_get:
            enrich_property_full(prop1)
            mock_get.assert_not_called()

    def test_extract_poi_anchor_prefers_building_name_and_extracts_missing_dong(self):
        from properties.services.enrichment import SpatialAndUrbanPlanService

        svc = SpatialAndUrbanPlanService()
        prop_named = Property(
            sigungu='천안시 서북구',
            eupmyeondong='',
            bldg_name='두정역코아루스위트',
            road_addr='충청남도 천안시 서북구 두정동 2056 두정역코아루스위트 106동 10층1001호',
        )
        self.assertEqual(svc._extract_poi_anchor(prop_named), '두정역코아루스위트 주변')

        prop_generic = Property(
            sigungu='관악구',
            eupmyeondong='',
            bldg_name='관악구 봉천동 MULTI_HOUSE',
            road_addr='서울특별시 관악구 봉천동 65-30',
        )
        self.assertEqual(svc._extract_poi_anchor(prop_generic), '관악구 봉천동')

    def test_geocode_refines_coordinates_to_matching_dong_polygon(self):
        from unittest.mock import MagicMock, patch
        from django.test import override_settings
        from properties.services.enrichment import SpatialAndUrbanPlanService

        prop = Property.objects.create(
            unique_addr_hash='dong_geo_test_106',
            sido='충청남도',
            sigungu='천안시 서북구',
            lawd_cd='44133',
            road_addr='충청남도 천안시 서북구 두정동 2056 두정역코아루스위트 106동 10층1001호',
            bldg_name='두정역코아루스위트',
            building_type='APT',
        )

        ncp_resp = MagicMock(status_code=200)
        ncp_resp.json.return_value = {
            'addresses': [{'x': '127.1515860', 'y': '36.8275439', 'roadAddress': '충청남도 천안시 서북구 천안대로 969 두정역 코아루 스위트'}]
        }
        vworld_resp = MagicMock(status_code=200)
        vworld_resp.json.return_value = {
            'response': {
                'status': 'OK',
                'result': {
                    'featureCollection': {
                        'features': [
                            {
                                'properties': {'buld_nm': '서해그랑블', 'buld_nm_dc': '106동', 'rd_nm': '천안대로', 'buld_no': '947'},
                                'geometry': {'coordinates': [[[[127.1524, 36.8255], [127.1525, 36.8255], [127.1525, 36.8256], [127.1524, 36.8256]]]]},
                            },
                            {
                                'properties': {'buld_nm': '두정역 코아루 스위트', 'buld_nm_dc': '106동', 'rd_nm': '천안대로', 'buld_no': '969'},
                                'geometry': {'coordinates': [[[[127.1520, 36.8279], [127.1521, 36.8279], [127.1521, 36.8280], [127.1520, 36.8280]]]]},
                            },
                        ]
                    }
                },
            }
        }

        svc = SpatialAndUrbanPlanService()
        with override_settings(NCP_MAP_CLIENT_ID='real_ncp_id_1234', NCP_MAP_CLIENT_SECRET='real_ncp_sec_1234', VWORLD_API_KEY='real_vw_key_1234'):
            with patch('properties.services.enrichment.httpx.get', side_effect=[ncp_resp, vworld_resp]):
                lat, lng = svc.geocode_via_naver_cloud(prop, force_refresh=True)

        self.assertAlmostEqual(lat, 36.82795, places=4)
        self.assertAlmostEqual(lng, 127.15205, places=4)

    def test_official_land_price_retries_with_vworld_pnu_when_local_bjdong_is_wrong(self):
        from unittest.mock import patch, MagicMock
        from django.core.cache import cache
        from properties.services.enrichment import OfficialLandPriceService

        cache.clear()
        prop = Property.objects.create(
            unique_addr_hash='land_price_pnu_retry_001',
            sido='전북특별자치도',
            sigungu='군산시',
            eupmyeondong='나운동',
            lawd_cd='52130',
            full_bjdong_cd='5213010100',  # 잘못된 기본 법정동코드
            road_addr='전북특별자치도 군산시 나운동 489',
            jibun_addr='전북특별자치도 군산시 나운동 489',
            building_type='APT',
            land_area_m2=40.0,
        )

        empty_land_resp = MagicMock(status_code=200, text='{"response":{"totalCount":"0"}}')
        empty_land_resp.json.return_value = {'response': {'totalCount': '0'}}

        vworld_search_resp = MagicMock(status_code=200)
        vworld_search_resp.json.return_value = {
            'response': {'result': {'items': [{'id': '5213014400104890000'}]}}
        }

        real_land_resp = MagicMock(status_code=200, text='{"indvdLandPrices":{"field":[{"pblntfPclnd":"604500"}]}}')
        real_land_resp.json.return_value = {
            'indvdLandPrices': {'field': [{'pblntfPclnd': '604500'}]}
        }

        svc = OfficialLandPriceService()
        with override_settings(VWORLD_API_KEY='real_vw_key_1234', MOLIT_LAND_PRICE_API_KEY='real_vw_key_1234'):
            # 잘못된 PNU로 2개 연도 조회(empty 2회) -> VWorld 주소검색(1회) -> 실제 PNU로 조회(1회)
            with patch(
                'properties.services.enrichment.httpx.get',
                side_effect=[empty_land_resp, empty_land_resp, vworld_search_resp, real_land_resp],
            ):
                res = svc.fetch_official_land_price(prop)

        prop.refresh_from_db()
        self.assertEqual(res['source'], 'LIVE_API')
        self.assertEqual(res['per_m2'], 604500)
        self.assertEqual(res['total'], 604500 * 40)
        self.assertEqual(prop.full_bjdong_cd, '5213014400')

    def test_extract_land_area_and_parcel_area_for_non_apt(self):
        from unittest.mock import patch, MagicMock
        from django.core.cache import cache
        from auctions.crawler.document_parsers import extract_land_area_m2
        from properties.services.enrichment import OfficialLandPriceService

        self.assertEqual(extract_land_area_m2('전유면적 59.77㎡, 대지권 31.6045㎡'), 31.6045)
        self.assertEqual(extract_land_area_m2('대지면적: 198.4 m2'), 198.4)
        self.assertEqual(extract_land_area_m2('철근콘크리트조 59.77 ㎡'), 0.0)

        cache.clear()
        prop = Property.objects.create(
            unique_addr_hash='parcel_area_test_001',
            sido='서울특별시',
            sigungu='관악구',
            eupmyeondong='봉천동',
            lawd_cd='11620',
            full_bjdong_cd='1162010100',
            road_addr='서울특별시 관악구 봉천동 100-1',
            jibun_addr='서울특별시 관악구 봉천동 100-1',
            building_type='MULTI_HOUSE',
            land_area_m2=50.0,
        )
        land_price_resp = MagicMock(status_code=200, text='{"indvdLandPrices":{"field":[{"pblntfPclnd":"3000000"}]}}')
        land_price_resp.json.return_value = {'indvdLandPrices': {'field': [{'pblntfPclnd': '3000000'}]}}
        parcel_resp = MagicMock(status_code=200)
        parcel_resp.json.return_value = {'landCharacteristicss': {'field': [{'lndpclAr': '165.4'}]}}

        svc = OfficialLandPriceService()
        with override_settings(VWORLD_API_KEY='real_vw_key_1234', MOLIT_LAND_PRICE_API_KEY='real_vw_key_1234'):
            with patch('properties.services.enrichment.httpx.get', side_effect=[land_price_resp, parcel_resp]):
                res = svc.fetch_official_land_price(prop)

        prop.refresh_from_db()
        self.assertEqual(res['source'], 'LIVE_API')
        self.assertEqual(prop.land_area_m2, 165.4)
        self.assertEqual(res['total'], int(3000000 * 165.4))

    def test_geocode_backfills_road_addr_when_jibun_like(self):
        from unittest.mock import patch, MagicMock
        from django.core.cache import cache
        from django.test import override_settings
        from properties.services.enrichment import SpatialAndUrbanPlanService

        cache.clear()
        prop = Property.objects.create(
            unique_addr_hash='geocode_road_backfill_001',
            sido='서울특별시',
            sigungu='관악구',
            eupmyeondong='봉천동',
            lawd_cd='11620',
            road_addr='서울특별시 관악구 봉천동 964-2',
            jibun_addr='서울특별시 관악구 봉천동 964-2',
            building_type='VILLA',
            lat=37.48,
            lng=126.95,
            data_sources={'geocode': 'LIVE_NCP'},
        )
        ncp_resp = MagicMock(status_code=200)
        ncp_resp.json.return_value = {
            'addresses': [
                {
                    'x': '126.951234',
                    'y': '37.481234',
                    'roadAddress': '서울특별시 관악구 봉천로23다길 14',
                    'jibunAddress': '서울특별시 관악구 봉천동 964-2',
                }
            ]
        }

        svc = SpatialAndUrbanPlanService()
        with override_settings(NCP_MAP_CLIENT_ID='real_ncp_id_1234', NCP_MAP_CLIENT_SECRET='real_ncp_sec_1234', VWORLD_API_KEY=''):
            with patch('properties.services.enrichment.httpx.get', return_value=ncp_resp):
                lat, lng = svc.geocode_via_naver_cloud(prop, force_refresh=False)

        prop.refresh_from_db()
        self.assertEqual(prop.road_addr, '서울특별시 관악구 봉천로23다길 14')
        self.assertEqual(prop.jibun_addr, '서울특별시 관악구 봉천동 964-2')
        self.assertAlmostEqual(lat, 37.481234, places=5)
        self.assertAlmostEqual(lng, 126.951234, places=5)


