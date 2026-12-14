from datetime import date
import re
import pymupdf as fitz
from auctions.models import AuctionCase, RegistryRecord
from auctions.crawler.document_parsers import parse_korean_date, parse_korean_money


# ==============================================================================
# 1. 말소기준권리, 인수권리 유무 및 Red Flag 위험 키워드 탐지기
# ==============================================================================
EXTINGUISHING_BASE_RIGHTS = ('근저당', '저당권', '담보가등기', '압류', '가압류', '경매개시결정')
NON_EXTINGUISHING_RIGHTS = ('가처분', '소유권이전청구권가등기', '보전가등기', '지상권', '지역권', '전세권')

RED_FLAG_RULES = [
    ('위반건축물(불법증축)', ['위반건축물', '불법증축', '무단증축', '무단확장', '이행강제금']),
    ('유치권 신고', ['유치권']),
    ('법정지상권', ['법정지상권', '분묘기지권']),
    ('지분매각', ['지분매각', '공유지분']),
    ('선순위 가처분', ['가처분']),
    ('대지권 미등기', ['대지권미등기', '대지권 미등기']),
    ('사도/맹지 위험', ['맹지', '사도', '개인소유 도로']),
    ('재매각 사건', ['재매각', '특별매각조건']),
]


def determine_earliest_base_right(case: AuctionCase) -> tuple[date | None, str]:
    """등기부 권리 내역 및 매각물건명세서의 최선순위 설정일을 종합해 말소기준권리일을 확정한다."""
    candidates: list[tuple[date, str]] = []
    if case.earliest_right_date:
        candidates.append((case.earliest_right_date, case.earliest_right_desc or '매각물건명세서 최선순위 설정일'))

    for rec in case.registry_records.all():
        if rec.receipt_date and any(k in rec.right_type for k in EXTINGUISHING_BASE_RIGHTS):
            candidates.append((rec.receipt_date, f"{rec.receipt_date} {rec.right_type}({rec.holder})"))

    if not candidates:
        return None, ''

    candidates.sort(key=lambda x: x[0])
    return candidates[0]


