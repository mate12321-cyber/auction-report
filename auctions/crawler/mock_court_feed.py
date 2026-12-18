"""
대법원 법원경매정보(courtauction.go.kr) CP949 HTML 시뮬레이션 피드 모듈.
외부 네트워크 차단 또는 로컬 개발/테스트 환경에서도 어떤 TargetRegion(lawd_cd 기반)에 대해서든
현실적인 한국 주거·수익형 4대 용도(아파트, 빌라/연립다세대, 다가구, 근린주택)의
신건·진행·유찰·과거낙찰 이력 및 매각물건명세서·감정평가서·현황조사서·송달내역 CP949 바이트를 생성한다.
"""

from datetime import date, timedelta


REGION_COORDINATES = {
    '11620': (37.4812, 126.9527, '봉천로', '봉천동', '서울대입구역'),       # 서울 관악구
    '11680': (37.5007, 127.0365, '역삼로', '역삼동', '역삼역'),             # 서울 강남구
    '11440': (37.5563, 126.9236, '월드컵북로', '서교동', '홍대입구역'),     # 서울 마포구
    '41135': (37.3827, 127.1189, '불정로', '정자동', '정자역'),             # 성남 분당구
    '41117': (37.2596, 127.0465, '영통로', '영통동', '영통역'),             # 수원 영통구
    '44131': (36.8065, 127.1522, '만남로', '신부동', '천안역'),             # 천안 동남구
    '44133': (36.8304, 127.1290, '불당대로', '불당동', '천안아산역'),       # 천안 서북구
    '44200': (36.7920, 127.1045, '배방로', '배방읍', '배방역'),             # 아산시
    '26350': (35.1631, 129.1635, '해운대로', '우동', '해운대역'),           # 부산 해운대구
    '30200': (36.3622, 127.3561, '대학로', '궁동', '유성온천역'),           # 대전 유성구
    '52130': (35.9677, 126.7366, '수송로', '수송동', '군산역'),             # 전북 군산시
    '52140': (35.9483, 126.9578, '무왕로', '영등동', '익산역'),             # 전북 익산시
}


def get_region_geo_seed(lawd_cd: str, sigungu: str) -> tuple[float, float, str, str, str]:
    if lawd_cd in REGION_COORDINATES:
        return REGION_COORDINATES[lawd_cd]
    seed_num = int(lawd_cd[:5]) if lawd_cd and lawd_cd[:5].isdigit() else 11110
    lat = 35.2 + ((seed_num % 250) / 100.0)
    lng = 126.8 + ((seed_num % 180) / 100.0)
    return (round(lat, 4), round(lng, 4), f'{sigungu}중앙로', '중앙동', f'{sigungu}역')


