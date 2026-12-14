from django.core.management.base import BaseCommand
from auctions.models import AuctionCase
from analysis.services.rights_and_dividend import analyze_rights_and_red_flags


class Command(BaseCommand):
    help = '모든 경매 사건에 대해 말소기준권리, 매수인 인수권리 유무, 추정 인수보증금 및 Red Flag 위험 태그를 판별합니다.'

    def handle(self, *args, **options):
        cases = AuctionCase.objects.select_related('property').prefetch_related('tenants', 'registry_records').all()
        count = 0
        for case in cases:
            analyze_rights_and_red_flags(case)
            count += 1
        self.stdout.write(self.style.SUCCESS(f'총 {count}건의 권리분석 및 Red Flag 판별 완료.'))
