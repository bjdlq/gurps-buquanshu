/* ==========================================================================
   正文搜索高亮桥
   外壳/搜索页通过 postMessage 发来 {type:'webhelp:apply-highlight', words:[...]}
   本脚本负责在当前文章里高亮这些词，并提供"上一个 / 下一个"跳转。
   仅同源可用；跨域或消息异常时静默失败，不影响阅读。
   ========================================================================== */

(function () {
  'use strict';

  var MARK_SEL = 'mark[data-search-highlight]';
  var NAV_ID = 'searchHighlightNavigator';
  var state = { marks: [], index: -1, counter: null };

  function escapeRegExp(s) {
    return String(s || '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  function installStyle() {
    if (document.getElementById('webhelpHighlightStyle')) return;
    var st = document.createElement('style');
    st.id = 'webhelpHighlightStyle';
    st.textContent =
      'mark[data-search-highlight="true"]{background:var(--topic-mark-bg,#fde68a);color:inherit;' +
      'padding:0 2px;border-radius:3px;font-weight:500;}' +
      'mark[data-search-highlight="current"]{background:var(--topic-mark-current,#f59e0b);color:#111418;' +
      'outline:2px solid rgba(245,158,11,.5);}';
    document.head.appendChild(st);
  }

  function clearHighlights() {
    var nav = document.getElementById(NAV_ID);
    if (nav && nav.parentNode) nav.parentNode.removeChild(nav);
    var marks = document.querySelectorAll(MARK_SEL);
    for (var i = 0; i < marks.length; i++) {
      var m = marks[i];
      if (m.parentNode) {
        m.parentNode.replaceChild(document.createTextNode(m.textContent || ''), m);
      }
    }
    state.marks = [];
    state.index = -1;
    state.counter = null;
    try { document.body.normalize(); } catch (e) {}
  }

  function jump(index, smooth) {
    if (!state.marks.length) return;
    var prev = state.marks[state.index];
    if (prev) prev.setAttribute('data-search-highlight', 'true');
    state.index = (index + state.marks.length) % state.marks.length;
    var cur = state.marks[state.index];
    cur.setAttribute('data-search-highlight', 'current');
    if (state.counter) state.counter.textContent = (state.index + 1) + ' / ' + state.marks.length;
    try {
      cur.scrollIntoView({ behavior: smooth ? 'smooth' : 'auto', block: 'center', inline: 'nearest' });
    } catch (e) {
      cur.scrollIntoView(true);
    }
  }

  function buildNavigator(count) {
    var box = document.createElement('div');
    box.id = NAV_ID;
    box.setAttribute('role', 'navigation');
    box.setAttribute('aria-label', '搜索关键词导航');

    var prev = document.createElement('button');
    prev.type = 'button';
    prev.textContent = '上一个';
    var counter = document.createElement('span');
    counter.className = 'count';
    var next = document.createElement('button');
    next.type = 'button';
    next.textContent = '下一个';
    var close = document.createElement('button');
    close.type = 'button';
    close.textContent = '清除';
    close.title = '清除高亮';

    box.appendChild(prev);
    box.appendChild(counter);
    box.appendChild(next);
    box.appendChild(close);
    document.body.appendChild(box);

    state.counter = counter;
    counter.textContent = count ? '1 / ' + count : '未找到';
    prev.disabled = count < 2;
    next.disabled = count < 2;
    prev.onclick = function () { jump(state.index - 1, true); };
    next.onclick = function () { jump(state.index + 1, true); };
    close.onclick = clearHighlights;
  }

  function applyHighlight(data) {
    var terms = (data.words || [])
      .map(function (w) { return String(w || '').trim(); })
      .filter(function (w, i, arr) { return w && arr.indexOf(w) === i; })
      .sort(function (a, b) { return b.length - a.length; });

    clearHighlights();
    installStyle();

    var marks = [];
    if (terms.length) {
      var regex = new RegExp('(' + terms.map(escapeRegExp).join('|') + ')', 'gi');
      var walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, null, false);
      var nodes = [];
      var node;
      while ((node = walker.nextNode())) {
        var parent = node.parentNode;
        var tag = parent && parent.tagName;
        if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'NOSCRIPT' || tag === 'MARK') continue;
        if (parent && parent.closest && parent.closest('#' + NAV_ID)) continue;
        nodes.push(node);
      }
      nodes.forEach(function (textNode) {
        var text = textNode.nodeValue || '';
        regex.lastIndex = 0;
        var match, last = 0, found = false;
        var frag = document.createDocumentFragment();
        while ((match = regex.exec(text)) !== null) {
          found = true;
          if (match.index > last) frag.appendChild(document.createTextNode(text.slice(last, match.index)));
          var mk = document.createElement('mark');
          mk.setAttribute('data-search-highlight', 'true');
          mk.textContent = match[0];
          frag.appendChild(mk);
          last = match.index + match[0].length;
          if (match.index === regex.lastIndex) regex.lastIndex++;
        }
        if (!found) return;
        if (last < text.length) frag.appendChild(document.createTextNode(text.slice(last)));
        textNode.parentNode.replaceChild(frag, textNode);
      });
      marks = Array.prototype.slice.call(document.querySelectorAll(MARK_SEL));
    }

    buildNavigator(marks.length);
    state.marks = marks;
    if (marks.length) jump(0, false);

    try {
      if (window.parent && window.parent.postMessage) {
        window.parent.postMessage({
          type: 'webhelp:highlighted',
          requestId: data.requestId || '',
          matches: marks.length
        }, '*');
      }
    } catch (e) {}
  }

  if (window.addEventListener) {
    window.addEventListener('message', function (ev) {
      var d = ev && ev.data;
      if (!d || typeof d !== 'object') return;
      if (d.type !== 'webhelp:apply-highlight') return;
      try { applyHighlight(d); } catch (e) {}
    }, false);
  }

  /* ------------------------------------------------------------ 上/下一页 */
  function pagerGo(url) {
    if (!url) return;
    /* ⚠️ 单独打开正文页时（没有外壳）走这里：`topics/x.htm` 是**相对 /topics/** 解析的，
       会变成 /topics/topics/x.htm（2026-10-06 前一直如此，单独打开时下一页是坏的）。
       统一补成根相对。外壳路径不受影响（外壳用 data-nav 原始值导航）。 */
    var abs = url.charAt(0) === '/' ? url : '/' + url;
    try {
      if (window.parent && window.parent.navigate) {
        window.parent.navigate(url, { history: 'push' });
        return;
      }
    } catch (e) {}
    window.top.location.href = 'index.htm?page=' + encodeURIComponent(url);
  }

  function bindPager() {
    var links = document.querySelectorAll('.pager-cell[data-nav]');
    for (var i = 0; i < links.length; i++) {
      (function (a) {
        a.addEventListener('click', function (ev) {
          ev.preventDefault();
          pagerGo(a.getAttribute('data-nav'));
        });
      })(links[i]);
    }
  }
  try { bindPager(); } catch (e) {}

  /* ------------------------------------------------------------ 自动互链
     构建期给「详见 xxx」「基本集第 N 页」加的 <a data-hbref>。
     点它不能直接跳 —— 要交给外壳导航，这样外壳才能记住「从哪一页来的」，
     并在右下角浮出「↩ 返回：<来时的页面名>」（不自动消失，点返回或小叉才收起）。 */
  function bindRefLinks() {
    var links = document.querySelectorAll('a[data-hbref]');
    for (var i = 0; i < links.length; i++) {
      (function (a) {
        a.addEventListener('click', function (ev) {
          var href = a.getAttribute('href') || '';
          if (!href) return;
          ev.preventDefault();
          var label = a.getAttribute('title') || a.textContent || '';
          var abs = href.charAt(0) === '/' ? href : '/' + href;
          try {
            if (window.parent && window.parent !== window &&
                window.parent.HB && window.parent.HB.navigateRef) {
              window.parent.HB.navigateRef(href, label);
              return;
            }
          } catch (e) {}
          location.href = abs;       // 单独打开某一页时退化成本地跳转（根相对）
        });
      })(links[i]);
    }
  }
  try { bindRefLinks(); } catch (e) {}

  document.addEventListener('keydown', function (ev) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    var t = ev.target || {};
    var tag = t.tagName || '';
    if (tag === 'INPUT' || tag === 'TEXTAREA' || t.isContentEditable) return;
    var prev = document.querySelector('.pager-prev[data-nav]');
    var next = document.querySelector('.pager-next[data-nav]');
    if (ev.key === 'ArrowLeft' && prev) { ev.preventDefault(); pagerGo(prev.getAttribute('data-nav')); }
    else if (ev.key === 'ArrowRight' && next) { ev.preventDefault(); pagerGo(next.getAttribute('data-nav')); }
  });
})();
