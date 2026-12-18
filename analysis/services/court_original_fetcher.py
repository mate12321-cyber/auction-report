import asyncio
import logging
import re
from datetime import date, datetime
from pathlib import Path
import pymupdf
from django.conf import settings
from auctions.models import AuctionCase, ScheduleHistory, Tenant
from auctions.crawler.document_parsers import parse_appraisal_document
from auctions.crawler.pgj_live_client import (
    CourtAuctionPgjLiveClient,
    CourtAuctionBlockedError,
    CourtAuctionNetworkError,
    DEFAULT_USER_AGENT,
    normalize_court_code,
    parse_case_schedules,
)

logger = logging.getLogger(__name__)


def parse_sa_no_from_case_no(case_no: str) -> str:
    """'2025타경102398' -> '20250130102398' 대법원 내부 사건번호 변환"""
    m = re.match(r'^(\d{4})타경(\d+)$', (case_no or '').strip())
    if not m:
        return ''
    return f"{m.group(1)}0130{m.group(2).zfill(6)}"


def get_saved_original_pdf_path(case_id: int, doc_type: str, case: AuctionCase | None = None) -> Path:
    """개별 case_id 경로(예: 물건번호별 spec.pdf) 우선, 없으면 사건번호 공유 경로를 반환한다."""
    per_case = Path(settings.MEDIA_ROOT) / 'court_docs' / str(case_id) / f'{doc_type}.pdf'
    if per_case.exists():
        return per_case
    if case is not None:
        bo_cd = normalize_court_code(case.region.court_code)
        sa_no = parse_sa_no_from_case_no(case.case_no)
        if bo_cd and sa_no:
            shared = Path(settings.MEDIA_ROOT) / 'court_docs' / 'shared' / f'{bo_cd}_{sa_no}' / f'{doc_type}.pdf'
            if shared.exists():
                return shared
    return per_case


def get_shared_doc_pdf_path(bo_cd: str, sa_no: str, doc_type: str) -> Path:
    return Path(settings.MEDIA_ROOT) / 'court_docs' / 'shared' / f'{bo_cd}_{sa_no}' / f'{doc_type}.pdf'


def get_per_case_doc_pdf_path(case_id: int, doc_type: str) -> Path:
    return Path(settings.MEDIA_ROOT) / 'court_docs' / str(case_id) / f'{doc_type}.pdf'


def _parse_and_apply_appraisal_pdf(case: AuctionCase, pdf_bytes: bytes) -> dict:
    """다운로드된 실제 감정평가서 PDF에서 승강기·준공연도·요약 텍스트를 추출해 반영한다."""
    parsed_info: dict = {}
    try:
        with pymupdf.open(stream=pdf_bytes, filetype='pdf') as doc:
            sample_pages = [doc[i].get_text('text') for i in range(min(12, len(doc)))]
            full_head_text = '\n'.join(sample_pages)
            parsed_info['pdf_pages'] = len(doc)

        parsed = parse_appraisal_document(full_head_text)
        prop = case.property
        prop_updated = []
        if parsed.get('road_width_m') and not prop.road_width_m:
            prop.road_width_m = parsed['road_width_m']
            prop_updated.append('road_width_m')
        if parsed.get('terrain_slope'):
            prop.terrain_slope = parsed['terrain_slope']
            prop_updated.append('terrain_slope')

        if any(k in full_head_text for k in ('승강기 설비', '승강기설비', '승강기 있음', '엘리베이터')):
            prop.has_elevator = True
            prop_updated.append('has_elevator')
        m_yr = re.search(r'(?:사용승인|준공)\s*[:：]?\s*(19\d{2}|20\d{2})', full_head_text)
        if m_yr:
            prop.approval_year = int(m_yr.group(1))
            prop_updated.append('approval_year')
        if prop_updated:
            prop.save(update_fields=list(dict.fromkeys(prop_updated + ['updated_at'])))
    except Exception as exc:
        logger.warning('감정평가서 PDF 파싱 예외 (%s): %s', case.case_no, exc)
    return parsed_info


def _parse_spec_date(raw: str) -> date | None:
    """'2022. 11. 28.' 또는 '18. 3. 26.' 형식의 날짜를 date로 변환한다."""
    if not raw:
        return None
    m = re.search(r'(\d{2,4})\.\s*(\d{1,2})\.\s*(\d{1,2})', raw)
    if not m:
        return None
    yr, mo, dy = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if yr < 100:
        yr += 2000 if yr <= 50 else 1900
    try:
        return date(yr, mo, dy)
    except ValueError:
        return None


def _parse_spec_money(raw: str) -> int:
    """'110,000,000' 또는 '500만원' 등을 원 단위 정수로 변환한다."""
    if not raw:
        return 0
    s = raw.replace(',', '').replace(' ', '')
    m_man = re.search(r'(\d+)\s*만', s)
    if m_man:
        return int(m_man.group(1)) * 10_000
    m_num = re.fullmatch(r'(\d+)(?:원)?', s)
    if m_num:
        return int(m_num.group(1))
    return 0


