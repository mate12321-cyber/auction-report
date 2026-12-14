def calculate_roi_metrics(
    bid_price: int,
    assumed_deposit: int = 0,
    ltv_pct: float = 70.0,
    interest_rate_pct: float = 4.5,
    acquisition_tax_pct: float = 1.1,
    extra_costs: int = 8_000_000,
    total_rental_deposit: int = 0,
    total_monthly_rent: int = 0,
) -> dict:
    """
    예상 입찰가 기준 연 수익률(ROI / Cap Rate) 계산 엔진:
    - 총 매입원가 = 입찰가 + 인수보증금 + 취득세 + 명도·수리 부대비용
    - 대출금액 = 입찰가 * (LTV / 100)
    - 실투자금(자기자본) = 총 매입원가 - 대출금액 - 임대보증금 합계
    - 월 순현금흐름 = 월 임대료 합계 - 월 대출이자
    - 연 순수익 = 월 순현금흐름 * 12
    - 자기자본 연 수익률(ROI) = (연 순수익 / 실투자금) * 100
    - 자산 대비 순영업수익률(Cap Rate) = ((월 임대료 * 12) / (입찰가 + 인수보증금 - 임대보증금)) * 100
    """
    bid_price = max(0, int(bid_price))
    assumed_deposit = max(0, int(assumed_deposit))
    acq_tax = int(bid_price * (acquisition_tax_pct / 100.0))
    total_cost = bid_price + assumed_deposit + acq_tax + max(0, int(extra_costs))

    loan_amount = int(bid_price * (max(0.0, min(90.0, ltv_pct)) / 100.0))
    annual_interest = int(loan_amount * (max(0.0, interest_rate_pct) / 100.0))
    monthly_interest = int(annual_interest / 12)

    net_equity = total_cost - loan_amount - max(0, int(total_rental_deposit))
    effective_equity = max(10_000_000, net_equity)  # 무피/플피 투자 시 분모 0 방지용 최소 기준자본 1,000만원

    monthly_net_cashflow = int(total_monthly_rent) - monthly_interest
    annual_net_income = monthly_net_cashflow * 12
    annual_gross_rent = int(total_monthly_rent) * 12

    roi_pct = round((annual_net_income / effective_equity) * 100.0, 2) if bid_price > 0 else 0.0
    cap_denom = max(1, bid_price + assumed_deposit - int(total_rental_deposit))
    cap_rate_pct = round((annual_gross_rent / cap_denom) * 100.0, 2) if bid_price > 0 else 0.0

    return {
        'bid_price': bid_price,
        'assumed_deposit': assumed_deposit,
        'acquisition_tax': acq_tax,
        'extra_costs': extra_costs,
        'total_acquisition_cost': total_cost,
        'loan_amount': loan_amount,
        'monthly_interest': monthly_interest,
        'total_rental_deposit': total_rental_deposit,
        'total_monthly_rent': total_monthly_rent,
        'net_equity': net_equity,
        'monthly_net_cashflow': monthly_net_cashflow,
        'annual_net_income': annual_net_income,
        'roi_pct': roi_pct,
        'cap_rate_pct': cap_rate_pct,
    }
