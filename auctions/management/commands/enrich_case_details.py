import asyncio
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from auctions.crawler.pgj_live_client import (
    CourtAuctionPgjLiveClient,
    parse_case_schedules,
    parse_ymd_str,
    strip_html_tags,
)
from auctions.models import AuctionCase, ScheduleHistory


class Command(BaseCommand):
    help = 'Playwright 없이 대법원 경량 JSON API(fetch_case_detail)로 배당요구종기일·이해관계인·기일내역을 보강합니다.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--limit',
            type=int,
            default=60,
            help='1회 실행 시 조회할 최대 사건 수 (기본 60건)',
        )
        parser.add_argument(
            '--grades',
            type=str,
            default='S,A',
            help='우선 조회할 입지 등급 (쉼표 구분, 예: S,A 또는 ALL)',
        )
        parser.add_argument(
            '--fast',
            action='store_true',
            help='요청 간 대기 시간 단축',
        )

    def handle(self, *args, **options):
        limit = max(1, options['limit'])
        grades_raw = (options['grades'] or 'S,A').strip().upper()
        fast = options['fast']

        qs = AuctionCase.objects.select_related('region', 'property').filter(
            Q(dividend_req_deadline__isnull=True) | Q(recent_documents=[])
        )
        if grades_raw != 'ALL':
            grade_list = [g.strip() for g in grades_raw.split(',') if g.strip()]
            qs = qs.filter(property__location_grade__in=grade_list)

        today = timezone.localdate()
        qs = qs.filter(next_auction_date__gte=today).order_by('next_auction_date', 'id')
        targets = list(qs[:limit])

        if not targets:
            self.stdout.write(self.style.SUCCESS('보강할 대상 사건이 없습니다.'))
            return

        self.stdout.write(f'경량 사건상세 보강 시작: {len(targets)}건 (grades={grades_raw})')
        updated_count = asyncio.run(self._enrich_async(targets, fast=fast))
        self.stdout.write(self.style.SUCCESS(f'경량 사건상세 보강 완료: {updated_count}건 갱신'))

    async def _enrich_async(self, targets: list[AuctionCase], fast: bool = False) -> int:
        client = CourtAuctionPgjLiveClient(fast_test_mode=fast)
        client.max_calls = max(client.max_calls, len(targets) * 4 + 20)
        updated = 0

        for case in targets:
            detail = await client.fetch_case_detail(case.region.court_code, case.case_no)
            if not isinstance(detail, dict):
                continue

            changed_fields: list[str] = []

            dl_rows = detail.get('dlt_dstrtDemnLstprdDts') or []
            if dl_rows and isinstance(dl_rows, list):
                dl_dt = parse_ymd_str(dl_rows[0].get('dstrtDemnLstprdYmd'))
                if dl_dt and case.dividend_req_deadline != dl_dt:
                    case.dividend_req_deadline = dl_dt
                    changed_fields.append('dividend_req_deadline')

            intrps = detail.get('dlt_rletCsIntrpsLst') or []
            docs: list[dict] = []
            for person in intrps[:6]:
                kind = strip_html_tags(
                    person.get('auctnIntrpsDvsNm')
                    or person.get('auctnIntrpsDvsNm1')
                    or person.get('auctnIntrpsDvsNm2')
                )
                nm = strip_html_tags(
                    person.get('intrpsNm')
                    or person.get('intrpsNm1')
                    or person.get('intrpsNm2')
                )
                if kind or nm:
                    docs.append({'date': '-', 'title': f'사건 이해관계인 등록 ({kind})', 'submitter': nm})
            if docs and not case.recent_documents:
                case.recent_documents = docs
                changed_fields.append('recent_documents')

            if changed_fields:
                await asyncio.to_thread(case.save, update_fields=changed_fields)
                updated += 1

            schedules = parse_case_schedules(
                detail, item_no=case.item_no, fallback_min_price=case.min_price
            )
            if schedules:
                await asyncio.to_thread(self._sync_schedules, case, schedules)

        return updated

    @staticmethod
    def _sync_schedules(case: AuctionCase, schedules: list[tuple]) -> None:
        if len(schedules) <= case.schedules.count():
            return
        ScheduleHistory.objects.filter(case=case).delete()
        ScheduleHistory.objects.bulk_create([
            ScheduleHistory(
                case=case,
                round_no=r_no,
                auction_date=s_dt,
                min_price=s_min,
                result=s_res,
            )
            for r_no, s_dt, s_min, s_res in schedules
        ])
