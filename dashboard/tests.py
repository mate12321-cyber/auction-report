from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from auctions.models import AuctionCase
from analysis.models import AlertRule
from analysis.services.telegram_notifier import TelegramNotificationService


class Phase5DashboardAndTelegramTest(TestCase):
    def setUp(self):
        call_command('run_pipeline', '--seed-regions', '--fast', '--mock-only')

    def test_collapsible_master_detail_dashboard_and_htmx_report(self):
        resp = self.client.get(reverse('dashboard:index'))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')

        # 최초 로딩 시 좌측 접기/펼치기 버튼 및 미선택 안내 화면 확인
        self.assertIn('sidebar-toggle-btn', html)
        self.assertIn('◀ 목록 접기', html)
        self.assertIn('좌측 목록에서 분석할 경매 물건을 선택해 주세요.', html)
        self.assertNotIn('case-card-item active', html)

        # 좌측 리스트 클릭 시 HTMX 비동기 우측 1페이지 보고서 렌더링 검증
        target_case = AuctionCase.objects.exclude(status='SOLD').last()
        partial_resp = self.client.get(
            reverse('dashboard:case_report_partial', args=[target_case.id]),
            HTTP_HX_REQUEST='true',
        )
        self.assertEqual(partial_resp.status_code, 200)
        partial_html = partial_resp.content.decode('utf-8')
        self.assertIn(target_case.case_no, partial_html)
        self.assertIn('토지 / 건물 분리 감정가', partial_html)
        self.assertIn('국토부 개별공시지가 비교', partial_html)
        self.assertIn('주변 500m 건축물 노후도', partial_html)
        self.assertIn('접면 도로 폭(m) 및 공도/사도', partial_html)
        self.assertIn('환산 면적 (평, 3.3058㎡ 기준)', partial_html)
        self.assertIn('인터랙티브 입찰가 연동 배당 & 연 수익률(ROI) 시뮬레이터', partial_html)
        self.assertNotIn('<html', partial_html)

        # 예상 입찰금액 변경 시 HTMX 배당 테이블 갱신 검증
        div_resp = self.client.get(
            reverse('analysis:simulate_dividend', args=[target_case.id]),
            {'bid_price': str(target_case.min_price + 50_000_000), 'format': 'html'},
            HTTP_HX_REQUEST='true',
        )
        self.assertEqual(div_resp.status_code, 200)
        self.assertIn('배당 수령액 (받는 금액)', div_resp.content.decode('utf-8'))

        # 기본 상태(위험물건 제외) 및 토글 상태(위험물건만 보기) 필터 검증
        clean_resp = self.client.get(reverse('dashboard:index'))
        self.assertEqual(clean_resp.status_code, 200)
        self.assertNotIn('드림캐슬빌라', clean_resp.content.decode('utf-8'))

        risk_resp = self.client.get(reverse('dashboard:index'), {'only_risk': '1'})
        self.assertEqual(risk_resp.status_code, 200)
        self.assertIn('드림캐슬빌라', risk_resp.content.decode('utf-8'))

    def test_case_no_accordion_grouping_and_sibling_switcher(self):
        base = AuctionCase.objects.exclude(status='SOLD').first()
        sib = AuctionCase.objects.create(
            property=base.property,
            region=base.region,
            case_no=base.case_no,
            item_no=base.item_no + 1,
            category=base.category,
            appraisal_price=base.appraisal_price,
            min_price=base.min_price - 10_000_000,
            next_auction_date=base.next_auction_date,
            status=base.status,
        )

        resp = self.client.get(reverse('dashboard:index'), {'case_id': sib.id})
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn('case-group is-open', html)
        self.assertIn('총 2건', html)
        self.assertIn(f'물건 {base.item_no}', html)
        self.assertIn(f'물건 {sib.item_no}', html)
        self.assertIn('sibling-switcher-bar', html)
        self.assertIn(f'◀ 물건 {base.item_no}', html)

    def test_telegram_alert_rule_matching(self):
        self.assertTrue(AlertRule.objects.filter(is_active=True).exists())
        sent = TelegramNotificationService().evaluate_and_notify_all(force_resend=True)
        self.assertGreaterEqual(len(sent), 1)
        self.assertTrue(sent[0]['delivered'])
        self.assertIn('경매 우량물건 알림', sent[0]['message'])