def generate_mock_case_bundles_for_region(region) -> list[dict]:
    """
    주어진 TargetRegion(court_code, sido, sigungu, lawd_cd)에 맞춰
    4대 타겟 용도(아파트, 빌라/연립다세대, 다가구, 근린주택) + 동일 주소 과거 낙찰 히스토리 번들을 생성한다.
    모든 문건 HTML은 CP949 바이트로 인코딩하여 실제 대법원 XHR 응답과 동일한 파이프라인을 거치도록 한다.
    """
    lat_base, lng_base, road_prefix, dong_name, station_name = get_region_geo_seed(region.lawd_cd, region.sigungu)
    today = date.today()
    code_suffix = region.lawd_cd[-3:]

    raw_items = [
        # 1. 다가구주택 (우량 입지, 유찰 2회, 다수 임차인 혼재, 모아타운/노후도 분석 적합)
        {
            'case_no': f'2026타경{code_suffix}101',
            'item_no': 1,
            'court_dept': '경매3계',
            'category': 'MULTI_HOUSE',
            'status': 'IN_PROGRESS',
            'road_addr': f'{region.sido} {region.sigungu} {road_prefix} 42',
            'jibun_addr': f'{region.sido} {region.sigungu} {dong_name} 128-4',
            'bldg_name': f'{region.sigungu} 리버뷰하임 다가구',
            'land_area_m2': 198.4,
            'bldg_area_m2': 386.2,
            'approval_year': 2017,
            'total_floors': 4,
            'land_appraisal': 920_000_000,
            'bldg_appraisal': 580_000_000,
            'min_price': 960_000_000,
            'fail_count': 2,
            'next_auction_date': today + timedelta(days=5),
            'dividend_deadline': today - timedelta(days=60),
            'lat': round(lat_base + 0.0021, 5),
            'lng': round(lng_base - 0.0015, 5),
            'station_name': station_name,
            'earliest_right': '2020.06.15 근저당권(주식회사국민은행)',
            'remarks': [
                '매각포함 제시외건물(옥탑 계단실 약 8.5㎡) 존재하나 본건 효용에 부합함',
                '임차인 박영희 배당요구종기일 내 배당요구 완료',
            ],
            'road_desc': '본건 남측으로 노폭 약 8m 아스팔트 포장 공도에 접함. 평지 및 정방형 토지.',
            'rooms_text': (
                '101호 | 1층 | 투룸 | 42.5㎡ / 102호 | 1층 | 원룸 | 24.8㎡ / '
                '201호 | 2층 | 원룸 | 25.1㎡ / 202호 | 2층 | 원룸 | 25.1㎡ / 203호 | 2층 | 투룸 | 44.0㎡ / '
                '301호 | 3층 | 원룸 | 25.1㎡ / 302호 | 3층 | 원룸 | 25.1㎡ / 303호 | 3층 | 투룸 | 44.0㎡ / '
                '401호 | 4층 | 쓰리룸 | 78.5㎡ / 402호 | 4층 | 원룸 | 26.0㎡'
            ),
            'survey_text': '현장조사 결과 총 10가구(원룸 6개, 투룸 3개, 쓰리룸 1개) 임대 운영 중이며 관리상태 양호함.',
            'tenants': [
                ('박영희', '203호', '주거', '2021.02.10', '2021.02.10', '2026.03.12', '110,000,000', '0'),
                ('이민수', '303호', '주거', '2022.05.20', '2022.05.21', '2026.03.18', '95,000,000', '200,000'),
                ('최지훈', '102호', '주거', '2023.08.01', '2023.08.01', '2026.03.25', '45,000,000', '350,000'),
                ('정수빈', '401호', '주거', '2023.11.15', '2023.11.15', '-', '160,000,000', '0'),
            ],
            'registry': [
                ('GAP', '2', '2017.04.10', '소유권보존', '강동원', 0, False, False),
                ('EUL', '1', '2020.06.15', '근저당권', '주식회사국민은행', 780_000_000, True, True),
                ('EUL', '2', '2022.09.12', '근저당권', '관악새마을금고', 240_000_000, True, False),
                ('GAP', '3', '2025.11.03', '가압류', '신한카드주식회사', 48_000_000, True, False),
            ],
            'schedules': [
                (1, today - timedelta(days=56), 1_500_000_000, '유찰', None),
                (2, today - timedelta(days=28), 1_200_000_000, '유찰', None),
                (3, today + timedelta(days=5), 960_000_000, '진행예정', None),
            ],
            'docs': [
                ((today - timedelta(days=45)).strftime('%Y.%m.%d'), '채권계산서 제출', '주식회사국민은행'),
                ((today - timedelta(days=30)).strftime('%Y.%m.%d'), '권리신고 및 배당요구신청서', '임차인 박영희'),
            ],
        },
        # 2. 아파트 (인기 역세권 대단지, 유찰 1회, 깨끗한 권리관계)
        {
            'case_no': f'2026타경{code_suffix}205',
            'item_no': 1,
            'court_dept': '경매1계',
            'category': 'APT',
            'status': 'IN_PROGRESS',
            'road_addr': f'{region.sido} {region.sigungu} {road_prefix} 180, 104동 1502호',
            'jibun_addr': f'{region.sido} {region.sigungu} {dong_name} 510 104동 1502호',
            'bldg_name': f'{region.sigungu} 센트럴푸르지오 104동 1502호',
            'land_area_m2': 41.2,
            'bldg_area_m2': 84.96,
            'approval_year': 2020,
            'total_floors': 25,
            'land_appraisal': 540_000_000,
            'bldg_appraisal': 410_000_000,
            'min_price': 760_000_000,
            'fail_count': 1,
            'next_auction_date': today + timedelta(days=3),
            'dividend_deadline': today - timedelta(days=45),
            'lat': round(lat_base - 0.0012, 5),
            'lng': round(lng_base + 0.0024, 5),
            'station_name': station_name,
            'earliest_right': '2021.03.22 근저당권(주식회사하나은행)',
            'remarks': ['특이사항 없음. 대지권 등기 완료.'],
            'road_desc': '단지 북측 노폭 약 20m 왕복 4차선 공도에 접함. 평지 및 가장형 단지.',
            'rooms_text': '1502호 | 15층 | 쓰리룸 | 84.96㎡',
            'survey_text': '채무자(소유자) 가족 점유 중이며 쓰리룸 1개(방3, 욕실2, 거실) 구조임.',
            'tenants': [],
            'registry': [
                ('GAP', '1', '2020.08.15', '소유권이전', '김성훈', 0, False, False),
                ('EUL', '1', '2021.03.22', '근저당권', '주식회사하나은행', 624_000_000, True, True),
                ('GAP', '2', '2025.09.10', '임의경매개시결정', '주식회사하나은행', 520_000_000, True, False),
            ],
            'schedules': [
                (1, today - timedelta(days=28), 950_000_000, '유찰', None),
                (2, today + timedelta(days=3), 760_000_000, '진행예정', None),
            ],
            'docs': [
                ((today - timedelta(days=20)).strftime('%Y.%m.%d'), '현황조사보고서 제출', '집행관'),
            ],
        },
        # 3. 빌라/연립다세대 (주의 물건: 선순위 임차인 + 위반건축물 + 사도 접면 Red Flag 검증용)
        {
            'case_no': f'2026타경{code_suffix}319',
            'item_no': 1,
            'court_dept': '경매5계',
            'category': 'VILLA',
            'status': 'FAILED',
            'road_addr': f'{region.sido} {region.sigungu} {road_prefix}14길 19, 402호',
            'jibun_addr': f'{region.sido} {region.sigungu} {dong_name} 332-11 402호',
            'bldg_name': f'{dong_name} 드림캐슬빌라 402호',
            'land_area_m2': 28.5,
            'bldg_area_m2': 59.8,
            'approval_year': 2002,
            'total_floors': 5,
            'land_appraisal': 190_000_000,
            'bldg_appraisal': 130_000_000,
            'min_price': 163_840_000,
            'fail_count': 3,
            'next_auction_date': today + timedelta(days=6),
            'dividend_deadline': today - timedelta(days=70),
            'lat': round(lat_base + 0.0045, 5),
            'lng': round(lng_base + 0.0038, 5),
            'station_name': station_name,
            'earliest_right': '2022.08.10 근저당권(우리금융캐피탈주식회사)',
            'remarks': [
                '건축물대장상 위반건축물(발코니 불법증축 패널조 11.2㎡) 표기되어 이행강제금 부과 가능성 있음',
                '선순위 임차인 홍길동 배당요구 미신청으로 보증금 매수인 인수 주의',
            ],
            'road_desc': '본건 동측 노폭 약 3.5m 사도(개인소유 도로 지분 미포함)에 접하며 완경사 부정형 토지임.',
            'rooms_text': '402호 | 4층 | 쓰리룸 | 59.8㎡',
            'survey_text': '선순위 임차인 홍길동 점유 중. 쓰리룸 1개 구조이며 베란다 무단 확장 확인됨.',
            'tenants': [
                ('홍길동', '402호 전체', '주거', '2021.04.05', '2021.04.05', '-', '190,000,000', '0'),
            ],
            'registry': [
                ('GAP', '1', '2019.05.02', '소유권이전', '윤상현', 0, False, False),
                ('EUL', '1', '2022.08.10', '근저당권', '우리금융캐피탈주식회사', 180_000_000, True, True),
            ],
            'schedules': [
                (1, today - timedelta(days=84), 320_000_000, '유찰', None),
                (2, today - timedelta(days=56), 256_000_000, '유찰', None),
                (3, today - timedelta(days=28), 204_800_000, '유찰', None),
                (4, today + timedelta(days=6), 163_840_000, '진행예정', None),
            ],
            'docs': [
                ((today - timedelta(days=12)).strftime('%Y.%m.%d'), '건축물대장 등본(위반건축물 표기) 송부', '관할구청'),
            ],
        },
        # 4. 근린주택(상가주택) (신건/유찰1회, 1층 상가 + 2~4층 원/투/쓰리룸 고수익형)
        {
            'case_no': f'2026타경{code_suffix}412',
            'item_no': 1,
            'court_dept': '경매2계',
            'category': 'COMMERCIAL_HOUSE',
            'status': 'IN_PROGRESS',
            'road_addr': f'{region.sido} {region.sigungu} {road_prefix} 88',
            'jibun_addr': f'{region.sido} {region.sigungu} {dong_name} 204-2',
            'bldg_name': f'{region.sigungu} 스퀘어 근린주택',
            'land_area_m2': 231.0,
            'bldg_area_m2': 495.5,
            'approval_year': 2015,
            'total_floors': 4,
            'land_appraisal': 1_350_000_000,
            'bldg_appraisal': 750_000_000,
            'min_price': 1_470_000_000,
            'fail_count': 1,
            'next_auction_date': today + timedelta(days=4),
            'dividend_deadline': today - timedelta(days=40),
            'lat': round(lat_base - 0.0031, 5),
            'lng': round(lng_base - 0.0022, 5),
            'station_name': station_name,
            'earliest_right': '2019.11.20 근저당권(중소기업은행)',
            'remarks': ['1층 근린생활시설(카페) 및 2~4층 다가구 주택 복합용도 건물임'],
            'road_desc': '본건 서측으로 노폭 약 12m 아스팔트 공도에 접함. 평지 및 가장형 각지.',
            'rooms_text': (
                '1층 상가 | 1층 | 근린상가 | 112.0㎡ / '
                '201호 | 2층 | 원룸 | 27.5㎡ / 202호 | 2층 | 투룸 | 48.0㎡ / 203호 | 2층 | 투룸 | 48.0㎡ / '
                '301호 | 3층 | 원룸 | 27.5㎡ / 302호 | 3층 | 투룸 | 48.0㎡ / 303호 | 3층 | 투룸 | 48.0㎡ / '
                '401호 | 4층 | 쓰리룸 | 108.5㎡'
            ),
            'survey_text': '1층 상가 1개, 2~3층 원룸 2개 및 투룸 4개, 4층 주인세대 쓰리룸 1개 구성임.',
            'tenants': [
                ('김카페', '1층 상가', '상가', '2020.05.01', '2020.05.01', '2026.04.01', '50,000,000', '2,200,000'),
                ('조현우', '202호', '주거', '2022.02.18', '2022.02.18', '2026.04.05', '120,000,000', '150,000'),
                ('한소희', '303호', '주거', '2023.06.10', '2023.06.10', '2026.04.10', '125,000,000', '100,000'),
            ],
            'registry': [
                ('GAP', '1', '2015.09.01', '소유권보존', '오세훈', 0, False, False),
                ('EUL', '1', '2019.11.20', '근저당권', '중소기업은행', 1_320_000_000, True, True),
                ('GAP', '2', '2025.06.01', '압류', '관할세무서(당해세)', 22_000_000, True, False),
            ],
            'schedules': [
                (1, today - timedelta(days=28), 2_100_000_000, '유찰', None),
                (2, today + timedelta(days=4), 1_470_000_000, '진행예정', None),
            ],
            'docs': [
                ((today - timedelta(days=25)).strftime('%Y.%m.%d'), '교부청구서 제출', '관할세무서'),
            ],
        },
        # 5. 동일 주소 과거 경매 히스토리 누적 검증용 (1번 다가구주택과 동일 주소의 2021년 종결 낙찰 사건)
        {
            'case_no': f'2021타경{code_suffix}088',
            'item_no': 1,
            'court_dept': '경매3계',
            'category': 'MULTI_HOUSE',
            'status': 'SOLD',
            'road_addr': f'{region.sido} {region.sigungu} {road_prefix} 42',
            'jibun_addr': f'{region.sido} {region.sigungu} {dong_name} 128-4',
            'bldg_name': f'{region.sigungu} 리버뷰하임 다가구',
            'land_area_m2': 198.4,
            'bldg_area_m2': 386.2,
            'approval_year': 2017,
            'total_floors': 4,
            'land_appraisal': 780_000_000,
            'bldg_appraisal': 520_000_000,
            'min_price': 1_040_000_000,
            'fail_count': 1,
            'next_auction_date': date(2021, 9, 14),
            'dividend_deadline': date(2021, 6, 30),
            'lat': round(lat_base + 0.0021, 5),
            'lng': round(lng_base - 0.0015, 5),
            'station_name': station_name,
            'earliest_right': '2017.05.10 근저당권(농협은행주식회사)',
            'remarks': ['2021년 매각 완료(낙찰가 11.45억) 이력 사건'],
            'road_desc': '본건 남측으로 노폭 약 8m 아스팔트 포장 공도에 접함. 평지 및 정방형 토지.',
            'rooms_text': '101호 | 1층 | 투룸 | 42.5㎡ / 201호 | 2층 | 원룸 | 25.1㎡',
            'survey_text': '원룸 6개, 투룸 3개, 쓰리룸 1개 운영 중.',
            'tenants': [],
            'registry': [],
            'schedules': [
                (1, date(2021, 8, 10), 1_300_000_000, '유찰', None),
                (2, date(2021, 9, 14), 1_040_000_000, '매각(낙찰)', 1_145_000_000),
            ],
            'docs': [],
        },
    ]

    bundles = []
    for item in raw_items:
        tenant_rows_html = ''.join(
            f"<tr><td>{t[0]}</td><td>{t[1]}</td><td>{t[2]}</td><td>{t[3]}</td>"
            f"<td>{t[4]}</td><td>{t[5]}</td><td>{t[6]}</td><td>{t[7]}</td></tr>"
            for t in item['tenants']
        )
        remarks_html = ''.join(f"<li class='spec-remark'>{r}</li>" for r in item['remarks'])
        spec_html = f"""
        <html><body>
          <div data-field="earliest_right">{item['earliest_right']}</div>
          <table class="tenant-table" data-role="tenants">
            <tbody>{tenant_rows_html}</tbody>
          </table>
          <ul class="remarks">{remarks_html}</ul>
        </body></html>
        """

        total_app = item['land_appraisal'] + item['bldg_appraisal']
        appraisal_html = f"""
        <html><body>
          <p>총 감정가액: {total_app:,}원</p>
          <p>토지 감정가액: {item['land_appraisal']:,}원</p>
          <p>건물 감정가액: {item['bldg_appraisal']:,}원</p>
          <p>{item['road_desc']}</p>
          <p>{item['rooms_text']}</p>
        </body></html>
        """

        survey_html = f"""
        <html><body>
          <div data-field="occupancy">{item['survey_text']}</div>
        </body></html>
        """

        doc_rows = ''.join(
            f"<tr class='doc-row'><td>{d[0]}</td><td>{d[1]}</td><td>{d[2]}</td></tr>"
            for d in item['docs']
        )
        docs_html = f"<html><body><table class='doc-table'><tbody>{doc_rows}</tbody></table></body></html>"

        bundles.append(
            {
                'meta': item,
                'spec_cp949': spec_html.encode('cp949', errors='replace'),
                'appraisal_cp949': appraisal_html.encode('cp949', errors='replace'),
                'survey_cp949': survey_html.encode('cp949', errors='replace'),
                'docs_cp949': docs_html.encode('cp949', errors='replace'),
            }
        )
    return bundles