def _parse_and_apply_spec_pdf(case: AuctionCase, pdf_bytes: bytes) -> dict:
    """매각물건명세서 PDF에서 최선순위 설정일·배당요구종기·임차인 목록을 추출해 반영한다."""
    result: dict = {'tenants_parsed': 0}
    try:
        with pymupdf.open(stream=pdf_bytes, filetype='pdf') as doc:
            full_text = '\n'.join(page.get_text('text') for page in doc)

            # 1. 최선순위 설정일 & 배당요구종기일 추출
            earliest_dt: date | None = None
            earliest_desc = ''
            m_first = re.search(r'최선순위\s*설정(?!일자)(.*?)(?:배당요구종기|부동산의\s*점유자)', full_text, re.S)
            if m_first:
                block = m_first.group(1)
                for m_dt in re.finditer(r'(\d{2,4}\.\s*\d{1,2}\.\s*\d{1,2})\.?\s*([가-힣]+권|가압류|압류|가등기)?', block):
                    dt = _parse_spec_date(m_dt.group(1))
                    if dt and (earliest_dt is None or dt < earliest_dt):
                        earliest_dt = dt
                        r_name = (m_dt.group(2) or '근저당권').strip()
                        earliest_desc = f"{dt.strftime('%Y.%m.%d')} {r_name}"

            m_dl = re.search(r'배당요구종기\s*[:：]?\s*(\d{2,4}\.\s*\d{1,2}\.\s*\d{1,2})', full_text)
            dl_dt = _parse_spec_date(m_dl.group(1)) if m_dl else None

            # 2. 임차인 표 추출 (다중 페이지 대응)
            tenants_map: dict[tuple[str, str], dict] = {}
            current_name = ''
            stop_keywords = ('<비고>', '비고란', '등기된 부동산에 관한 권리', '매각에 따라 설정된 것으로 보는')
            skip_keywords = ('사건', '부동산 및 감정평가액', '부동산의 점유자와', '점유자', '정보출처', '해당사항없음')

            for page in doc:
                tabs = page.find_tables()
                for tab in tabs.tables:
                    in_remarks = False
                    for raw_row in tab.extract():
                        cells = [re.sub(r'\s+', ' ', (c or '')).strip() for c in raw_row]
                        non_empty = [c for c in cells if c]
                        if not non_empty:
                            continue
                        joined = ' '.join(non_empty)
                        if any(k in joined for k in stop_keywords):
                            in_remarks = True
                            continue
                        if in_remarks:
                            continue
                        if any(non_empty[0].startswith(k) for k in skip_keywords):
                            continue

                        # 한 셀에 '점포 101호 현황조사 임차인 홍원영 ...' 또는 '김우형 등기사항전부증명서 ...' 형태로 합쳐진 경우 분리 처리
                        if len(raw_row[0] or '') > 20 and any(
                            k in (raw_row[0] or '') for k in ('현황조사', '권리신고', '등기사항', '임차인', '임차권')
                        ):
                            name_cand = ''
                            for tok in cells[0].split():
                                if re.fullmatch(r'[가-힣]{2,4}', tok) and tok not in {
                                    '점포', '주거', '임차인', '현황조사', '권리신고', '상가', '건물의', '전부', '전체', '미상', '주택임', '차권자', '부증명서',
                                }:
                                    name_cand = tok
                                    break
                            part_cand = ''
                            m_part = re.search(r'(건물의\s*전부|\d+호|지하\d*호?|옥탑|전체)', cells[0])
                            if m_part:
                                part_cand = re.sub(r'\s+', ' ', m_part.group(1))
                            if name_cand:
                                current_name = name_cand
                                usage = '상가' if any(k in joined for k in ('점포', '상가', '근린')) else '주거'
                                # 셀 내 줄바꿈된 보증금/차임/날짜 파싱
                                money_vals = []
                                dates_found = []
                                for c in raw_row[1:]:
                                    c_flat = (c or '').replace('\n', '')
                                    if '~' in c_flat or re.search(r'\d{4}\.\s*\d{1,2}\.\s*\d{1,2}\s*-', c_flat):
                                        continue
                                    for ln in (c or '').splitlines():
                                        ln = ln.strip()
                                        if not ln:
                                            continue
                                        dt = _parse_spec_date(ln)
                                        if dt:
                                            dates_found.append(dt)
                                        else:
                                            mv = _parse_spec_money(ln)
                                            if mv > 0:
                                                money_vals.append(mv)
                                key = (current_name, part_cand or '건물 일부')
                                entry = tenants_map.setdefault(key, {
                                    'name': current_name,
                                    'occupied_part': part_cand or '건물 일부',
                                    'usage': usage,
                                    'deposit': 0,
                                    'monthly_rent': 0,
                                    'move_in_date': None,
                                    'fixed_date': None,
                                    'dividend_req_date': None,
                                })
                                if money_vals:
                                    entry['deposit'] = max(entry['deposit'], money_vals[0])
                                    if len(money_vals) >= 3:
                                        entry['monthly_rent'] = max(entry['monthly_rent'], money_vals[2])
                                    elif len(money_vals) == 2 and money_vals[1] != money_vals[0]:
                                        entry['monthly_rent'] = max(entry['monthly_rent'], money_vals[1])
                                if dates_found:
                                    entry['move_in_date'] = min([d for d in [entry['move_in_date'], dates_found[0]] if d])
                                    if len(dates_found) >= 2:
                                        entry['fixed_date'] = entry['fixed_date'] or dates_found[1]
                                    if len(dates_found) >= 5:
                                        entry['dividend_req_date'] = entry['dividend_req_date'] or dates_found[-1]
                            continue

                        # 일반 표 행 파싱
                        first_cell = cells[0]
                        if first_cell and re.fullmatch(r'[가-힣]{2,6}(?:\([^)]+\))?', first_cell) and first_cell not in {'현황조사', '권리신고'}:
                            current_name = first_cell
                        if not current_name:
                            continue

                        # 점유부분 추출
                        occ_part = ''
                        for c in cells[1:5]:
                            if c and (re.search(r'(?:\d+호|층|전체|전부|지하|옥탑)', c) or re.fullmatch(r'\d{2,4}', c)):
                                occ_part = c
                                break
                        occ_part = occ_part or '건물 일부'
                        usage = '상가' if any(k in joined for k in ('점포', '상가', '근린')) else '주거'

                        # 보증금 / 차임 / 날짜 추출 (임대차기간 셀 및 점유부분 셀 제외)
                        money_vals: list[int] = []
                        date_vals: list[date] = []
                        for c in cells[1:]:
                            if not c or c == occ_part or '~' in c or re.search(r'\d{2,4}\.\d{1,2}\.\d{1,2}\s*-\s*\d', c):
                                continue
                            dt = _parse_spec_date(c)
                            if dt:
                                date_vals.append(dt)
                                continue
                            if re.fullmatch(r'[\d,]+(?:\s*만원|원)?(?:\([^)]*\))?', c) or '만원' in c:
                                mv = _parse_spec_money(c)
                                if mv >= 10_000:
                                    money_vals.append(mv)

                        key = (current_name, occ_part)
                        entry = tenants_map.setdefault(key, {
                            'name': current_name,
                            'occupied_part': occ_part,
                            'usage': usage,
                            'deposit': 0,
                            'monthly_rent': 0,
                            'move_in_date': None,
                            'fixed_date': None,
                            'dividend_req_date': None,
                        })
                        if money_vals:
                            entry['deposit'] = max(entry['deposit'], money_vals[0])
                            if len(money_vals) >= 2:
                                entry['monthly_rent'] = max(entry['monthly_rent'], money_vals[1])

                        # 날짜 매핑: [전입신고일, 확정일자, 배당요구일]
                        if date_vals:
                            mv_dt = date_vals[0]
                            entry['move_in_date'] = min([d for d in [entry['move_in_date'], mv_dt] if d])
                            if len(date_vals) >= 2:
                                entry['fixed_date'] = entry['fixed_date'] or date_vals[1]
                            if len(date_vals) >= 3:
                                entry['dividend_req_date'] = entry['dividend_req_date'] or date_vals[2]

        # 3. <비고> / 비고란에서 임차인별 특이사항(타 주소 전출, HUG 대항력 포기 확약서 등) 추출
        notes_by_name: dict[str, list[str]] = {}
        m_notes = re.search(r'<비고>(.*?)(?:※|등기된 부동산에 관한 권리|$)', full_text, re.S)
        if m_notes:
            for line in m_notes.group(1).splitlines():
                line = line.strip()
                m_nt = re.match(r'^([가-힣]{2,6})\s*[:：]\s*(.+)$', line)
                if m_nt:
                    notes_by_name.setdefault(m_nt.group(1), []).append(m_nt.group(2).strip())

        has_waiver_in_spec = bool(re.search(r'대항력[은을]?\s*포기', full_text))

        # DB 반영
        case_updated = []
        if earliest_dt and case.earliest_right_date != earliest_dt:
            case.earliest_right_date = earliest_dt
            case.earliest_right_desc = earliest_desc
            case_updated.extend(['earliest_right_date', 'earliest_right_desc'])
        if dl_dt and not case.dividend_req_deadline:
            case.dividend_req_deadline = dl_dt
            case_updated.append('dividend_req_deadline')
        if has_waiver_in_spec:
            warnings = list(case.spec_warnings or [])
            waiver_msg = '임차인(또는 양수인) 대항력 포기 확약서 제출'
            if waiver_msg not in warnings:
                warnings.append(waiver_msg)
                case.spec_warnings = warnings
                case_updated.append('spec_warnings')
        if case_updated:
            case.save(update_fields=list(dict.fromkeys(case_updated)))

        if tenants_map:
            Tenant.objects.filter(case=case).delete()
            for t in tenants_map.values():
                t_notes = list(notes_by_name.get(t['name'], []))
                if has_waiver_in_spec and earliest_dt and t['move_in_date'] and t['move_in_date'] < earliest_dt:
                    t_notes.append('대항력 포기 확약서 제출')
                t_note = ' / '.join(t_notes)
                Tenant.objects.create(
                    case=case,
                    name=t['name'],
                    occupied_part=t['occupied_part'],
                    usage=t['usage'],
                    move_in_date=t['move_in_date'],
                    fixed_date=t['fixed_date'],
                    dividend_req_date=t['dividend_req_date'],
                    deposit=t['deposit'],
                    monthly_rent=t['monthly_rent'],
                    note=t_note[:200],
                )
            result['tenants_parsed'] = len(tenants_map)

        from analysis.services.rights_and_dividend import analyze_rights_and_red_flags
        analyze_rights_and_red_flags(case)
    except Exception as exc:
        logger.warning('매각물건명세서 PDF 파싱 예외 (%s): %s', case.case_no, exc)
    return result


