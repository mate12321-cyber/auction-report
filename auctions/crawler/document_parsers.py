from datetime import date
import re
from bs4 import BeautifulSoup
import pymupdf as fitz

PYEONG_DIVISOR = 3.3058


def parse_korean_date(raw: str) -> date | None:
    if not raw:
        return None
    m = re.search(r'(\d{4})[.\-/년\s]+(\d{1,2})[.\-/월\s]+(\d{1,2})', raw.strip())
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def parse_korean_money(raw: str) -> int:
    """'금 85,000,000원', '9억 5,000만원', '1,240,000,000' 등의 문자열을 원 단위 정수로 변환"""
    if not raw:
        return 0
    text = raw.strip().replace(',', '').replace(' ', '')
    if text in ('-', '없음', '미상', '0'):
        return 0

    # 억/만 단위 복합 표기 처리
    eok_match = re.search(r'(\d+(?:\.\d+)?)억', text)
    man_match = re.search(r'(\d+(?:\.\d+)?)만', text)
    if eok_match or man_match:
        total = 0
        if eok_match:
            total += int(float(eok_match.group(1)) * 100_000_000)
        if man_match:
            total += int(float(man_match.group(1)) * 10_000)
        return total

    digits = re.findall(r'\d+', text)
    return int(''.join(digits)) if digits else 0


def parse_sale_specification_html(html_text: str) -> dict:
    """
    1) 매각물건명세서 파서 (BeautifulSoup4)
    - 최선순위 설정일자 및 권리 내용
    - 임차인 테이블 (성명, 점유부분, 전입일, 확정일, 배당요구일, 보증금, 월세)
    - 불법증축(위반건축물) 유무 및 비고란 주의사항 기록 추출
    """
    soup = BeautifulSoup(html_text or '', 'lxml')
    full_text = soup.get_text(' ', strip=True)

    earliest_date = None
    earliest_desc = ''
    earliest_node = soup.find(attrs={'data-field': 'earliest_right'})
    if earliest_node:
        raw_text = earliest_node.get_text(' ', strip=True)
        earliest_date = parse_korean_date(raw_text)
        earliest_desc = raw_text
    else:
        m = re.search(r'최선순위\s*설정일자[:\s]*([0-9.\-/년월일\s]+)\s*([가-힣A-Za-z0-9()]+)?', full_text)
        if m:
            earliest_date = parse_korean_date(m.group(1))
            earliest_desc = f"{m.group(1).strip()} {(m.group(2) or '').strip()}".strip()

    # 임차인 테이블 추출
    tenants = []
    tenant_table = soup.find('table', class_='tenant-table') or soup.find('table', attrs={'data-role': 'tenants'})
    if tenant_table:
        for row in tenant_table.select('tbody tr'):
            cols = [c.get_text(' ', strip=True) for c in row.find_all(['td', 'th'])]
            if len(cols) >= 6:
                tenants.append(
                    {
                        'name': cols[0],
                        'occupied_part': cols[1],
                        'usage': cols[2] if len(cols) >= 8 else '주거',
                        'move_in_date': parse_korean_date(cols[3] if len(cols) >= 8 else cols[2]),
                        'fixed_date': parse_korean_date(cols[4] if len(cols) >= 8 else cols[3]),
                        'dividend_req_date': parse_korean_date(cols[5] if len(cols) >= 8 else cols[4]),
                        'deposit': parse_korean_money(cols[6] if len(cols) >= 8 else cols[5]),
                        'monthly_rent': parse_korean_money(cols[7]) if len(cols) >= 8 else (parse_korean_money(cols[6]) if len(cols) >= 7 else 0),
                    }
                )

    # 비고란 주의사항 및 불법증축 유무 추출
    warnings = []
    for remark_el in soup.select('.spec-remark, [data-field="remark"], .remarks li, td.remark'):
        txt = remark_el.get_text(' ', strip=True)
        if txt and txt not in warnings:
            warnings.append(txt)

    if not warnings:
        for kw in ['위반건축물', '불법증축', '무단증축', '유치권', '법정지상권', '대지권미등기', '지분매각', '재매각']:
            if kw in full_text:
                m_line = re.search(rf'([^.\n]*{kw}[^.\n]*)', full_text)
                if m_line:
                    warnings.append(m_line.group(1).strip())

    has_illegal_extension = any(
        kw in ' '.join(warnings) + ' ' + full_text for kw in ['위반건축물', '불법증축', '무단증축', '무허가건물']
    )

    return {
        'earliest_right_date': earliest_date,
        'earliest_right_desc': earliest_desc,
        'tenants': tenants,
        'spec_warnings': warnings,
        'is_violated': has_illegal_extension,
    }


