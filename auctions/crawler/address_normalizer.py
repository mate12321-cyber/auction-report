import hashlib
import re


SIDO_CANONICAL_MAP = {
    '서울': '서울특별시',
    '서울시': '서울특별시',
    '부산': '부산광역시',
    '부산시': '부산광역시',
    '대구': '대구광역시',
    '대구시': '대구광역시',
    '인천': '인천광역시',
    '인천시': '인천광역시',
    '광주': '광주광역시',
    '광주시': '광주광역시',
    '대전': '대전광역시',
    '대전시': '대전광역시',
    '울산': '울산광역시',
    '울산시': '울산광역시',
    '세종': '세종특별자치시',
    '세종시': '세종특별자치시',
    '경기': '경기도',
    '강원': '강원특별자치도',
    '강원도': '강원특별자치도',
    '충북': '충청북도',
    '충남': '충청남도',
    '전북': '전북특별자치도',
    '전라북도': '전북특별자치도',
    '전남': '전라남도',
    '경북': '경상북도',
    '경남': '경상남도',
    '제주': '제주특별자치도',
    '제주도': '제주특별자치도',
}


def normalize_korean_address(raw_addr: str) -> str:
    """주소 문자열에서 불필요한 괄호/공백을 정리하고 표준 시도명을 통일한다."""
    if not raw_addr:
        return ''
    text = re.sub(r'\([^)]*\)', ' ', raw_addr)
    text = re.sub(r'[,]+', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()

    tokens = text.split(' ')
    if tokens and tokens[0] in SIDO_CANONICAL_MAP:
        tokens[0] = SIDO_CANONICAL_MAP[tokens[0]]
    normalized = ' '.join(tokens)
    normalized = re.sub(r'(\d+)\s*번지', r'\1', normalized)
    normalized = re.sub(r'(\d+)\s*호', r'\1호', normalized)
    normalized = re.sub(r'(\d+)\s*동', r'\1동', normalized)
    return normalized.strip()


def build_unique_addr_hash(lawd_cd: str, road_or_jibun_addr: str, unit_detail: str = '') -> str:
    """
    전국 표준 법정동코드(5~10자리) + 정규화된 주소를 조합하여
    동일 물건의 과거 경매 이력을 누적 연결할 수 있는 SHA-256 고유 해시를 생성한다.
    """
    clean_code = (lawd_cd or '00000').strip()[:10]
    norm_addr = normalize_korean_address(road_or_jibun_addr)
    norm_unit = normalize_korean_address(unit_detail)
    key = f"{clean_code}|{norm_addr}|{norm_unit}".lower()
    return hashlib.sha256(key.encode('utf-8')).hexdigest()
