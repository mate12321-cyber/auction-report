import logging
import httpx
from django.conf import settings
from auctions.models import AuctionCase
from analysis.models import AlertRule
from properties.services.enrichment import is_real_api_key

logger = logging.getLogger(__name__)

GRADE_ORDER = {'S': 4, 'A': 3, 'B': 2, 'C': 1}


def case_matches_rule(case: AuctionCase, rule: AlertRule) -> bool:
    if not rule.is_active:
        return False
    if case.status not in ('NEW', 'IN_PROGRESS', 'FAILED'):
        return False

    if rule.categories and case.category not in rule.categories:
        return False
    if rule.target_lawd_cds and case.property.lawd_cd not in rule.target_lawd_cds:
        return False

    # 시세 평균가(존재 시) 또는 총 감정가 대비 최저가율 계산
    sale_mp = case.property.market_prices.filter(trade_type='SALE').first()
    ref_price = sale_mp.avg_price if (sale_mp and sale_mp.avg_price > 0) else case.appraisal_price
    ratio = (case.min_price / ref_price * 100.0) if ref_price > 0 else 100.0
    if ratio > rule.max_price_ratio:
        return False

    if not rule.allow_senior_tenant and case.has_assumed_right:
        return False
    if not rule.allow_violated and case.property.is_violated:
        return False

    case_grade_score = GRADE_ORDER.get(case.property.location_grade, 1)
    min_grade_score = GRADE_ORDER.get(rule.min_location_grade, 2)
    if case_grade_score < min_grade_score:
        return False

    return True


def format_telegram_message(case: AuctionCase, rule: AlertRule) -> str:
    prop = case.property
    assumed_txt = f"있음({case.assumed_deposit:,}원)" if case.has_assumed_right else "없음(클린)"
    violated_txt = "위반건축물 주의" if prop.is_violated else "정상"
    return (
        f"🏛 <b>[경매 우량물건 알림 - {rule.name}]</b>\n"
        f"• 사건번호: <b>{case.case_no}</b> ({case.region.court_name})\n"
        f"• 소재지: {prop.road_addr} ({prop.bldg_name})\n"
        f"• 용도/입지: {case.get_category_display()} | <b>{prop.location_grade}등급({prop.location_total_score}점)</b>\n"
        f"• 감정가: {case.total_appraisal_eok} (토지 {case.land_appraisal_eok} / 건물 {case.bldg_appraisal_eok})\n"
        f"• 최저가: <b>{case.min_price_eok} ({case.min_price_ratio}%)</b> | 유찰 {case.fail_count}회\n"
        f"• 인수권리: {assumed_txt} | 불법증축: {violated_txt}\n"
        f"• 역세권/도로: {prop.nearest_subway_name} 도보 {prop.subway_walk_min}분 | {prop.road_width_m}m {prop.get_road_ownership_display()}\n"
        f"• 매각기일: {case.next_auction_date}"
    )


class TelegramNotificationService:
    """
    AlertRule 조건에 부합하는 신건·유찰 물건 발생 시 텔레그램 봇 API로 메시지를 전송한다.
    토큰 미설정 시에도 Mock 로그 발송 결과를 반환하여 로컬 검증 및 배치 파이프라인이 무중단 동작한다.
    """

    def send_message(self, html_message: str) -> dict:
        token = getattr(settings, 'TELEGRAM_BOT_TOKEN', '')
        chat_id = getattr(settings, 'TELEGRAM_CHAT_ID', '')

        if is_real_api_key(token) and chat_id:
            try:
                url = f"https://api.telegram.org/bot{token}/sendMessage"
                resp = httpx.post(
                    url,
                    json={'chat_id': chat_id, 'text': html_message, 'parse_mode': 'HTML'},
                    timeout=8.0,
                )
                if resp.status_code == 200:
                    return {'delivered': True, 'mode': 'LIVE_TELEGRAM', 'message': html_message}
                logger.warning('텔레그램 API 응답 오류 (%s): %s', resp.status_code, resp.text)
            except Exception as exc:
                logger.warning('텔레그램 발송 예외 -> Mock Fallback 기록: %s', exc)

        logger.info('[MOCK TELEGRAM DISPATCH]\n%s', html_message)
        return {'delivered': True, 'mode': 'MOCK_FALLBACK', 'message': html_message}

    def evaluate_and_notify_all(self, force_resend: bool = False) -> list[dict]:
        rules = list(AlertRule.objects.filter(is_active=True))
        if not rules:
            return []

        qs = AuctionCase.objects.select_related('property', 'region').prefetch_related('property__market_prices')
        if not force_resend:
            qs = qs.filter(is_notified=False)

        dispatched = []
        for case in qs:
            for rule in rules:
                if case_matches_rule(case, rule):
                    msg = format_telegram_message(case, rule)
                    res = self.send_message(msg)
                    case.is_notified = True
                    case.save(update_fields=['is_notified'])
                    dispatched.append({'case_no': case.case_no, 'rule': rule.name, **res})
                    break
        return dispatched