def analyze_rights_and_red_flags(case: AuctionCase) -> dict:
    """
    1) 인수권리 유무 및 추정 인수 보증금 산출:
       - Tenant.move_in_date <= AuctionCase.earliest_right_date 인 선순위 대항력 임차인 확인
       - 등기부상 말소기준권리보다 앞선 가처분/보전가등기/선순위 전세권 인수 여부 판별
    2) Red Flag 위험 키워드 탐지:
       - 불법증축(위반건축물), 유치권, 법정지상권, 지분매각, 선순위 가처분, 대지권 미등기, 사도/맹지, 재매각
    """
    base_dt, base_desc = determine_earliest_base_right(case)
    if base_dt and case.earliest_right_date != base_dt:
        case.earliest_right_date = base_dt
    if base_desc and not case.earliest_right_desc:
        case.earliest_right_desc = base_desc

    # 등기부 각 항목 소멸/인수 판별 갱신
    has_senior_registry_right = False
    for rec in case.registry_records.all():
        if any(k in rec.right_type for k in ('소유권보존', '소유권이전')):
            rec.is_extinguished = True
            rec.is_base_right = False
        elif base_dt and rec.receipt_date and rec.receipt_date < base_dt and any(
            k in rec.right_type for k in NON_EXTINGUISHING_RIGHTS
        ):
            rec.is_extinguished = False
            rec.is_base_right = False
            has_senior_registry_right = True
        else:
            rec.is_extinguished = True
            rec.is_base_right = bool(base_dt and rec.receipt_date == base_dt and any(k in rec.right_type for k in EXTINGUISHING_BASE_RIGHTS))
        rec.save(update_fields=['is_extinguished', 'is_base_right'])

    # 임차인 대항력(선순위) 판별
    senior_tenants_count = 0
    assumed_deposit_prelim = 0
    for tenant in case.tenants.all():
        is_senior = bool(tenant.move_in_date and base_dt and tenant.move_in_date <= base_dt)
        if tenant.is_senior != is_senior:
            tenant.is_senior = is_senior
            tenant.save(update_fields=['is_senior'])
        if is_senior:
            senior_tenants_count += 1
            # 배당요구를 하지 않았거나 배당요구종기일을 넘긴 선순위 임차인은 전액 인수 대상
            has_valid_div_req = bool(
                tenant.dividend_req_date
                and (not case.dividend_req_deadline or tenant.dividend_req_date <= case.dividend_req_deadline)
            )
            if not has_valid_div_req:
                assumed_deposit_prelim += tenant.deposit

    # 최저매각가 기준 실제 배당 시뮬레이션을 돌려 배당요구한 선순위 임차인의 미배당 잔액 인수분까지 정밀 합산
    sim_at_min_price = simulate_dividend_distribution(case, case.min_price or case.appraisal_price)
    total_assumed_deposit = sim_at_min_price['total_assumed_amount']
    has_assumed = bool(total_assumed_deposit > 0 or has_senior_registry_right or senior_tenants_count > 0 and assumed_deposit_prelim > 0)

    # Red Flag 키워드 탐지
    prop = case.property
    combined_corpus = ' '.join(
        [
            ' '.join(case.spec_warnings or []),
            case.survey_summary or '',
            case.appraisal_summary or '',
            prop.violation_detail or '',
            ' '.join(d.get('title', '') for d in (case.recent_documents or [])),
            ' '.join(r.right_type for r in case.registry_records.all() if not r.is_extinguished),
        ]
    )

    flags: list[str] = []
    if prop.is_violated:
        flags.append('위반건축물(불법증축)')
    if prop.road_ownership in ('PRIVATE', 'LANDLOCKED'):
        flags.append('사도/맹지 위험')
    if has_assumed:
        flags.append('선순위 인수권리 주의')

    for badge_label, keywords in RED_FLAG_RULES:
        if badge_label not in flags and any(kw in combined_corpus for kw in keywords):
            flags.append(badge_label)

    case.has_assumed_right = has_assumed
    case.assumed_deposit = total_assumed_deposit
    case.risk_flags = flags
    case.save(update_fields=['earliest_right_date', 'earliest_right_desc', 'has_assumed_right', 'assumed_deposit', 'risk_flags'])

    return {
        'has_assumed_right': has_assumed,
        'assumed_deposit': total_assumed_deposit,
        'risk_flags': flags,
        'earliest_right_date': case.earliest_right_date,
    }


# ==============================================================================
# 2. 법정 배당순위 기반 실시간 배당 시뮬레이션 엔진
# ==============================================================================
def get_small_tenant_threshold(sido: str) -> tuple[int, int]:
    """
    주택임대차보호법 지역별 소액임차인 보증금 기준 및 최우선변제 한도액 반환:
    (보증금 상한, 최우선변제금 상한)
    """
    if '서울' in sido:
        return (165_000_000, 55_000_000)
    if any(k in sido for k in ['인천', '경기', '세종', '용인', '화성', '김포']):
        return (145_000_000, 48_000_000)
    if any(k in sido for k in ['부산', '대구', '광주', '대전', '울산']):
        return (85_000_000, 28_000_000)
    return (75_000_000, 25_000_000)


