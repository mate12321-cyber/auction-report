(function () {
  const SIDEBAR_STORAGE_KEY = 'auction_report_sidebar_collapsed';
  let activeRadarChart = null;
  let toastTimer = null;

  function showToast(message) {
    const toast = document.getElementById('app-toast');
    if (!toast || !message) return;
    toast.textContent = message;
    toast.classList.add('is-visible');
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      toast.classList.remove('is-visible');
    }, 2400);
  }

  function copyToClipboard(text, toastMessage) {
    if (!text) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        if (toastMessage) showToast(toastMessage);
      }).catch(function () {});
    }
  }

  function isMobileViewport() {
    return window.innerWidth <= 768;
  }

  function isDrawerViewport() {
    return window.innerWidth <= 1080;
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

  let lockedScrollY = null;

  // 1. 좌측 물건 리스트 패널 접기/펼치기 및 모바일 드로어/필터 시트 제어
  function setMobileBodyScrollLock(locked) {
    const html = document.documentElement;
    if (locked) {
      if (lockedScrollY === null) {
        lockedScrollY = window.scrollY || window.pageYOffset || 0;
        html.classList.add('mobile-scroll-locked');
        document.body.classList.add('mobile-scroll-locked');
        document.body.style.position = 'fixed';
        document.body.style.top = '-' + lockedScrollY + 'px';
        document.body.style.left = '0';
        document.body.style.right = '0';
        document.body.style.width = '100%';
      }
    } else if (lockedScrollY !== null) {
      const restoreY = lockedScrollY;
      lockedScrollY = null;
      html.classList.remove('mobile-scroll-locked');
      document.body.classList.remove('mobile-scroll-locked');
      document.body.style.position = '';
      document.body.style.top = '';
      document.body.style.left = '';
      document.body.style.right = '';
      document.body.style.width = '';
      window.scrollTo(0, restoreY);
    }
  }

  function syncMobileOverlayState() {
    const layout = document.getElementById('workspace-layout');
    const filterForm = document.getElementById('top-filter-form');
    const backdrop = document.getElementById('mobile-sheet-backdrop');

    const drawerOpen = isDrawerViewport() && layout && !layout.classList.contains('sidebar-collapsed');
    const filterOpen = isMobileViewport() && filterForm && filterForm.classList.contains('is-open');
    const anyOpen = Boolean(drawerOpen || filterOpen);

    if (backdrop) {
      backdrop.classList.toggle('is-visible', anyOpen);
      backdrop.setAttribute('aria-hidden', anyOpen ? 'false' : 'true');
    }
    setMobileBodyScrollLock(anyOpen);
  }

  function setFilterOpen(open) {
    const filterBtn = document.getElementById('filter-toggle-btn');
    const filterForm = document.getElementById('top-filter-form');
    if (!filterForm) return;
    filterForm.classList.toggle('is-open', open);
    if (filterBtn) {
      const textEl = filterBtn.querySelector('.filter-toggle-text');
      if (textEl) {
        textEl.textContent = open ? '✕ 필터 닫기' : '🔍 필터 열기';
      } else {
        filterBtn.textContent = open ? '✕ 필터 닫기' : '🔍 필터 열기';
      }
      filterBtn.classList.toggle('is-active', open);
      filterBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
    }
    syncMobileOverlayState();
  }

  function updateSidebarButtonLabel(collapsed) {
    const toggleBtn = document.getElementById('sidebar-toggle-btn');
    if (!toggleBtn) return;
    if (isDrawerViewport()) {
      toggleBtn.textContent = collapsed ? '📋 물건 목록 보기' : '✕ 물건 목록 닫기';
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
    syncMobileOverlayState();
  }

  function initSidebarAndMobileFilterToggle() {
    const savedPref = localStorage.getItem(SIDEBAR_STORAGE_KEY);
    // 모바일/태블릿 드로어 뷰포트에서는 항상 닫힌 상태로 시작해 리포트를 먼저 보여줌
    const initialCollapsed = isDrawerViewport() ? true : (savedPref !== null ? savedPref === '1' : false);
    applySidebarState(initialCollapsed);

    const toggleBtn = document.getElementById('sidebar-toggle-btn');
    if (toggleBtn) {
      toggleBtn.addEventListener('click', function () {
        const layout = document.getElementById('workspace-layout');
        const nextCollapsed = !layout.classList.contains('sidebar-collapsed');
        if (!isDrawerViewport()) {
          localStorage.setItem(SIDEBAR_STORAGE_KEY, nextCollapsed ? '1' : '0');
        }
        if (!nextCollapsed && isMobileViewport()) {
          setFilterOpen(false);
        }
        applySidebarState(nextCollapsed);
      });
    }

    const filterBtn = document.getElementById('filter-toggle-btn');
    const filterForm = document.getElementById('top-filter-form');
    if (filterBtn && filterForm) {
      filterBtn.addEventListener('click', function () {
        const nextOpen = !filterForm.classList.contains('is-open');
        if (nextOpen && isDrawerViewport()) {
          applySidebarState(true);
        }
        setFilterOpen(nextOpen);
      });
    }

    const mobileFilterApplyBtn = document.getElementById('mobile-filter-apply-btn');
    if (mobileFilterApplyBtn) {
      mobileFilterApplyBtn.addEventListener('click', function () {
        setFilterOpen(false);
        if (isDrawerViewport()) {
          applySidebarState(false);
        }
      });
    }

    const mobileSidebarCloseBtn = document.getElementById('mobile-sidebar-close-btn');
    if (mobileSidebarCloseBtn) {
      mobileSidebarCloseBtn.addEventListener('click', function () {
        applySidebarState(true);
      });
    }

    const mobileSidebarFilterBtn = document.getElementById('mobile-sidebar-filter-btn');
    if (mobileSidebarFilterBtn) {
      mobileSidebarFilterBtn.addEventListener('click', function () {
        applySidebarState(true);
        setFilterOpen(true);
      });
    }

    const mobileBottomListBtn = document.getElementById('mobile-bottom-list-btn');
    if (mobileBottomListBtn) {
      mobileBottomListBtn.addEventListener('click', function () {
        const layout = document.getElementById('workspace-layout');
        const isClosed = layout && layout.classList.contains('sidebar-collapsed');
        setFilterOpen(false);
        applySidebarState(!isClosed);
      });
    }

    const mobileBottomFilterBtn = document.getElementById('mobile-bottom-filter-btn');
    if (mobileBottomFilterBtn) {
      mobileBottomFilterBtn.addEventListener('click', function () {
        const filterFormEl = document.getElementById('top-filter-form');
        const nextOpen = !(filterFormEl && filterFormEl.classList.contains('is-open'));
        applySidebarState(true);
        setFilterOpen(nextOpen);
      });
    }

    const mobileBottomTopBtn = document.getElementById('mobile-bottom-top-btn');
    if (mobileBottomTopBtn) {
      mobileBottomTopBtn.addEventListener('click', function () {
        window.scrollTo({ top: 0, behavior: 'smooth' });
      });
    }

    // 모바일 목록 내 빠른 검색창 & 위험제외 토글 <-> 상단 필터 폼 양방향 동기화
    const quickSearch = document.getElementById('mobile-quick-search');
    const formSearch = filterForm ? filterForm.querySelector('input[name="q"]') : null;
    if (quickSearch && formSearch) {
      let quickTimer = null;
      quickSearch.addEventListener('input', function () {
        formSearch.value = quickSearch.value;
        if (quickTimer) clearTimeout(quickTimer);
        quickTimer = setTimeout(function () {
          if (window.htmx) {
            window.htmx.trigger(filterForm, 'submit');
          }
        }, 280);
      });
      formSearch.addEventListener('input', function () {
        if (quickSearch.value !== formSearch.value) {
          quickSearch.value = formSearch.value;
        }
      });
    }

    const quickRisk = document.getElementById('mobile-quick-risk');
    const formRisk = filterForm ? filterForm.querySelector('input[name="only_risk"]') : null;
    if (quickRisk && formRisk) {
      quickRisk.addEventListener('change', function () {
        formRisk.checked = quickRisk.checked;
        formRisk.dispatchEvent(new Event('change', { bubbles: true }));
      });
      formRisk.addEventListener('change', function () {
        if (quickRisk.checked !== formRisk.checked) {
          quickRisk.checked = formRisk.checked;
        }
      });
    }

    const backdrop = document.getElementById('mobile-sheet-backdrop');
    if (backdrop) {
      backdrop.addEventListener('click', function () {
        setFilterOpen(false);
        applySidebarState(true);
      });
    }

    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') {
        if (filterForm && filterForm.classList.contains('is-open')) {
          setFilterOpen(false);
        }
        const layout = document.getElementById('workspace-layout');
        if (isDrawerViewport() && layout && !layout.classList.contains('sidebar-collapsed')) {
          applySidebarState(true);
        }
      }
    });

    const mobileFilterCloseBtn = document.getElementById('mobile-filter-close-btn');
    if (mobileFilterCloseBtn) {
      mobileFilterCloseBtn.addEventListener('click', function () {
        setFilterOpen(false);
      });
    }

    // 데스크톱 드롭다운: 패널 바깥 클릭 시 자동 닫기
    document.addEventListener('click', function (e) {
      if (isMobileViewport()) return;
      if (!filterForm || !filterForm.classList.contains('is-open')) return;
      if (e.target.closest('#top-filter-form') || e.target.closest('#filter-toggle-btn') || e.target.closest('.c-tooltip-popover')) {
        return;
      }
      setFilterOpen(false);
    });

    window.addEventListener('resize', function () {
      const layout = document.getElementById('workspace-layout');
      if (layout) {
        updateSidebarButtonLabel(layout.classList.contains('sidebar-collapsed'));
      }
      syncMobileOverlayState();
    });

    initFilterEnhancements();
  }

  const PRICE_SLIDER_MAX = 20;

  function formatEokShort(val) {
    const num = Number(val) || 0;
    if (num <= 0) return '0원';
    if (num < 1) return Math.round(num * 10000).toLocaleString('ko-KR') + '만';
    return num + '억';
  }

  function syncPriceSliderUI(changedThumb) {
    const minSlider = document.getElementById('price-slider-min');
    const maxSlider = document.getElementById('price-slider-max');
    const minHidden = document.getElementById('filter-price-min');
    const maxHidden = document.getElementById('filter-price-max');
    const fillEl = document.getElementById('price-slider-fill');
    const readoutEl = document.getElementById('price-slider-readout');
    if (!minSlider || !maxSlider || !minHidden || !maxHidden) return;

    let minVal = parseFloat(minSlider.value);
    let maxVal = parseFloat(maxSlider.value);
    if (isNaN(minVal)) minVal = 0;
    if (isNaN(maxVal)) maxVal = PRICE_SLIDER_MAX;

    if (minVal > maxVal) {
      if (changedThumb === 'min') {
        minVal = maxVal;
        minSlider.value = String(minVal);
      } else {
        maxVal = minVal;
        maxSlider.value = String(maxVal);
      }
    }

    // 두 썸이 겹칠 때 최소/최대 조작이 막히지 않도록 z-index 우선순위 보정
    minSlider.style.zIndex = minVal >= PRICE_SLIDER_MAX - 0.5 ? '4' : '2';
    maxSlider.style.zIndex = '3';

    const leftPct = (minVal / PRICE_SLIDER_MAX) * 100;
    const rightPct = 100 - (maxVal / PRICE_SLIDER_MAX) * 100;
    if (fillEl) {
      fillEl.style.left = leftPct + '%';
      fillEl.style.right = rightPct + '%';
    }

    let label = '전체 가격대';
    if (minVal === 0 && maxVal < PRICE_SLIDER_MAX) {
      label = formatEokShort(maxVal) + ' 이하';
    } else if (minVal > 0 && maxVal >= PRICE_SLIDER_MAX) {
      label = formatEokShort(minVal) + ' 이상';
    } else if (minVal > 0 && maxVal < PRICE_SLIDER_MAX) {
      label = formatEokShort(minVal) + ' ~ ' + formatEokShort(maxVal);
    }
    if (readoutEl) readoutEl.textContent = label;

    minHidden.value = minVal > 0 ? String(minVal) : '';
    maxHidden.value = maxVal < PRICE_SLIDER_MAX ? String(maxVal) : '';

    document.querySelectorAll('.price-preset-btn').forEach(function (btn) {
      const pMin = parseFloat(btn.dataset.min || '0');
      const pMax = parseFloat(btn.dataset.max || String(PRICE_SLIDER_MAX));
      btn.classList.toggle('is-active', Math.abs(minVal - pMin) < 0.01 && Math.abs(maxVal - pMax) < 0.01);
    });
  }

  function submitFilterForm() {
    const filterForm = document.getElementById('top-filter-form');
    if (!filterForm) return;
    if (window.htmx) {
      window.htmx.trigger(filterForm, 'submit');
    } else {
      filterForm.submit();
    }
  }

  function renderActiveFilterSummary() {
    const filterForm = document.getElementById('top-filter-form');
    const badgeEl = document.getElementById('filter-active-badge');
    const barEl = document.getElementById('active-filter-bar');
    if (!filterForm) return;

    const chips = [];
    const getSelectedText = function (name) {
      const sel = filterForm.querySelector('select[name="' + name + '"]');
      if (!sel || !sel.value) return '';
      const opt = sel.options[sel.selectedIndex];
      return opt ? opt.textContent.replace(/\s*\(\d+\)\s*$/, '').trim() : sel.value;
    };

    const getCheckedLabels = function (name) {
      const labels = [];
      filterForm.querySelectorAll('input[type="checkbox"][name="' + name + '"]:checked').forEach(function (cb) {
        const pill = cb.closest('.filter-pill-check');
        const span = pill ? pill.querySelector('span') : null;
        labels.push(span ? span.textContent.trim() : cb.value);
      });
      return labels;
    };

    const catLabels = getCheckedLabels('category');
    if (catLabels.length) chips.push({ key: 'category', label: '용도: ' + catLabels.join(', ') });

    const failLabels = getCheckedLabels('fail');
    if (failLabels.length) chips.push({ key: 'fail', label: '유찰: ' + failLabels.join(', ') });

    const gradeLabels = getCheckedLabels('grade');
    if (gradeLabels.length) chips.push({ key: 'grade', label: '입지: ' + gradeLabels.join(', ') });

    const minVal = (filterForm.querySelector('input[name="price_min"]')?.value || '').trim();
    const maxVal = (filterForm.querySelector('input[name="price_max"]')?.value || '').trim();
    if (minVal || maxVal) {
      let rangeLabel = '';
      if (minVal && maxVal) rangeLabel = formatEokShort(minVal) + ' ~ ' + formatEokShort(maxVal);
      else if (minVal) rangeLabel = formatEokShort(minVal) + ' 이상';
      else rangeLabel = formatEokShort(maxVal) + ' 이하';
      chips.push({ key: 'price', label: '가격: ' + rangeLabel });
    }

    const sortText = getSelectedText('sort');
    if (sortText) chips.push({ key: 'sort', label: '정렬: ' + sortText });

    const onlyRisk = filterForm.querySelector('input[name="only_risk"]')?.checked;
    if (onlyRisk) chips.push({ key: 'only_risk', label: '위험물건만 보기' });

    const qVal = (filterForm.querySelector('input[name="q"]')?.value || '').trim();
    if (qVal) chips.push({ key: 'q', label: '검색: "' + qVal + '"' });

    if (badgeEl) {
      badgeEl.textContent = String(chips.length);
      badgeEl.hidden = chips.length === 0;
    }

    if (barEl) {
      barEl.innerHTML = '';
      if (chips.length === 0) {
        barEl.hidden = true;
        return;
      }
      const titleSpan = document.createElement('span');
      titleSpan.className = 'active-filter-title';
      titleSpan.textContent = '적용 필터';
      barEl.appendChild(titleSpan);

      chips.forEach(function (chip) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'active-filter-chip';
        btn.dataset.clearKey = chip.key;
        btn.setAttribute('aria-label', chip.label + ' 필터 해제');

        const lbl = document.createElement('span');
        lbl.textContent = chip.label;
        const xSpan = document.createElement('span');
        xSpan.className = 'chip-x';
        xSpan.setAttribute('aria-hidden', 'true');
        xSpan.textContent = '✕';

        btn.appendChild(lbl);
        btn.appendChild(xSpan);
        barEl.appendChild(btn);
      });

      const clearAllBtn = document.createElement('button');
      clearAllBtn.type = 'button';
      clearAllBtn.className = 'active-filter-clear-all';
      clearAllBtn.textContent = '전체 초기화';
      barEl.appendChild(clearAllBtn);

      barEl.hidden = false;
    }
  }

  function resetAllFiltersKeepRegion() {
    const filterForm = document.getElementById('top-filter-form');
    if (!filterForm) return;
    const sortSel = filterForm.querySelector('select[name="sort"]');
    if (sortSel) {
      sortSel.value = '';
      if (window.syncCustomSelect) window.syncCustomSelect(sortSel);
    }
    ['category', 'fail', 'grade'].forEach(function (name) {
      filterForm.querySelectorAll('input[type="checkbox"][name="' + name + '"]').forEach(function (cb) {
        cb.checked = false;
      });
    });
    ['price_min', 'price_max', 'q'].forEach(function (name) {
      const inp = filterForm.querySelector('input[name="' + name + '"]');
      if (inp) inp.value = '';
    });
    const minSlider = document.getElementById('price-slider-min');
    const maxSlider = document.getElementById('price-slider-max');
    if (minSlider) minSlider.value = '0';
    if (maxSlider) maxSlider.value = String(PRICE_SLIDER_MAX);

    const riskCb = filterForm.querySelector('input[name="only_risk"]');
    if (riskCb) riskCb.checked = false;

    const quickSearch = document.getElementById('mobile-quick-search');
    if (quickSearch) quickSearch.value = '';
    const quickRisk = document.getElementById('mobile-quick-risk');
    if (quickRisk) quickRisk.checked = false;

    syncPriceSliderUI();
    renderActiveFilterSummary();
    submitFilterForm();
  }

  function initFilterEnhancements() {
    const filterForm = document.getElementById('top-filter-form');
    if (!filterForm) return;

    const minSlider = document.getElementById('price-slider-min');
    const maxSlider = document.getElementById('price-slider-max');
    if (minSlider && maxSlider) {
      minSlider.addEventListener('input', function () {
        syncPriceSliderUI('min');
        renderActiveFilterSummary();
      });
      maxSlider.addEventListener('input', function () {
        syncPriceSliderUI('max');
        renderActiveFilterSummary();
      });
      minSlider.addEventListener('change', function () {
        syncPriceSliderUI('min');
        renderActiveFilterSummary();
        submitFilterForm();
      });
      maxSlider.addEventListener('change', function () {
        syncPriceSliderUI('max');
        renderActiveFilterSummary();
        submitFilterForm();
      });
    }

    document.querySelectorAll('.price-preset-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        if (minSlider) minSlider.value = btn.dataset.min || '0';
        if (maxSlider) maxSlider.value = btn.dataset.max || String(PRICE_SLIDER_MAX);
        syncPriceSliderUI();
        renderActiveFilterSummary();
        submitFilterForm();
      });
    });

    filterForm.addEventListener('change', renderActiveFilterSummary);
    filterForm.addEventListener('input', renderActiveFilterSummary);

    const resetBtn = document.getElementById('filter-reset-btn');
    if (resetBtn) {
      resetBtn.addEventListener('click', resetAllFiltersKeepRegion);
    }

    const activeBar = document.getElementById('active-filter-bar');
    if (activeBar) {
      activeBar.addEventListener('click', function (e) {
        if (e.target.closest('.active-filter-clear-all')) {
          resetAllFiltersKeepRegion();
          return;
        }
        const chipBtn = e.target.closest('.active-filter-chip');
        if (!chipBtn) return;
        const key = chipBtn.dataset.clearKey;
        if (key === 'price') {
          if (minSlider) minSlider.value = '0';
          if (maxSlider) maxSlider.value = String(PRICE_SLIDER_MAX);
          syncPriceSliderUI();
        } else if (key === 'only_risk') {
          const riskCb = filterForm.querySelector('input[name="only_risk"]');
          if (riskCb) riskCb.checked = false;
          const quickRisk = document.getElementById('mobile-quick-risk');
          if (quickRisk) quickRisk.checked = false;
        } else if (key === 'q') {
          const qInp = filterForm.querySelector('input[name="q"]');
          if (qInp) qInp.value = '';
          const quickSearch = document.getElementById('mobile-quick-search');
          if (quickSearch) quickSearch.value = '';
        } else if (key === 'category' || key === 'fail' || key === 'grade') {
          filterForm.querySelectorAll('input[type="checkbox"][name="' + key + '"]').forEach(function (cb) {
            cb.checked = false;
          });
        } else {
          const sel = filterForm.querySelector('select[name="' + key + '"]');
          if (sel) {
            sel.value = '';
            if (window.syncCustomSelect) window.syncCustomSelect(sel);
          }
        }
        renderActiveFilterSummary();
        submitFilterForm();
      });
    }

    syncPriceSliderUI();
    renderActiveFilterSummary();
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
        labels: [
          '교통(역세권)',
          ['학군', '(초중고)'],
          '상권/편의',
          ['도로/', '지형'],
        ],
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
        layout: {
          padding: { left: 4, right: 4 },
        },
        scales: {
          r: {
            min: 0,
            max: 100,
            ticks: { stepSize: 25, display: false },
            pointLabels: {
              padding: 4,
              font: { size: 12, weight: '800' },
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
    const hasExactCoords = mapContainer.dataset.hasExactCoords === '1';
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

      function applyExactPosition(exactLat, exactLng) {
        const exactPos = new window.naver.maps.LatLng(exactLat, exactLng);
        map.setCenter(exactPos);
        marker.setPosition(exactPos);
        const landBtn = document.querySelector('.btn-naver-land');
        if (landBtn && landBtn.href && landBtn.href.includes('m.land.naver.com/map/')) {
          landBtn.href = landBtn.href.replace(
            /\/map\/[^/]+\//,
            '/map/' + exactPos.lat().toFixed(6) + ':' + exactPos.lng().toFixed(6) + ':19/'
          );
        }
      }

      if (!hasExactCoords && addr && window.naver.maps.Service && window.naver.maps.Service.geocode) {
        const geoCacheKey = 'ncp_geo:' + addr;
        let cachedCoords = null;
        try {
          const raw = window.sessionStorage.getItem(geoCacheKey);
          if (raw) cachedCoords = JSON.parse(raw);
        } catch (e) {}

        if (cachedCoords && cachedCoords.lat && cachedCoords.lng) {
          applyExactPosition(cachedCoords.lat, cachedCoords.lng);
        } else {
          window.naver.maps.Service.geocode({ query: addr }, function (status, response) {
            if (status === window.naver.maps.Service.Status.OK && response.v2 && response.v2.addresses && response.v2.addresses.length > 0) {
              const item = response.v2.addresses[0];
              const exactLat = parseFloat(item.y);
              const exactLng = parseFloat(item.x);
              applyExactPosition(exactLat, exactLng);
              try {
                window.sessionStorage.setItem(geoCacheKey, JSON.stringify({ lat: exactLat, lng: exactLng }));
              } catch (e) {}
            }
          });
        }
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
            window.dispatchEvent(new Event('resize'));
          } else {
            panoContainer.style.display = 'none';
            mapContainer.style.display = 'block';
            panoBtn.classList.remove('btn-primary');
            panoBtn.textContent = '🚶 내장 거리뷰 전환';
            window.dispatchEvent(new Event('resize'));
          }
        };
      }

      function escapeHtml(str) {
        return String(str || '')
          .replace(/&/g, '&amp;')
          .replace(/</g, '&lt;')
          .replace(/>/g, '&gt;')
          .replace(/"/g, '&quot;')
          .replace(/'/g, '&#39;');
      }

      let mapPois = [];
      const poisScript = document.getElementById('naver-map-pois-data');
      if (poisScript && poisScript.textContent) {
        try {
          mapPois = JSON.parse(poisScript.textContent) || [];
        } catch (e) {
          mapPois = [];
        }
      }

      const poiMarkers = [];
      const poiMarkerByKey = {};
      const poiInfoWindow = new window.naver.maps.InfoWindow({
        borderWidth: 0,
        backgroundColor: 'transparent',
        disableAnchor: false,
      });

      function openPoiInfoWindow(entry) {
        const poi = entry.poi;
        poiInfoWindow.setContent(
          '<div class="naver-poi-infowindow">' +
            '<div class="naver-poi-infowindow-title">' + escapeHtml(poi.icon) + ' ' + escapeHtml(poi.name) + '</div>' +
            '<div class="naver-poi-infowindow-sub">' + escapeHtml(poi.category) + ' · ' + escapeHtml(poi.dist_str) + '</div>' +
          '</div>'
        );
        poiInfoWindow.open(map, entry.marker);
      }

      mapPois.forEach(function (poi) {
        if (typeof poi.lat !== 'number' || typeof poi.lng !== 'number') return;
        const poiPos = new window.naver.maps.LatLng(poi.lat, poi.lng);
        const poiMarker = new window.naver.maps.Marker({
          position: poiPos,
          map: map,
          title: poi.name,
          zIndex: 50,
          icon: {
            content: '<div class="naver-poi-marker"><span>' + escapeHtml(poi.icon) + '</span><span>' + escapeHtml(poi.category) + '</span></div>',
          },
        });
        const entry = { poi: poi, marker: poiMarker };
        poiMarkers.push(entry);
        if (poi.key && !poiMarkerByKey[poi.key]) {
          poiMarkerByKey[poi.key] = entry;
        }
        window.naver.maps.Event.addListener(poiMarker, 'click', function () {
          openPoiInfoWindow(entry);
        });
      });

      window.naver.maps.Event.addListener(map, 'click', function () {
        poiInfoWindow.close();
      });

      const poiToggleBtn = document.getElementById('toggle-poi-markers-btn');
      let poiMarkersVisible = true;
      if (poiToggleBtn) {
        poiToggleBtn.onclick = function () {
          poiMarkersVisible = !poiMarkersVisible;
          poiMarkers.forEach(function (entry) {
            entry.marker.setMap(poiMarkersVisible ? map : null);
          });
          if (poiMarkersVisible) {
            poiToggleBtn.classList.add('btn-primary');
            poiToggleBtn.textContent = '📍 주변 시설 숨기기';
          } else {
            poiInfoWindow.close();
            poiToggleBtn.classList.remove('btn-primary');
            poiToggleBtn.textContent = '📍 주변 시설 표시';
          }
        };
      }

      const poiBadges = document.querySelectorAll('.poi-badge-strip [data-poi-key]');
      poiBadges.forEach(function (badge) {
        const key = badge.dataset.poiKey;
        const entry = key ? poiMarkerByKey[key] : null;
        if (!entry) return;
        badge.classList.add('poi-badge-clickable');
        badge.title = '지도에서 ' + entry.poi.name + ' 위치 보기';
        badge.addEventListener('click', function () {
          if (panoOn && panoBtn) {
            panoBtn.click();
          }
          if (!poiMarkersVisible && poiToggleBtn) {
            poiToggleBtn.click();
          }
          poiBadges.forEach(function (b) { b.classList.remove('poi-badge-active'); });
          badge.classList.add('poi-badge-active');
          map.panTo(entry.marker.getPosition());
          openPoiInfoWindow(entry);
        });
      });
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
    setTxt('sim-summary-pill', 'LTV ' + ltvPct + '% · 금리 ' + ratePct + '% · 취득세 ' + taxPct + '%');
  }

  // 5. 등기부 PDF 드래그 앤 드롭 이벤트 바인딩
  function initRegistryDropzone() {
    const dropzone = document.getElementById('registry-pdf-dropzone');
    const fileInput = document.getElementById('registry-pdf-input');
    const form = document.getElementById('registry-upload-form');
    if (!dropzone || !fileInput || !form) return;

    const hiddenUploadBid = document.getElementById('upload-form-bid-hidden');
    if (hiddenUploadBid) {
      hiddenUploadBid.value = getBidPriceWonFromInput();
    }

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

    // 등기부등본 열람 링크 클릭 시 도로명주소 자동 복사 + 토스트 알림
    document.querySelectorAll('.btn-iros-link').forEach(function (link) {
      link.onclick = function () {
        const addr = link.dataset.copyAddr;
        if (addr) {
          copyToClipboard(addr, '도로명주소가 복사되었습니다. 인터넷등기소에서 붙여넣기(Ctrl/Cmd+V)하세요.');
        }
      };
    });

    // 대법원 사이트 열람 링크 클릭 시 타경 뒤 사건번호 숫자만 자동 복사 + 토스트 알림
    document.querySelectorAll('.btn-court-link').forEach(function (link) {
      link.onclick = function () {
        const raw = link.dataset.copyCaseNo || '';
        const numPart = raw.includes('타경') ? raw.split('타경').pop().replace(/[^\d]/g, '') : raw.replace(/[^\d]/g, '');
        if (numPart) {
          copyToClipboard(numPart, '사건번호(' + numPart + ')가 복사되었습니다. 대법원 사건검색에 붙여넣으세요.');
        }
      };
    });

    // 배너 인라인 복사 버튼 (사건번호 / 도로명주소)
    document.querySelectorAll('.copy-inline-btn').forEach(function (btn) {
      btn.onclick = function () {
        const txt = btn.dataset.copyText;
        const label = btn.dataset.copyLabel || '텍스트';
        if (txt) {
          copyToClipboard(txt, label + '가 복사되었습니다.');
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

  function syncSidebarActiveCase(caseId) {
    if (!caseId) return;
    document.querySelectorAll('.case-card-item.active').forEach(function (el) {
      el.classList.remove('active');
    });
    const targetCard = document.querySelector('.case-card-item[data-case-id="' + caseId + '"]');
    if (targetCard) {
      targetCard.classList.add('active');
      const group = targetCard.closest('.case-group');
      if (group && !group.classList.contains('is-open')) {
        group.classList.add('is-open');
        const headerBtn = group.querySelector('.case-group-header');
        if (headerBtn) headerBtn.setAttribute('aria-expanded', 'true');
      }
    }
  }
  window.syncSidebarActiveCase = syncSidebarActiveCase;

  document.addEventListener('DOMContentLoaded', function () {
    syncStickyHeaderOffset();
    initSidebarAndMobileFilterToggle();
    initReportComponents();

    document.body.addEventListener('click', function (e) {
      const groupHeader = e.target.closest('.case-group-header');
      if (groupHeader) {
        const group = groupHeader.closest('.case-group');
        if (group) {
          const opened = group.classList.toggle('is-open');
          groupHeader.setAttribute('aria-expanded', opened ? 'true' : 'false');
        }
        return;
      }

      const sibBtn = e.target.closest('.sibling-nav-btn');
      if (sibBtn && sibBtn.dataset.switchCaseId) {
        syncSidebarActiveCase(sibBtn.dataset.switchCaseId);
        return;
      }

      const card = e.target.closest('.case-card-item');
      if (card) {
        document.querySelectorAll('.case-card-item.active').forEach(function (el) {
          el.classList.remove('active');
        });
        card.classList.add('active');
        if (isDrawerViewport()) {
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

    const scrollTopBtn = document.getElementById('scroll-top-btn');
    if (scrollTopBtn) {
      const toggleScrollBtn = function () {
        if (window.scrollY > 360) {
          scrollTopBtn.classList.add('is-visible');
        } else {
          scrollTopBtn.classList.remove('is-visible');
        }
      };
      window.addEventListener('scroll', toggleScrollBtn, { passive: true });
      toggleScrollBtn();
      scrollTopBtn.addEventListener('click', function () {
        window.scrollTo({ top: 0, behavior: 'smooth' });
      });
    }

    let skipNextReportScrollTop = false;

    document.body.addEventListener('courtOriginalSynced', function (evt) {
      const detail = evt.detail || {};
      const reportSheet = document.querySelector('#report-detail-container .report-sheet[data-case-id]');
      if (!reportSheet || !detail.caseId || !detail.reportUrl) return;
      if (String(reportSheet.dataset.caseId) !== String(detail.caseId)) return;
      if (window.htmx) {
        skipNextReportScrollTop = true;
        window.htmx.ajax('GET', detail.reportUrl, {
          target: '#report-detail-container',
          swap: 'innerHTML',
        });
      }
    });

    document.body.addEventListener('htmx:afterSwap', function (evt) {
      const targetId = evt.detail && evt.detail.target ? evt.detail.target.id : '';
      if (targetId === 'master-case-list-container') {
        const countEl = document.querySelector('#master-case-list-container .sidebar-list-header strong');
        if (countEl) {
          const countText = countEl.textContent.trim();
          const bottomCountEl = document.querySelector('#mobile-bottom-list-btn .mobile-bottom-count');
          const filterCountEl = document.getElementById('mobile-filter-count');
          if (bottomCountEl) bottomCountEl.textContent = countText;
          if (filterCountEl) filterCountEl.textContent = countText;
        }
      } else if (targetId === 'report-detail-container') {
        initReportComponents();
        if (skipNextReportScrollTop) {
          skipNextReportScrollTop = false;
        } else {
          window.scrollTo({ top: 0, behavior: 'smooth' });
        }
      } else if (targetId === 'dividend-result-container') {
        recalculateRoi();
      } else if (targetId === 'registry-and-dividend-wrapper') {
        initRegistryDropzone();
        recalculateRoi();
        const wrapper = document.getElementById('registry-and-dividend-wrapper');
        if (wrapper) {
          wrapper.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      }
    });
  });
})();