def _parse_and_apply_delivery_pdf(case: AuctionCase, pdf_bytes: bytes) -> dict:
    """문건/송달내역 PDF(delivery.pdf)에서 실제 문건 접수 내역을 추출해 recent_documents에 반영한다."""
    parsed_docs: list[dict] = []
    try:
        with pymupdf.open(stream=pdf_bytes, filetype='pdf') as doc:
            lines = []
            for page in doc:
                lines.extend(ln.strip() for ln in page.get_text('text').splitlines() if ln.strip())

        in_receipt_section = False
        i = 0
        while i < len(lines):
            ln = lines[i]
            if ln == '접수내역':
                in_receipt_section = True
                i += 1
                continue
            if ln == '송달일':
                break
            if in_receipt_section and re.fullmatch(r'\d{4}\.\d{2}\.\d{2}', ln):
                dt_str = ln
                title = lines[i + 1] if i + 1 < len(lines) else ''
                if title and not re.fullmatch(r'\d{4}\.\d{2}\.\d{2}', title):
                    parsed_docs.append({'date': dt_str, 'title': title, 'result': '접수'})
                    i += 2
                    continue
            i += 1

        if parsed_docs:
            # 최신순 12건 저장
            case.recent_documents = list(reversed(parsed_docs))[:12]
            case.save(update_fields=['recent_documents', 'updated_at'])
            from analysis.services.rights_and_dividend import analyze_rights_and_red_flags
            analyze_rights_and_red_flags(case)
    except Exception as exc:
        logger.warning('송달내역 PDF 파싱 예외 (%s): %s', case.case_no, exc)
    return {'docs_parsed': len(parsed_docs)}


def _parse_and_apply_survey_pdf(case: AuctionCase, pdf_bytes: bytes) -> dict:
    """현황조사서 PDF(survey.pdf)에서 임대차관계 인원수 및 구조 요약을 추출해 반영한다."""
    tenant_heads = 0
    try:
        with pymupdf.open(stream=pdf_bytes, filetype='pdf') as doc:
            text = '\n'.join(page.get_text('text') for page in doc)
        for m in re.finditer(r'(\d+)\s*명', text):
            tenant_heads += int(m.group(1))
        if tenant_heads > 0 and '임대차관계' not in (case.survey_summary or ''):
            note = f"현황조사서 임대차관계 {tenant_heads}명 확인"
            case.survey_summary = f"{note} | {case.survey_summary}" if case.survey_summary else note
            case.save(update_fields=['survey_summary', 'updated_at'])
    except Exception as exc:
        logger.warning('현황조사서 PDF 파싱 예외 (%s): %s', case.case_no, exc)
    return {'survey_tenant_heads': tenant_heads}


