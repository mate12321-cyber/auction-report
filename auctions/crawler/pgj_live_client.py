"""
대한민국 법원 법원경매정보(courtauction.go.kr) 차세대 WebSquare 5 (/pgj/*) 실전 서버 크롤러 클라이언트.

[핵심 엔드포인트 스펙]
1. 법원코드 목록: POST /pgj/pgjComm/selectCortOfcCdLst.on
2. 자유 조건검색: POST /pgj/pgjsearch/searchControllerMain.on
   - 헤더: submissionid="mf_wfm_mainFrame_sbm_selectGdsDtlSrch", sc-userid="SYSTEM", X-Requested-With="XMLHttpRequest"
   - lawd_cd(5자리) 분해: rprsAdongSdCd = lawd_cd[:2], rprsAdongSggCd = lawd_cd[2:5], cortStDvs = "2"
   - 4대 주거·수익형 용도 코드 매핑:
     * 아파트: 20000 / 20100 / 20104 (및 21200 / 21201 호환)
     * 빌라(연립/다세대): 20000 / 20100 / 20106
     * 다가구주택: 20000 / 20100 / 20102 (단독·다가구)
     * 근린주택(상가주택): 20000 / 21100 / 21101
3. 사건 상세(기일내역·배당요구종기·청구금액·목적물): POST /pgj/pgj15A/selectAuctnCsSrchRslt.on

[안티봇 및 방어 정책]
- 요청 간 2.5~4.0초 무작위 지터(Jitter) 강제
- data.ipcheck === False 감지 시 즉시 CourtAuctionBlockedError 발생 및 1시간 쿨다운 보호
- 1차 httpx.AsyncClient 직접 호출 -> WAF HTTP 400 또는 세션 차단 시 2차 Playwright Headless Chromium 브라우저 내부 fetch() 자동 폴백
"""

import asyncio
import json
import logging
import math
import random
import re
from datetime import date, timedelta
import httpx
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = 'https://www.courtauction.go.kr'
DEFAULT_USER_AGENT = (
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
)

ENDPOINT_PATHS = {
    'courts': '/pgj/pgjComm/selectCortOfcCdLst.on',
    'propertySearch': '/pgj/pgjsearch/searchControllerMain.on',
    'caseDetail': '/pgj/pgj15A/selectAuctnCsSrchRslt.on',
    'notices': '/pgj/pgj143/selectRletDspslPbanc.on',
    'noticeDetail': '/pgj/pgj143/selectRletDspslPbancDtl.on',
    'caseSchedules': '/pgj/pgj15A/selectCsDtlDxdyDts.on',
}

ENDPOINT_WARMUPS = {
    'courts': '/pgj/index.on?w2xPath=/pgj/ui/pgj100/PGJ143M01.xml&pgjId=143M01',
    'propertySearch': '/pgj/index.on?w2xPath=/pgj/ui/pgj100/PGJ151F00.xml&pgjId=151F00',
    'caseDetail': '/pgj/index.on?w2xPath=/pgj/ui/pgj100/PGJ159M00.xml&pgjId=159M00',
    'caseSchedules': '/pgj/index.on?w2xPath=/pgj/ui/pgj100/PGJ159M00.xml&pgjId=159M00',
    'notices': '/pgj/index.on?w2xPath=/pgj/ui/pgj100/PGJ143M01.xml&pgjId=143M01',
    'noticeDetail': '/pgj/index.on?w2xPath=/pgj/ui/pgj100/PGJ143M01.xml&pgjId=143M01',
}

ENDPOINT_SUBMISSION_IDS = {
    'propertySearch': 'mf_wfm_mainFrame_sbm_selectGdsDtlSrch',
}

