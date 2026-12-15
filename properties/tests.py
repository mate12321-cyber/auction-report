from datetime import date
from django.test import TestCase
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