class Phase6MultiRegionAndRecoveryIntegrationTest(TestCase):
    def test_multi_region_isolation_and_filtering(self):
        from auctions.models import TargetRegion

        # 3개 지역 등록: 서울 관악구(활성), 충남 천안 서북구(활성), 부산 해운대구(비활성)
        TargetRegion.objects.create(
            court_code='2110',
            court_name='서울중앙지방법원',
            sido='서울특별시',
            sigungu='관악구',
            lawd_cd='11620',
            is_active=True,
        )
        TargetRegion.objects.create(
            court_code='2811',
            court_name='대전지방법원 천안지원',
            sido='충청남도',
            sigungu='천안시 서북구',
            lawd_cd='44133',
            is_active=True,
        )
        TargetRegion.objects.create(
            court_code='2312',
            court_name='부산지방법원 동부지원',
            sido='부산광역시',
            sigungu='해운대구',
            lawd_cd='26350',
            is_active=False,
        )

        call_command('run_pipeline', '--fast', '--mock-only')

        # 비활성화된 부산 해운대구(26350)는 수집되지 않아야 함
        self.assertEqual(AuctionCase.objects.filter(property__lawd_cd='26350').count(), 0)
        # 활성화된 두 지역(11620, 44133)은 각각 독립적으로 수집·분석되어야 함
        self.assertGreaterEqual(AuctionCase.objects.filter(property__lawd_cd='11620').count(), 4)
        self.assertGreaterEqual(AuctionCase.objects.filter(property__lawd_cd='44133').count(), 4)

        # 대시보드 lawd_cd 필터링 격리 검증
        resp_gwanak = self.client.get(reverse('dashboard:index'), {'lawd_cd': '11620'})
        html_gwanak = resp_gwanak.content.decode('utf-8')
        self.assertIn('관악구 리버뷰하임', html_gwanak)
        self.assertNotIn('천안시 서북구 리버뷰하임', html_gwanak)

        resp_cheonan = self.client.get(reverse('dashboard:index'), {'lawd_cd': '44133'})
        html_cheonan = resp_cheonan.content.decode('utf-8')
        self.assertIn('천안시 서북구 리버뷰하임', html_cheonan)
        self.assertNotIn('관악구 리버뷰하임', html_cheonan)

        # 전체 활성 지역 선택 불가 및 기본 단일 지역 강제 검증
        resp_default = self.client.get(reverse('dashboard:index'))
        html_default = resp_default.content.decode('utf-8')
        self.assertNotIn('전체 활성 지역', html_default)
        self.assertIn('관악구 리버뷰하임', html_default)
        self.assertNotIn('천안시 서북구 리버뷰하임', html_default)

        resp_empty_lawd = self.client.get(reverse('dashboard:index'), {'lawd_cd': ''})
        html_empty_lawd = resp_empty_lawd.content.decode('utf-8')
        self.assertIn('관악구 리버뷰하임', html_empty_lawd)
        self.assertNotIn('천안시 서북구 리버뷰하임', html_empty_lawd)

    def test_sparse_market_auto_expansion_and_api_quota_cache_fallback(self):
        from django.core.cache import cache
        from properties.models import Property
        from properties.services.enrichment import RealTradeMarketService

        call_command('run_pipeline', '--seed-regions', '--fast', '--mock-only')
        prop = Property.objects.filter(building_type='COMMERCIAL_HOUSE').first()
        svc = RealTradeMarketService()

        # 1) 표본이 반경 300m/12개월에 1건뿐이고 850m/32개월에 2건이 있을 때 -> 1000m/36개월로 자동 확장 확인
        sparse_samples = [
            {'name': '근접1건', 'distance_m': 220, 'months_ago': 4, 'deal_date': '2026-08-01', 'price': 1_800_000_000, 'area_m2': 450},
            {'name': '원거리1', 'distance_m': 820, 'months_ago': 28, 'deal_date': '2024-08-01', 'price': 1_950_000_000, 'area_m2': 450},
            {'name': '원거리2', 'distance_m': 910, 'months_ago': 33, 'deal_date': '2024-03-01', 'price': 2_100_000_000, 'area_m2': 450},
        ]
        mp = svc.compute_and_save_market_price(prop, appraisal_hint=2_000_000_000, simulated_transactions=sparse_samples)
        self.assertTrue(mp.is_expanded_search)
        self.assertEqual(mp.search_radius_m, 1000)
        self.assertEqual(mp.search_months, 36)
        self.assertEqual(mp.sample_count, 3)
        self.assertEqual(mp.min_price, 1_800_000_000)
        self.assertEqual(mp.max_price, 2_100_000_000)

        # 2) 공공 API 일일 호출 한도 초과(429) 상황에서도 캐시/Mock 폴백으로 에러 없이 복구 동작 검증
        cache.clear()
        mp_fallback = svc.compute_and_save_market_price(prop, appraisal_hint=2_000_000_000, force_quota_exceeded=True)
        self.assertGreater(mp_fallback.avg_price, 0)
        self.assertGreaterEqual(mp_fallback.sample_count, 3)

        # 두 번째 호출 시에는 캐시 히트로 즉시 복구되는지 확인
        cache_key = f"real_trades:{prop.lawd_cd}:{prop.building_type}:{prop.unique_addr_hash}"
        self.assertIsNotNone(cache.get(cache_key))

    def test_case_card_displays_unit_label_for_single_and_subitem_cards(self):
        from datetime import date
        from auctions.models import TargetRegion
        from properties.models import Property

        region = TargetRegion.objects.create(
            court_code='2811',
            court_name='대전지방법원 천안지원',
            sido='충청남도',
            sigungu='천안시 서북구',
            lawd_cd='44133',
            is_active=True,
        )
        prop_single = Property.objects.create(
            unique_addr_hash='unit-test-single-102-1001',
            sido='충청남도',
            sigungu='천안시 서북구',
            lawd_cd='44133',
            road_addr='충청남도 천안시 서북구 천일고2길 113-16 102동 10층1001호 (신당동,에스씨그린아파트)',
            bldg_name='에스씨그린아파트',
            building_type='APT',
        )
        prop_sub = Property.objects.create(
            unique_addr_hash='unit-test-sub-101-202',
            sido='충청남도',
            sigungu='천안시 서북구',
            lawd_cd='44133',
            road_addr='충청남도 천안시 서북구 천일고2길 113-16 101동 2층202호 (신당동,에스씨그린아파트)',
            bldg_name='에스씨그린아파트',
            building_type='APT',
        )

        self.assertEqual(prop_single.unit_label, '102동 1001호')
        self.assertEqual(prop_sub.unit_label, '101동 202호')

        single_case = AuctionCase.objects.create(
            property=prop_single,
            region=region,
            case_no='2026타경99001',
            item_no=1,
            category='APT',
            appraisal_price=300_000_000,
            min_price=210_000_000,
            next_auction_date=date(2026, 12, 30),
            status='IN_PROGRESS',
        )
        sub_case_1 = AuctionCase.objects.create(
            property=prop_single,
            region=region,
            case_no='2026타경99002',
            item_no=1,
            category='APT',
            appraisal_price=300_000_000,
            min_price=210_000_000,
            next_auction_date=date(2026, 12, 30),
            status='IN_PROGRESS',
        )
        sub_case_2 = AuctionCase.objects.create(
            property=prop_sub,
            region=region,
            case_no='2026타경99002',
            item_no=2,
            category='APT',
            appraisal_price=300_000_000,
            min_price=210_000_000,
            next_auction_date=date(2026, 12, 30),
            status='IN_PROGRESS',
        )

        resp = self.client.get(reverse('dashboard:index'), {'case_id': sub_case_1.id})
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn('<span class="case-unit-tag">102동 1001호</span>', html)
        self.assertIn('<span class="case-unit-tag">101동 202호</span>', html)
        self.assertGreaterEqual(html.count('<span class="case-unit-tag">102동 1001호</span>'), 2)
        self.assertTrue(single_case.id)
        self.assertTrue(sub_case_2.id)

    def test_price_range_filter_and_desktop_toggle_and_htmx_kpi_oob(self):
        from datetime import date
        from auctions.models import TargetRegion
        from properties.models import Property

        region = TargetRegion.objects.create(
            court_code='2811',
            court_name='대전지방법원 천안지원',
            sido='충청남도',
            sigungu='천안시 서북구',
            lawd_cd='44133',
            is_active=True,
        )
        prop_low = Property.objects.create(
            unique_addr_hash='price-test-low',
            sido='충청남도',
            sigungu='천안시 서북구',
            lawd_cd='44133',
            road_addr='충청남도 천안시 서북구 테스트로 1',
            bldg_name='소액테스트빌라',
            building_type='VILLA',
        )
        prop_mid = Property.objects.create(
            unique_addr_hash='price-test-mid',
            sido='충청남도',
            sigungu='천안시 서북구',
            lawd_cd='44133',
            road_addr='충청남도 천안시 서북구 테스트로 2',
            bldg_name='중가테스트아파트',
            building_type='APT',
        )
        prop_high = Property.objects.create(
            unique_addr_hash='price-test-high',
            sido='충청남도',
            sigungu='천안시 서북구',
            lawd_cd='44133',
            road_addr='충청남도 천안시 서북구 테스트로 3',
            bldg_name='고가테스트주택',
            building_type='MULTI_HOUSE',
        )

        AuctionCase.objects.create(
            property=prop_low,
            region=region,
            case_no='2026타경88001',
            item_no=1,
            category='VILLA',
            appraisal_price=120_000_000,
            min_price=85_000_000,
            next_auction_date=date(2026, 12, 30),
            status='IN_PROGRESS',
        )
        AuctionCase.objects.create(
            property=prop_mid,
            region=region,
            case_no='2026타경88002',
            item_no=1,
            category='APT',
            appraisal_price=350_000_000,
            min_price=245_000_000,
            next_auction_date=date(2026, 12, 30),
            status='IN_PROGRESS',
        )
        AuctionCase.objects.create(
            property=prop_high,
            region=region,
            case_no='2026타경88003',
            item_no=1,
            category='MULTI_HOUSE',
            appraisal_price=1_500_000_000,
            min_price=1_200_000_000,
            next_auction_date=date(2026, 12, 30),
            status='IN_PROGRESS',
        )

        # 1) 데스크톱에서도 필터 토글 버튼이 노출되고 active-filter-bar 및 가격 슬라이더·중복선택 체크박스가 존재해야 함
        resp = self.client.get(reverse('dashboard:index'), {'lawd_cd': '44133'})
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn('id="filter-toggle-btn" class="btn btn-filter-toggle"', html)
        self.assertNotIn('id="filter-toggle-btn" class="btn mobile-only-btn"', html)
        self.assertIn('id="active-filter-bar"', html)
        self.assertIn('id="price-slider-min"', html)
        self.assertIn('id="price-slider-max"', html)
        self.assertIn('name="price_min"', html)
        self.assertIn('name="price_max"', html)

        # 2) 용도 중복 선택 필터 (아파트 + 다가구주택)
        resp_multi_cat = self.client.get(
            reverse('dashboard:index'),
            {'lawd_cd': '44133', 'category': ['APT', 'MULTI_HOUSE']},
        )
        html_multi_cat = resp_multi_cat.content.decode('utf-8')
        self.assertIn('중가테스트아파트', html_multi_cat)
        self.assertIn('고가테스트주택', html_multi_cat)
        self.assertNotIn('소액테스트빌라', html_multi_cat)

        # 3) 슬라이더 가격대 필터 (1억 ~ 3억)
        resp_mid = self.client.get(reverse('dashboard:index'), {'lawd_cd': '44133', 'price_min': '1', 'price_max': '3'})
        html_mid = resp_mid.content.decode('utf-8')
        self.assertIn('중가테스트아파트', html_mid)
        self.assertNotIn('소액테스트빌라', html_mid)
        self.assertNotIn('고가테스트주택', html_mid)

        # 3) 직접 입력 가격대 필터 (최소/최대 역전 입력도 안전하게 보정) + 목록 건수 갱신
        resp_custom = self.client.get(
            reverse('dashboard:index'),
            {'lawd_cd': '44133', 'price_range': 'custom', 'price_min': '10', 'price_max': '15'},
            HTTP_HX_REQUEST='true',
            HTTP_HX_TARGET='master-case-list-container',
        )
        self.assertEqual(resp_custom.status_code, 200)
        html_custom = resp_custom.content.decode('utf-8')
        self.assertIn('고가테스트주택', html_custom)
        self.assertNotIn('중가테스트아파트', html_custom)
        self.assertIn('조회 결과 <strong>1건</strong>', html_custom)

        # 4) 최소/최대가 반대로 입력되어도 보정되어 정상 조회
        resp_swapped = self.client.get(
            reverse('dashboard:index'),
            {'lawd_cd': '44133', 'price_range': 'custom', 'price_min': '3', 'price_max': '2'},
        )
        html_swapped = resp_swapped.content.decode('utf-8')
        self.assertIn('중가테스트아파트', html_swapped)
        self.assertNotIn('소액테스트빌라', html_swapped)