# 레거시 4자리 법원코드 -> 차세대 B000xxx 법원코드 호환 매핑
COURT_CODE_MAP = {
    '2110': 'B000210',  # 서울중앙지방법원
    '2111': 'B000211',  # 서울동부지방법원
    '2112': 'B000212',  # 서울남부지방법원
    '2113': 'B000213',  # 서울북부지방법원
    '2115': 'B000215',  # 서울서부지방법원
    '2140': 'B000214',  # 의정부지방법원
    '2210': 'B000250',  # 수원지방법원
    '2211': 'B250825',  # 성남지원
    '2400': 'B000240',  # 인천지방법원
    '2810': 'B000280',  # 대전지방법원
    '2811': 'B280814',  # 천안지원
    '2310': 'B000310',  # 부산지방법원
    '2312': 'B310812',  # 부산동부지원
    '5210': 'B000520',  # 전주지방법원
    '5211': 'B000521',  # 전주지방법원 군산지원
}

BLOCK_CACHE_KEY = 'courtauction:ip_blocked_until'


class CourtAuctionBlockedError(Exception):
    """대법원 사이트 IP 일시 차단(data.ipcheck == false) 예외"""


class CourtAuctionNetworkError(Exception):
    """대법원 사이트 네트워크 타임아웃/점검 시간대 접속 불가 예외"""


def normalize_court_code(raw_code: str) -> str:
    code = (raw_code or '').strip()
    if re.match(r'^B\d{6}$', code):
        return code
    return COURT_CODE_MAP.get(code, '')


def katect_to_wgs84_approx(x_katec: float, y_katec: float, fallback_lat: float, fallback_lng: float) -> tuple[float, float]:
    """
    대법원 응답의 wgs84Xcordi/Ycordi가 정수('127', '37')로 잘려 내려올 때,
    KATEC(TM128) 좌표(xCordi, yCordi)를 한국 중심 기준 WGS84 위경도로 근사 변환한다.
    (정밀 좌표는 이후 카카오 로컬 API 지오코딩 시 덮어씀)
    """
    if not x_katec or not y_katec or x_katec < 100000 or y_katec < 100000:
        return (fallback_lat, fallback_lng)
    # KATEC 원점: 북위 38.0, 동경 128.0, False Easting 400,000m, False Northing 600,000m
    lat = 38.0 + ((y_katec - 600000.0) / 110940.0)
    lng = 128.0 + ((x_katec - 400000.0) / (111320.0 * math.cos(math.radians(max(33.0, min(39.0, lat))))))
    if 33.0 <= lat <= 39.0 and 124.0 <= lng <= 132.0:
        return (round(lat, 5), round(lng, 5))
    return (fallback_lat, fallback_lng)


def classify_target_category(row: dict) -> str | None:
    """
    대법원 검색 결과 행(dlt_srchResult)의 용도코드 및 표제부·건물명 텍스트를 분석하여
    우리 대시보드의 4대 타겟 용도(APT, VILLA, MULTI_HOUSE, COMMERCIAL_HOUSE)로 분류한다.
    해당하지 않는 순수 토지·공장·창고·차량 등은 None을 반환하여 자동 필터링한다.
    """
    scl = str(row.get('sclsUtilCd') or '').strip()
    mcl = str(row.get('mclsUtilCd') or '').strip()
    usg_nm = str(row.get('dspslUsgNm') or '').strip()
    struct_desc = ' '.join(
        str(row.get(k) or '')
        for k in ('dspslUsgNm', 'pjbBuldList', 'buldNm', 'areaList')
    )
    full_desc = f"{struct_desc} {row.get('mulBigo') or ''}"

    commercial_kws = ('근린', '점포', '상가', '소매점', '음식점', '사무실', '근린생활')

    # 1) 소분류 코드 및 공식 용도명(dspslUsgNm) 우선 판별 (비고란 주변 건물 언급으로 인한 오분류 방지)
    if scl in ('20104', '21201') or '아파트' in usg_nm:
        return 'APT'
    if scl in ('20106', '21202', '21203') or any(k in usg_nm for k in ('다세대', '연립', '빌라')):
        return 'VILLA'
    if any(k in usg_nm for k in ('근린주택', '상가주택', '점포및주택', '주택및점포')):
        return 'COMMERCIAL_HOUSE'
    if '다가구' in usg_nm or '다중주택' in usg_nm:
        return 'COMMERCIAL_HOUSE' if any(k in full_desc for k in commercial_kws) else 'MULTI_HOUSE'
    if '근린생활' in usg_nm or '근린시설' in usg_nm or '상가' in usg_nm:
        if any(k in full_desc for k in ('주택', '주거', '원룸', '방', '다가구', '다중')):
            return 'COMMERCIAL_HOUSE'
        return None
    if any(k in usg_nm for k in ('단독주택', '단독', '주택')):
        return 'COMMERCIAL_HOUSE' if any(k in full_desc for k in commercial_kws) else 'MULTI_HOUSE'

    # 2) 공식 용도명이 비어 있거나 모호한 경우 표제부/건물명 텍스트로 보조 판별
    if '아파트' in struct_desc:
        return 'APT'
    if any(k in struct_desc for k in ('다세대', '연립', '빌라')):
        return 'VILLA'
    if any(k in full_desc for k in ('근린주택', '상가주택', '점포및주택', '주택및점포')):
        return 'COMMERCIAL_HOUSE'
    if '다가구' in full_desc or '다중주택' in full_desc:
        return 'COMMERCIAL_HOUSE' if any(k in full_desc for k in commercial_kws) else 'MULTI_HOUSE'
    if mcl in ('20100', '21100', '30100') and any(k in full_desc for k in ('단독주택', '주택')):
        return 'COMMERCIAL_HOUSE' if any(k in full_desc for k in commercial_kws) else 'MULTI_HOUSE'
    return None