def simulate_dividend_distribution(case: AuctionCase, bid_price: int) -> dict:
    """
    예상 입찰금액(bid_price)을 입력받아 법정 배당순위:
      0순위: 경매집행비용 (입찰가의 약 1.2%, 상한 1,500만원)
      1순위: 소액임차인 최우선변제금 (낙찰가액의 1/2 범위 내, 배당요구한 주거용 소액임차인)
      2순위: 당해세 (재산세·종합부동산세·상속증여세 교부청구/압류)
      3순위: 확정일자부 임차인(전입+확정+배당요구) 및 근저당권·담보가등기·전세권·가압류 접수일(효력발생일) 순
    에 따라 배당받는 사람(수령액)과 못 받는 사람(미배당액 및 매수인 인수 여부)을 정밀 계산한다.
    """
    bid_price = max(0, int(bid_price))
    exec_cost = min(15_000_000, max(1_500_000, int(bid_price * 0.012))) if bid_price > 0 else 0
    distributable_pool = max(0, bid_price - exec_cost)
    remaining = distributable_pool

    base_dt = case.earliest_right_date
    deadline = case.dividend_req_deadline
    max_deposit_limit, priority_cap = get_small_tenant_threshold(case.property.sido)
    half_house_value_cap = bid_price // 2

    # 참여 권리자 레코드 초기화
    entries: dict[str, dict] = {}

    # (A) 임차인 등록
    tenants = list(case.tenants.all())
    for t in tenants:
        key = f"tenant_{t.id}"
        has_valid_div_req = bool(t.dividend_req_date and (not deadline or t.dividend_req_date <= deadline))
        is_senior = bool(t.move_in_date and base_dt and t.move_in_date <= base_dt)
        # 대항력 효력일은 전입신고 다음날 0시이나 실무 비교 시 move_in_date와 확정일 중 늦은 날 기준
        eff_date = None
        if t.move_in_date and t.fixed_date:
            eff_date = max(t.move_in_date, t.fixed_date)

        entries[key] = {
            'key': key,
            'kind': '임차인',
            'holder': f"{t.name} ({t.occupied_part})",
            'right_type': '선순위 임차인' if is_senior else '주택/상가 임차인',
            'priority_date': eff_date.strftime('%Y-%m-%d') if eff_date else (t.move_in_date.strftime('%Y-%m-%d') if t.move_in_date else '-'),
            'sort_date': eff_date or date(2099, 12, 31),
            'claim_amount': t.deposit,
            'received_amount': 0,
            'has_div_req': has_valid_div_req,
            'is_senior': is_senior,
            'usage': t.usage,
            'priority_step_notes': [],
        }

    # (B) 등기부 채권자 등록 (소유권 제외, 청구금액 > 0 인 담보물권·압류·가압류)
    for r in case.registry_records.all():
        if r.claim_amount <= 0 or any(k in r.right_type for k in ['소유권보존', '소유권이전', '경매개시결정']):
            continue
        key = f"reg_{r.id}"
        is_current_tax = '당해세' in r.holder or '당해세' in r.right_type or '당해세' in (r.note or '')
        entries[key] = {
            'key': key,
            'kind': '당해세/조세' if is_current_tax else '등기권리자',
            'holder': r.holder,
            'right_type': r.right_type,
            'priority_date': r.receipt_date.strftime('%Y-%m-%d') if r.receipt_date else '-',
            'sort_date': r.receipt_date or date(2099, 12, 31),
            'claim_amount': r.claim_amount,
            'received_amount': 0,
            'has_div_req': True,
            'is_senior': not r.is_extinguished,
            'is_current_tax': is_current_tax,
            'is_provisional_seizure': '가압류' in r.right_type,
            'priority_step_notes': [],
        }

    # --- 1순위: 소액임차인 최우선변제 ---
    eligible_small = [
        e for e in entries.values()
        if e['kind'] == '임차인'
        and e['usage'] == '주거'
        and e['has_div_req']
        and 0 < e['claim_amount'] <= max_deposit_limit
    ]
    if eligible_small and remaining > 0:
        desired_list = [min(e['claim_amount'], priority_cap) for e in eligible_small]
        total_desired = sum(desired_list)
        allowed_pool = min(remaining, half_house_value_cap, total_desired)
        for e, desired in zip(eligible_small, desired_list):
            alloc = int(allowed_pool * (desired / total_desired)) if total_desired > 0 else 0
            alloc = min(alloc, remaining)
            e['received_amount'] += alloc
            remaining -= alloc
            if alloc > 0:
                e['priority_step_notes'].append('1순위 소액최우선변제')

    # --- 2순위: 당해세 우선 배당 ---
    for e in entries.values():
        if e.get('is_current_tax') and remaining > 0:
            need = e['claim_amount'] - e['received_amount']
            alloc = min(remaining, need)
            e['received_amount'] += alloc
            remaining -= alloc
            if alloc > 0:
                e['priority_step_notes'].append('2순위 당해세')

    # --- 3순위: 확정일자 임차인 및 근저당·담보권·가압류 날짜순 배당 ---
    ranked_pool = [
        e for e in entries.values()
        if e['has_div_req']
        and not e.get('is_current_tax')
        and (e['claim_amount'] - e['received_amount']) > 0
        and e['sort_date'] < date(2099, 12, 31)
    ]
    ranked_pool.sort(key=lambda x: x['sort_date'])

    for e in ranked_pool:
        if remaining <= 0:
            break
        need = e['claim_amount'] - e['received_amount']
        alloc = min(remaining, need)
        e['received_amount'] += alloc
        remaining -= alloc
        if alloc > 0:
            e['priority_step_notes'].append('3순위 확정일/접수일순')

    # 최종 배당 결과 분류 (배당 수령자 vs 미수령자 및 매수인 인수액 계산)
    recipients = []
    unpaid_or_partial = []
    all_rows = []
    total_assumed = 0

    for e in sorted(entries.values(), key=lambda x: (x['sort_date'], x['key'])):
        unpaid = max(0, e['claim_amount'] - e['received_amount'])
        # 선순위 대항력 임차인이 배당받지 못한 잔액(배당미요구 전액 또는 일부 미배당액)은 매수인이 인수!
        is_assumed_by_buyer = bool(e['is_senior'] and unpaid > 0)
        assumed_amt = unpaid if is_assumed_by_buyer else 0
        total_assumed += assumed_amt

        if e['received_amount'] >= e['claim_amount'] and e['claim_amount'] > 0:
            status_label = '전액배당'
        elif e['received_amount'] > 0:
            status_label = '일부배당'
        else:
            status_label = '배당제외(미신청)' if not e['has_div_req'] else '미배당(재원부족)'

        row = {
            'kind': e['kind'],
            'holder': e['holder'],
            'right_type': e['right_type'],
            'priority_date': e['priority_date'],
            'claim_amount': e['claim_amount'],
            'received_amount': e['received_amount'],
            'unpaid_amount': unpaid,
            'is_assumed': is_assumed_by_buyer,
            'assumed_amount': assumed_amt,
            'status_label': status_label,
            'step_note': ', '.join(e['priority_step_notes']) if e['priority_step_notes'] else ('배당요구 미신청' if not e['has_div_req'] else '후순위'),
        }
        all_rows.append(row)
        if row['received_amount'] > 0:
            recipients.append(row)
        if row['unpaid_amount'] > 0:
            unpaid_or_partial.append(row)

    return {
        'bid_price': bid_price,
        'execution_cost': exec_cost,
        'distributable_pool': distributable_pool,
        'surplus_to_owner': remaining,
        'total_assumed_amount': total_assumed,
        'effective_acquisition_price': bid_price + total_assumed,
        'all_rows': all_rows,
        'recipients': recipients,
        'unpaid_list': unpaid_or_partial,
    }


