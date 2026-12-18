from django.core.management.base import BaseCommand, CommandError
from properties.models import Property
from auctions.models import TargetRegion, AuctionCase
from auctions.crawler.collector import CourtAuctionCollector
from auctions.crawler.pgj_live_client import CourtAuctionBlockedError, CourtAuctionNetworkError
from properties.services.enrichment import enrich_property_full
from analysis.services.rights_and_dividend import analyze_rights_and_red_flags
import asyncio
from django.utils import timezone


class Command(BaseCommand):
    help = '서버단에서 대법원 법원경매정보(courtauction.go.kr /pgj/*) 실시간 물건을 수집하고 시세·권리분석까지 적재합니다.'

    def add_arguments(self, parser):
        parser.add_argument('--lawd-cd', type=str, default=None, help='특정 법정동코드(5자리)만 수집')
        parser.add_argument('--fast', action='store_true', help='테스트용 슬립 단축 실행')
        parser.add_argument('--live', action='store_true', help='.env 설정과 무관하게 대법원 실서버 연결 우선 시도')
        parser.add_argument(
            '--live-only',
            action='store_true',
            help='가짜(Mock) 폴백을 사용하지 않고 실제 대법원 응답만 적재 (점검/타임아웃 시 즉시 에러 출력)',
        )
        parser.add_argument(
            '--purge-mock',
            action='store_true',
            help='실데이터 적재 성공 시 기존 샘플(Mock) 물건을 DB에서 정리',
        )

    def handle(self, *args, **options):
        lawd_cd = options.get('lawd_cd')
        fast = options.get('fast', False)
        strict_live = options.get('live_only', False)
        use_live = True if (options.get('live') or strict_live) else None

        if not TargetRegion.objects.exists():
            TargetRegion.objects.create(
                court_code='B000210',
                court_name='서울중앙지방법원',
                sido='서울특별시',
                sigungu='관악구',
                lawd_cd='11620',
                is_active=True,
            )
            self.stdout.write(self.style.WARNING('기본 수집 지역(서울 관악구 11620)을 생성했습니다.'))

        qs = TargetRegion.objects.filter(is_active=True)
        if lawd_cd:
            qs = qs.filter(lawd_cd=lawd_cd)
        regions = list(qs)

        collector = CourtAuctionCollector(
            fast_test_mode=fast,
            use_live_site=use_live,
            strict_live=strict_live,
        )

        try:
            fetched_payloads = asyncio.run(collector.fetch_all_regions_async(regions))
        except (CourtAuctionBlockedError, CourtAuctionNetworkError) as exc:
            raise CommandError(
                f'대법원 법원경매정보(courtauction.go.kr) 실서버 연결 실패: {exc}\n'
                f'※ 대법원 경매 시스템 심야/새벽 정기점검 시간대(보통 23:00~06:00)이거나 방화벽 응답 지연일 수 있습니다. '
                f'주간 운영 시간대에 다시 `python manage.py crawl_auctions --live-only --purge-mock`을 실행해 주세요.'
            ) from exc

        if options.get('purge_mock') and collector.last_run_source == 'LIVE_COURTAUCTION':
            Property.objects.all().delete()
            self.stdout.write(self.style.WARNING('기존 샘플(Mock) 데이터를 모두 정리했습니다.'))

        collected_cases: list[AuctionCase] = []
        for region, bundles in fetched_payloads:
            for bundle in bundles:
                case = collector.persist_bundle(region, bundle)
                if case:
                    collected_cases.append(case)
            region.last_crawled_at = timezone.now()
            region.save(update_fields=['last_crawled_at'])

        # 수집 직후 정밀 시세·입지·권리분석 자동 연동 (동일 Property 중복 분석 방지)
        enriched_prop_ids: set[int] = set()
        for case in collected_cases:
            if case.property_id not in enriched_prop_ids:
                enrich_property_full(
                    case.property,
                    land_appraisal_hint=case.land_appraisal_price,
                    total_appraisal_hint=case.appraisal_price,
                    appraisal_text_hint=case.appraisal_summary,
                )
                enriched_prop_ids.add(case.property_id)
            analyze_rights_and_red_flags(case)

        src_badge = '실제 대법원(courtauction.go.kr)' if collector.last_run_source == 'LIVE_COURTAUCTION' else 'Mock Fallback(대법원 서버 무응답/점검 중)'
        self.stdout.write(
            self.style.SUCCESS(f'[{src_badge}] 총 {len(collected_cases)}건의 경매 사건 수집 및 입지·권리분석 완료.')
        )