def strip_html_tags(raw: str | None) -> str:
    if not raw:
        return ''
    txt = re.sub(r'<br\s*/?>', ' / ', str(raw), flags=re.IGNORECASE)
    txt = re.sub(r'<[^>]+>', ' ', txt)
    return re.sub(r'\s+', ' ', txt).strip()


def parse_ymd_str(raw: str | None) -> date | None:
    if not raw:
        return None
    digits = re.sub(r'[^0-9]', '', str(raw))
    if len(digits) == 8:
        try:
            return date(int(digits[:4]), int(digits[4:6]), int(digits[6:8]))
        except ValueError:
            return None
    return None


def parse_case_schedules(
    detail: dict | None,
    item_no: int = 1,
    fallback_min_price: int = 0,
) -> list[tuple[int, date, int, str]]:
    """대법원 사건상세(dlt_dxdyDtsLst 우선, 없으면 dlt_rletCsGdsDtsDxdyInf)에서 회차별 기일내역을 파싱한다."""
    if not isinstance(detail, dict):
        return []

    DXDY_RSLT_CODE_MAP = {
        '001': '매각',
        '002': '유찰',
        '003': '변경',
        '004': '연기',
        '005': '취하',
        '006': '기각',
        '007': '정지',
    }

    parsed: list[tuple[int, date, int, str]] = []
    full_rows = detail.get('dlt_dxdyDtsLst') or []
    if full_rows and isinstance(full_rows, list):
        round_idx = 1
        for row in full_rows:
            if not isinstance(row, dict):
                continue
            seq = str(row.get('dspslGdsSeq') or item_no).strip()
            if seq != str(item_no):
                continue
            raw_time = strip_html_tags(row.get('dxdyTime'))
            m_dt = re.search(r'(\d{4})[.\-/](\d{2})[.\-/](\d{2})', raw_time)
            if not m_dt:
                continue
            s_dt = parse_ymd_str(f'{m_dt.group(1)}{m_dt.group(2)}{m_dt.group(3)}')
            if not s_dt:
                continue

            raw_prc = re.sub(r'[^0-9]', '', str(row.get('tsLwsDspslPrc') or ''))
            s_min = int(raw_prc) if raw_prc else 0

            knd = strip_html_tags(row.get('auctnDxdyKndNm')) or '매각기일'
            rslt = strip_html_tags(row.get('dxdyRslt'))
            if knd == '매각기일':
                s_res = rslt or '진행예정'
            else:
                s_res = f'{knd} ({rslt})' if rslt else knd
            parsed.append((round_idx, s_dt, s_min, s_res))
            round_idx += 1
        if parsed:
            return parsed

    dxdy_rows = detail.get('dlt_rletCsGdsDtsDxdyInf') or []
    if dxdy_rows and isinstance(dxdy_rows, list):
        round_idx = 1
        for s_row in dxdy_rows:
            if not isinstance(s_row, dict):
                continue
            if str(s_row.get('dspslGdsSeq') or item_no) != str(item_no):
                continue
            s_dt = parse_ymd_str(s_row.get('dspslDxdyYmd') or s_row.get('dxdyYmd'))
            if not s_dt:
                continue
            s_min = int(float(s_row.get('lwsDspslPrc') or fallback_min_price or 0))
            raw_code = strip_html_tags(s_row.get('rsltCd') or s_row.get('auctnDxdyRsltCd'))
            s_res = DXDY_RSLT_CODE_MAP.get(raw_code, raw_code) or '진행예정'
            parsed.append((round_idx, s_dt, s_min, s_res))
            round_idx += 1
    return parsed


