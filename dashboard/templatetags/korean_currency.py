from django import template

register = template.Library()


def format_krw_eok_man(value, suffix: str = '원') -> str:
    """
    원 단위 정수를 50대 시인성에 최적화된 깔끔한 한글 '억·만' 단위로 통일 변환한다.
    복잡한 '000' 나열을 제거한다.
    예:
      - 578,294,000 -> '5억 7,829만원'
      - 1,500,000,000 -> '15억원'
      - 85,000,000 -> '8,500만원'
      - -12,500,000 -> '-1,250만원'
      - 0 -> '0원'
    """
    try:
        num = int(round(float(value or 0)))
    except (TypeError, ValueError):
        return '0원'

    if num == 0:
        return '0원'

    sign = '-' if num < 0 else ''
    abs_num = abs(num)

    total_man = int(round(abs_num / 10_000.0))
    if total_man == 0:
        return f"{sign}{abs_num:,}원"

    eok = total_man // 10_000
    rem_man = total_man % 10_000

    if eok > 0 and rem_man > 0:
        return f"{sign}{eok:,}억 {rem_man:,}만{suffix}"
    if eok > 0:
        return f"{sign}{eok:,}억{suffix}"
    return f"{sign}{rem_man:,}만{suffix}"


@register.filter
def krw_readable(value):
    """'5억 7,829만원' 형태의 한글 억·만원 통일 필터"""
    return format_krw_eok_man(value, suffix='원')


@register.filter
def krw_short(value):
    """표/카드 공간 절약용 '5억 7,829만' 필터 ('원' 생략)"""
    res = format_krw_eok_man(value, suffix='')
    return res


@register.filter
def to_manwon_int(value):
    """원 단위를 만원 단위 정수(입력창 기본값용)로 변환"""
    try:
        return int(round(float(value or 0) / 10_000.0))
    except (TypeError, ValueError):
        return 0


@register.filter
def krw_comma(value):
    """원 단위 정수를 천단위 콤마 문자열로 변환 (예: 578,294,000)"""
    try:
        return f"{int(round(float(value or 0))):,}"
    except (TypeError, ValueError):
        return '0'


@register.filter
def eok_format(value, decimals=1):
    """하위 호환용 억 단위 포맷 (요청에 따라 억·만원 한글 포맷으로 위임)"""
    return format_krw_eok_man(value, suffix='원')


@register.filter
def manwon_format(value):
    """하위 호환용 만원 단위 포맷 (억·만원 한글 포맷으로 위임)"""
    return format_krw_eok_man(value, suffix='원')


@register.filter
def dist_readable(value):
    """거리(m)를 현실적인 m / km 단위로 변환한다. (1000m 이상 -> '1.5km')"""
    try:
        m = int(round(float(value or 0)))
    except (TypeError, ValueError):
        return '0m'
    if m < 1000:
        return f"{m}m"
    return f"{m / 1000.0:.1f}km"