async def _export_isolated_element_pdf(page, selector: str, save_path: Path) -> bool:
    """WebSquare 팝업 또는 탭 영역만 격리해 내부 스크롤·고정폭을 풀고 A4 PDF로 저장한 뒤 원복한다."""
    isolated = await page.evaluate(
        """(sel) => {
            const target = document.querySelector(sel);
            if (!target) return false;

            const style = document.createElement('style');
            style.id = '__pdf_export_style__';
            style.textContent = `
                html, body {
                    height: auto !important;
                    min-height: 0 !important;
                    overflow: visible !important;
                    position: static !important;
                }
                #__pdf_export_clone__,
                #__pdf_export_clone__ * {
                    position: static !important;
                    max-height: none !important;
                    overflow: visible !important;
                    overflow-x: visible !important;
                    overflow-y: visible !important;
                }
                #__pdf_export_clone__ .w2tabcontrol_contents_wrapper,
                #__pdf_export_clone__ .w2tabcontrol_container,
                #__pdf_export_clone__ [id*="contents_content"] {
                    display: block !important;
                    visibility: visible !important;
                    position: static !important;
                    height: auto !important;
                }
                #__pdf_export_clone__,
                #__pdf_export_clone__ div,
                #__pdf_export_clone__ .w2window_body,
                #__pdf_export_clone__ .w2window_content,
                #__pdf_export_clone__ .w2wframe,
                #__pdf_export_clone__ .pop_contents,
                #__pdf_export_clone__ .w2group,
                #__pdf_export_clone__ .w2grid {
                    position: static !important;
                    height: auto !important;
                    min-height: 0 !important;
                    max-width: 100% !important;
                    margin-left: 0 !important;
                    margin-right: 0 !important;
                    box-shadow: none !important;
                }
                #__pdf_export_clone__ .w2grid {
                    display: block !important;
                    width: 100% !important;
                    margin-bottom: 20px !important;
                }
                #__pdf_export_clone__,
                #__pdf_export_clone__ .w2window_body,
                #__pdf_export_clone__ .w2window_content,
                #__pdf_export_clone__ .w2wframe,
                #__pdf_export_clone__ .pop_contents {
                    width: 100% !important;
                }
                #__pdf_export_clone__ button,
                #__pdf_export_clone__ input[type="button"],
                #__pdf_export_clone__ .btn_cm,
                #__pdf_export_clone__ .w2window_header,
                #__pdf_export_clone__ .w2window_close,
                #__pdf_export_clone__ caption {
                    display: none !important;
                }
                #__pdf_export_clone__ table {
                    width: 100% !important;
                    border-collapse: collapse !important;
                }
                #__pdf_export_clone__ tr {
                    break-inside: avoid !important;
                    page-break-inside: avoid !important;
                }
                #__pdf_export_clone__ thead {
                    display: table-header-group !important;
                }
                #__pdf_export_clone__ td,
                #__pdf_export_clone__ th {
                    word-break: keep-all !important;
                    white-space: normal !important;
                }
            `;
            document.head.appendChild(style);

            const clone = target.cloneNode(true);
            clone.id = '__pdf_export_clone__';

            // cloneNode(true)는 select의 현재 선택값을 복사하지 않으므로 원본 선택 상태 동기화
            const origSelects = target.querySelectorAll('select');
            const cloneSelects = clone.querySelectorAll('select');
            origSelects.forEach((origSel, idx) => {
                if (cloneSelects[idx]) {
                    cloneSelects[idx].selectedIndex = origSel.selectedIndex;
                    const chosenOpt = origSel.options[origSel.selectedIndex];
                    if (chosenOpt) {
                        const span = document.createElement('span');
                        span.textContent = chosenOpt.text;
                        span.style.cssText = 'display:inline-block; white-space:nowrap; padding:2px 6px; border:1px solid #cbd5e1; border-radius:3px; background:#fff; font-size:11.5px;';
                        cloneSelects[idx].replaceWith(span);
                    }
                }
            });

            Array.from(document.body.children).forEach(ch => {
                ch.dataset.__prevDisp = ch.style.display || '';
                ch.style.display = 'none';
            });
            document.body.appendChild(clone);
            return true;
        }""",
        selector,
    )
    if not isolated:
        return False
    try:
        pdf_bytes = await page.pdf(
            format='A4',
            scale=0.70,
            print_background=True,
            margin={'top': '10mm', 'bottom': '10mm', 'left': '8mm', 'right': '8mm'},
        )
        if pdf_bytes and pdf_bytes.startswith(b'%PDF-'):
            save_path.parent.mkdir(parents=True, exist_ok=True)
            save_path.write_bytes(pdf_bytes)
            return True
    finally:
        await page.evaluate(
            """() => {
                document.getElementById('__pdf_export_clone__')?.remove();
                document.getElementById('__pdf_export_style__')?.remove();
                Array.from(document.body.children).forEach(ch => {
                    if ('__prevDisp' in ch.dataset) {
                        ch.style.display = ch.dataset.__prevDisp;
                        delete ch.dataset.__prevDisp;
                    }
                });
            }"""
        )
    return False


