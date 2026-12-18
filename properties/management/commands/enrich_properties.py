from django.core.management.base import BaseCommand
from properties.models import Property
from properties.services.enrichment import enrich_property_full


class Command(BaseCommand):
    help = '수집된 모든 Property에 대해 공시지가, 동적 확장 실거래가, 노후도/정비구역, 공도·사도, 방 면적 및 입지 등급을 산출합니다.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--force-refresh',
            action='store_true',
            help='이미 실조회(LIVE)된 데이터가 있어도 외부 API를 강제로 재조회합니다.',
        )

    def handle(self, *args, **options):
        force_refresh = options.get('force_refresh', False)
        props = Property.objects.prefetch_related('auction_cases').all()
        count = 0
        for prop in props:
            latest_case = prop.auction_cases.order_by('-created_at').first()
            land_hint = latest_case.land_appraisal_price if latest_case else 0
            total_hint = latest_case.appraisal_price if latest_case else 0
            text_hint = latest_case.appraisal_summary if latest_case else ''
            enrich_property_full(
                prop,
                land_appraisal_hint=land_hint,
                total_appraisal_hint=total_hint,
                appraisal_text_hint=text_hint,
                force_refresh=force_refresh,
            )
            count += 1
        self.stdout.write(self.style.SUCCESS(f'총 {count}개 물건의 정밀 시세·지형·도로·방 구성·입지등급 분석 완료.'))
