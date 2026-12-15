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

        # 좌측 접기/펼치기 버튼, 토지/건물 분리 감정가, 공시지가, 노후도, 도로 공도/사도, 방 면적(㎡/평), 시뮬레이터 포함 확인
        self.assertIn('sidebar-toggle-btn', html)
        self.assertIn('◀ 목록 접기', html)
        self.assertIn('토지 / 건물 분리 감정가', html)
        self.assertIn('국토부 개별공시지가 비교', html)
        self.assertIn('주변 500m 건축물 노후도', html)
        self.assertIn('접면 도로 폭(m) 및 공도/사도', html)
        self.assertIn('환산 면적 (평, 3.3058㎡ 기준)', html)
        self.assertIn('인터랙티브 입찰가 연동 배당 & 연 수익률(ROI) 시뮬레이터', html)

        # 좌측 리스트 클릭 시 HTMX 비동기 우측 1페이지 보고서 렌더링 검증
        target_case = AuctionCase.objects.exclude(status='SOLD').last()
        partial_resp = self.client.get(
            reverse('dashboard:case_report_partial', args=[target_case.id]),
            HTTP_HX_REQUEST='true',
        )
        self.assertEqual(partial_resp.status_code, 200)
        partial_html = partial_resp.content.decode('utf-8')
        self.assertIn(target_case.case_no, partial_html)
        self.assertNotIn('<html', partial_html)

        # 예상 입찰금액 변경 시 HTMX 배당 테이블 갱신 검증
        div_resp = self.client.get(
            reverse('analysis:simulate_dividend', args=[target_case.id]),
            {'bid_price': str(target_case.min_price + 50_000_000), 'format': 'html'},
            HTTP_HX_REQUEST='true',
        )
        self.assertEqual(div_resp.status_code, 200)
        self.assertIn('배당 수령액 (받는 금액)', div_resp.content.decode('utf-8'))

        # 위험물건 제외 필터 검증 (위반건축물/사도 빌라가 제외되는지 확인)
        clean_resp = self.client.get(reverse('dashboard:index'), {'exclude_risk': '1'})
        self.assertEqual(clean_resp.status_code, 200)
        self.assertNotIn('드림캐슬빌라', clean_resp.content.decode('utf-8'))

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