async def _export_survey_popup_pdf(page, save_path: Path) -> bool:
    """현황조사서 팝업의 각 탭(현황조사내역·부동산표시목록)을 순차 스냅샷해 하나의 A4 PDF로 저장한다."""
    tab_links = page.locator('.w2popup_window .w2tabcontrol_tabhost a, .w2popup_window [role="tab"]')
    t_cnt = await tab_links.count()

    tab_snapshots: list[dict[str, str]] = []
    if t_cnt > 0:
        for ti in range(t_cnt):
            try:
                await tab_links.nth(ti).click()
                await page.wait_for_timeout(800)
            except Exception:
                pass
            snap = await page.evaluate(
                """(tabIdx) => {
                    const pop = document.querySelector('.w2popup_window');
                    if (!pop) return null;
                    const tabs = Array.from(pop.querySelectorAll('.w2tabcontrol_tabhost a, [role="tab"]'));
                    const title = tabs[tabIdx] ? (tabs[tabIdx].textContent || '').trim() : '';
                    const panels = Array.from(
                        pop.querySelectorAll('.w2tabcontrol_container > div, .w2tabcontrol_contents > div, .w2tabcontrol_contents_wrapper, [role="tabpanel"]')
                    );
                    let activePanel = panels.find(p => p.offsetParent !== null && (p.innerText || '').trim().length > 0);
                    if (!activePanel) {
                        activePanel = panels[tabIdx] || panels[0];
                    }
                    if (!activePanel) return null;
                    const clonePanel = activePanel.cloneNode(true);
                    return { title, html: clonePanel.innerHTML };
                }""",
                ti,
            )
            if snap and snap.get('html'):
                tab_snapshots.append(snap)
    else:
        return await _export_isolated_element_pdf(page, '.w2popup_window', save_path)

    if not tab_snapshots:
        return await _export_isolated_element_pdf(page, '.w2popup_window', save_path)

    isolated = await page.evaluate(
        """(snapshots) => {
            const pop = document.querySelector('.w2popup_window');
            if (!pop) return false;
            document.getElementById('__pdf_export_clone__')?.remove();
            document.getElementById('__pdf_export_style__')?.remove();

            const style = document.createElement('style');
            style.id = '__pdf_export_style__';
            style.textContent = `
                html, body {
                    height: auto !important;
                    min-height: 0 !important;
                    overflow: visible !important;
                    position: static !important;
                    background: #fff !important;
                }
                #__pdf_export_clone__,
                #__pdf_export_clone__ * {
                    position: static !important;
                    max-height: none !important;
                    overflow: visible !important;
                }
                #__pdf_export_clone__ {
                    display: block !important;
                    width: 100% !important;
                    max-width: 100% !important;
                    margin: 0 !important;
                    padding: 0 !important;
                    box-shadow: none !important;
                    border: none !important;
                    background: #fff !important;
                }
                #__pdf_export_clone__ button,
                #__pdf_export_clone__ input[type="button"],
                #__pdf_export_clone__ .btn_cm,
                #__pdf_export_clone__ .w2window_header,
                #__pdf_export_clone__ .w2window_close,
                #__pdf_export_clone__ .w2tabcontrol_tabhost,
                #__pdf_export_clone__ caption {
                    display: none !important;
                }
                #__pdf_export_clone__ table {
                    width: 100% !important;
                    border-collapse: collapse !important;
                }
                #__pdf_export_clone__ tr {
                    break-inside: avoid !important;
                    page-break-inside: avoid !important;
                }
                #__pdf_export_clone__ td,
                #__pdf_export_clone__ th {
                    word-break: keep-all !important;
                    white-space: normal !important;
                }
                .survey-pdf-tab-section + .survey-pdf-tab-section {
                    break-before: page !important;
                    page-break-before: always !important;
                }
                .survey-pdf-tab-badge {
                    margin: 10px 0 8px !important;
                    padding: 6px 10px !important;
                    background: #eff6ff !important;
                    border-left: 4px solid #1d4ed8 !important;
                    font-size: 13px !important;
                    font-weight: 700 !important;
                    color: #1e3a8a !important;
                }
            `;
            document.head.appendChild(style);

            const clone = pop.cloneNode(true);
            clone.id = '__pdf_export_clone__';

            const origSelects = pop.querySelectorAll('select');
            const cloneSelects = clone.querySelectorAll('select');
            origSelects.forEach((origSel, idx) => {
                if (cloneSelects[idx]) {
                    const chosenOpt = origSel.options[origSel.selectedIndex];
                    if (chosenOpt) {
                        const span = document.createElement('span');
                        span.textContent = chosenOpt.text;
                        span.style.cssText = 'display:inline-block; white-space:nowrap; padding:2px 6px; border:1px solid #cbd5e1; border-radius:3px; background:#fff; font-size:11.5px;';
                        cloneSelects[idx].replaceWith(span);
                    }
                }
            });

            const tabContents = clone.querySelector('.w2tabcontrol_container, .w2tabcontrol_contents');
            if (tabContents) {
                tabContents.innerHTML = '';
                snapshots.forEach((s) => {
                    const sec = document.createElement('div');
                    sec.className = 'survey-pdf-tab-section';
                    if (s.title) {
                        const badge = document.createElement('div');
                        badge.className = 'survey-pdf-tab-badge';
                        badge.textContent = s.title;
                        sec.appendChild(badge);
                    }
                    const inner = document.createElement('div');
                    inner.innerHTML = s.html;
                    sec.appendChild(inner);
                    tabContents.appendChild(sec);
                });
            }

            Array.from(document.body.children).forEach(ch => {
                ch.dataset.__prevDisp = ch.style.display || '';
                ch.style.display = 'none';
            });
            document.body.appendChild(clone);
            return true;
        }""",
        tab_snapshots,
    )
    if not isolated:
        return False
    try:
        pdf_bytes = await page.pdf(
            format='A4',
            scale=0.70,
            print_background=True,
            margin={'top': '10mm', 'bottom': '10mm', 'left': '8mm', 'right': '8mm'},
        )
        if pdf_bytes and pdf_bytes.startswith(b'%PDF-'):
            save_path.parent.mkdir(parents=True, exist_ok=True)
            save_path.write_bytes(pdf_bytes)
            return True
    finally:
        await page.evaluate(
            """() => {
                document.getElementById('__pdf_export_clone__')?.remove();
                document.getElementById('__pdf_export_style__')?.remove();
                Array.from(document.body.children).forEach(ch => {
                    if ('__prevDisp' in ch.dataset) {
                        ch.style.display = ch.dataset.__prevDisp;
                        delete ch.dataset.__prevDisp;
                    }
                });
            }"""
        )
    return False


async def _close_websquare_popups(page) -> None:
    await page.evaluate(
        """() => {
            document.querySelectorAll('.w2window_close').forEach(el => el.click());
            document.querySelectorAll('.w2popup_window, .w2modal').forEach(el => el.remove());
        }"""
    )
    await page.wait_for_timeout(300)


