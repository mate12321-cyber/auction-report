(function () {
  'use strict';

  const PDFJS_CDN = 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js';
  const PDFJS_WORKER_CDN = 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js';

  let pdfjsLoadPromise = null;
  let modalEl = null;
  let titleEl = null;
  let pageInfoEl = null;
  let zoomInfoEl = null;
  let bodyEl = null;
  let pagesContainerEl = null;
  let statusEl = null;

  let currentPdfDoc = null;
  let currentScale = 1;
  let fitMode = 'width'; // 'width' | 'custom'
  let currentUrl = '';
  let currentTitle = '';
  let pageObserver = null;
  let renderTasks = new Map();
  let renderedPages = new Set();
  let openSessionId = 0;
  let globalListenersBound = false;

  function loadPdfJs() {
    if (window.pdfjsLib) {
      window.pdfjsLib.GlobalWorkerOptions.workerSrc = PDFJS_WORKER_CDN;
      return Promise.resolve(window.pdfjsLib);
    }
    if (pdfjsLoadPromise) {
      return pdfjsLoadPromise;
    }
    pdfjsLoadPromise = new Promise(function (resolve, reject) {
      const script = document.createElement('script');
      script.src = PDFJS_CDN;
      script.async = true;
      script.onload = function () {
        if (window.pdfjsLib) {
          window.pdfjsLib.GlobalWorkerOptions.workerSrc = PDFJS_WORKER_CDN;
          resolve(window.pdfjsLib);
        } else {
          reject(new Error('PDF.js 라이브러리를 초기화하지 못했습니다.'));
        }
      };
      script.onerror = function () {
        pdfjsLoadPromise = null;
        reject(new Error('PDF.js 스크립트를 불러오지 못했습니다. 네트워크 연결을 확인해 주세요.'));
      };
      document.head.appendChild(script);
    });
    return pdfjsLoadPromise;
  }

  function ensureModalDom() {
    if (modalEl && document.body.contains(modalEl)) return modalEl;

    modalEl = document.createElement('div');
    modalEl.id = 'pdf-viewer-modal';
    modalEl.className = 'pdf-viewer-modal no-print';
    modalEl.setAttribute('role', 'dialog');
    modalEl.setAttribute('aria-modal', 'true');
    modalEl.setAttribute('aria-labelledby', 'pdf-viewer-title');
    modalEl.hidden = true;

    modalEl.innerHTML = [
      '<div class="pdf-viewer-backdrop" data-pdf-close="true"></div>',
      '<div class="pdf-viewer-shell">',
      '  <header class="pdf-viewer-toolbar">',
      '    <div class="pdf-viewer-title-wrap">',
      '      <span id="pdf-viewer-title" class="pdf-viewer-title">문서 뷰어</span>',
      '      <span id="pdf-viewer-page-info" class="pdf-viewer-page-info">- / -</span>',
      '    </div>',
      '    <div class="pdf-viewer-controls">',
      '      <button type="button" class="pdf-tool-btn" data-pdf-action="zoom-out" aria-label="축소" title="축소">−</button>',
      '      <span id="pdf-viewer-zoom-info" class="pdf-zoom-info">맞춤</span>',
      '      <button type="button" class="pdf-tool-btn" data-pdf-action="zoom-in" aria-label="확대" title="확대">+</button>',
      '      <button type="button" class="pdf-tool-btn pdf-tool-btn-text" data-pdf-action="fit-width" title="화면 너비에 맞춤">맞춤</button>',
      '      <button type="button" class="pdf-tool-btn pdf-tool-close" data-pdf-close="true" aria-label="닫기" title="닫기">✕</button>',
      '    </div>',
      '  </header>',
      '  <div id="pdf-viewer-body" class="pdf-viewer-body">',
      '    <div id="pdf-viewer-status" class="pdf-viewer-status" hidden></div>',
      '    <div id="pdf-viewer-pages" class="pdf-viewer-pages"></div>',
      '  </div>',
      '</div>',
    ].join('');

    document.body.appendChild(modalEl);

    titleEl = document.getElementById('pdf-viewer-title');
    pageInfoEl = document.getElementById('pdf-viewer-page-info');
    zoomInfoEl = document.getElementById('pdf-viewer-zoom-info');
    bodyEl = document.getElementById('pdf-viewer-body');
    pagesContainerEl = document.getElementById('pdf-viewer-pages');
    statusEl = document.getElementById('pdf-viewer-status');

    modalEl.addEventListener('click', function (e) {
      if (e.target.closest('[data-pdf-close="true"]')) {
        closeViewer();
        return;
      }
      const actionBtn = e.target.closest('[data-pdf-action]');
      if (!actionBtn) return;
      const action = actionBtn.dataset.pdfAction;
      if (action === 'zoom-in') {
        changeZoom(0.25);
      } else if (action === 'zoom-out') {
        changeZoom(-0.25);
      } else if (action === 'fit-width') {
        fitToWidthAndRerender();
      } else if (action === 'retry') {
        openPdfViewer(currentUrl, currentTitle);
      }
    });

    bodyEl.addEventListener('scroll', updateActivePageIndicator, { passive: true });

    if (!globalListenersBound) {
      globalListenersBound = true;

      window.addEventListener('resize', function () {
        if (modalEl && !modalEl.hidden && currentPdfDoc && fitMode === 'width') {
          fitToWidthAndRerender();
        }
      });

      document.addEventListener('keydown', function (e) {
        if (!modalEl || modalEl.hidden) return;
        if (e.key === 'Escape') {
          e.preventDefault();
          closeViewer();
        } else if (e.key === '+' || e.key === '=') {
          e.preventDefault();
          changeZoom(0.25);
        } else if (e.key === '-') {
          e.preventDefault();
          changeZoom(-0.25);
        }
      });
    }

    return modalEl;
  }

  function showStatus(html, isError) {
    if (!statusEl) return;
    statusEl.innerHTML = html;
    statusEl.className = 'pdf-viewer-status' + (isError ? ' is-error' : '');
    statusEl.hidden = false;
  }

  function hideStatus() {
    if (!statusEl) return;
    statusEl.hidden = true;
    statusEl.innerHTML = '';
  }

  function cancelAllRenderTasks() {
    renderTasks.forEach(function (task) {
      try {
        task.cancel();
      } catch (e) {
        // ignore
      }
    });
    renderTasks.clear();
  }

  function cleanupObserver() {
    if (pageObserver) {
      pageObserver.disconnect();
      pageObserver = null;
    }
  }

  function closeViewerInternal() {
    openSessionId += 1;
    cleanupObserver();
    cancelAllRenderTasks();
    renderedPages.clear();

    if (currentPdfDoc) {
      try {
        currentPdfDoc.destroy();
      } catch (e) {
        // ignore
      }
      currentPdfDoc = null;
    }

    if (pagesContainerEl) {
      pagesContainerEl.innerHTML = '';
    }
    hideStatus();

    if (modalEl) {
      modalEl.hidden = true;
      document.body.classList.remove('pdf-viewer-open');
    }
  }

  function closeViewer() {
    closeViewerInternal();
  }

  function updateZoomLabel() {
    if (!zoomInfoEl) return;
    if (fitMode === 'width') {
      zoomInfoEl.textContent = '맞춤';
    } else {
      zoomInfoEl.textContent = Math.round(currentScale * 100) + '%';
    }
  }

  function updateActivePageIndicator() {
    if (!currentPdfDoc || !bodyEl || !pagesContainerEl || !pageInfoEl) return;
    const slots = pagesContainerEl.querySelectorAll('.pdf-page-slot');
    if (!slots.length) return;

    const bodyRect = bodyEl.getBoundingClientRect();
    const centerLine = bodyRect.top + bodyRect.height * 0.4;
    let activePage = 1;
    let minDistance = Infinity;

    slots.forEach(function (slot) {
      const rect = slot.getBoundingClientRect();
      const slotCenter = rect.top + rect.height / 2;
      const dist = Math.abs(slotCenter - centerLine);
      if (dist < minDistance) {
        minDistance = dist;
        activePage = Number(slot.dataset.pageNum) || 1;
      }
    });

    pageInfoEl.textContent = activePage + ' / ' + currentPdfDoc.numPages;
  }

  function computeFitWidthScale(pageViewport) {
    if (!bodyEl) return 1;
    const padding = window.innerWidth <= 640 ? 20 : 48;
    const availableWidth = Math.max(260, bodyEl.clientWidth - padding);
    const maxDesktopWidth = 920;
    const targetWidth = Math.min(availableWidth, maxDesktopWidth);
    return targetWidth / pageViewport.width;
  }

  function renderPageSlot(slot, sessionId) {
    if (!currentPdfDoc || sessionId !== openSessionId) return;
    const pageNum = Number(slot.dataset.pageNum);
    if (!pageNum || renderedPages.has(pageNum)) return;

    renderedPages.add(pageNum);

    currentPdfDoc.getPage(pageNum).then(function (page) {
      if (sessionId !== openSessionId || !currentPdfDoc) return;

      const viewport = page.getViewport({ scale: currentScale });
      const outputScale = Math.min(window.devicePixelRatio || 1, 2.5);

      const canvas = document.createElement('canvas');
      canvas.className = 'pdf-page-canvas';
      canvas.width = Math.floor(viewport.width * outputScale);
      canvas.height = Math.floor(viewport.height * outputScale);
      canvas.style.width = Math.floor(viewport.width) + 'px';
      canvas.style.height = Math.floor(viewport.height) + 'px';

      slot.style.width = Math.floor(viewport.width) + 'px';
      slot.style.height = Math.floor(viewport.height) + 'px';
      slot.innerHTML = '';
      slot.appendChild(canvas);

      const ctx = canvas.getContext('2d', { alpha: false });
      const transform = outputScale !== 1 ? [outputScale, 0, 0, outputScale, 0, 0] : null;

      const renderTask = page.render({
        canvasContext: ctx,
        transform: transform,
        viewport: viewport,
      });
      renderTasks.set(pageNum, renderTask);

      renderTask.promise
        .then(function () {
          renderTasks.delete(pageNum);
        })
        .catch(function (err) {
          renderTasks.delete(pageNum);
          if (err && err.name === 'RenderingCancelledException') {
            renderedPages.delete(pageNum);
          }
        });
    }).catch(function () {
      renderedPages.delete(pageNum);
    });
  }

  function buildPageSlots(sessionId) {
    if (!currentPdfDoc || !pagesContainerEl || sessionId !== openSessionId) return;

    cleanupObserver();
    cancelAllRenderTasks();
    renderedPages.clear();
    pagesContainerEl.innerHTML = '';

    currentPdfDoc.getPage(1).then(function (firstPage) {
      if (sessionId !== openSessionId || !currentPdfDoc) return;

      const baseViewport = firstPage.getViewport({ scale: 1 });
      if (fitMode === 'width') {
        currentScale = computeFitWidthScale(baseViewport);
      }
      updateZoomLabel();

      const scaledViewport = firstPage.getViewport({ scale: currentScale });
      const defaultW = Math.floor(scaledViewport.width);
      const defaultH = Math.floor(scaledViewport.height);

      const fragment = document.createDocumentFragment();
      for (let i = 1; i <= currentPdfDoc.numPages; i += 1) {
        const slot = document.createElement('div');
        slot.className = 'pdf-page-slot';
        slot.dataset.pageNum = String(i);
        slot.style.width = defaultW + 'px';
        slot.style.height = defaultH + 'px';
        slot.innerHTML = '<div class="pdf-page-placeholder">' + i + '페이지 불러오는 중…</div>';
        fragment.appendChild(slot);
      }
      pagesContainerEl.appendChild(fragment);

      pageInfoEl.textContent = '1 / ' + currentPdfDoc.numPages;

      if ('IntersectionObserver' in window) {
        pageObserver = new IntersectionObserver(
          function (entries) {
            entries.forEach(function (entry) {
              if (entry.isIntersecting) {
                renderPageSlot(entry.target, sessionId);
              }
            });
          },
          {
            root: bodyEl,
            rootMargin: '450px 0px',
            threshold: 0.01,
          }
        );

        pagesContainerEl.querySelectorAll('.pdf-page-slot').forEach(function (slot) {
          pageObserver.observe(slot);
        });
      } else {
        pagesContainerEl.querySelectorAll('.pdf-page-slot').forEach(function (slot) {
          renderPageSlot(slot, sessionId);
        });
      }
    });
  }

  function changeZoom(delta) {
    if (!currentPdfDoc) return;
    fitMode = 'custom';
    currentScale = Math.min(3.0, Math.max(0.5, Number((currentScale + delta).toFixed(2))));
    buildPageSlots(openSessionId);
  }

  function fitToWidthAndRerender() {
    if (!currentPdfDoc) return;
    fitMode = 'width';
    buildPageSlots(openSessionId);
  }

  function openPdfViewer(url, title) {
    if (!url) return;

    ensureModalDom();
    closeViewerInternal();

    const sessionId = openSessionId;
    currentUrl = url;
    currentTitle = title || '문서 뷰어';
    fitMode = 'width';
    currentScale = 1;

    titleEl.textContent = currentTitle;
    pageInfoEl.textContent = '- / -';
    updateZoomLabel();

    modalEl.hidden = false;
    document.body.classList.add('pdf-viewer-open');
    if (bodyEl) bodyEl.scrollTop = 0;

    showStatus(
      '<div class="pdf-spinner" aria-hidden="true"></div><div>문서를 불러오는 중입니다…</div>',
      false
    );

    Promise.all([
      loadPdfJs(),
      fetch(url, { credentials: 'same-origin' }).then(function (resp) {
        if (!resp.ok) {
          throw new Error('문서를 불러오지 못했습니다. (HTTP ' + resp.status + ')');
        }
        return resp.arrayBuffer();
      }),
    ])
      .then(function (results) {
        if (sessionId !== openSessionId) return;
        const pdfjsLib = results[0];
        const buffer = results[1];

        return pdfjsLib.getDocument({ data: buffer }).promise;
      })
      .then(function (pdfDoc) {
        if (!pdfDoc || sessionId !== openSessionId) return;
        currentPdfDoc = pdfDoc;
        hideStatus();
        buildPageSlots(sessionId);
      })
      .catch(function (err) {
        if (sessionId !== openSessionId) return;
        const message = err && err.message ? err.message : 'PDF 문서를 표시할 수 없습니다.';
        showStatus(
          '<div class="pdf-error-msg">' +
            message +
            '</div><button type="button" class="btn btn-primary" data-pdf-action="retry">다시 시도</button>',
          true
        );
      });
  }

  document.addEventListener('DOMContentLoaded', function () {
    document.body.addEventListener('click', function (e) {
      const trigger = e.target.closest('[data-pdf-viewer="true"]');
      if (!trigger) return;

      e.preventDefault();
      const url = trigger.getAttribute('href') || trigger.dataset.pdfUrl;
      const title = trigger.dataset.pdfTitle || trigger.textContent.trim();
      openPdfViewer(url, title);
    });
  });

  window.AuctionPdfViewer = {
    open: openPdfViewer,
    close: closeViewer,
  };
})();
