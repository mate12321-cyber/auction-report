import json
import re
import shutil
from pathlib import Path
from django.conf import settings
from django.core.management import BaseCommand, call_command
from django.test import Client
from auctions.models import AuctionCase
from analysis.services.rights_and_dividend import simulate_dividend_distribution


class Command(BaseCommand):
    help = 'GitHub Pages 배포용 정적 프리뷰 사이트(docs/)를 생성합니다. 물건 전환, 필터링, 실시간 배당·수익률 시뮬레이터가 브라우저에서 동작합니다.'

    def add_arguments(self, parser):
        parser.add_argument('--out-dir', type=str, default='docs', help='정적 빌드 출력 디렉토리 (기본값: docs)')

    def handle(self, *args, **options):
        out_dir = Path(settings.BASE_DIR) / options['out_dir']
        if out_dir.exists():
            shutil.rmtree(out_dir)
        (out_dir / 'cases').mkdir(parents=True, exist_ok=True)
        (out_dir / 'static' / 'css').mkdir(parents=True, exist_ok=True)
        (out_dir / 'static' / 'js').mkdir(parents=True, exist_ok=True)
        (out_dir / '.nojekyll').write_text('', encoding='utf-8')

        if AuctionCase.objects.count() == 0:
            call_command('run_pipeline', '--seed-regions', '--fast')

        # 정적 CSS / JS 복사
        shutil.copy2(Path(settings.BASE_DIR) / 'static' / 'css' / 'report.css', out_dir / 'static' / 'css' / 'report.css')
        shutil.copy2(Path(settings.BASE_DIR) / 'static' / 'css' / 'components.css', out_dir / 'static' / 'css' / 'components.css')
        shutil.copy2(Path(settings.BASE_DIR) / 'static' / 'js' / 'components.js', out_dir / 'static' / 'js' / 'components.js')
        shutil.copy2(Path(settings.BASE_DIR) / 'static' / 'js' / 'dashboard.js', out_dir / 'static' / 'js' / 'dashboard.js')

        client = Client()
        cases = list(
            AuctionCase.objects.select_related('property', 'region')
            .prefetch_related('tenants', 'schedules', 'registry_records', 'property__market_prices')
            .exclude(status='SOLD')
            .order_by('next_auction_date', 'id')
        )

        # 클라이언트 사이드 실시간 배당 시뮬레이터용 권리/임차인 JSON 메타데이터 직렬화
        cases_sim_meta = {}
        for c in cases:
            # 기본 최저가 기준 배당 결과 + 권리자 원본 데이터 저장
            base_div = simulate_dividend_distribution(c, c.min_price)
            tenants_data = [
                {
                    'id': t.id,
                    'holder': f"{t.name} ({t.occupied_part})",
                    'usage': t.usage,
                    'is_senior': t.is_senior,
                    'has_div_req': bool(t.dividend_req_date and (not c.dividend_req_deadline or t.dividend_req_date <= c.dividend_req_deadline)),
                    'priority_date': (
                        max(t.move_in_date, t.fixed_date).strftime('%Y-%m-%d')
                        if (t.move_in_date and t.fixed_date)
                        else (t.move_in_date.strftime('%Y-%m-%d') if t.move_in_date else '2099-12-31')
                    ),
                    'claim_amount': t.deposit,
                }
                for t in c.tenants.all()
            ]
            regs_data = [
                {
                    'id': r.id,
                    'holder': r.holder,
                    'right_type': r.right_type,
                    'is_senior': not r.is_extinguished,
                    'is_current_tax': ('당해세' in r.holder or '당해세' in r.right_type),
                    'priority_date': r.receipt_date.strftime('%Y-%m-%d') if r.receipt_date else '2099-12-31',
                    'claim_amount': r.claim_amount,
                }
                for r in c.registry_records.all()
                if r.claim_amount > 0 and not any(k in r.right_type for k in ['소유권보존', '소유권이전', '경매개시결정'])
            ]
            cases_sim_meta[str(c.id)] = {
                'id': c.id,
                'case_no': c.case_no,
                'lawd_cd': c.property.lawd_cd,
                'sido': c.property.sido,
                'category': c.category,
                'fail_count': c.fail_count,
                'location_grade': c.property.location_grade,
                'is_risk': bool(c.has_assumed_right or c.property.is_violated or c.property.road_ownership != 'PUBLIC'),
                'search_text': f"{c.case_no} {c.property.road_addr} {c.property.bldg_name}".lower(),
                'tenants': tenants_data,
                'regs': regs_data,
                'base_dividend': base_div,
            }

            # 각 사건별 우측 1페이지 보고서 파셜 HTML 저장
            p_resp = client.get(f'/cases/{c.id}/report/', HTTP_HX_REQUEST='true')
            p_html = p_resp.content.decode('utf-8')
            p_html = self._rewrite_urls_for_pages(p_html)
            (out_dir / 'cases' / f'{c.id}.html').write_text(p_html, encoding='utf-8')

        # 메인 index.html 렌더링
        idx_resp = client.get('/')
        idx_html = idx_resp.content.decode('utf-8')
        idx_html = self._rewrite_urls_for_pages(idx_html)

        # 좌측 카드들에 정적 필터링용 data-* 속성 보강
        for c in cases:
            meta = cases_sim_meta[str(c.id)]
            old_attr = f'hx-get="./cases/{c.id}.html"'
            new_attr = (
                f'hx-get="./cases/{c.id}.html" '
                f'data-case-id="{c.id}" '
                f'data-lawd="{meta["lawd_cd"]}" '
                f'data-category="{meta["category"]}" '
                f'data-fail="{meta["fail_count"]}" '
                f'data-grade="{meta["location_grade"]}" '
                f'data-risk="{"1" if meta["is_risk"] else "0"}" '
                f'data-search="{meta["search_text"]}"'
            )
            idx_html = idx_html.replace(old_attr, new_attr)

        # GitHub Pages 전용 클라이언트 사이드 어댑터(정적 필터 + 브라우저 배당 시뮬레이터 + 샘플 등기부 PDF 데모) 주입
        pages_adapter_js = self._build_pages_adapter_js(cases_sim_meta)
        (out_dir / 'static' / 'js' / 'pages_adapter.js').write_text(pages_adapter_js, encoding='utf-8')

        banner_note = (
            '<div class="no-print" style="background:#1e293b;color:#f8fafc;font-size:12px;padding:6px 20px;'
            'display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">'
            '<span>🌐 <strong>GitHub Pages 정적 프리뷰 모드</strong> — 좌측 목록 접기/펼치기, 물건별 1페이지 보고서 전환, 상단 필터, 실시간 입찰가 배당·연 수익률 시뮬레이터, A4 인쇄 미리보기가 모두 동작합니다.</span>'
            '<a href="https://github.com/mate12321-cyber/auction-report" target="_blank" rel="noopener" style="color:#93c5fd;text-decoration:none;font-weight:700;">GitHub 저장소 보기 ↗</a>'
            '</div>'
        )
        idx_html = idx_html.replace('<body>', f'<body>\n  {banner_note}', 1)
        idx_html = re.sub(
            r'(<script src="\./static/js/dashboard\.js(?:\?[^"]*)?"></script>)',
            r'\1\n  <script src="./static/js/pages_adapter.js?v=20261216"></script>',
            idx_html,
            count=1,
        )

        (out_dir / 'index.html').write_text(idx_html, encoding='utf-8')
        self.stdout.write(self.style.SUCCESS(f'GitHub Pages 정적 사이트 생성 완료: {out_dir} (총 {len(cases)}개 리포트 포함)'))

    def _rewrite_urls_for_pages(self, html: str) -> str:
        html = html.replace('href="/static/', 'href="./static/')
        html = html.replace('src="/static/', 'src="./static/')
        html = re.sub(r'hx-get="/cases/(\d+)/report/"', r'hx-get="./cases/\1.html"', html)
        # 정적 환경에서는 HTMX 서버 배당 요청을 제거하고 pages_adapter.js가 실시간 DOM 갱신 처리
        html = re.sub(r'hx-get="/api/analysis/cases/(\d+)/dividend/\?format=html"', r'data-static-case-id="\1"', html)
        html = re.sub(r'hx-post="/api/analysis/cases/(\d+)/registry-upload/"', r'data-static-upload-case="\1"', html)
        return html

    def _build_pages_adapter_js(self, cases_meta: dict) -> str:
        meta_json = json.dumps(cases_meta, ensure_ascii=False)
        return f"""
(function () {{
  const CASES_META = {meta_json};
  const GRADE_MAP = {{ 'S': ['S'], 'A': ['S', 'A'], 'B': ['S', 'A', 'B'], '': ['S', 'A', 'B', 'C'] }};

  function krwFmt(amount, withWonSuffix = true) {{
    const num = Math.round(Number(amount) || 0);
    if (num === 0) return '0원';
    const sign = num < 0 ? '-' : '';
    const abs = Math.abs(num);
    const totalMan = Math.round(abs / 10000);
    if (totalMan === 0) return sign + abs.toLocaleString('ko-KR') + '원';
    const eok = Math.floor(totalMan / 10000);
    const remMan = totalMan % 10000;
    const suffix = withWonSuffix ? '원' : '';
    if (eok > 0 && remMan > 0) return sign + eok.toLocaleString('ko-KR') + '억 ' + remMan.toLocaleString('ko-KR') + '만' + suffix;
    if (eok > 0) return sign + eok.toLocaleString('ko-KR') + '억' + suffix;
    return sign + remMan.toLocaleString('ko-KR') + '만' + suffix;
  }}

  function smallTenantCap(sido) {{
    if (sido.indexOf('서울') >= 0) return [165000000, 55000000];
    if (['인천', '경기', '세종'].some(k => sido.indexOf(k) >= 0)) return [145000000, 48000000];
    if (['부산', '대구', '광주', '대전', '울산'].some(k => sido.indexOf(k) >= 0)) return [85000000, 28000000];
    return [75000000, 25000000];
  }}

  // GitHub Pages 정적 환경용 법정 배당순위 실시간 시뮬레이터 (백엔드 파이썬 로직과 1:1 동일)
  function simulateDividendClient(caseId, bidPrice) {{
    const meta = CASES_META[String(caseId)];
    if (!meta) return;
    bidPrice = Math.max(0, Math.round(Number(bidPrice) || 0));
    const execCost = bidPrice > 0 ? Math.min(15000000, Math.max(1500000, Math.round(bidPrice * 0.012))) : 0;
    const pool = Math.max(0, bidPrice - execCost);
    let remaining = pool;
    const [maxDepLimit, priCap] = smallTenantCap(meta.sido);
    const halfCap = Math.floor(bidPrice / 2);

    const entries = [];
    meta.tenants.forEach(t => {{
      entries.push({{
        kind: '임차인',
        holder: t.holder,
        right_type: t.is_senior ? '선순위 임차인' : '주택/상가 임차인',
        priority_date: t.priority_date === '2099-12-31' ? '-' : t.priority_date,
        sort_date: t.priority_date,
        claim_amount: t.claim_amount,
        received: 0,
        has_div_req: t.has_div_req,
        is_senior: t.is_senior,
        usage: t.usage,
        notes: []
      }});
    }});
    meta.regs.forEach(r => {{
      entries.push({{
        kind: r.is_current_tax ? '당해세/조세' : '등기권리자',
        holder: r.holder,
        right_type: r.right_type,
        priority_date: r.priority_date === '2099-12-31' ? '-' : r.priority_date,
        sort_date: r.priority_date,
        claim_amount: r.claim_amount,
        received: 0,
        has_div_req: true,
        is_senior: r.is_senior,
        is_current_tax: r.is_current_tax,
        notes: []
      }});
    }});

    // 1순위 소액임차인 최우선변제
    const smalls = entries.filter(e => e.kind === '임차인' && e.usage === '주거' && e.has_div_req && e.claim_amount > 0 && e.claim_amount <= maxDepLimit);
    if (smalls.length && remaining > 0) {{
      const desired = smalls.map(e => Math.min(e.claim_amount, priCap));
      const totalDesired = desired.reduce((a, b) => a + b, 0);
      const allowed = Math.min(remaining, halfCap, totalDesired);
      smalls.forEach((e, idx) => {{
        let alloc = totalDesired > 0 ? Math.floor(allowed * (desired[idx] / totalDesired)) : 0;
        alloc = Math.min(alloc, remaining);
        e.received += alloc;
        remaining -= alloc;
        if (alloc > 0) e.notes.push('1순위 소액최우선변제');
      }});
    }}

    // 2순위 당해세
    entries.forEach(e => {{
      if (e.is_current_tax && remaining > 0) {{
        const alloc = Math.min(remaining, e.claim_amount - e.received);
        e.received += alloc;
        remaining -= alloc;
        if (alloc > 0) e.notes.push('2순위 당해세');
      }}
    }});

    // 3순위 확정일/접수일순
    const ranked = entries.filter(e => e.has_div_req && !e.is_current_tax && (e.claim_amount - e.received) > 0 && e.sort_date < '2099-12-31');
    ranked.sort((a, b) => a.sort_date.localeCompare(b.sort_date));
    ranked.forEach(e => {{
      if (remaining <= 0) return;
      const alloc = Math.min(remaining, e.claim_amount - e.received);
      e.received += alloc;
      remaining -= alloc;
      if (alloc > 0) e.notes.push('3순위 확정일/접수일순');
    }});

    entries.sort((a, b) => a.sort_date.localeCompare(b.sort_date));
    let totalAssumed = 0;
    let recCnt = 0;
    let unpCnt = 0;

    const rowsHtml = entries.map(e => {{
      const unpaid = Math.max(0, e.claim_amount - e.received);
      const isAssumed = Boolean(e.is_senior && unpaid > 0);
      const assumedAmt = isAssumed ? unpaid : 0;
      totalAssumed += assumedAmt;
      if (e.received > 0) recCnt++;
      if (unpaid > 0) unpCnt++;

      let statusLabel = '미배당(재원부족)';
      if (e.received >= e.claim_amount && e.claim_amount > 0) statusLabel = '전액배당';
      else if (e.received > 0) statusLabel = '일부배당';
      else if (!e.has_div_req) statusLabel = '배당제외(미신청)';

      const stepNote = e.notes.length ? e.notes.join(', ') : (!e.has_div_req ? '배당요구 미신청' : '후순위');
      let badgeHtml = '';
      if (isAssumed) badgeHtml = '<span class="badge badge-danger">🔴 매수인 인수 (' + krwFmt(assumedAmt, false) + ')</span>';
      else if (statusLabel === '전액배당') badgeHtml = '<span class="badge badge-safe">🟢 전액배당·소멸</span>';
      else badgeHtml = '<span class="badge badge-info">' + statusLabel + '·매각소멸</span>';

      return '<tr>' +
        '<td>' + e.kind + '</td>' +
        '<td><strong>' + e.holder + '</strong></td>' +
        '<td>' + e.right_type + ' <span class="sub-date">(' + e.priority_date + ')</span></td>' +
        '<td>' + stepNote + '</td>' +
        '<td class="num">' + krwFmt(e.claim_amount) + '</td>' +
        '<td class="num" style="font-weight:800;color:#1e40af;">' + krwFmt(e.received) + '</td>' +
        '<td class="num" style="color:' + (unpaid > 0 ? '#b45309' : '#57534e') + ';">' + krwFmt(unpaid) + '</td>' +
        '<td>' + badgeHtml + '</td>' +
      '</tr>';
    }}).join('');

    const container = document.getElementById('dividend-result-container');
    if (!container) return;
    container.innerHTML =
      '<div id="dividend-assumed-hidden" data-assumed="' + totalAssumed + '" style="display:none;"></div>' +
      '<div class="grid-3col" style="margin-bottom:14px;">' +
        '<div class="stat-card"><div class="stat-label">배당 가능 재원 <button type="button" class="c-tip-btn" data-tooltip-title="배당 가능 재원" data-tooltip="예상 입찰가에서 법원 경매집행비용(약 1.2%)을 먼저 뺀 뒤 실제로 채권자·임차인들에게 나누어 줄 수 있는 총 금액입니다.">?</button></div><div class="stat-val">' + krwFmt(pool) + '</div><div class="stat-sub">예상 집행비용: ' + krwFmt(execCost) + '</div></div>' +
        '<div class="stat-card"><div class="stat-label">매수인 추가 인수보증금 <button type="button" class="c-tip-btn" data-tooltip-title="매수인 추가 인수보증금" data-tooltip="선순위 임차인이 법원에서 배당받지 못한 보증금 잔액으로, 낙찰가 외에 낙찰자가 추가로 물어주어야 하는 금액입니다.">?</button></div><div class="stat-val" style="color:' + (totalAssumed > 0 ? '#b91c1c' : '#15803d') + ';">' + (totalAssumed > 0 ? '🔴 ' + krwFmt(totalAssumed) + ' (인수 주의)' : '🟢 0원 (추가 인수 없음)') + '</div><div class="stat-sub">실질 취득원가(입찰+인수): ' + krwFmt(bidPrice + totalAssumed) + '</div></div>' +
        '<div class="stat-card"><div class="stat-label">배당 수령 / 미수령 권리자 <button type="button" class="c-tip-btn" data-tooltip-title="법정 배당순위 요약" data-tooltip="① 경매집행비용 → ② 소액임차인 최우선변제 → ③ 당해세 → ④ 확정일자 임차인 및 근저당권 날짜순으로 배당합니다.">?</button></div><div class="stat-val">수령 ' + recCnt + '명 / 미배당 ' + unpCnt + '명</div><div class="stat-sub">채무자(소유자) 잉여배당금: ' + krwFmt(remaining) + '</div></div>' +
      '</div>' +
      '<div class="table-responsive"><table class="report-table"><thead><tr><th>구분</th><th>권리자 / 임차인</th><th>권리종류 (우선순위 기준일)</th><th>적용 배당단계</th><th class="num">청구/보증금액</th><th class="num">배당 수령액 (받는 금액)</th><th class="num">미배당액 (못 받는 금액)</th><th>소멸 / 매수인 인수</th></tr></thead><tbody>' +
      (rowsHtml || '<tr><td colspan="8" style="text-align:center;color:#57534e;padding:18px;">등록된 배당 참여 임차인 또는 등기 채권자가 없습니다.</td></tr>') +
      '</tbody></table></div>';

    if (window.AuctionCustomUI) window.AuctionCustomUI.initAll(container);

    // ROI 계산기도 인수금 변경에 맞춰 즉시 트리거
    const ltvInp = document.getElementById('roi-ltv-pct');
    if (ltvInp) ltvInp.dispatchEvent(new Event('input'));
  }}

  function bindStaticReportHandlers() {{
    const bidManInput = document.getElementById('sim-bid-price-man-input');
    if (bidManInput && bidManInput.dataset.staticCaseId) {{
      const caseId = bidManInput.dataset.staticCaseId;
      const handler = () => simulateDividendClient(caseId, (Number(bidManInput.value) || 0) * 10000);
      bidManInput.addEventListener('input', handler);
      bidManInput.addEventListener('change', handler);
    }}

    const uploadForm = document.getElementById('registry-upload-form');
    if (uploadForm && uploadForm.dataset.staticUploadCase) {{
      uploadForm.addEventListener('submit', function (e) {{
        e.preventDefault();
        alert('GitHub Pages 정적 프리뷰 모드입니다.\\n로컬/서버 실행 환경(Django + PyMuPDF)에서는 실제 인터넷등기소 PDF 업로드 시 갑구·을구가 즉시 추출되어 배당표에 반영됩니다.');
      }});
    }}
  }}

  // 상단 필터 바 클라이언트 사이드 필터링
  function initStaticFilterBar() {{
    const form = document.querySelector('form.filter-bar');
    if (!form) return;
    form.addEventListener('submit', function (e) {{
      e.preventDefault();
      const lawd = form.querySelector('[name="lawd_cd"]')?.value || '';
      const cat = form.querySelector('[name="category"]')?.value || '';
      const minFail = parseInt(form.querySelector('[name="min_fail"]')?.value || '0', 10) || 0;
      const minGrade = form.querySelector('[name="min_grade"]')?.value || '';
      const exclRisk = form.querySelector('[name="exclude_risk"]')?.checked || false;
      const q = (form.querySelector('[name="q"]')?.value || '').trim().toLowerCase();
      const allowedGrades = GRADE_MAP[minGrade] || ['S', 'A', 'B', 'C'];

      let firstVisible = null;
      document.querySelectorAll('.case-card-item').forEach(card => {{
        const okLawd = !lawd || card.dataset.lawd === lawd;
        const okCat = !cat || card.dataset.category === cat;
        const okFail = (parseInt(card.dataset.fail || '0', 10) >= minFail);
        const okGrade = allowedGrades.indexOf(card.dataset.grade) >= 0;
        const okRisk = !exclRisk || card.dataset.risk === '0';
        const okQ = !q || (card.dataset.search || '').indexOf(q) >= 0;

        if (okLawd && okCat && okFail && okGrade && okRisk && okQ) {{
          card.style.display = '';
          if (!firstVisible) firstVisible = card;
        }} else {{
          card.style.display = 'none';
        }}
      }});

      if (firstVisible) firstVisible.click();
    }});

    const resetLink = form.querySelector('a.btn');
    if (resetLink) {{
      resetLink.addEventListener('click', function (e) {{
        e.preventDefault();
        form.reset();
        if (window.AuctionCustomUI) {{
          form.querySelectorAll('select').forEach(s => window.AuctionCustomUI.syncSelect(s));
        }}
        document.querySelectorAll('.case-card-item').forEach(c => c.style.display = '');
      }});
    }}
  }}

  document.addEventListener('DOMContentLoaded', function () {{
    bindStaticReportHandlers();
    initStaticFilterBar();
    document.body.addEventListener('htmx:afterSwap', function (evt) {{
      if (evt.detail && evt.detail.target && evt.detail.target.id === 'report-detail-container') {{
        bindStaticReportHandlers();
      }}
    }});
  }});
}})();
""".strip()