async def _download_court_docs_via_playwright(
    case_no: str,
    court_name: str,
    item_no: int,
    doc_paths: dict[str, Path],
) -> tuple[dict[str, bool], bool]:
    """
    Playwright Chromium으로 대법원 메인(/pgj/index.on)에 접속해 사건을 검색하고
    감정평가서(appraisal), 현황조사서(survey), 매각물건명세서(spec), 문건/송달내역(delivery)을 저장한다.
    반환값: (saved_flags, spec_unpublished)
    """
    saved_flags = {k: p.exists() for k, p in doc_paths.items()}
    if saved_flags.get('survey') and doc_paths['survey'].exists():
        try:
            with pymupdf.open(str(doc_paths['survey'])) as _sdoc:
                _stxt = '\n'.join(pg.get_text('text') for pg in _sdoc)
            if '타경' not in _stxt:
                saved_flags['survey'] = False
        except Exception:
            saved_flags['survey'] = False
    spec_unpublished = False
    if all(saved_flags.values()):
        return saved_flags, spec_unpublished

    m = re.match(r'^(\d{4})타경(\d+)$', (case_no or '').strip())
    if not m:
        return saved_flags, spec_unpublished
    sa_year, sa_num = m.group(1), m.group(2)

    from playwright.async_api import async_playwright

    captured_pdf: list[bytes] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            ctx = await browser.new_context(
                user_agent=DEFAULT_USER_AGENT,
                locale='ko-KR',
                timezone_id='Asia/Seoul',
                viewport={'width': 1280, 'height': 900},
                accept_downloads=True,
            )
            page = await ctx.new_page()

            async def _on_response(resp):
                try:
                    ct = (resp.headers.get('content-type') or '').lower()
                    if 'application/pdf' in ct and resp.status == 200:
                        body = None
                        try:
                            body = await resp.body()
                        except Exception:
                            import httpx
                            async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as hc:
                                hr = await hc.get(
                                    resp.url,
                                    headers={'Referer': 'https://www.courtauction.go.kr/', 'User-Agent': DEFAULT_USER_AGENT},
                                )
                                if hr.status_code == 200:
                                    body = hr.content
                        if body and body.startswith(b'%PDF-'):
                            captured_pdf.append(body)
                except Exception as exc:
                    logger.debug('PDF 응답 캡처 예외: %s', exc)

            page.on('response', _on_response)
            ctx.on('page', lambda new_p: new_p.on('response', _on_response))
            await page.goto('https://www.courtauction.go.kr/pgj/index.on', wait_until='networkidle', timeout=18000)

            await page.evaluate(
                """() => {
                    document.querySelectorAll('.w2window_close').forEach(el => el.click());
                    document.getElementById('mf_wfm_header_anc_auctnCsSrch')?.click();
                }"""
            )
            await page.wait_for_selector('#mf_wfm_mainFrame_sbx_auctnCsSrchCortOfc', timeout=10000)
            await page.wait_for_timeout(800)

            matched_court = await page.evaluate(
                """(courtName) => {
                    const sel = document.querySelector('#mf_wfm_mainFrame_sbx_auctnCsSrchCortOfc');
                    if (!sel) return '';
                    const opts = Array.from(sel.options).map(o => ({ val: o.value, txt: (o.text || '').trim() })).filter(o => o.txt);
                    const exact = opts.find(o => o.txt === courtName);
                    if (exact) return exact.val;
                    const lastTok = courtName.split(/\\s+/).pop();
                    const tokMatch = opts.find(o => o.txt === lastTok);
                    if (tokMatch) return tokMatch.val;
                    const partial = opts.filter(o => courtName.includes(o.txt) || o.txt.includes(courtName)).sort((a, b) => b.txt.length - a.txt.length);
                    return partial.length ? partial[0].val : '';
                }""",
                court_name,
            )
            if not matched_court:
                return saved_flags, spec_unpublished

            await page.select_option('#mf_wfm_mainFrame_sbx_auctnCsSrchCortOfc', value=matched_court)
            await page.wait_for_timeout(300)
            await page.select_option('#mf_wfm_mainFrame_sbx_auctnCsSrchCsYear', value=sa_year)
            await page.wait_for_timeout(300)
            await page.fill('#mf_wfm_mainFrame_ibx_auctnCsSrchCsNo', sa_num)
            await page.wait_for_timeout(500)
            await page.click('#mf_wfm_mainFrame_btn_auctnCsSrchBtn')
            await page.wait_for_timeout(2500)

            # 1) 감정평가서 (appraisal)
            if not saved_flags.get('appraisal'):
                captured_pdf.clear()
                for sel in ('#mf_wfm_mainFrame_btn_aeeWevl2', '#mf_wfm_mainFrame_btn_aeeWevl'):
                    loc = page.locator(sel)
                    if await loc.count() > 0 and await loc.is_visible():
                        await loc.click()
                        break
                for _ in range(18):
                    if captured_pdf:
                        break
                    await page.wait_for_timeout(500)
                if captured_pdf:
                    doc_paths['appraisal'].parent.mkdir(parents=True, exist_ok=True)
                    doc_paths['appraisal'].write_bytes(captured_pdf[0])
                    saved_flags['appraisal'] = True
                await _close_websquare_popups(page)
                for extra_p in ctx.pages[1:]:
                    try:
                        await extra_p.close()
                    except Exception:
                        pass

            # 2) 현황조사서 (survey) - 팝업 데이터 바인딩 대기 후 모든 탭(현황조사내역·부동산표시목록) 스냅샷 병합 저장
            if not saved_flags.get('survey'):
                for sel in ('#mf_wfm_mainFrame_btn_curstExmndc2', '#mf_wfm_mainFrame_btn_curstExmndc'):
                    loc = page.locator(sel)
                    if await loc.count() > 0 and await loc.is_visible() and await loc.is_enabled():
                        await loc.click()
                        try:
                            await page.wait_for_function(
                                """() => {
                                    const pop = document.querySelector('.w2popup_window');
                                    if (!pop) return false;
                                    const txt = pop.innerText || '';
                                    return txt.includes('타경') && txt.includes('조사일시');
                                }""",
                                timeout=8000,
                            )
                        except Exception:
                            await page.wait_for_timeout(3000)
                        await page.wait_for_timeout(600)
                        if await _export_survey_popup_pdf(page, doc_paths['survey']):
                            saved_flags['survey'] = True
                        await _close_websquare_popups(page)
                        break

            # 3) 매각물건명세서 (spec - 물건번호별, 입찰기일 1주일 전 공개; ecfs 문서뷰어 #mf_btn_save 또는 팝업)
            if not saved_flags.get('spec'):
                captured_pdf.clear()
                spec_sel = f'#mf_wfm_mainFrame_gen_gdsDts_{max(0, item_no - 1)}_btn_gdsSpcfc'
                loc = page.locator(spec_sel)
                if await loc.count() > 0 and await loc.is_visible():
                    if await loc.is_enabled():
                        prev_pages = len(ctx.pages)
                        await loc.click()
                        for _ in range(18):
                            if captured_pdf or len(ctx.pages) > prev_pages:
                                break
                            await page.wait_for_timeout(500)

                        if captured_pdf:
                            doc_paths['spec'].parent.mkdir(parents=True, exist_ok=True)
                            doc_paths['spec'].write_bytes(captured_pdf[0])
                            saved_flags['spec'] = True
                        elif len(ctx.pages) > prev_pages:
                            viewer_page = ctx.pages[-1]
                            try:
                                await viewer_page.wait_for_selector('#mf_btn_save, [id*="_body_btn_save"]', timeout=12000)
                                try:
                                    await viewer_page.wait_for_load_state('networkidle', timeout=8000)
                                except Exception:
                                    pass
                                await viewer_page.wait_for_timeout(1500)
                                save_loc = viewer_page.locator('#mf_btn_save')
                                if await save_loc.count() == 0:
                                    save_loc = viewer_page.locator('[id*="_body_btn_save"]').first
                                async with viewer_page.expect_download(timeout=20000) as dl_info:
                                    await save_loc.click(force=True)
                                download = await dl_info.value
                                doc_paths['spec'].parent.mkdir(parents=True, exist_ok=True)
                                await download.save_as(str(doc_paths['spec']))
                                if doc_paths['spec'].exists() and doc_paths['spec'].read_bytes()[:5] == b'%PDF-':
                                    saved_flags['spec'] = True
                                else:
                                    doc_paths['spec'].unlink(missing_ok=True)
                            except Exception as exc:
                                logger.warning('매각물건명세서 ecfs 파일저장 실패: %s', exc)
                        if not saved_flags.get('spec'):
                            if await _export_isolated_element_pdf(page, '.w2popup_window', doc_paths['spec']):
                                saved_flags['spec'] = True
                        await _close_websquare_popups(page)
                        for extra_p in ctx.pages[1:]:
                            try:
                                await extra_p.close()
                            except Exception:
                                pass
                    else:
                        spec_unpublished = True

            # 4) 문건/송달내역 (delivery - 탭 클릭 후 테이블 PDF 저장)
            if not saved_flags.get('delivery'):
                tab_loc = page.locator('#mf_wfm_mainFrame_tac_srchRsltDvs_tab_tabs3_tabHTML')
                if await tab_loc.count() > 0 and await tab_loc.is_visible():
                    await tab_loc.click()
                    await page.wait_for_timeout(1500)
                    if await _export_isolated_element_pdf(
                        page,
                        '#mf_wfm_mainFrame_tac_srchRsltDvs_contents_content3',
                        doc_paths['delivery'],
                    ):
                        saved_flags['delivery'] = True
        finally:
            await browser.close()

    return saved_flags, spec_unpublished


