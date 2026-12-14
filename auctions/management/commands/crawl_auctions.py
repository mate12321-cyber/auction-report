from django.core.management.base import BaseCommand
from auctions.models import TargetRegion
from auctions.crawler.collector import run_crawler_sync


class Command(BaseCommand):
    help = '활성화된 TargetRegion(관할 법원/법정동코드)을 대상으로 대법원 경매 물건 및 문건을 증분 수집합니다.'

    def add_arguments(self, parser):
        parser.add_argument('--lawd-cd', type=str, default=None, help='특정 법정동코드(5자리)만 수집')
        parser.add_argument('--fast', action='store_true', help='테스트용 슬립 단축 실행')

    def handle(self, *args, **options):
        lawd_cd = options.get('lawd_cd')
        fast = options.get('fast', False)

        if not TargetRegion.objects.exists():
            TargetRegion.objects.create(
                court_code='2110',
                court_name='서울중앙지방법원',
                sido='서울특별시',
                sigungu='관악구',
                lawd_cd='11620',
                is_active=True,
            )
            self.stdout.write(self.style.WARNING('등록된 TargetRegion이 없어 기본 샘플 지역(서울 관악구 11620)을 생성했습니다.'))

        cases = run_crawler_sync(lawd_cd_filter=lawd_cd, fast_test_mode=fast)
        self.stdout.write(self.style.SUCCESS(f'총 {len(cases)}건의 경매 사건 및 정밀 문건 적재 완료.'))