# ==============================================================================
# 3. 인터넷등기소 등기부등본 PDF 파서 (PyMuPDF)
# ==============================================================================
def parse_registry_pdf_and_save(case: AuctionCase, pdf_bytes: bytes, replace_existing: bool = True) -> list[RegistryRecord]:
    """
    업로드된 인터넷등기소 등기사항전부증명서 PDF에서
    표제부·갑구(소유권/가압류/가처분/압류)·을구(근저당권/전세권/지상권) 권리 내역
    (접수일자, 권리종류, 권리자, 채권최고액/청구금액)을 정규식으로 추출해 RegistryRecord에 저장하고
    권리분석 및 말소기준권리를 즉시 재계산한다.
    """
    with fitz.open(stream=pdf_bytes, filetype='pdf') as doc:
        full_text = '\n'.join(page.get_text('text') for page in doc)

    # 줄바꿈 정리 후 갑구 / 을구 섹션 분리
    lines = [ln.strip() for ln in full_text.splitlines() if ln.strip()]
    current_section = 'GAP'
    extracted: list[dict] = []

    # 패턴 지원:
    # 1) 표/라인형: "[갑구] | 2 | 가압류 | 2023년10월12일 | 청구금액 금 50,000,000원 | 채권자 서울보증보험"
    # 2) 표준 등기부 텍스트 블록형: 순위번호 + 등기목적 + 접수일자 + 채권최고액/청구금액 + 권리자
    buffer_block: list[str] = []

    def flush_block(sec: str, block_lines: list[str]):
        if not block_lines:
            return
        joined = ' '.join(block_lines)
        dt = parse_korean_date(joined)
        if not dt:
            return

        right_type = ''
        for rt in [
            '근저당권설정',
            '근저당권',
            '전세권설정',
            '전세권',
            '담보가등기',
            '소유권이전청구권가등기',
            '가처분',
            '가압류',
            '압류',
            '임의경매개시결정',
            '강제경매개시결정',
            '소유권이전',
            '소유권보존',
            '지상권설정',
        ]:
            if rt in joined:
                right_type = rt.replace('설정', '') if rt in ('근저당권설정', '전세권설정', '지상권설정') else rt
                break
        if not right_type:
            return

        amt = 0
        m_amt = re.search(r'(?:채권최고액|청구금액|전세금|보증금)\s*금?\s*([0-9,억만원\s]+?)(?:원|\s|$)', joined)
        if m_amt:
            amt = parse_korean_money(m_amt.group(1))

        holder = '권리자미상'
        m_holder = re.search(r'(?:근저당권자|채권자|권리자|전세권자|소유자|처분청)\s*[:\s]*([가-힣A-Za-z0-9()주식회사]+)', joined)
        if m_holder:
            holder = m_holder.group(1).strip()

        m_rank = re.match(r'^(?:\[[갑을]구\]\s*)?(\d+(?:-\d+)?)', joined)
        rank_no = m_rank.group(1) if m_rank else str(len(extracted) + 1)

        extracted.append(
            {
                'section': sec,
                'rank_no': rank_no,
                'receipt_date': dt,
                'right_type': right_type,
                'holder': holder,
                'claim_amount': amt,
            }
        )

    for ln in lines:
        if '갑 구' in ln or '【 갑 구 】' in ln or '[갑구]' in ln:
            flush_block(current_section, buffer_block)
            buffer_block = []
            current_section = 'GAP'
            if any(rt in ln for rt in ['가압류', '압류', '가처분', '소유권', '경매개시']):
                buffer_block.append(ln)
            continue
        if '을 구' in ln or '【 을 구 】' in ln or '[을구]' in ln:
            flush_block(current_section, buffer_block)
            buffer_block = []
            current_section = 'EUL'
            if any(rt in ln for rt in ['근저당', '전세권', '지상권']):
                buffer_block.append(ln)
            continue

        # 새 순위 행 시작 감지 (예: "1 근저당권설정 2021년..." 또는 "2 | 가압류 | ...")
        if re.match(r'^\d+(?:-\d+)?\s+[|·\s]*[가-힣]+', ln) and buffer_block:
            flush_block(current_section, buffer_block)
            buffer_block = [ln]
        else:
            buffer_block.append(ln)

    flush_block(current_section, buffer_block)

    if extracted and replace_existing:
        case.registry_records.all().delete()

    created_records: list[RegistryRecord] = []
    for item in extracted:
        rec = RegistryRecord.objects.create(
            case=case,
            section=item['section'],
            rank_no=item['rank_no'],
            receipt_date=item['receipt_date'],
            right_type=item['right_type'],
            holder=item['holder'],
            claim_amount=item['claim_amount'],
            is_extinguished=True,
        )
        created_records.append(rec)

    # 등기부 반영 즉시 권리분석 및 말소기준권리 재판별
    analyze_rights_and_red_flags(case)
    return created_records