def extract_land_area_m2(text: str) -> float:
    """대지권/대지면적(㎡) 표기가 명시된 경우 실제 면적을 추출하고, 없으면 0.0을 반환한다."""
    if not text:
        return 0.0
    patterns = [
        r'대지권\s*(?:면적|지분)?\s*[:：\-\s]*([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)\s*(?:㎡|m2|m²)',
        r'대지면적\s*[:：\-\s]*([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)\s*(?:㎡|m2|m²)',
        r'대지\s*\(\s*([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)\s*(?:㎡|m2|m²)\s*\)',
    ]
    for pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            val = float(m.group(1).replace(',', ''))
            if val > 0:
                return round(val, 4)
    return 0.0


def parse_appraisal_document(html_or_text: str = '', pdf_bytes: bytes | None = None) -> dict:
    """
    2) 감정평가서 / 목록내역 파서 (BeautifulSoup4 & PyMuPDF)
    - 토지 감정가와 건물 감정가 분리 추출 (00.0억 표기용)
    - 도로 접면 / 지형 고저 / 필지 형상 설명 추출
    - 호실별 구조 및 면적 내역 추출
    """
    combined_text = html_or_text or ''
    if pdf_bytes:
        with fitz.open(stream=pdf_bytes, filetype='pdf') as doc:
            pdf_pages = [page.get_text('text') for page in doc]
            combined_text = combined_text + '\n' + '\n'.join(pdf_pages)

    soup = BeautifulSoup(combined_text, 'lxml')
    plain = soup.get_text(' ', strip=True)

    land_price = 0
    bldg_price = 0
    total_price = 0

    m_land = re.search(r'토지\s*감정가[액격]?[:\s]*([0-9,억만원\s]+)', plain)
    if m_land:
        land_price = parse_korean_money(m_land.group(1))
    m_bldg = re.search(r'건물\s*감정가[액격]?[:\s]*([0-9,억만원\s]+)', plain)
    if m_bldg:
        bldg_price = parse_korean_money(m_bldg.group(1))
    m_total = re.search(r'총?\s*감정가[액격]?[:\s]*([0-9,억만원\s]+)', plain)
    if m_total:
        total_price = parse_korean_money(m_total.group(1))

    if total_price == 0 and (land_price or bldg_price):
        total_price = land_price + bldg_price

    # 도로 폭 및 공도/사도, 지형, 형상 추출
    road_width_m = 0.0
    m_road = re.search(r'(?:도로폭|노폭|폭\s*약?)\s*(\d+(?:\.\d+)?)\s*m', plain, re.IGNORECASE)
    if m_road:
        road_width_m = float(m_road.group(1))

    road_ownership = 'PUBLIC'
    if '맹지' in plain:
        road_ownership = 'LANDLOCKED'
    elif '사도' in plain or '개인소유 도로' in plain:
        road_ownership = 'PRIVATE'

    terrain_slope = '평지'
    if any(k in plain for k in ['급경사', '언덕', '고지대']):
        terrain_slope = '급경사/언덕'
    elif '완경사' in plain:
        terrain_slope = '완경사'

    land_shape = '정방형'
    for shape in ['정방형', '가장형', '세장형', '부정형', '자루형', '사다리형']:
        if shape in plain:
            land_shape = shape
            break

    # 호실별 구조 내역 파싱 (예: "101호 | 1층 | 원룸 | 24.8㎡")
    room_details = []
    for m_unit in re.finditer(
        r'(\d{3}호|지층\d*호|\d층\s*상가)\s*[|/·,\s]+\s*(\d+층|지하\d*층)?\s*[|/·,\s]*\s*(원룸|투룸|쓰리룸|근린상가|다세대)?\s*[|/·,\s]*\s*(\d+(?:\.\d+)?)\s*(?:㎡|m2)',
        plain,
    ):
        area_m2 = float(m_unit.group(4))
        room_details.append(
            {
                'unit': m_unit.group(1).strip(),
                'floor': (m_unit.group(2) or '1층').strip(),
                'room_type': (m_unit.group(3) or '원룸').strip(),
                'area_m2': round(area_m2, 2),
                'area_pyeong': round(area_m2 / PYEONG_DIVISOR, 2),
            }
        )

    return {
        'total_appraisal_price': total_price,
        'land_appraisal_price': land_price,
        'bldg_appraisal_price': bldg_price,
        'land_area_m2': extract_land_area_m2(plain),
        'road_width_m': road_width_m,
        'road_ownership': road_ownership,
        'terrain_slope': terrain_slope,
        'land_shape': land_shape,
        'room_details': room_details,
        'summary_text': plain[:500],
    }


