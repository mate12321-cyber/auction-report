(function () {
  const SIDEBAR_STORAGE_KEY = 'auction_report_sidebar_collapsed';
  let activeRadarChart = null;

  function isMobileViewport() {
    return window.innerWidth <= 768;
  }

  // 복잡한 '000'을 제거하고 깔끔한 한글 '억·만원' 단위로 통일 포맷팅
  function formatKoreanEokMan(amount, withWonSuffix = true) {
    const num = Math.round(Number(amount) || 0);
    if (num === 0) return '0원';
    const sign = num < 0 ? '-' : '';
    const abs = Math.abs(num);
    const totalMan = Math.round(abs / 10000);
    if (totalMan === 0) {
      return sign + abs.toLocaleString('ko-KR') + '원';
    }
    const eok = Math.floor(totalMan / 10000);
    const remMan = totalMan % 10000;
    const suffix = withWonSuffix ? '원' : '';

    if (eok > 0 && remMan > 0) {
      return sign + eok.toLocaleString('ko-KR') + '억 ' + remMan.toLocaleString('ko-KR') + '만' + suffix;
    }
    if (eok > 0) {
      return sign + eok.toLocaleString('ko-KR') + '억' + suffix;
    }
    return sign + remMan.toLocaleString('ko-KR') + '만' + suffix;
  }

  // 1. 좌측 물건 리스트 패널 접기/펼치기 및 상태 유지
  function updateSidebarButtonLabel(collapsed) {
    const toggleBtn = document.getElementById('sidebar-toggle-btn');
    if (!toggleBtn) return;
    if (isMobileViewport()) {
      toggleBtn.textContent = collapsed ? '📋 물건 목록 보기' : '▲ 물건 목록 닫기';
    } else {
      toggleBtn.textContent = collapsed ? '▶ 목록 펼치기' : '◀ 목록 접기';
    }
    toggleBtn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
  }

  function applySidebarState(collapsed) {
    const layout = document.getElementById('workspace-layout');
    if (!layout) return;
    if (collapsed) {
      layout.classList.add('sidebar-collapsed');
    } else {
      layout.classList.remove('sidebar-collapsed');
    }
    updateSidebarButtonLabel(collapsed);
  }

  function initSidebarAndMobileFilterToggle() {
    const savedPref = localStorage.getItem(SIDEBAR_STORAGE_KEY);
    const initialCollapsed = savedPref !== null ? savedPref === '1' : isMobileViewport();
    applySidebarState(initialCollapsed);

    const toggleBtn = document.getElementById('sidebar-toggle-btn');
    if (toggleBtn) {
      toggleBtn.addEventListener('click', function () {
        const layout = document.getElementById('workspace-layout');
        const nextCollapsed = !layout.classList.contains('sidebar-collapsed');
        localStorage.setItem(SIDEBAR_STORAGE_KEY, nextCollapsed ? '1' : '0');
        applySidebarState(nextCollapsed);
      });
    }

    const filterBtn = document.getElementById('filter-toggle-btn');
    const filterForm = document.getElementById('top-filter-form');
    if (filterBtn && filterForm) {
      filterBtn.addEventListener('click', function () {
        const opened = filterForm.classList.toggle('mobile-open');
        filterBtn.textContent = opened ? '✕ 필터 닫기' : '🔍 필터 열기';
        filterBtn.setAttribute('aria-expanded', opened ? 'true' : 'false');
      });
    }

    window.addEventListener('resize', function () {
      const layout = document.getElementById('workspace-layout');
      if (layout) {
        updateSidebarButtonLabel(layout.classList.contains('sidebar-collapsed'));
      }
    });
  }

  // 2. 입지 4축 레이더 차트 (Chart.js - 50대 가독성용 13.5px 굵은 라벨)
  function initLocationRadarChart() {
    const canvas = document.getElementById('locationRadarChart');
    if (!canvas || typeof Chart === 'undefined') return;

    if (activeRadarChart) {
      activeRadarChart.destroy();
      activeRadarChart = null;
    }

    const traffic = Number(canvas.dataset.traffic || 75);
    const education = Number(canvas.dataset.education || 75);
    const commercial = Number(canvas.dataset.commercial || 75);
    const roadTerrain = Number(canvas.dataset.roadTerrain || 75);

    activeRadarChart = new Chart(canvas, {
      type: 'radar',
      data: {
        labels: ['교통(역세권)', '학군(초중고)', '상권/편의', '도로/지형'],
        datasets: [
          {
            label: '입지 분석 점수(100점 기준)',
            data: [traffic, education, commercial, roadTerrain],
            backgroundColor: 'rgba(29, 78, 216, 0.20)',
            borderColor: 'rgba(23, 37, 84, 0.95)',
            pointBackgroundColor: '#1d4ed8',
            pointRadius: 4,
            borderWidth: 2.5,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          r: {
            min: 0,
            max: 100,
            ticks: { stepSize: 25, display: false },
            pointLabels: {
              font: { size: 13.5, weight: '800' },
              color: '#18181b',
            },
          },
        },
        plugins: {
          legend: { display: false },
        },
      },
    });
  }

  // 3. 네이버 지도 JS SDK v3 (내장 지적편집도 CadastralLayer + 내장 거리뷰 Panorama + 지오코더 연동)
  function initNaverMiniMap() {
    const mapContainer = document.getElementById('naver-minimap-canvas');
    const panoContainer = document.getElementById('naver-pano-canvas');
    if (!mapContainer) return;

    const lat = parseFloat(mapContainer.dataset.lat || '37.4812');
    const lng = parseFloat(mapContainer.dataset.lng || '126.9527');
    const addr = mapContainer.dataset.addr || '';
    const title = mapContainer.dataset.title || '대상 경매 물건';

    if (window.naver && window.naver.maps && window.naver.maps.LatLng) {
      mapContainer.innerHTML = '';
      const center = new window.naver.maps.LatLng(lat, lng);
      const map = new window.naver.maps.Map(mapContainer, {
        center: center,
        zoom: 17,
        mapTypeControl: true,
        zoomControl: true,
      });
      const marker = new window.naver.maps.Marker({
        position: center,
        map: map,
        title: title,
      });

      if (addr && window.naver.maps.Service && window.naver.maps.Service.geocode) {
        window.naver.maps.Service.geocode({ query: addr }, function (status, response) {
          if (status === window.naver.maps.Service.Status.OK && response.v2 && response.v2.addresses && response.v2.addresses.length > 0) {
            const item = response.v2.addresses[0];
            const exactPos = new window.naver.maps.LatLng(parseFloat(item.y), parseFloat(item.x));
            map.setCenter(exactPos);
            marker.setPosition(exactPos);
          }
        });
      }

      const cadLayer = new window.naver.maps.CadastralLayer();
      const cadBtn = document.getElementById('toggle-cadastral-btn');
      let cadastralOn = false;
      if (cadBtn) {
        cadBtn.onclick = function () {
          cadastralOn = !cadastralOn;
          if (cadastralOn) {
            cadLayer.setMap(map);
            cadBtn.classList.add('btn-primary');
            cadBtn.textContent = '📐 지적편집도 끄기';
          } else {
            cadLayer.setMap(null);
            cadBtn.classList.remove('btn-primary');
            cadBtn.textContent = '📐 지적편집도 켜기';
          }
        };
      }

      const panoBtn = document.getElementById('toggle-panorama-btn');
      let panoInstance = null;
      let panoOn = false;
      if (panoBtn && panoContainer && window.naver.maps.Panorama) {
        panoBtn.onclick = function () {
          panoOn = !panoOn;
          if (panoOn) {
            mapContainer.style.display = 'none';
            panoContainer.style.display = 'block';
            panoBtn.classList.add('btn-primary');
            panoBtn.textContent = '🗺 일반 지도로 복귀';
            if (!panoInstance) {
              panoInstance = new window.naver.maps.Panorama(panoContainer, {
                position: map.getCenter(),
                pov: { pan: -15, tilt: 0, fov: 100 },
              });
            } else {
              panoInstance.setPosition(map.getCenter());
            }
          } else {
            panoContainer.style.display = 'none';
            mapContainer.style.display = 'block';
            panoBtn.classList.remove('btn-primary');
            panoBtn.textContent = '🚶 내장 거리뷰 전환';
          }
        };
      }
    }
  }

  // 4. 실시간 입찰가(원 단위 · 콤마 구분) 기준 연 수익률(ROI / Cap Rate) 자동 계산기
  function formatCommaNumber(num) {
    return Math.max(0, Math.round(Number(num) || 0)).toLocaleString('ko-KR');
  }

  function getBidPriceWonFromInput() {
    const rawInp = document.getElementById('sim-bid-price-input');
    if (rawInp) {
      const cleaned = String(rawInp.value || '').replace(/[^\d]/g, '');
      return Number(cleaned) || 0;
    }
    const manInp = document.getElementById('sim-bid-price-man-input');
    if (manInp) {
      const manVal = Number(String(manInp.value).replace(/,/g, '')) || 0;
      return Math.max(0, Math.round(manVal * 10000));
    }
    return 0;
  }

  function recalculateRoi() {
    const box = document.getElementById('roi-simulator-root');
    if (!box) return;

    const bidPrice = getBidPriceWonFromInput();

    const previewEl = document.getElementById('bid-korean-live-preview');
    if (previewEl) {
      previewEl.textContent = '= ' + formatKoreanEokMan(bidPrice, true);
    }

    const assumedEl = document.getElementById('dividend-assumed-hidden');
    const assumedDeposit = Number(assumedEl ? assumedEl.dataset.assumed : (box.dataset.initialAssumed || 0)) || 0;

    const ltvPct = parseFloat(document.getElementById('roi-ltv-pct')?.value || '70') || 0;
    const ratePct = parseFloat(document.getElementById('roi-interest-pct')?.value || '4.5') || 0;
    const taxPct = parseFloat(document.getElementById('roi-tax-pct')?.value || '1.1') || 0;
    const extraMan = parseFloat(document.getElementById('roi-extra-man')?.value || '800') || 0;

    const oneCnt = Number(box.dataset.oneCnt || 0);
    const twoCnt = Number(box.dataset.twoCnt || 0);
    const threeCnt = Number(box.dataset.threeCnt || 0);
    const commCnt = Number(box.dataset.commCnt || 0);

    const oneDep = (parseFloat(document.getElementById('rent-one-dep')?.value || '0') || 0) * 10000;
    const oneMon = (parseFloat(document.getElementById('rent-one-mon')?.value || '0') || 0) * 10000;
    const twoDep = (parseFloat(document.getElementById('rent-two-dep')?.value || '0') || 0) * 10000;
    const twoMon = (parseFloat(document.getElementById('rent-two-mon')?.value || '0') || 0) * 10000;
    const threeDep = (parseFloat(document.getElementById('rent-three-dep')?.value || '0') || 0) * 10000;
    const threeMon = (parseFloat(document.getElementById('rent-three-mon')?.value || '0') || 0) * 10000;
    const commDep = (parseFloat(document.getElementById('rent-comm-dep')?.value || '0') || 0) * 10000;
    const commMon = (parseFloat(document.getElementById('rent-comm-mon')?.value || '0') || 0) * 10000;

    const totalDeposit = (oneCnt * oneDep) + (twoCnt * twoDep) + (threeCnt * threeDep) + (commCnt * commDep);
    const totalMonthlyRent = (oneCnt * oneMon) + (twoCnt * twoMon) + (threeCnt * threeMon) + (commCnt * commMon);

    const acqTax = Math.round(bidPrice * (taxPct / 100.0));
    const extraCost = Math.round(extraMan * 10000);
    const totalCost = bidPrice + assumedDeposit + acqTax + extraCost;
    const loanAmount = Math.round(bidPrice * (Math.min(90, Math.max(0, ltvPct)) / 100.0));
    const monthlyInterest = Math.round((loanAmount * (ratePct / 100.0)) / 12.0);

    const netEquity = totalCost - loanAmount - totalDeposit;
    const effectiveEquity = Math.max(10000000, netEquity);
    const monthlyNetCashflow = totalMonthlyRent - monthlyInterest;
    const annualNetIncome = monthlyNetCashflow * 12;
    const roiPct = bidPrice > 0 ? ((annualNetIncome / effectiveEquity) * 100.0).toFixed(2) : '0.00';

    const capDenom = Math.max(1, bidPrice + assumedDeposit - totalDeposit);
    const capRatePct = bidPrice > 0 ? (((totalMonthlyRent * 12) / capDenom) * 100.0).toFixed(2) : '0.00';

    const setTxt = (id, val) => {
      const el = document.getElementById(id);
      if (el) el.textContent = val;
    };

    setTxt('out-net-equity', formatKoreanEokMan(netEquity));
    setTxt('out-loan-amount', formatKoreanEokMan(loanAmount) + ' (월이자 ' + formatKoreanEokMan(monthlyInterest) + ')');
    setTxt('out-assumed-deposit', formatKoreanEokMan(assumedDeposit));
    setTxt('out-rental-sum', '보증금 ' + formatKoreanEokMan(totalDeposit, false) + ' / 월세 ' + formatKoreanEokMan(totalMonthlyRent));
    setTxt('out-monthly-cashflow', formatKoreanEokMan(monthlyNetCashflow));
    setTxt('out-roi-pct', roiPct + '%');
    setTxt('out-cap-rate-pct', 'Cap Rate ' + capRatePct + '% · 연 순수익 ' + formatKoreanEokMan(annualNetIncome));
  }

  // 5. 등기부 PDF 드래그 앤 드롭 이벤트 바인딩
  function initRegistryDropzone() {
    const dropzone = document.getElementById('registry-pdf-dropzone');
    const fileInput = document.getElementById('registry-pdf-input');
    const form = document.getElementById('registry-upload-form');
    if (!dropzone || !fileInput || !form) return;

    dropzone.onclick = function (e) {
      if (e.target !== fileInput) fileInput.click();
    };

    dropzone.addEventListener('dragover', function (e) {
      e.preventDefault();
      dropzone.classList.add('dragover');
    });

    dropzone.addEventListener('dragleave', function () {
      dropzone.classList.remove('dragover');
    });

    dropzone.addEventListener('drop', function (e) {
      e.preventDefault();
      dropzone.classList.remove('dragover');
      if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
        fileInput.files = e.dataTransfer.files;
        if (window.htmx) {
          window.htmx.trigger(form, 'submit');
        } else {
          form.submit();
        }
      }
    });

    fileInput.addEventListener('change', function () {
      if (fileInput.files && fileInput.files.length > 0) {
        if (window.htmx) {
          window.htmx.trigger(form, 'submit');
        } else {
          form.submit();
        }
      }
    });
  }

  function bindSimulatorInputs() {
    document.querySelectorAll('.roi-live-input').forEach(function (inp) {
      inp.removeEventListener('input', recalculateRoi);
      inp.addEventListener('input', recalculateRoi);
    });

    // 원 단위 콤마 자동 포맷팅 (커서 위치 보정)
    const bidWonInp = document.getElementById('sim-bid-price-input');
    const hiddenUploadBid = document.getElementById('upload-form-bid-hidden');
    if (bidWonInp) {
      bidWonInp.addEventListener('input', function () {
        const prevVal = bidWonInp.value;
        const selStart = bidWonInp.selectionStart || prevVal.length;
        const digitsBeforeCursor = prevVal.slice(0, selStart).replace(/[^\d]/g, '').length;
        const digitsOnly = prevVal.replace(/[^\d]/g, '');
        const formatted = digitsOnly ? Number(digitsOnly).toLocaleString('ko-KR') : '';

        if (prevVal !== formatted) {
          bidWonInp.value = formatted;
          // 커서 앞 숫자 개수에 맞춰 새 커서 위치 복원
          let newPos = 0;
          let seenDigits = 0;
          while (newPos < formatted.length && seenDigits < digitsBeforeCursor) {
            if (/\d/.test(formatted[newPos])) seenDigits += 1;
            newPos += 1;
          }
          bidWonInp.setSelectionRange(newPos, newPos);
        }
        if (hiddenUploadBid) {
          hiddenUploadBid.value = getBidPriceWonFromInput();
        }
      });
    }

    // 원 단위 증감 버튼 (-1,000만 / +100만 / +1,000만 / +5,000만 / 최저가로 초기화)
    document.querySelectorAll('[data-bid-won-step]').forEach(function (btn) {
      btn.onclick = function () {
        if (!bidWonInp) return;
        const step = Number(btn.dataset.bidWonStep);
        if (step === 0) {
          bidWonInp.value = formatCommaNumber(btn.dataset.minWon);
        } else {
          const cur = getBidPriceWonFromInput();
          bidWonInp.value = formatCommaNumber(Math.max(0, cur + step));
        }
        bidWonInp.dispatchEvent(new Event('input', { bubbles: true }));
        bidWonInp.dispatchEvent(new Event('change', { bubbles: true }));
      };
    });

    // 등기부등본 열람 링크 클릭 시 도로명주소 자동 복사
    document.querySelectorAll('.btn-iros-link').forEach(function (link) {
      link.onclick = function () {
        const addr = link.dataset.copyAddr;
        if (addr && navigator.clipboard) {
          navigator.clipboard.writeText(addr).catch(function () {});
        }
      };
    });
  }

  function initReportComponents() {
    initLocationRadarChart();
    initNaverMiniMap();
    initRegistryDropzone();
    bindSimulatorInputs();
    recalculateRoi();
  }

  function syncStickyHeaderOffset() {
    const header = document.querySelector('.top-header');
    if (!header) return;
    const update = function () {
      document.documentElement.style.setProperty('--header-height', header.offsetHeight + 'px');
    };
    update();
    if (typeof ResizeObserver !== 'undefined') {
      new ResizeObserver(update).observe(header);
    } else {
      window.addEventListener('resize', update);
    }
  }

  document.addEventListener('DOMContentLoaded', function () {
    syncStickyHeaderOffset();
    initSidebarAndMobileFilterToggle();
    initReportComponents();

    document.body.addEventListener('click', function (e) {
      const card = e.target.closest('.case-card-item');
      if (card) {
        document.querySelectorAll('.case-card-item.active').forEach(function (el) {
          el.classList.remove('active');
        });
        card.classList.add('active');
        if (isMobileViewport()) {
          applySidebarState(true);
          const reportEl = document.getElementById('report-detail-container');
          if (reportEl) {
            setTimeout(function () {
              reportEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }, 80);
          }
        }
      }
    });

    document.body.addEventListener('htmx:afterSwap', function (evt) {
      const targetId = evt.detail && evt.detail.target ? evt.detail.target.id : '';
      if (targetId === 'report-detail-container') {
        initReportComponents();
      } else if (targetId === 'dividend-result-container' || targetId === 'registry-and-dividend-wrapper') {
        initRegistryDropzone();
        recalculateRoi();
      }
    });
  });
})();
