from django import template

register = template.Library()


@register.filter
def eok_format(value, decimals=1):
    """원 단위 정수를 '00.0억' 형태로 포맷팅"""
    try:
        num = float(value or 0)
    except (TypeError, ValueError):
        return '0.0억'
    eok = num / 100_000_000.0
    fmt = f"{{:.{int(decimals)}f}}억"
    return fmt.format(eok)


@register.filter
def manwon_format(value):
    """원 단위 정수를 '0,000만' 또는 '0.00억' 형태로 가독성 좋게 표기"""
    try:
        num = int(value or 0)
    except (TypeError, ValueError):
        return '0원'
    if abs(num) >= 100_000_000:
        return f"{num / 100_000_000:.2f}억"
    if abs(num) >= 10_000:
        return f"{num // 10_000:,}만"
    return f"{num:,}원"
