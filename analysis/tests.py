from datetime import date
import pymupdf as fitz
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from properties.models import Property
from auctions.models import TargetRegion, AuctionCase, Tenant, RegistryRecord
from analysis.services.rights_and_dividend import (
    analyze_rights_and_red_flags,
    simulate_dividend_distribution,
    parse_registry_pdf_and_save,
)


class Phase4RightsDividendAndPdfTest(TestCase):
    def setUp(self):
        self.region = TargetRegion.objects.create(
            court_code='2110',
            court_name='서울중앙지방법원',
            sido='서울특별시',
            sigungu='관악구',
            lawd_cd='11620',
            is_active=True,
        )
        self.prop = Property.objects.create(
            unique_addr_hash='phase4_multi_tenant_hash',
            sido='서울특별시',
            sigungu='관악구',
            lawd_cd='11620',
            road_addr='서울특별시 관악구 남부순환로 1800',
            bldg_name='관악하이츠 다가구',
            building_type='MULTI_HOUSE',
            is_violated=True,
            violation_detail='옥탑 불법증축 12㎡',
            road_ownership='PRIVATE',
            road_width_m=3.5,
        )
        self.case = AuctionCase.objects.create(
            property=self.prop,
            region=self.region,
            case_no='2026타경55501',
            item_no=1,
            category='MULTI_HOUSE',
            appraisal_price=1_200_000_000,
            land_appraisal_price=800_000_000,
            bldg_appraisal_price=400_000_000,
            min_price=800_000_000,
            earliest_right_date=date(2021, 6, 1),
            dividend_req_deadline=date(2026, 4, 30),
            spec_warnings=['유치권 신고서 제출되어 있으나 성립여부 불분명', '위반건축물 표기됨'],
        )
        # 말소기준권리 근저당 (2021-06-01, 5억)
        RegistryRecord.objects.create(
            case=self.case,
            section='EUL',
            rank_no='1',
            receipt_date=date(2021, 6, 1),
            right_type='근저당권',
            holder='주식회사국민은행',
            claim_amount=500_000_000,
            is_extinguished=True,
        )
        # 당해세 압류 (2025-02-01, 2,000만)
        RegistryRecord.objects.create(
            case=self.case,
            section='GAP',
            rank_no='2',
            receipt_date=date(2025, 2, 1),
            right_type='압류(당해세)',
            holder='관악세무서(당해세)',
            claim_amount=20_000_000,
            is_extinguished=True,
        )
        # 후순위 근저당 (2023-03-01, 3억)
        RegistryRecord.objects.create(
            case=self.case,
            section='EUL',
            rank_no='2',
            receipt_date=date(2023, 3, 1),
            right_type='근저당권',
            holder='새마을금고',
            claim_amount=300_000_000,
            is_extinguished=True,
        )

        # 임차인 1: 선순위 대항력 + 배당요구 미신청 (보증금 1.5억 -> 전액 인수 대상!)
        Tenant.objects.create(
            case=self.case,
            name='김선순',
            occupied_part='401호',
            usage='주거',
            move_in_date=date(2020, 3, 10),
            fixed_date=date(2020, 3, 10),
            dividend_req_date=None,
            deposit=150_000_000,
        )
        # 임차인 2: 소액임차인 (말소기준권리 2021-06-01 당시 서울 1.5억 이하 -> 최우선변제 5,000만원 대상, 보증금 8,000만원, 2022-04-01 확정/배당요구)
        Tenant.objects.create(
            case=self.case,
            name='박소액',
            occupied_part='201호',
            usage='주거',
            move_in_date=date(2022, 4, 1),
            fixed_date=date(2022, 4, 1),
            dividend_req_date=date(2026, 3, 15),
            deposit=80_000_000,
        )

    def test_assumed_rights_red_flags_and_dynamic_bid_dividend_recalculation(self):
        summary = analyze_rights_and_red_flags(self.case)
        self.assertTrue(summary['has_assumed_right'])
        self.assertEqual(summary['assumed_deposit'], 150_000_000)
        self.assertIn('위반건축물(불법증축)', summary['risk_flags'])
        self.assertIn('유치권 신고', summary['risk_flags'])
        self.assertIn('사도/맹지 위험', summary['risk_flags'])
        self.assertIn('선순위 인수권리 주의', summary['risk_flags'])

        # [시나리오 A] 낮은 입찰가(5.5억원):
        # 집행비용(660만) -> 소액최우선변제(박소액 5,000만) -> 당해세(2,000만) -> 1순위 국민은행(일부배당), 후순위 새마을금고 0원
        sim_low = simulate_dividend_distribution(self.case, 550_000_000)
        self.assertEqual(sim_low['total_assumed_amount'], 150_000_000)
        by_holder_low = {r['holder']: r for r in sim_low['all_rows']}
        self.assertEqual(by_holder_low['박*액 (201호)']['received_amount'], 50_000_000)
        self.assertEqual(by_holder_low['관악세무서(당해세)']['received_amount'], 20_000_000)
        self.assertEqual(by_holder_low['새마을금고']['received_amount'], 0)
        self.assertTrue(by_holder_low['김*순 (401호)']['is_assumed'])

        # [시나리오 B] 높은 입찰가(10억원)로 변경 시:
        # 국민은행 전액(5억) + 박소액 잔여 확정일분(2,500만 추가 = 총 8,000만 전액) + 새마을금고(3억 전액)까지 모두 수령 확인
        sim_high = simulate_dividend_distribution(self.case, 1_000_000_000)
        by_holder_high = {r['holder']: r for r in sim_high['all_rows']}
        self.assertEqual(by_holder_high['주식회사국민은행']['received_amount'], 500_000_000)
        self.assertEqual(by_holder_high['박*액 (201호)']['received_amount'], 80_000_000)
        self.assertEqual(by_holder_high['새마을금고']['received_amount'], 300_000_000)
        self.assertGreater(sim_high['surplus_to_owner'], 0)

    def test_opposability_next_day_and_moved_out_and_historical_threshold(self):
        """전입 익일 0시 법리(== 후순위), 타 주소 전출 상실, 시기별 소액임차인 기준 검증"""
        # 1) 말소기준권리일(2021-06-01)과 같은 날 전입한 임차인은 대항력 없음
        same_day = Tenant.objects.create(
            case=self.case,
            name='이동일',
            occupied_part='102호',
            usage='주거',
            move_in_date=date(2021, 6, 1),
            fixed_date=date(2021, 6, 1),
            dividend_req_date=None,
            deposit=90_000_000,
        )
        # 2) 선순위 전입이지만 타 주소 전출이 비고에 기재된 임차인은 대항력 상실
        moved = Tenant.objects.create(
            case=self.case,
            name='최전출',
            occupied_part='103호',
            usage='주거',
            move_in_date=date(2019, 1, 10),
            fixed_date=date(2019, 1, 10),
            dividend_req_date=date(2026, 3, 15),
            deposit=120_000_000,
            note='2025. 12. 11. 타 주소로 전출',
        )
        analyze_rights_and_red_flags(self.case)
        same_day.refresh_from_db()
        moved.refresh_from_db()
        self.assertFalse(same_day.is_senior)
        self.assertFalse(moved.is_senior)

    def test_registry_pdf_parser_and_upload_api(self):
        # 인터넷등기소 형식 PDF를 PyMuPDF로 직접 생성 후 파싱 및 API 업로드 검증
        doc = fitz.open()
        page = doc.new_page()
        font = fitz.Font('korea')
        page.insert_font(fontname='F0', fontbuffer=font.buffer)
        registry_text = (
            '등기사항전부증명서 (말소사항 포함)\n'
            '【 갑 구 】 (소유권에 관한 사항)\n'
            '1 소유권보존 2018년05월10일 소유자 이몽룡\n'
            '2 가처분 2019년03월15일 권리자 성춘향\n'
            '3 가압류 2024년08월20일 청구금액 금 60,000,000원 채권자 서울보증보험주식회사\n'
            '【 을 구 】 (소유권 이외의 권리에 관한 사항)\n'
            '1 근저당권설정 2021년06월01일 채권최고액 금 480,000,000원 근저당권자 주식회사신한은행\n'
            '2 근저당권설정 2023년09월12일 채권최고액 금 220,000,000원 근저당권자 우리은행주식회사\n'
        )
        page.insert_textbox(fitz.Rect(30, 30, 560, 750), registry_text, fontname='F0', fontsize=10)
        pdf_bytes = doc.tobytes()
        doc.close()

        # API 엔드포인트 업로드 테스트
        upload_file = SimpleUploadedFile('registry_sample.pdf', pdf_bytes, content_type='application/pdf')
        url = reverse('analysis:upload_registry_pdf', args=[self.case.id])
        resp = self.client.post(url, {'registry_pdf': upload_file, 'bid_price': '750000000'})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()

        self.assertEqual(data['parsed_count'], 5)
        # 2019-03-15 선순위 가처분(말소기준권리 2021-06-01 이전)이 탐지되어 Red Flag에 '선순위 가처분' 부착 확인
        self.assertIn('선순위 가처분', data['risk_flags'])
        holders = [r['holder'] for r in data['dividend']['all_rows']]
        self.assertIn('주식회사신한은행', holders)
        self.assertIn('서울보증보험주식회사', holders)

    def test_new_requirements_comprehensive_and_pdfs(self):
        from properties.services.enrichment import enrich_property_full

        enrich_property_full(self.prop, total_appraisal_hint=self.case.appraisal_price)
        self.prop.refresh_from_db()

        # 4) 편의점 POI 및 입지점수 반영
        self.assertIn('convenience', self.prop.poi_summary)
        self.assertIn('score', self.prop.poi_summary['convenience'])

        # 6) 호실 상세 분석 (다수 호실 생성 및 승강기 추정)
        self.assertGreater(self.prop.room_summary.get('total', 0), 1)
        self.assertGreater(len(self.prop.room_details), 1)
        self.assertIsNotNone(self.prop.has_elevator)

        # 3) 법원 문서 4종 PDF 열람 엔드포인트 검증
        for doc_type in ('appraisal', 'spec', 'survey', 'delivery'):
            pdf_url = reverse('analysis:court_document_pdf', args=[self.case.id, doc_type])
            resp = self.client.get(pdf_url)
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp['Content-Type'], 'application/pdf')
            self.assertTrue(resp.content.startswith(b'%PDF-'))

        # 1, 2, 5, 7) 대시보드 리포트 HTML 렌더링 검증 (권리요약, 종합분석, 네이버 직결, 원 단위 입찰)
        report_url = reverse('dashboard:case_report_partial', args=[self.case.id])
        r = self.client.get(report_url)
        self.assertEqual(r.status_code, 200)
        html = r.content.decode('utf-8')
        self.assertIn('임차 세대수', html)
        self.assertIn('0. 종합분석 결과', html)
        self.assertIn('sim-bid-price-input', html)
        self.assertIn('iros.go.kr', html)
        self.assertIn('m.land.naver.com/map/', html)

        # 7) 원 단위 콤마 입찰가 배당 시뮬레이터 파라미터 검증
        div_url = reverse('analysis:simulate_dividend', args=[self.case.id])
        r_div = self.client.get(div_url, {'bid_price': '712,345,678'})
        self.assertEqual(r_div.status_code, 200)
        self.assertEqual(r_div.json()['bid_price'], 712_345_678)

        # 8) 온디맨드 대법원 최신 상세 가져오기 + 저장된 원본 PDF 우선 서빙 검증
        from unittest.mock import patch, AsyncMock
        mock_detail = {
            'dlt_dstrtDemnLstprdDts': [{'dstrtDemnLstprdYmd': '20260715'}],
            'dlt_rletCsGdsDtsDxdyInf': [{'dspslGdsSeq': '1', 'dspslDxdyYmd': '20260820', 'lwsDspslPrc': '700000000', 'rsltCd': '진행예정'}],
            'dlt_rletCsIntrpsLst': [{'auctnIntrpsDvsNm1': '채권자', 'intrpsNm1': '국민은행'}],
        }
        with patch('analysis.services.court_original_fetcher.CourtAuctionPgjLiveClient.fetch_case_detail', new=AsyncMock(return_value=mock_detail)), \
             patch('analysis.services.court_original_fetcher._download_court_docs_via_playwright', new=AsyncMock(return_value=({'appraisal': False, 'survey': False, 'spec': False, 'delivery': False}, False))):
            fetch_url = reverse('analysis:fetch_court_original', args=[self.case.id])
            rf = self.client.post(fetch_url)
            self.assertEqual(rf.status_code, 200)
            self.assertEqual(rf.json()['status'], 'OK')
            self.case.refresh_from_db()
            self.assertEqual(self.case.dividend_req_deadline.strftime('%Y-%m-%d'), '2026-07-15')

        # 동일 사건번호의 두 번째 물건번호(item_no=2)는 네트워크 호출 없이 형제 물건 데이터 재사용 검증
        sibling_case = AuctionCase.objects.create(
            property=self.prop,
            region=self.case.region,
            case_no=self.case.case_no,
            item_no=2,
            category=self.case.category,
            appraisal_price=500_000_000,
            min_price=400_000_000,
        )
        rf2 = self.client.post(reverse('analysis:fetch_court_original', args=[sibling_case.id]))
        self.assertEqual(rf2.status_code, 200)
        self.assertEqual(rf2.json().get('reused_from_case_id'), self.case.id)
        self.assertEqual(rf2.json().get('message', '').count('(캐시 재사용)'), 1)

        # 원본 사건이나 세 번째 물건에서 반복 재사용해도 '(캐시 재사용)' 문구가 중복 누적되지 않아야 함
        rf_again = self.client.post(reverse('analysis:fetch_court_original', args=[sibling_case.id]))
        self.assertEqual(rf_again.status_code, 200)
        self.assertEqual(rf_again.json().get('message', '').count('(캐시 재사용)'), 1)

        rf_orig = self.client.post(reverse('analysis:fetch_court_original', args=[self.case.id]))
        self.assertEqual(rf_orig.status_code, 200)
        self.assertEqual(rf_orig.json().get('message', '').count('(캐시 재사용)'), 1)