def build_property_search_payload(
    lawd_cd: str,
    page_no: int = 1,
    page_size: int = 50,
    sale_date_from: date | None = None,
    sale_date_to: date | None = None,
    court_code: str = '',
    usage_large: str = '20000',
    usage_medium: str = '',
    usage_small: str = '',
) -> dict:
    """
    대법원 /pgj/pgjsearch/searchControllerMain.on 표준 47필드 JSON 페이로드를 생성한다.
    lawd_cd(5자리, 예: '11620' 또는 '44133')를 시도 2자리('11') + 시군구 3자리('620')로 정확히 분해한다.
    """
    clean_lawd = (lawd_cd or '').strip()
    sd_cd = clean_lawd[:2] if len(clean_lawd) >= 5 else ''
    sgg_cd = clean_lawd[2:5] if len(clean_lawd) >= 5 else ''
    has_region = bool(sd_cd and sgg_cd)

    dt_from = sale_date_from or date.today()
    dt_to = sale_date_to or (date.today() + timedelta(days=90))

    return {
        'dma_pageInfo': {
            'pageNo': page_no,
            'pageSize': page_size if page_size in (10, 20, 50, 100) else 50,
            'bfPageNo': '',
            'startRowNo': '',
            'totalCnt': '',
            'totalYn': 'Y',
            'groupTotalCount': '',
        },
        'dma_srchGdsDtlSrchInfo': {
            'rletDspslSpcCondCd': '',
            'bidDvsCd': '000331',       # 기일입찰
            'mvprpRletDvsCd': '00031R', # 부동산
            'cortAuctnSrchCondCd': '0004601',
            'rprsAdongSdCd': sd_cd,
            'rprsAdongSggCd': sgg_cd,
            'rprsAdongEmdCd': '',
            'rdnmSdCd': '',
            'rdnmSggCd': '',
            'rdnmNo': '',
            'mvprpDspslPlcAdongSdCd': '',
            'mvprpDspslPlcAdongSggCd': '',
            'mvprpDspslPlcAdongEmdCd': '',
            'rdDspslPlcAdongSdCd': '',
            'rdDspslPlcAdongSggCd': '',
            'rdDspslPlcAdongEmdCd': '',
            'cortOfcCd': normalize_court_code(court_code) if not has_region else '',
            'jdbnCd': '',
            'execrOfcDvsCd': '',
            'lclDspslGdsLstUsgCd': usage_large,
            'mclDspslGdsLstUsgCd': usage_medium,
            'sclDspslGdsLstUsgCd': usage_small,
            'cortAuctnMbrsId': '',
            'aeeEvlAmtMin': '',
            'aeeEvlAmtMax': '',
            'lwsDspslPrcRateMin': '',
            'lwsDspslPrcRateMax': '',
            'flbdNcntMin': '',
            'flbdNcntMax': '',
            'objctArDtsMin': '',
            'objctArDtsMax': '',
            'mvprpArtclKndCd': '',
            'mvprpArtclNm': '',
            'mvprpAtchmPlcTypCd': '',
            'notifyLoc': 'off',
            'lafjOrderBy': '',
            'pgmId': 'PGJ151F01',
            'csNo': '',
            'cortStDvs': '2' if has_region else '1',
            'statNum': 1,
            'bidBgngYmd': dt_from.strftime('%Y%m%d'),
            'bidEndYmd': dt_to.strftime('%Y%m%d'),
            'dspslDxdyYmd': '',
            'fstDspslHm': '',
            'scndDspslHm': '',
            'thrdDspslHm': '',
            'fothDspslHm': '',
            'dspslPlcNm': '',
            'lwsDspslPrcMin': '',
            'lwsDspslPrcMax': '',
            'grbxTypCd': '',
            'gdsVendNm': '',
            'fuelKndCd': '',
            'carMdyrMax': '',
            'carMdyrMin': '',
            'carMdlNm': '',
            'sideDvsCd': '',
        },
    }


