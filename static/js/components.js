(function () {
  /* ==========================================================================
     1. 50대 친화형 커스텀 드롭다운 (CustomSelect)
        - 행 높이 48~52px, 선택 항목 '✔' 체크 + 파란 하이라이트
        - 키보드(↑/↓/Enter/Escape) 접근성 지원
        - 모바일(<=768px)에서는 화면 하단 바텀시트 + 반투명 배경 딤으로 동작
     ========================================================================== */
  let selectBackdrop = null;
  let openSelectWrapper = null;

  function ensureSelectBackdrop() {
    if (selectBackdrop) return selectBackdrop;
    selectBackdrop = document.createElement('div');
    selectBackdrop.className = 'c-select-backdrop';
    selectBackdrop.addEventListener('click', closeAllCustomSelects);
    document.body.appendChild(selectBackdrop);
    return selectBackdrop;
  }

  function closeAllCustomSelects() {
    if (openSelectWrapper) {
      openSelectWrapper.classList.remove('is-open');
      const trig = openSelectWrapper.querySelector('.c-select-trigger');
      if (trig) trig.setAttribute('aria-expanded', 'false');
      const openMenu = openSelectWrapper.querySelector('.c-select-menu');
      if (openMenu) {
        openMenu.style.top = '';
        openMenu.style.bottom = '';
        openMenu.style.maxHeight = '';
      }
      openSelectWrapper = null;
    }
    if (selectBackdrop) {
      selectBackdrop.classList.remove('is-visible');
    }
  }

  function syncCustomSelectFromNative(selectEl) {
    const wrapper = selectEl._customWrapper;
    if (!wrapper) return;
    const labelEl = wrapper.querySelector('.c-select-label');
    const selectedOpt = selectEl.options[selectEl.selectedIndex] || selectEl.options[0];
    if (labelEl && selectedOpt) {
      labelEl.textContent = selectedOpt.textContent.trim();
    }
    if (selectEl.value && selectEl.value !== '') {
      wrapper.classList.add('has-active-filter');
    } else {
      wrapper.classList.remove('has-active-filter');
    }

    wrapper.querySelectorAll('.c-select-option').forEach(function (btn) {
      const matched = btn.dataset.value === selectEl.value;
      btn.classList.toggle('is-selected', matched);
      btn.setAttribute('aria-selected', matched ? 'true' : 'false');
    });
  }

  function enhanceNativeSelect(selectEl) {
    if (!selectEl || selectEl.dataset.customEnhanced === '1') return;
    selectEl.dataset.customEnhanced = '1';
    selectEl.classList.add('c-select-native-hidden');

    const wrapper = document.createElement('div');
    wrapper.className = 'c-select';
    if (selectEl.name === 'lawd_cd') {
      wrapper.classList.add('c-select-wide');
    }

    const ariaTitle = selectEl.getAttribute('aria-label') || '항목 선택';

    const trigger = document.createElement('button');
    trigger.type = 'button';
    trigger.className = 'c-select-trigger';
    trigger.setAttribute('aria-haspopup', 'listbox');
    trigger.setAttribute('aria-expanded', 'false');
    trigger.setAttribute('aria-label', ariaTitle);

    const labelSpan = document.createElement('span');
    labelSpan.className = 'c-select-label';

    const arrowSpan = document.createElement('span');
    arrowSpan.className = 'c-select-arrow';
    arrowSpan.setAttribute('aria-hidden', 'true');
    arrowSpan.textContent = '▼';

    trigger.appendChild(labelSpan);
    trigger.appendChild(arrowSpan);

    const menu = document.createElement('div');
    menu.className = 'c-select-menu';
    menu.setAttribute('role', 'listbox');
    menu.setAttribute('aria-label', ariaTitle);

    // 모바일 바텀시트 헤더
    const mobileHeader = document.createElement('div');
    mobileHeader.className = 'c-select-mobile-header';
    const mobileTitle = document.createElement('span');
    mobileTitle.className = 'c-select-mobile-title';
    mobileTitle.textContent = ariaTitle;
    const mobileClose = document.createElement('button');
    mobileClose.type = 'button';
    mobileClose.className = 'c-select-mobile-close';
    mobileClose.textContent = '닫기 ✕';
    mobileClose.addEventListener('click', function (e) {
      e.stopPropagation();
      closeAllCustomSelects();
    });
    mobileHeader.appendChild(mobileTitle);
    mobileHeader.appendChild(mobileClose);
    menu.appendChild(mobileHeader);

    Array.from(selectEl.options).forEach(function (opt) {
      const optBtn = document.createElement('button');
      optBtn.type = 'button';
      optBtn.className = 'c-select-option';
      optBtn.setAttribute('role', 'option');
      optBtn.dataset.value = opt.value;

      const textSpan = document.createElement('span');
      textSpan.textContent = opt.textContent.trim();

      const checkSpan = document.createElement('span');
      checkSpan.className = 'c-select-check';
      checkSpan.setAttribute('aria-hidden', 'true');
      checkSpan.textContent = '✔';

      optBtn.appendChild(textSpan);
      optBtn.appendChild(checkSpan);

      optBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        selectEl.value = opt.value;
        syncCustomSelectFromNative(selectEl);
        closeAllCustomSelects();
        selectEl.dispatchEvent(new Event('change', { bubbles: true }));
        trigger.focus();
      });

      menu.appendChild(optBtn);
    });

    trigger.addEventListener('click', function (e) {
      e.stopPropagation();
      const willOpen = !wrapper.classList.contains('is-open');
      closeAllCustomSelects();
      if (willOpen) {
        wrapper.classList.add('is-open');
        trigger.setAttribute('aria-expanded', 'true');
        openSelectWrapper = wrapper;
        const inMobileFilterSheet = Boolean(wrapper.closest('.filter-bar.is-open, .filter-bar.mobile-open'));
        if (window.innerWidth <= 768 && !inMobileFilterSheet) {
          ensureSelectBackdrop().classList.add('is-visible');
        }
        if (inMobileFilterSheet) {
          const rect = trigger.getBoundingClientRect();
          const spaceBelow = window.innerHeight - rect.bottom - 12;
          const spaceAbove = rect.top - 12;
          if (spaceBelow < 150 && spaceAbove > spaceBelow) {
            menu.style.top = 'auto';
            menu.style.bottom = 'calc(100% + 4px)';
            menu.style.maxHeight = Math.max(120, Math.min(240, Math.floor(spaceAbove))) + 'px';
          } else {
            menu.style.top = 'calc(100% + 4px)';
            menu.style.bottom = 'auto';
            menu.style.maxHeight = Math.max(110, Math.min(240, Math.floor(spaceBelow))) + 'px';
          }
        }
        const selectedBtn = menu.querySelector('.c-select-option.is-selected');
        if (selectedBtn) {
          selectedBtn.scrollIntoView({ block: 'nearest' });
        }
      }
    });

    // 키보드 방향키 조작 지원
    trigger.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        const opts = Array.from(selectEl.options);
        if (!opts.length) return;
        const delta = e.key === 'ArrowDown' ? 1 : -1;
        const nextIdx = Math.max(0, Math.min(opts.length - 1, selectEl.selectedIndex + delta));
        selectEl.selectedIndex = nextIdx;
        syncCustomSelectFromNative(selectEl);
        selectEl.dispatchEvent(new Event('change', { bubbles: true }));
      }
    });

    selectEl.parentNode.insertBefore(wrapper, selectEl);
    wrapper.appendChild(trigger);
    wrapper.appendChild(menu);
    wrapper.appendChild(selectEl);

    selectEl._customWrapper = wrapper;
    syncCustomSelectFromNative(selectEl);

    // 폼 reset 시 커스텀 라벨도 즉시 동기화
    if (selectEl.form && !selectEl.form._customResetBound) {
      selectEl.form._customResetBound = true;
      selectEl.form.addEventListener('reset', function () {
        setTimeout(function () {
          selectEl.form.querySelectorAll('select').forEach(syncCustomSelectFromNative);
        }, 10);
      });
    }
  }

  window.syncCustomSelect = syncCustomSelectFromNative;

  function initCustomSelects(root = document) {
    root.querySelectorAll('select.custom-select, form.filter-bar select').forEach(enhanceNativeSelect);
  }

  /* ==========================================================================
     2. 50대 친화형 커스텀 툴팁 (CustomTooltip)
        - 마우스 호버 시 즉시 열리고, 클릭(터치) 시 고정(Pin)되어 여유 있게 읽음
        - 화면 좌우·상하 가장자리 잘림 자동 방지(Viewport Auto-Flip)
     ========================================================================== */
  let tooltipEl = null;
  let activeTipTrigger = null;
  let isTooltipPinned = false;
  let hoverHideTimer = null;

  function ensureTooltipPopover() {
    if (tooltipEl) return tooltipEl;
    tooltipEl = document.createElement('div');
    tooltipEl.className = 'c-tooltip-popover';
    tooltipEl.setAttribute('role', 'tooltip');
    tooltipEl.innerHTML =
      '<div class="c-tooltip-header">' +
        '<span class="c-tooltip-title"></span>' +
        '<button type="button" class="c-tooltip-close" aria-label="도움말 닫기">닫기 ✕</button>' +
      '</div>' +
      '<div class="c-tooltip-body"></div>' +
      '<div class="c-tooltip-hint"></div>';

    tooltipEl.querySelector('.c-tooltip-close').addEventListener('click', function (e) {
      e.stopPropagation();
      hideTooltip(true);
    });

    tooltipEl.addEventListener('mouseenter', function () {
      if (hoverHideTimer) clearTimeout(hoverHideTimer);
    });

    tooltipEl.addEventListener('mouseleave', function () {
      if (!isTooltipPinned) {
        scheduleHideTooltip();
      }
    });

    document.body.appendChild(tooltipEl);
    return tooltipEl;
  }

  function positionTooltip(triggerEl) {
    if (!tooltipEl || !triggerEl) return;
    const rect = triggerEl.getBoundingClientRect();
    const popRect = tooltipEl.getBoundingClientRect();
    const margin = 12;

    let top = rect.bottom + 8;
    if (top + popRect.height > window.innerHeight - margin) {
      top = Math.max(margin, rect.top - popRect.height - 8);
    }

    let left = rect.left + (rect.width / 2) - (popRect.width / 2);
    left = Math.max(margin, Math.min(window.innerWidth - popRect.width - margin, left));

    tooltipEl.style.top = Math.round(top) + 'px';
    tooltipEl.style.left = Math.round(left) + 'px';
  }

  function showTooltip(triggerEl, pin = false) {
    if (hoverHideTimer) clearTimeout(hoverHideTimer);
    const bodyText = triggerEl.dataset.tooltip || '';
    if (!bodyText) return;
    const titleText = triggerEl.dataset.tooltipTitle || '용어 도움말';

    const pop = ensureTooltipPopover();
    if (activeTipTrigger && activeTipTrigger !== triggerEl) {
      activeTipTrigger.classList.remove('is-pinned');
    }

    activeTipTrigger = triggerEl;
    isTooltipPinned = pin;
    triggerEl.classList.toggle('is-pinned', pin);

    pop.querySelector('.c-tooltip-title').textContent = '💡 ' + titleText;
    pop.querySelector('.c-tooltip-body').textContent = bodyText;
    pop.querySelector('.c-tooltip-hint').textContent = pin
      ? '고정됨 · 바깥 화면이나 [닫기 ✕]를 누르면 닫힙니다.'
      : '클릭(터치)하면 말풍선이 화면에 고정됩니다.';

    pop.classList.add('is-visible');
    positionTooltip(triggerEl);
  }

  function scheduleHideTooltip() {
    if (hoverHideTimer) clearTimeout(hoverHideTimer);
    hoverHideTimer = setTimeout(function () {
      if (!isTooltipPinned) {
        hideTooltip(false);
      }
    }, 180);
  }

  function hideTooltip(forceUnpin = false) {
    if (isTooltipPinned && !forceUnpin) return;
    if (hoverHideTimer) clearTimeout(hoverHideTimer);
    if (tooltipEl) {
      tooltipEl.classList.remove('is-visible');
    }
    if (activeTipTrigger) {
      activeTipTrigger.classList.remove('is-pinned');
      activeTipTrigger = null;
    }
    isTooltipPinned = false;
  }

  function bindTooltipTriggers(root = document) {
    // 남은 네이티브 title 속성이 있으면 커스텀 data-tooltip으로 자동 승격해 작은 기본 툴팁 노출을 제거
    root.querySelectorAll('[title]').forEach(function (el) {
      const nativeTitle = el.getAttribute('title');
      if (nativeTitle && !el.dataset.tooltip) {
        el.dataset.tooltip = nativeTitle;
        el.dataset.tooltipTitle = el.getAttribute('aria-label') || '안내';
      }
      el.removeAttribute('title');
    });

    root.querySelectorAll('[data-tooltip]').forEach(function (el) {
      if (el.dataset.tipBound === '1') return;
      el.dataset.tipBound = '1';

      el.addEventListener('mouseenter', function () {
        if (window.innerWidth > 768 && !isTooltipPinned) {
          showTooltip(el, false);
        }
      });

      el.addEventListener('mouseleave', function () {
        if (!isTooltipPinned) {
          scheduleHideTooltip();
        }
      });

      el.addEventListener('focus', function () {
        if (!isTooltipPinned) {
          showTooltip(el, false);
        }
      });

      el.addEventListener('blur', function () {
        if (!isTooltipPinned) {
          scheduleHideTooltip();
        }
      });

      // '?' 도움말 전용 버튼(.c-tip-btn)은 클릭/터치 시 고정 토글
      if (el.classList.contains('c-tip-btn')) {
        el.addEventListener('click', function (e) {
          e.preventDefault();
          e.stopPropagation();
          if (activeTipTrigger === el && isTooltipPinned) {
            hideTooltip(true);
          } else {
            showTooltip(el, true);
          }
        });
      }
    });
  }

  function initAllCustomUI(root = document) {
    initCustomSelects(root);
    bindTooltipTriggers(root);
  }

  document.addEventListener('DOMContentLoaded', function () {
    initAllCustomUI(document);

    // 바깥 영역 클릭 또는 ESC 입력 시 열린 드롭다운 및 고정 툴팁 닫기
    document.addEventListener('click', function (e) {
      if (openSelectWrapper && !openSelectWrapper.contains(e.target)) {
        closeAllCustomSelects();
      }
      if (tooltipEl && tooltipEl.classList.contains('is-visible')) {
        const clickedTipBtn = e.target.closest('[data-tooltip]');
        if (!tooltipEl.contains(e.target) && !clickedTipBtn) {
          hideTooltip(true);
        }
      }
    });

    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') {
        closeAllCustomSelects();
        hideTooltip(true);
      }
    });

    window.addEventListener('scroll', function () {
      if (tooltipEl && tooltipEl.classList.contains('is-visible') && activeTipTrigger) {
        positionTooltip(activeTipTrigger);
      }
    }, { passive: true });

    window.addEventListener('resize', function () {
      if (tooltipEl && tooltipEl.classList.contains('is-visible') && activeTipTrigger) {
        positionTooltip(activeTipTrigger);
      }
    });

    // HTMX 부분 갱신 후에도 새 DOM 안의 드롭다운/툴팁 자동 활성화
    document.body.addEventListener('htmx:afterSwap', function (evt) {
      hideTooltip(true);
      if (evt.detail && evt.detail.target) {
        initAllCustomUI(evt.detail.target);
      }
    });
  });

  window.AuctionCustomUI = {
    initAll: initAllCustomUI,
    syncSelect: syncCustomSelectFromNative,
    hideTooltip: function () { hideTooltip(true); },
  };
})();
