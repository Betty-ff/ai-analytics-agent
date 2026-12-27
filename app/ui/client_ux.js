() => {
  if (window.__agyUxBooted) { return; }
  window.__agyUxBooted = true;

  function getDrawerParts() {
    var nav = document.querySelector('.nav-col');
    var backdrop = document.getElementById('agy-nav-backdrop');
    if (!backdrop && nav) {
      backdrop = document.createElement('div');
      backdrop.id = 'agy-nav-backdrop';
      backdrop.className = 'nav-backdrop';
      backdrop.setAttribute('aria-hidden', 'true');
      document.body.appendChild(backdrop);
    }
    return { nav: nav, backdrop: backdrop };
  }

  function setDrawerOpen(open) {
    var parts = getDrawerParts();
    if (!parts.nav) { return; }
    parts.nav.classList.toggle('drawer-open', !!open);
    if (parts.backdrop) {
      parts.backdrop.classList.toggle('is-open', !!open);
    }
    var toggleBtn = document.querySelector('[data-agy-nav-toggle]');
    if (toggleBtn) {
      toggleBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
    }
    document.body.style.overflow = open ? 'hidden' : '';
  }

  /* ── 聊天气泡：表格自动包横向滚动层 & 滚底 ── */
  function enhanceChatView() {
    var bodies = document.querySelectorAll('.chat-body');
    bodies.forEach(function (body) {
      body.querySelectorAll('.msg table').forEach(function (tbl) {
        if (tbl.parentElement && tbl.parentElement.classList.contains('table-scroll')) {
          return;
        }
        var wrap = document.createElement('div');
        wrap.className = 'table-scroll';
        tbl.parentNode.insertBefore(wrap, tbl);
        wrap.appendChild(tbl);
      });
      body.scrollTop = body.scrollHeight;
    });
  }

  function injectChatLoading(questionText) {
    var body = document.querySelector('.chat-body');
    if (!body || body.querySelector('.bubble.is-loading')) { return; }
    if (questionText && questionText.trim()) {
      var userRow = document.createElement('div');
      userRow.className = 'bubble user is-optimistic';
      userRow.innerHTML = '<div class="avatar">我</div><div class="msg"></div>';
      userRow.querySelector('.msg').textContent = questionText.trim();
      body.appendChild(userRow);
    }
    var loadingRow = document.createElement('div');
    loadingRow.className = 'bubble bot is-loading';
    loadingRow.innerHTML =
      '<div class="avatar">AI</div>' +
      '<div class="msg"><span class="loading-spinner" aria-hidden="true"></span>' +
      '<span>正在查询并分析当前数据集，请稍候…</span></div>';
    body.appendChild(loadingRow);
    body.scrollTop = body.scrollHeight;
  }

  /* ── 快捷提问关键词过滤 ── */
  function filterQuickPrompts(query) {
    var q = (query || '').trim().toLowerCase();
    var btns = document.querySelectorAll('.chat-side button.quick-btn');
    var shown = 0;
    btns.forEach(function (btn) {
      var text = (btn.textContent || '').trim().toLowerCase();
      var match = !q || text.indexOf(q) !== -1;
      btn.classList.toggle('is-filtered-out', !match);
      if (match) { shown += 1; }
    });
    var clearBtn = document.querySelector('[data-agy-prompt-clear]');
    if (clearBtn) { clearBtn.style.display = q ? 'inline-flex' : 'none'; }
    var emptyEl = document.querySelector('[data-agy-prompt-empty]');
    if (emptyEl) { emptyEl.style.display = shown === 0 ? 'block' : 'none'; }
  }

  /* ── 报告预览目录跳转与移动端折叠 ── */
  function handleTocClick(link) {
    var targetId = link.getAttribute('data-toc-target');
    if (!targetId) { return; }
    var container = link.closest('.report-preview') || document;
    var target = container.querySelector('#' + targetId);
    if (target) {
      target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
    var toc = link.closest('.rpt-toc');
    if (toc) {
      toc.querySelectorAll('.rpt-toc-link').forEach(function (el) {
        el.classList.toggle('is-active', el === link);
      });
      if (window.innerWidth <= 768) {
        toc.classList.remove('is-open');
        var tBtn = toc.querySelector('[data-rpt-toc-toggle]');
        if (tBtn) { tBtn.setAttribute('aria-expanded', 'false'); }
      }
    }
  }

  /* ── 全局事件委托 ── */
  document.addEventListener('click', function (e) {
    var target = e.target;
    if (!target || !target.closest) { return; }

    var toggle = target.closest('[data-agy-nav-toggle]');
    if (toggle) {
      var nav = document.querySelector('.nav-col');
      setDrawerOpen(!(nav && nav.classList.contains('drawer-open')));
      return;
    }

    if (target.closest('[data-agy-nav-close]') || target.id === 'agy-nav-backdrop') {
      setDrawerOpen(false);
      return;
    }

    if (target.closest('.nav-col button.nav-btn')) {
      var mainScroll = document.querySelector('.main-scroll');
      if (mainScroll) { mainScroll.scrollTop = 0; }
      if (window.innerWidth <= 768) { setDrawerOpen(false); }
      return;
    }

    var clearSearch = target.closest('[data-agy-prompt-clear]');
    if (clearSearch) {
      var input = document.querySelector('[data-agy-prompt-search]');
      if (input) {
        input.value = '';
        filterQuickPrompts('');
        input.focus();
      }
      return;
    }

    var tocToggle = target.closest('[data-rpt-toc-toggle]');
    if (tocToggle) {
      var toc = tocToggle.closest('.rpt-toc');
      if (toc) {
        var next = !toc.classList.contains('is-open');
        toc.classList.toggle('is-open', next);
        tocToggle.setAttribute('aria-expanded', next ? 'true' : 'false');
      }
      return;
    }

    var tocLink = target.closest('.rpt-toc-link');
    if (tocLink) {
      e.preventDefault();
      handleTocClick(tocLink);
      return;
    }

    /* 聊天发送按钮 / 快捷提问点击 → 乐观显示加载中 */
    var sendBtn = target.closest('.chat-send button, button.chat-send');
    if (sendBtn && !sendBtn.disabled) {
      var field = document.querySelector('.chat-text textarea, .chat-text input');
      if (field && field.value && field.value.trim()) {
        injectChatLoading(field.value);
      }
      return;
    }
    var quickBtn = target.closest('button.quick-btn');
    if (quickBtn && !quickBtn.disabled) {
      injectChatLoading(quickBtn.textContent || '');
    }
  });

  document.addEventListener('input', function (e) {
    if (e.target && e.target.matches('[data-agy-prompt-search]')) {
      filterQuickPrompts(e.target.value);
    }
  });

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') {
      setDrawerOpen(false);
    }
    if (e.key === 'Enter' && !e.shiftKey && e.target && e.target.closest('.chat-text')) {
      if (e.target.value && e.target.value.trim()) {
        setTimeout(function () { injectChatLoading(e.target.value); }, 10);
      }
    }
  });

  window.addEventListener('resize', function () {
    if (window.innerWidth > 768) {
      setDrawerOpen(false);
    }
  });

  /* 监听 Gradio 重渲染 chat-view 后自动包表格并滚底 */
  try {
    var mo = new MutationObserver(function (mutations) {
      for (var i = 0; i < mutations.length; i++) {
        var node = mutations[i].target;
        if (node && node.closest && node.closest('.chat-view')) {
          enhanceChatView();
          break;
        }
      }
    });
    mo.observe(document.body, { childList: true, subtree: true });
  } catch (err) {}

  setTimeout(enhanceChatView, 120);
}