def parse_status_survey_html(html_text: str) -> dict:
    """
    3) 현황조사서 파서
    - 점유관계, 방 구성(원룸/투룸/쓰리룸 개수) 및 현장 특이사항 텍스트 추출
    """
    soup = BeautifulSoup(html_text or '', 'lxml')
    plain = soup.get_text(' ', strip=True)

    one_cnt = 0
    two_cnt = 0
    three_cnt = 0
    comm_cnt = 0

    m1 = re.search(r'원룸\s*(\d+)\s*(?:개|실|가구|호)', plain)
    m2 = re.search(r'투룸\s*(\d+)\s*(?:개|실|가구|호)', plain)
    m3 = re.search(r'쓰리룸\s*(\d+)\s*(?:개|실|가구|호)', plain)
    mc = re.search(r'상가\s*(\d+)\s*(?:개|실|호)', plain)

    if m1:
        one_cnt = int(m1.group(1))
    if m2:
        two_cnt = int(m2.group(1))
    if m3:
        three_cnt = int(m3.group(1))
    if mc:
        comm_cnt = int(mc.group(1))

    total_rooms = one_cnt + two_cnt + three_cnt + comm_cnt

    occupancy_note = ''
    occ_el = soup.find(attrs={'data-field': 'occupancy'})
    if occ_el:
        occupancy_note = occ_el.get_text(' ', strip=True)
    else:
        occupancy_note = plain[:300]

    return {
        'room_summary': {
            'total': total_rooms,
            'one_room': one_cnt,
            'two_room': two_cnt,
            'three_room': three_cnt,
            'commercial': comm_cnt,
        },
        'survey_summary': occupancy_note,
    }


def parse_delivery_documents_html(html_text: str) -> list[dict]:
    """
    4) 문건/송달내역 파서
    - 최근 제출 서류(취하, 연기, 배당요구, 유치권신고 등) 목록 추출
    """
    soup = BeautifulSoup(html_text or '', 'lxml')
    docs = []
    for row in soup.select('table.doc-table tbody tr, tr.doc-row'):
        cols = [c.get_text(' ', strip=True) for c in row.find_all('td')]
        if len(cols) >= 2:
            docs.append(
                {
                    'date': cols[0],
                    'title': cols[1],
                    'submitter': cols[2] if len(cols) >= 3 else '',
                }
            )
    return docs
