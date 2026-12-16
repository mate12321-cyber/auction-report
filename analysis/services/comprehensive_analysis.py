from datetime import date
from auctions.models import AuctionCase
from properties.models import Property, MarketPrice


def build_comprehensive_pros_cons(
    case: AuctionCase,
    prop: Property,
    market_sale: MarketPrice | None = None,
) -> dict:
    """
    감정가 적정성, 지형·도로 분석, 건물 정보(노후도·방구성·엘리베이터 유무) 및 권리 안전성을
    종합하여 장점(pros)과 단점/유의사항(cons) 리스트로 구조화한다.
    """
    pros: list[dict] = []
    cons: list[dict] = []

    # 1. 감정가 적정성 분석
    min_ratio = case.min_price_ratio
    if case.fail_count >= 2 or (0 < min_ratio <= 65):
        pros.append({
            'category': '감정가 적정성',
            'title': f'유찰 {case.fail_count}회로 가격 메리트 확보 (감정가 대비 {min_ratio}%)',
            'detail': f'최저매각가 {case.min_price_eok}으로 감정가({case.total_appraisal_eok}) 대비 가격 완충 폭이 큽니다.',
        })
    elif min_ratio >= 95:
        cons.append({
            'category': '감정가 적정성',
            'title': f'신건/고비율 구간 (감정가 대비 {min_ratio}%)',
            'detail': '유찰 할인 폭이 작아 주변 실거래가와 비교해 보수적 입찰가 산정이 필요합니다.',
        })

    if market_sale and market_sale.avg_price > 0:
        est_market_total = int(market_sale.avg_price)
        if est_market_total > 0:
            diff_pct = round(((case.min_price - est_market_total) / est_market_total) * 100, 1)
            if diff_pct <= -15:
                pros.append({
                    'category': '감정가 적정성',
                    'title': f'주변 실거래 추산가 대비 약 {abs(diff_pct)}% 저렴',
                    'detail': f'반경 {market_sale.search_radius_m}m 실거래 평균 기준 시세 차익 여력이 확인됩니다.',
                })
            elif diff_pct >= 5:
                cons.append({
                    'category': '감정가 적정성',
                    'title': f'주변 실거래 추산가 대비 {diff_pct}% 높음',
                    'detail': '감정평가 시점과 현재 실거래 시세 간 괴리가 있어 고가 낙찰에 유의해야 합니다.',
                })

    # 2. 지형 및 도로 분석 결과
    if prop.terrain_slope == '평지':
        pros.append({
            'category': '지형 분석',
            'title': '평지 입지 · 보행 및 차량 접근성 양호',
            'detail': f'지형 고저가 평지이며 필지 형상({prop.land_shape})이 양호해 주거·임대 선호도가 높습니다.',
        })
    else:
        cons.append({
            'category': '지형 분석',
            'title': f'경사 지형 ({prop.terrain_slope})',
            'detail': '평지 대비 도보 피로도와 겨울철 결빙·주차 접근성 저하 요인이 될 수 있습니다.',
        })

    if prop.road_ownership == 'PUBLIC' and prop.road_width_m >= 6.0:
        pros.append({
            'category': '도로 조건',
            'title': f'공도 접도 · 도로폭 {prop.road_width_m}m 확보',
            'detail': '지자체 관리 공도에 넓게 접해 있어 통행 분쟁 및 건축·담보대출 제약이 적습니다.',
        })
    elif prop.road_ownership in ('PRIVATE', 'LANDLOCKED') or (0 < prop.road_width_m < 4.0):
        cons.append({
            'category': '도로 조건',
            'title': f'도로 리스크 ({prop.get_road_ownership_display()}, 폭 {prop.road_width_m}m)',
            'detail': '사도/맹지 또는 협소 도로는 통행권 분쟁 및 향후 신축·대수선 인허가 제한 위험이 있습니다.',
        })

    # 3. 건물 정보 (노후도, 방 구성, 엘리베이터 유무)
    current_year = date.today().year
    approval_year = prop.approval_year or 2016
    age_years = max(0, current_year - approval_year)

    if age_years <= 10:
        pros.append({
            'category': '건물 노후도',
            'title': f'준신축 컨디션 ({approval_year}년 준공 · 경과 {age_years}년)',
            'detail': '건물 노후도가 낮아 단기 수선·리모델링 비용 부담이 적고 임차 수요가 안정적입니다.',
        })
    elif age_years >= 22:
        if prop.is_redevelopment_area:
            pros.append({
                'category': '건물 노후도',
                'title': f'노후 건물({age_years}년)이나 정비구역 지정 ({prop.redevelopment_zone})',
                'detail': '건물 자체는 노후화되었으나 정비사업(재개발·모아타운 등) 추진 기대감이 반영됩니다.',
            })
        else:
            cons.append({
                'category': '건물 노후도',
                'title': f'건물 노후화 진행 ({approval_year}년 준공 · 경과 {age_years}년)',
                'detail': '방수·배관·외벽 등 유지보수 및 명도 후 수리 비용을 입찰가에 반영해야 합니다.',
            })

    rs = prop.room_summary or {}
    total_rooms = int(rs.get('total', 0) or len(prop.room_details or []))
    one_cnt = int(rs.get('one_room', 0))
    two_cnt = int(rs.get('two_room', 0))
    three_cnt = int(rs.get('three_room', 0))
    comm_cnt = int(rs.get('commercial', 0))

    if prop.building_type in ('MULTI_HOUSE', 'COMMERCIAL_HOUSE'):
        if total_rooms >= 4:
            pros.append({
                'category': '방 구성',
                'title': f'다세대·수익형 호실 분산 (총 {total_rooms}개 호실)',
                'detail': f'원룸 {one_cnt}·투룸 {two_cnt}·쓰리룸 {three_cnt}·상가 {comm_cnt} 구성으로 공실 리스크 분산에 유리합니다.',
            })
        else:
            cons.append({
                'category': '방 구성',
                'title': f'호실 수 제한적 (총 {total_rooms}개 호실)',
                'detail': '다가구·근린주택 대비 임대 호실 수가 적어 세대당 공실 영향이 클 수 있습니다.',
            })
    else:
        area_py = prop.bldg_area_pyeong
        if prop.bldg_area_m2 >= 59:
            pros.append({
                'category': '방 구성·면적',
                'title': f'실거주 선호 면적 ({prop.bldg_area_m2}㎡ / {area_py}평)',
                'detail': '방·거실 구성이 2~3인 이상 실거주 및 전월세 수요에 적합한 크기입니다.',
            })
        elif prop.bldg_area_m2 > 0:
            cons.append({
                'category': '방 구성·면적',
                'title': f'소형 면적 ({prop.bldg_area_m2}㎡ / {area_py}평)',
                'detail': '1~2인 가구 위주로 수요층이 한정될 수 있습니다.',
            })

    if prop.has_elevator is True:
        pros.append({
            'category': '엘리베이터',
            'title': f'승강기(엘리베이터) 설치 건물 (지상 {prop.total_floors}층)',
            'detail': '상층부 임차인 선호도와 매각 시 환금성이 우수합니다.',
        })
    elif prop.has_elevator is False:
        if prop.total_floors >= 4:
            cons.append({
                'category': '엘리베이터',
                'title': f'승강기 미설치 ({prop.total_floors}층 건물)',
                'detail': '4층 이상 승강기 미설치 건물은 고층부 임대 선호도 및 월세 단가가 낮아질 수 있습니다.',
            })
        else:
            pros.append({
                'category': '엘리베이터',
                'title': f'저층 건물 ({prop.total_floors}층) · 승강기 유지비 없음',
                'detail': '승강기 정기검사·유지관리비 부담이 없는 저층 구조입니다.',
            })

    # 4. 권리·건축물 안전성 보완
    if case.has_assumed_right:
        cons.append({
            'category': '권리 안전성',
            'title': f'매수인 인수권리 존재 (추정 {case.assumed_deposit:,}원)',
            'detail': '선순위 임차인 보증금 등 인수 비용만큼 입찰가에서 반드시 차감해야 합니다.',
        })
    if prop.is_violated:
        cons.append({
            'category': '건축물 안전성',
            'title': '위반건축물 등재 (이행강제금 유의)',
            'detail': prop.violation_detail or '무단 증축·용도변경 이력으로 대출 한도 축소 및 이행강제금 부과 가능성이 있습니다.',
        })

    if not pros:
        pros.append({
            'category': '기본 조건',
            'title': '입지 및 시세 비교 가능 물건',
            'detail': '하단 세부 지표와 현장 임장을 통해 추가 강점을 확인하시기 바랍니다.',
        })
    if not cons:
        cons.append({
            'category': '권리/물건',
            'title': '중대 결격 사유 미탐지 (표준 주의사항 준수)',
            'detail': '명백한 인수권리나 위반내역은 없으나 입찰 전 최신 등기부와 현장 확인은 필수입니다.',
        })

    if len(pros) >= len(cons) + 2 and not case.has_assumed_right and not prop.is_violated:
        verdict = '적극 검토 추천 (장점 우위)'
        verdict_tone = 'safe'
    elif case.has_assumed_right or prop.is_violated or len(cons) > len(pros):
        verdict = '보수적 접근 필요 (리스크 반영 입찰)'
        verdict_tone = 'danger'
    else:
        verdict = '조건부 검토 (시세·임장 교차 검증 권장)'
        verdict_tone = 'warn'

    return {
        'pros': pros,
        'cons': cons,
        'verdict': verdict,
        'verdict_tone': verdict_tone,
    }