class CourtAuctionPgjLiveClient:
    """
    2-Tier 실전 대법원 WebSquare JSON 클라이언트:
      Tier 1: httpx.AsyncClient (웜업 쿠키 + 정식 WebSquare 헤더 + 2.5~4.0초 지터)
      Tier 2: Playwright Headless Chromium 브라우저 내 same-origin fetch() 폴백 (WAF 400 대응)
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        timeout_sec: float = 12.0,
        min_delay_sec: float | None = None,
        max_delay_sec: float | None = None,
        max_calls_per_session: int | None = None,
        fast_test_mode: bool = False,
    ):
        self.base_url = base_url.rstrip('/')
        self.timeout_sec = timeout_sec
        self.min_delay = min_delay_sec if min_delay_sec is not None else max(2.0, float(getattr(settings, 'CRAWLER_MIN_DELAY_SEC', 2.0)))
        self.max_delay = max_delay_sec if max_delay_sec is not None else max(3.5, float(getattr(settings, 'CRAWLER_MAX_DELAY_SEC', 4.0)))
        self.max_calls = (
            max_calls_per_session
            if max_calls_per_session is not None
            else int(getattr(settings, 'CRAWLER_MAX_CALLS_PER_SESSION', 60))
        )
        self.fast_test_mode = fast_test_mode

        self.http_client: httpx.AsyncClient | None = None
        self.warmed_endpoints: set[str] = set()
        self.calls_count = 0
        self.pw = None
        self.pw_browser = None
        self.pw_page = None

    def _check_ip_cooldown(self):
        blocked_until = cache.get(BLOCK_CACHE_KEY)
        if blocked_until:
            raise CourtAuctionBlockedError(
                '대법원 사이트 IP 차단 쿨다운 보호가 활성화되어 있습니다 (약 1시간 후 자동 해제).'
            )

    def _build_headers(self, endpoint_key: str) -> dict[str, str]:
        referer_path = ENDPOINT_WARMUPS.get(endpoint_key, ENDPOINT_WARMUPS['propertySearch'])
        headers = {
            'User-Agent': DEFAULT_USER_AGENT,
            'Accept': 'application/json, text/javascript, */*; q=0.01',
            'Accept-Language': 'ko-KR,ko;q=0.9,en;q=0.8',
            'Content-Type': 'application/json; charset=UTF-8',
            'Origin': self.base_url,
            'Referer': f'{self.base_url}{referer_path}',
            'X-Requested-With': 'XMLHttpRequest',
        }
        sub_id = ENDPOINT_SUBMISSION_IDS.get(endpoint_key)
        if sub_id:
            headers['submissionid'] = sub_id
            headers['sc-userid'] = 'SYSTEM'
        return headers

    async def _get_http_client(self) -> httpx.AsyncClient:
        if self.http_client is None or self.http_client.is_closed:
            self.http_client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout_sec,
                follow_redirects=True,
            )
        return self.http_client

    async def _polite_jitter(self):
        if self.calls_count > 0 and not self.fast_test_mode:
            await asyncio.sleep(random.uniform(self.min_delay, self.max_delay))

    async def _warmup_http(self, endpoint_key: str):
        warmup_path = ENDPOINT_WARMUPS.get(endpoint_key, ENDPOINT_WARMUPS['propertySearch'])
        if warmup_path in self.warmed_endpoints:
            return
        client = await self._get_http_client()
        try:
            await client.get(warmup_path, headers=self._build_headers(endpoint_key))
            self.warmed_endpoints.add(warmup_path)
        except httpx.RequestError as exc:
            raise CourtAuctionNetworkError(f'대법원 서버 연결 실패({warmup_path}): {exc}') from exc

    def _validate_payload(self, payload: dict, endpoint_path: str) -> dict:
        if not isinstance(payload, dict):
            raise CourtAuctionNetworkError(f'비정상 JSON 응답 ({endpoint_path})')
        errors = payload.get('errors')
        if isinstance(errors, dict) and errors.get('errorMessage'):
            raise CourtAuctionNetworkError(f"대법원 서버 오류({endpoint_path}): {errors['errorMessage']}")
        data = payload.get('data')
        if isinstance(data, dict) and data.get('ipcheck') is False:
            cache.set(BLOCK_CACHE_KEY, True, timeout=3600)
            raise CourtAuctionBlockedError('대법원 사이트 자동화 감지(ipcheck=false) — IP 보호를 위해 1시간 동안 요청을 중단합니다.')
        return payload

    async def _post_via_playwright_fallback(self, endpoint_key: str, body: dict) -> dict:
        """WAF가 직접 HTTP 호출에 400을 반환할 때 실제 Chromium 브라우저 컨텍스트에서 same-origin fetch 수행"""
        from playwright.async_api import async_playwright

        path = ENDPOINT_PATHS[endpoint_key]
        warmup_path = ENDPOINT_WARMUPS.get(endpoint_key, ENDPOINT_WARMUPS['propertySearch'])
        sub_id = ENDPOINT_SUBMISSION_IDS.get(endpoint_key, '')

        if self.pw_page is None:
            self.pw = await async_playwright().start()
            self.pw_browser = await self.pw.chromium.launch(headless=True)
            ctx = await self.pw_browser.new_context(
                user_agent=DEFAULT_USER_AGENT,
                locale='ko-KR',
                timezone_id='Asia/Seoul',
                viewport={'width': 1280, 'height': 900},
            )
            self.pw_page = await ctx.new_page()

        try:
            await self.pw_page.goto(f'{self.base_url}{warmup_path}', wait_until='domcontentloaded', timeout=int(self.timeout_sec * 1000))
            res = await self.pw_page.evaluate(
                """async ({ targetUrl, payloadStr, submissionid }) => {
                    const headers = {
                        'Content-Type': 'application/json;charset=UTF-8',
                        'Accept': 'application/json'
                    };
                    if (submissionid) {
                        headers['submissionid'] = submissionid;
                        headers['sc-userid'] = 'SYSTEM';
                    }
                    const r = await fetch(targetUrl, {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers,
                        body: payloadStr
                    });
                    return { status: r.status, text: await r.text() };
                }""",
                {
                    'targetUrl': f'{self.base_url}{path}',
                    'payloadStr': json.dumps(body, ensure_ascii=False),
                    'submissionid': sub_id,
                },
            )
        except Exception as exc:
            raise CourtAuctionNetworkError(f'Playwright 폴백 네트워크 오류({path}): {exc}') from exc

        if not res or res.get('status', 500) >= 400:
            raise CourtAuctionNetworkError(f"Playwright 폴백 HTTP {res.get('status')} ({path})")
        return self._validate_payload(json.loads(res['text']), path)

    async def post_json(self, endpoint_key: str, body: dict) -> dict:
        self._check_ip_cooldown()
        if self.calls_count >= self.max_calls:
            raise CourtAuctionNetworkError(f'세션당 최대 호출 예산({self.max_calls}회) 도달 — 과도한 요청 방지')

        path = ENDPOINT_PATHS[endpoint_key]
        await self._polite_jitter()
        self.calls_count += 1

        # Tier 1: httpx 직접 호출 (연결 끊김 시 세션 재초기화 후 최대 1회 자동 재시도)
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                await self._warmup_http(endpoint_key)
                client = await self._get_http_client()
                resp = await client.post(path, headers=self._build_headers(endpoint_key), json=body)
                if resp.status_code == 400:
                    logger.warning('대법원 WAF HTTP 400 감지 (%s) -> Playwright Chromium 폴백 시도', path)
                    return await self._post_via_playwright_fallback(endpoint_key, body)
                if resp.status_code >= 400:
                    raise CourtAuctionNetworkError(f'대법원 응답 HTTP {resp.status_code} ({path})')
                return self._validate_payload(resp.json(), path)
            except CourtAuctionBlockedError:
                raise
            except httpx.RequestError as exc:
                last_exc = exc
                if attempt == 0:
                    logger.warning('대법원 연결 끊김 감지 (%s: %s) -> 세션 재초기화 후 1회 재시도', path, exc)
                    if self.http_client and not self.http_client.is_closed:
                        try:
                            await self.http_client.aclose()
                        except Exception:
                            pass
                    self.http_client = None
                    self.warmed_endpoints.discard(endpoint_key)
                    await asyncio.sleep(0.05 if self.fast_test_mode else 1.2)
                    continue
                raise CourtAuctionNetworkError(f'대법원 사이트 접속 타임아웃/점검 중 ({path}): {exc}') from exc

        raise CourtAuctionNetworkError(f'대법원 사이트 접속 타임아웃/점검 중 ({path}): {last_exc}')

    async def search_region_properties(
        self,
        lawd_cd: str,
        court_code: str = '',
        page_no: int = 1,
        page_size: int = 50,
        usage_large: str = '20000',
    ) -> list[dict]:
        body = build_property_search_payload(
            lawd_cd=lawd_cd,
            court_code=court_code,
            page_no=page_no,
            page_size=page_size,
            usage_large=usage_large,
        )
        payload = await self.post_json('propertySearch', body)
        rows = (payload.get('data') or {}).get('dlt_srchResult') or []
        return rows if isinstance(rows, list) else []

    async def fetch_case_schedules(self, court_code: str, cs_no: str) -> list[dict]:
        b_code = normalize_court_code(court_code)
        if not b_code or not cs_no:
            return []
        body = {
            'dma_srchDxdyDtsLst': {
                'cortOfcCd': b_code,
                'csNo': cs_no,
            }
        }
        try:
            payload = await self.post_json('caseSchedules', body)
            data = payload.get('data') if isinstance(payload, dict) else None
            rows = (data or {}).get('dlt_dxdyDtsLst') if isinstance(data, dict) else None
            return rows if isinstance(rows, list) else []
        except CourtAuctionBlockedError:
            raise
        except Exception as exc:
            logger.debug('기일내역 탭 조회 생략 (%s %s): %s', b_code, cs_no, exc)
            return []

    async def fetch_case_detail(self, court_code: str, case_no: str) -> dict | None:
        b_code = normalize_court_code(court_code)
        if not b_code or not case_no:
            return None
        body = {
            'dma_srchCsDtlInf': {
                'cortOfcCd': b_code,
                'csNo': case_no,
            }
        }
        try:
            payload = await self.post_json('caseDetail', body)
            data = payload.get('data') if isinstance(payload, dict) else None
            if isinstance(data, dict):
                internal_cs_no = str((data.get('dma_csBasInf') or {}).get('csNo') or case_no).strip()
                sched_rows = await self.fetch_case_schedules(b_code, internal_cs_no)
                if sched_rows:
                    data['dlt_dxdyDtsLst'] = sched_rows
            return data
        except CourtAuctionBlockedError:
            raise
        except Exception as exc:
            logger.warning('사건 상세 조회 생략 (%s %s): %s', b_code, case_no, exc)
            return None

    async def close(self):
        if self.http_client and not self.http_client.is_closed:
            await self.http_client.aclose()
        self.http_client = None
        if self.pw_browser:
            try:
                await self.pw_browser.close()
            except Exception:
                pass
        if self.pw:
            try:
                await self.pw.stop()
            except Exception:
                pass
        self.pw_page = None
        self.pw_browser = None
        self.pw = None