async def _async_fetch_case_detail(
    bo_cd: str,
    sa_no: str,
    case_no: str,
    court_name: str,
    item_no: int,
    doc_paths: dict[str, Path],
) -> tuple[dict | None, dict[str, bool], bool]:
    client = CourtAuctionPgjLiveClient(fast_test_mode=False)
    try:
        detail = await client.fetch_case_detail(bo_cd, sa_no)
    finally:
        await client.close()

    saved_flags = {k: p.exists() for k, p in doc_paths.items()}
    if saved_flags.get('survey') and doc_paths['survey'].exists():
        try:
            with pymupdf.open(str(doc_paths['survey'])) as _sdoc:
                _stxt = '\n'.join(pg.get_text('text') for pg in _sdoc)
            if '타경' not in _stxt:
                saved_flags['survey'] = False
        except Exception:
            saved_flags['survey'] = False
    spec_unpublished = False
    if not all(saved_flags.values()):
        try:
            saved_flags, spec_unpublished = await _download_court_docs_via_playwright(
                case_no, court_name, item_no, doc_paths
            )
        except Exception as exc:
            logger.warning('법원 서류 PDF 자동 다운로드 일부 생략 (%s): %s', case_no, exc)
    return detail, saved_flags, spec_unpublished


def fetch_and_update_court_original(case: AuctionCase) -> dict:
    """
    단일 경매 사건에 대해 대법원 법원경매정보(/pgj/*)에 온디맨드 접속하여
    최신 기일내역·배당요구종기·이해관계인/문건내역 및 감정평가서 원본 PDF를 동기화한다.
    동일 사건번호(region + case_no)에 여러 물건이 있는 경우 이미 수집된 데이터를 재사용한다.
    """
    bo_cd = normalize_court_code(case.region.court_code)
    sa_no = parse_sa_no_from_case_no(case.case_no)
    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    if not bo_cd or not sa_no:
        meta = {
            **(case.original_docs_meta or {}),
            'status': 'UNSUPPORTED',
            'fetched_at': now_str,
            'message': f'법원코드({case.region.court_code}) 또는 사건번호({case.case_no}) 매핑 불가',
        }
        case.original_docs_meta = meta
        case.save(update_fields=['original_docs_meta', 'updated_at'])
        return meta

    # 동일 (region, case_no) 형제 물건이 이미 정상 수집했다면 네트워크 호출 없이 즉시 재사용
    siblings = (
        AuctionCase.objects.filter(region=case.region, case_no=case.case_no)
        .exclude(pk=case.pk)
        .filter(original_docs_meta__status='OK')
    )
    sibling = next(
        (s for s in siblings if not (s.original_docs_meta or {}).get('reused_from_case_id')),
        siblings.first(),
    )
    if sibling:
        sib_meta = sibling.original_docs_meta or {}
        base_msg = str(sib_meta.get('message') or '동일 사건 데이터 재사용').strip()
        while base_msg.endswith('(캐시 재사용)'):
            base_msg = base_msg[: -len('(캐시 재사용)')].strip()
        meta = {
            **sib_meta,
            'reused_from_case_id': sibling.id,
            'message': f'{base_msg} (캐시 재사용)',
        }
        updated_fields = ['original_docs_meta', 'updated_at']
        if sibling.dividend_req_deadline and not case.dividend_req_deadline:
            case.dividend_req_deadline = sibling.dividend_req_deadline
            updated_fields.append('dividend_req_deadline')
        if sibling.recent_documents and not case.recent_documents:
            case.recent_documents = sibling.recent_documents
            updated_fields.append('recent_documents')
        case.original_docs_meta = meta
        case.save(update_fields=updated_fields)
        return meta

    doc_paths = {
        'appraisal': get_shared_doc_pdf_path(bo_cd, sa_no, 'appraisal'),
        'survey': get_shared_doc_pdf_path(bo_cd, sa_no, 'survey'),
        'delivery': get_shared_doc_pdf_path(bo_cd, sa_no, 'delivery'),
        'spec': get_per_case_doc_pdf_path(case.id, 'spec'),
    }
    court_name = case.region.court_name

    try:
        detail, saved_flags, spec_unpublished = asyncio.run(
            _async_fetch_case_detail(bo_cd, sa_no, case.case_no, court_name, case.item_no, doc_paths)
        )
    except CourtAuctionBlockedError as exc:
        meta = {
            **(case.original_docs_meta or {}),
            'status': 'BLOCKED',
            'fetched_at': now_str,
            'message': str(exc),
        }
        case.original_docs_meta = meta
        case.save(update_fields=['original_docs_meta', 'updated_at'])
        return meta
    except CourtAuctionNetworkError as exc:
        meta = {
            **(case.original_docs_meta or {}),
            'status': 'NETWORK_ERROR',
            'fetched_at': now_str,
            'message': str(exc),
        }
        case.original_docs_meta = meta
        case.save(update_fields=['original_docs_meta', 'updated_at'])
        return meta
    except Exception as exc:
        logger.warning('대법원 온디맨드 조회 예외 (%s): %s', case.case_no, exc)
        meta = {
            **(case.original_docs_meta or {}),
            'status': 'ERROR',
            'fetched_at': now_str,
            'message': f'조회 중 오류: {exc}',
        }
        case.original_docs_meta = meta
        case.save(update_fields=['original_docs_meta', 'updated_at'])
        return meta

    if not isinstance(detail, dict) or not detail:
        meta = {
            **(case.original_docs_meta or {}),
            'status': 'EMPTY',
            'fetched_at': now_str,
            'message': '대법원 상세 응답이 비어 있습니다 (종결/취하 또는 미공개 상태).',
        }
        case.original_docs_meta = meta
        case.save(update_fields=['original_docs_meta', 'updated_at'])
        return meta

    updated_fields = ['original_docs_meta', 'updated_at']

    dl_rows = detail.get('dlt_dstrtDemnLstprdDts') or []
    if dl_rows and isinstance(dl_rows, list):
        raw_dl = str(dl_rows[0].get('dstrtDemnLstprdYmd') or '').strip()
        if len(raw_dl) == 8 and raw_dl.isdigit():
            try:
                case.dividend_req_deadline = datetime.strptime(raw_dl, '%Y%m%d').date()
                updated_fields.append('dividend_req_deadline')
            except ValueError:
                pass

    parsed_schedules = parse_case_schedules(
        detail, item_no=case.item_no, fallback_min_price=case.min_price or 0
    )
    sched_count = 0
    if parsed_schedules:
        case.schedules.all().delete()
        for round_idx, s_dt, s_min, s_res in parsed_schedules:
            ScheduleHistory.objects.create(
                case=case,
                round_no=round_idx,
                auction_date=s_dt,
                min_price=s_min,
                result=s_res,
            )
            sched_count += 1

    intrps = detail.get('dlt_rletCsIntrpsLst') or []
    if intrps:
        docs = []
        for person in intrps[:8]:
            kind = str(
                person.get('auctnIntrpsDvsNm')
                or person.get('auctnIntrpsDvsNm1')
                or person.get('auctnIntrpsDvsNm2')
                or ''
            ).strip()
            nm = str(
                person.get('intrpsNm')
                or person.get('intrpsNm1')
                or person.get('intrpsNm2')
                or ''
            ).strip()
            if kind or nm:
                docs.append({'date': now_str[:10], 'title': f'이해관계인 ({kind})', 'result': nm or '등록'})
        if docs:
            case.recent_documents = docs
            updated_fields.append('recent_documents')

    pdf_info = {}
    if saved_flags.get('appraisal') and doc_paths['appraisal'].exists():
        pdf_info = _parse_and_apply_appraisal_pdf(case, doc_paths['appraisal'].read_bytes())
    if saved_flags.get('delivery') and doc_paths['delivery'].exists():
        _parse_and_apply_delivery_pdf(case, doc_paths['delivery'].read_bytes())
    if saved_flags.get('survey') and doc_paths['survey'].exists():
        _parse_and_apply_survey_pdf(case, doc_paths['survey'].read_bytes())
    if saved_flags.get('spec') and doc_paths['spec'].exists():
        _parse_and_apply_spec_pdf(case, doc_paths['spec'].read_bytes())

    saved_labels = [lbl for k, lbl in (('appraisal', '감정평가서'), ('survey', '현황조사서'), ('spec', '물건명세서'), ('delivery', '송달내역')) if saved_flags.get(k)]
    docs_txt = f" · 원본 저장: {', '.join(saved_labels)}" if saved_labels else ''
    unpub_txt = ' · 물건명세서 미공개 기간(요약본 제공)' if spec_unpublished else ''
    meta = {
        **(case.original_docs_meta or {}),
        'status': 'OK',
        'fetched_at': now_str,
        'bo_cd': bo_cd,
        'sa_no': sa_no,
        'schedules_synced': sched_count,
        'saved_docs': saved_flags,
        'spec_unpublished': spec_unpublished,
        'appraisal_pdf_saved': bool(saved_flags.get('appraisal')),
        'message': f'대법원 실시간 상세 동기화 완료 (기일 {sched_count}건{docs_txt}{unpub_txt})',
    }
    meta.pop('reused_from_case_id', None)
    case.original_docs_meta = meta
    case.save(update_fields=list(dict.fromkeys(updated_fields)))
    return meta
