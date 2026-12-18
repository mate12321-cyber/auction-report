from django.core.management.base import BaseCommand
from auctions.models import TargetRegion
from analysis.models import AlertRule
from auctions.crawler.collector import run_crawler_sync
from properties.models import Property
from properties.services.enrichment import enrich_property_full
from analysis.services.rights_and_dividend import analyze_rights_and_red_flags
from analysis.services.telegram_notifier import TelegramNotificationService
from auctions.models import AuctionCase


class Command(BaseCommand):
    help = '초기 다중 지역 샘플 데이터 시딩 또는 정기 배치(크롤링 -> 입지/시세/방 분석 -> 권리/배당 분석 -> 텔레그램 알림)를 원스톱 실행합니다.'

    def add_arguments(self, parser):
        parser.add_argument('--seed-regions', action='store_true', help='다중 지역(서울 관악구, 충남 천안시 서북구, 전북 익산시/군산시, 경기 성남 분당구) 기본 시드 생성')
        parser.add_argument('--fast', action='store_true', help='크롤러 대기시간 단축 모드')
        parser.add_argument('--mock-only', action='store_true', help='테스트용 Mock 피드 강제 사용')

    def handle(self, *args, **options):
        if options.get('seed_regions') or not TargetRegion.objects.exists():
            default_regions = [
                ('B000210', '서울중앙지방법원', '서울특별시', '관악구', '11620', True),
                ('B280814', '대전지방법원 천안지원', '충청남도', '천안시 서북구', '44133', True),
                ('B000521', '전주지방법원 군산지원', '전북특별자치도', '익산시', '52140', True),
                ('B000521', '전주지방법원 군산지원', '전북특별자치도', '군산시', '52130', True),
                ('B250825', '수원지방법원 성남지원', '경기도', '성남시 분당구', '41135', False),
            ]
            for c_code, c_name, sido, sigungu, lawd, active in default_regions:
                TargetRegion.objects.get_or_create(
                    court_code=c_code,
                    lawd_cd=lawd,
                    defaults={
                        'court_name': c_name,
                        'sido': sido,
                        'sigungu': sigungu,
                        'is_active': active,
                    },
                )

        if not AlertRule.objects.exists():
            AlertRule.objects.create(
                name='역세권 우량 수익형·아파트 특가 알림',
                categories=['APT', 'MULTI_HOUSE', 'COMMERCIAL_HOUSE'],
                max_price_ratio=85.0,
                allow_senior_tenant=False,
                allow_violated=False,
                min_location_grade='A',
                is_active=True,
            )

        # 1. 크롤링
        use_live = False if options.get('mock_only') else None
        cases = run_crawler_sync(fast_test_mode=options.get('fast', False), use_live_site=use_live)
        self.stdout.write(f'[1/4] 크롤러 수집 완료: {len(cases)}건')

        # 2. 시세/입지/지형/도로/방 정밀 분석
        for prop in Property.objects.prefetch_related('auction_cases').all():
            latest = prop.auction_cases.order_by('-created_at').first()
            enrich_property_full(
                prop,
                land_appraisal_hint=latest.land_appraisal_price if latest else 0,
                total_appraisal_hint=latest.appraisal_price if latest else 0,
                appraisal_text_hint=latest.appraisal_summary if latest else '',
            )
        self.stdout.write('[2/4] 공시지가·동적확장 실거래가·노후도·방 면적·입지점수 산출 완료')

        # 3. 권리분석 및 Red Flag 판별
        for case in AuctionCase.objects.select_related('property').prefetch_related('tenants', 'registry_records').all():
            analyze_rights_and_red_flags(case)
        self.stdout.write('[3/4] 말소기준권리·인수권리·위험태그(Red Flag) 판별 완료')

        # 4. 텔레그램 알림 평가 및 발송
        sent = TelegramNotificationService().evaluate_and_notify_all()
        self.stdout.write(self.style.SUCCESS(f'[4/4] 알림 규칙 매칭 발송 완료: {len(sent)}건'))
