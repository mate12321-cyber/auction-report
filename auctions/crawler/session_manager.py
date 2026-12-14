import asyncio
import logging
import random
from urllib.parse import urlencode
import httpx
from django.conf import settings

logger = logging.getLogger(__name__)

COURTAUCTION_BASE_URL = 'https://www.courtauction.go.kr'
SESSION_EXPIRED_MARKERS = ['세션이 만료', '비정상적인 접근', '초기화면으로 이동', '로그인이 필요']


def encode_cp949_params(params: dict[str, str]) -> str:
    """대법원 경매 XHR 요청을 위해 파라미터를 CP949(EUC-KR 상위호환) 퍼센트 인코딩 문자열로 변환한다."""
    encoded_pairs = []
    for key, val in params.items():
        val_str = '' if val is None else str(val)
        encoded_pairs.append((key, val_str.encode('cp949', errors='replace')))
    return urlencode(encoded_pairs)


def decode_cp949_bytes(raw_bytes: bytes) -> str:
    """응답 바이트를 CP949로 강제 디코딩(깨진 한글 방지, 필요 시 UTF-8 폴백 검증)한다."""
    if not raw_bytes:
        return ''
    try:
        return raw_bytes.decode('cp949')
    except UnicodeDecodeError:
        try:
            return raw_bytes.decode('utf-8')
        except UnicodeDecodeError:
            return raw_bytes.decode('cp949', errors='replace')


class CourtAuctionSessionManager:
    """
    Playwright로 대법원 법원경매정보 메인 페이지에 진입해 유효 쿠키(WMONID, JSESSIONID 등)를 추출하고,
    이를 httpx.AsyncClient 세션에 주입해 CP949 디코딩 및 1.5~3.5초 랜덤 슬립·재시도를 수행하는 하이브리드 세션 관리자.
    """

    def __init__(
        self,
        min_delay: float | None = None,
        max_delay: float | None = None,
        use_live_site: bool | None = None,
        fast_test_mode: bool = False,
    ):
        self.min_delay = min_delay if min_delay is not None else float(getattr(settings, 'CRAWLER_MIN_DELAY_SEC', 1.5))
        self.max_delay = max_delay if max_delay is not None else float(getattr(settings, 'CRAWLER_MAX_DELAY_SEC', 3.5))
        self.use_live_site = (
            use_live_site
            if use_live_site is not None
            else bool(getattr(settings, 'CRAWLER_USE_LIVE_COURTAUCTION', False))
        )
        self.fast_test_mode = fast_test_mode
        self.cookies: dict[str, str] = {}
        self.client: httpx.AsyncClient | None = None
        self.last_sleep_duration: float = 0.0
        self.refresh_count: int = 0

    async def bootstrap_cookies_via_playwright(self) -> dict[str, str]:
        """Playwright 헤드리스 브라우저로 대법원 메인 진입 후 세션 쿠키를 추출한다."""
        if not self.use_live_site:
            self.cookies = {
                'WMONID': f'MOCKWMON_{random.randint(100000, 999999)}',
                'JSESSIONID': f'MOCKJSESS_{random.randint(10000000, 99999999)}',
            }
            self.refresh_count += 1
            return self.cookies

        try:
            from playwright.async_api import async_playwright

            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                context = await browser.new_context(
                    locale='ko-KR',
                    user_agent=(
                        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
                        'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'
                    ),
                )
                page = await context.new_page()
                await page.goto(COURTAUCTION_BASE_URL, wait_until='domcontentloaded', timeout=20000)
                raw_cookies = await context.cookies()
                await browser.close()

                self.cookies = {c['name']: c['value'] for c in raw_cookies}
                if not self.cookies:
                    self.cookies = {'WMONID': 'FALLBACK_WMONID', 'JSESSIONID': 'FALLBACK_JSESSIONID'}
                self.refresh_count += 1
                return self.cookies
        except Exception as exc:
            logger.warning('Playwright 쿠키 초기화 실패, 안전 폴백 쿠키 적용: %s', exc)
            self.cookies = {
                'WMONID': f'FALLBACK_{random.randint(10000, 99999)}',
                'JSESSIONID': f'FALLBACK_{random.randint(100000, 999999)}',
            }
            self.refresh_count += 1
            return self.cookies

    async def get_client(self) -> httpx.AsyncClient:
        if not self.cookies:
            await self.bootstrap_cookies_via_playwright()
        if self.client is None or self.client.is_closed:
            self.client = httpx.AsyncClient(
                base_url=COURTAUCTION_BASE_URL,
                cookies=self.cookies,
                headers={
                    'User-Agent': (
                        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
                        'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'
                    ),
                    'Referer': f'{COURTAUCTION_BASE_URL}/InitMulSrch.laf',
                    'Content-Type': 'application/x-www-form-urlencoded; charset=euc-kr',
                },
                timeout=20.0,
            )
        return self.client

    async def polite_random_sleep(self) -> float:
        """WAF 차단 방지를 위한 1.5~3.5초 무작위 슬립 수행"""
        delay = random.uniform(self.min_delay, self.max_delay)
        self.last_sleep_duration = delay
        if not self.fast_test_mode:
            await asyncio.sleep(delay)
        return delay

    def _is_session_expired(self, status_code: int, html_text: str) -> bool:
        if status_code in (401, 403):
            return True
        return any(marker in html_text for marker in SESSION_EXPIRED_MARKERS)

    async def post_cp949(
        self,
        endpoint: str,
        params: dict[str, str],
        max_retries: int = 2,
        transport_override=None,
    ) -> str:
        """
        CP949 인코딩 POST 요청 + 1.5~3.5초 랜덤 지연 + CP949 디코딩 + 세션 만료 시 쿠키 자동 재발급(Retry).
        """
        encoded_body = encode_cp949_params(params)

        for attempt in range(max_retries + 1):
            await self.polite_random_sleep()
            client = await self.get_client()

            if transport_override is not None:
                raw_bytes, status_code = await transport_override(endpoint, encoded_body, self.cookies, attempt)
            else:
                resp = await client.post(endpoint, content=encoded_body.encode('ascii'))
                raw_bytes = resp.content
                status_code = resp.status_code

            decoded_html = decode_cp949_bytes(raw_bytes)
            if self._is_session_expired(status_code, decoded_html) and attempt < max_retries:
                logger.info('대법원 세션 만료 감지 (attempt=%d), Playwright 쿠키 재발급 수행', attempt + 1)
                await self.close()
                await self.bootstrap_cookies_via_playwright()
                continue
            return decoded_html

        return ''

    async def close(self):
        if self.client and not self.client.is_closed:
            await self.client.aclose()
        self.client = None
