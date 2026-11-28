/* ==========================================================================
   正文页侧的「反馈」入口（公网也加载，**不依赖本地编辑服务**）
   · 选中一段文字 → 选区末尾浮出「⚑ 反馈问题」→ 点它打开外壳里的反馈弹窗
   · 没选中文字时用顶栏右上角那个「⚑ 反馈」按钮（在外壳里，不在这里）

   为什么不写在 editor.js 里：editor.js 只在本地/局域网服务下才注入
   （editHostOK() 在公网直接 bail），而用户 2026-09-23 明确要求
   「公网也要有这个按钮，因为我一般都在公网上看」。
   ========================================================================== */

(function () {
  'use strict';

  var article = document.querySelector('article.topic');
  if (!article) return;

  var MAX_QUOTE = 2000;
  var bubble = null;
  var lastText = '';

  function shellHB() {
    try { return (window.parent && window.parent !== window && window.parent.HB) || null; }
    catch (e) { return null; }
  }

  function remove() {
    if (bubble && bubble.parentNode) bubble.parentNode.removeChild(bubble);
    bubble = null;
  }

  function selectionText() {
    var sel = window.getSelection();
    if (!sel || !sel.rangeCount || sel.isCollapsed) return '';
    var t = String(sel.toString() || '').replace(/\s+/g, ' ').trim();
    return t;
  }

  /** 选区里有没有落在我们的 UI 上（复制/高亮导航条、弹窗…） */
  function insideUI(node) {
    var n = node;
    while (n && n !== document.body) {
      if (n.nodeType === 1) {
        var id = n.id || '';
        if (id === 'searchHighlightNavigator' || id === 'hbFeedbackBubble') return true;
        if (n.classList && (n.classList.contains('hb-toolbar') ||
                            n.classList.contains('hb-editbtn') ||
                            n.classList.contains('hb-source'))) return true;
      }
      n = n.parentNode;
    }
    return false;
  }

  function show(text, rect) {
    remove();
    var b = document.createElement('button');
    b.id = 'hbFeedbackBubble';
    b.type = 'button';
    b.className = 'hb-fb-bubble';
    b.textContent = '⚑ 反馈问题';
    b.title = '把选中的这段文字报给作者';
    // 别让 mousedown 把选区清掉（清了就读不到原文了）
    b.addEventListener('mousedown', function (e) { e.preventDefault(); });
    b.addEventListener('click', function (e) {
      e.preventDefault();
      e.stopPropagation();
      var hb = shellHB();
      var quote = text.slice(0, MAX_QUOTE);
      remove();
      var wasMobile = window.innerWidth < 720;
      if (!wasMobile) {
        try { window.getSelection().removeAllRanges(); } catch (err) {}
      }
      if (hb && hb.openFeedback) {
        hb.openFeedback({ quote: quote, page: location.pathname, title: document.title });
      } else {
        window.alert('反馈入口要用站点首页打开（当前是单独打开这一页）。');
      }
    });
    document.body.appendChild(b);

    // 浮在选区**上方**，不要盖住正在看的字
    var top = rect.top + window.scrollY - b.offsetHeight - 6;
    if (top < window.scrollY + 4) top = rect.bottom + window.scrollY + 6;
    var left = rect.left + window.scrollX + rect.width / 2 - b.offsetWidth / 2;
    left = Math.max(6, Math.min(left, window.scrollX + document.documentElement.clientWidth - b.offsetWidth - 6));
    b.style.top = Math.round(top) + 'px';
    b.style.left = Math.round(left) + 'px';
    bubble = b;
  }

  function maybeShow() {
    var text = selectionText();
    if (!text || text.length > MAX_QUOTE) { lastText = ''; remove(); return; }
    var sel = window.getSelection();
    if (!sel.rangeCount || insideUI(sel.getRangeAt(0).startContainer)) { remove(); return; }
    var rect = sel.getRangeAt(0).getBoundingClientRect();
    if (!rect || (!rect.width && !rect.height)) { remove(); return; }
    // 选区短暂变化（拖拽中）不重建，避免按钮乱闪
    if (lastText === text && bubble) return;
    lastText = text;
    show(text, rect);
  }

  var timer = 0;
  function schedule() {
    if (timer) clearTimeout(timer);
    timer = setTimeout(function () { timer = 0; try { maybeShow(); } catch (e) { remove(); } }, 180);
  }

  document.addEventListener('selectionchange', schedule);
  document.addEventListener('mouseup', schedule);
  document.addEventListener('touchend', schedule);
  document.addEventListener('keyup', schedule);
  window.addEventListener('scroll', function () { lastText = ''; remove(); }, { passive: true });
  document.addEventListener('mousedown', function (ev) {
    if (bubble && ev.target !== bubble) remove();
  });

  /* 外壳要求「重新打开这一页时把气泡收掉」 */
  window.hbHideFeedbackBubble = function () { lastText = ''; remove(); };
})();
