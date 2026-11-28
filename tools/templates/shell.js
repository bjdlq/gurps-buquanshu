/* ==========================================================================
   阅读外壳逻辑
   · ?page= 路由 + 前进后退
   · 主题 / 字号（跨 iframe 同步）
   · 侧栏（拖拽、折叠、移动端抽屉）
   · 全文搜索：侧栏搜索页负责查询，结果点击后在本页 iframe 打开并高亮
   ========================================================================== */

(function () {
  'use strict';

  var CFG = window.SITE_CONFIG || {};
  var FEAT = CFG.features || {};
  var FONT = CFG.font || {};
  var STATE_KEY = (CFG.storagePrefix || 'webhelp.') + 'state';

  var body = document.body;
  var contentFrame = document.getElementById('content');
  var navFrame = document.getElementById('navFrame');
  var sidebar = document.getElementById('sidebar');
  var resizer = document.getElementById('sidebarResizer');
  var searchInput = document.getElementById('globalSearchInput');
  var searchForm = document.getElementById('globalSearch');
  var themeSelect = document.getElementById('themeSelect');
  var fontMenu = document.getElementById('fontAdjustMenu');
  var moreMenu = document.getElementById('moreMenu');
  var contentRange = document.getElementById('fontSizeRange');
  var uiRange = document.getElementById('uiFontSizeRange');
  var contentOut = document.getElementById('fontSizeOutput');
  var uiOut = document.getElementById('uiFontSizeOutput');
  var liveRegion = document.getElementById('liveRegion');

  var NAV_VIEWS = {
    contents: { src: 'contents.htm', title: '文档目录', id: 'tabContents' },
    index: { src: 'nav-index.htm', title: '文档索引', id: 'tabIndex' },
    bookmark: { src: 'nav-bookmarks.htm', title: '书签', id: 'tabBookmark' },
    search: { src: 'nav-search.htm', title: '全文搜索', id: null }
  };

  var currentView = 'contents';
  var currentPage = '';
  var pendingSearch = '';
  var historyMode = 'push';
  var lastNavigate = '';
  var contentReady = false;
  var pendingHighlight = null;

  /* ------------------------------------------------------------ 状态存取 */

  /* 字号默认值改过之后，**老访客的 localStorage 会把新默认盖掉**：
     他们在 site.yml 还是 16/14 的时候访问过，存的是 `fontContent:16, fontUi:14`，
     之后永远按存档走，改了 site.yml 他们也看不到。
     所以给「字号默认值」配一个版本号：存档里没有它（或版本更小）时，
     丢掉存档里的这两个字段、改用站点新默认，然后记下版本。
     ⚠️ 以后每改一次 site.yml 的 font 默认值，就把 FONT_VERSION +1。 */
  var FONT_VERSION = 2;

  function defaultState() {
    return {
      theme: (CFG.theme && CFG.theme.default) || 'light',
      fontContent: FONT.contentDefault || 20,
      fontUi: FONT.uiDefault || 16,
      fontVersion: FONT_VERSION,
      navWidth: CFG.navWidth || 285,
      tab: 'contents',
      bookmarks: []
    };
  }

  function readState() {
    var s = defaultState();
    try {
      var raw = window.localStorage.getItem(STATE_KEY);
      if (raw) {
        var obj = JSON.parse(raw);
        if (Number(obj.fontVersion || 1) < FONT_VERSION) {
          delete obj.fontContent;
          delete obj.fontUi;
        }
        for (var k in obj) if (Object.prototype.hasOwnProperty.call(obj, k)) s[k] = obj[k];
        s.fontVersion = FONT_VERSION;
      }
    } catch (e) { /* 无痕模式 / 禁用 localStorage：静默降级 */ }
    return s;
  }

  function writeState(patch) {
    try {
      var s = readState();
      for (var k in patch) if (Object.prototype.hasOwnProperty.call(patch, k)) s[k] = patch[k];
      window.localStorage.setItem(STATE_KEY, JSON.stringify(s));
      return s;
    } catch (e) { return readState(); }
  }

  var state = readState();

  /* 搜索选项（用户 2026-09-23：「改成点击搜索框后下拉的菜单里显示，默认勾选精确搜索」）。
     这里把旧的右下角「🔍 查找」能干的事**全部**收进来：匹配方式、范围、大小写/全字/正则、替换。
     `state` 只在启动时读一次，所以单独拿一个对象当唯一真相，顶栏与侧栏共用。 */
  var searchPrefs = Object.assign(
    { mode: 'exact', scope: 'all', case: false, whole: false, regex: false },
    state.searchPrefs || {}
  );
  if (['exact', 'fuzzy'].indexOf(searchPrefs.mode) < 0) searchPrefs.mode = 'exact';
  if (['all', 'page', 'folder', 'subtree'].indexOf(searchPrefs.scope) < 0) searchPrefs.scope = 'all';

  /* 需要写接口的选项：公网（没有 /__edit/*）时置灰并说明 */
  var needServer = function () {
    return searchPrefs.scope !== 'all' || searchPrefs.regex === true;
  };

  function setSearchPrefs(patch) {
    Object.assign(searchPrefs, patch || {});
    writeState({ searchPrefs: searchPrefs });
    paintSearchPrefs();
  }

  /* 兼容老的调用点（侧栏搜索页切换模式时会回调过来） */
  function setSearchMode(mode) { setSearchPrefs({ mode: mode === 'exact' ? 'exact' : 'fuzzy' }); }

  /* 第五十四轮补丁：模式切换立刻作用于当前搜索页，不靠 iframe 异步重载留旧结果。 */
  function applySearchMode(mode) {
    mode = mode === 'exact' ? 'exact' : 'fuzzy';
    setSearchPrefs({ mode: mode });
    if (currentView !== 'search') return;
    var q = (searchInput && searchInput.value ? searchInput.value : pendingSearch || '').trim();
    pendingSearch = q;
    var applied = false;
    try {
      var w = navFrame && navFrame.contentWindow;
      if (w && typeof w.hbSetMode === 'function') { w.hbSetMode(mode, q); applied = true; }
    } catch (e) { applied = false; }
    if (!applied) setView('search', { persist: false, reload: true });
  }

  function refreshSearchForPrefs() {
    if (currentView !== 'search') return;
    pendingSearch = (searchInput && searchInput.value ? searchInput.value : pendingSearch || '').trim();
    setView('search', { persist: false, reload: true });
  }

  function paintSearchPrefs() {
    var menu = document.getElementById('searchMenu');
    if (!menu) return;
    var set = function (name, val) {
      Array.prototype.forEach.call(menu.querySelectorAll('input[name="' + name + '"]'), function (r) {
        r.checked = (r.value === val);
      });
    };
    set('smMode', searchPrefs.mode);
    set('smScope', searchPrefs.scope);
    var c = document.getElementById('smCase'); if (c) c.checked = !!searchPrefs.case;
    var w = document.getElementById('smWhole'); if (w) w.checked = !!searchPrefs.whole;
    var re = document.getElementById('smRegex'); if (re) re.checked = !!searchPrefs.regex;
    var hint = document.querySelector('.global-search-mode-hint');
    if (hint) {
      hint.textContent = (searchPrefs.mode === 'exact'
        ? '精确：整串连续出现；字间空格视为相同，其他标点不算'
        : '模糊：先精确，再按相关度；中文按两字切分') +
        (searchPrefs.scope === 'all' ? '，全站' : '，限本页/本层');
    }
    var chip = document.getElementById('searchModeChip');
    if (chip) {
      chip.textContent = searchPrefs.mode === 'exact' ? '精确' : '模糊';
      chip.classList.toggle('is-fuzzy', searchPrefs.mode !== 'exact');
      chip.title = searchPrefs.mode === 'exact'
        ? '当前：精确搜索（字间空格视为相同，其他标点不算）'
        : '当前：模糊搜索（精确结果优先，再按相关度）';
    }
    /* 第五十四轮：范围/大小写/全字/正则改为**客户端过滤**，公网也可用；
       只有「替换」仍然必须本地编辑服务。 */
    var local = !!(HB && HB.api);
    Array.prototype.forEach.call(menu.querySelectorAll('input[name="smScope"]'), function (r) {
      r.disabled = false;
    });
    [c, w, re].forEach(function (el) { if (el) el.disabled = false; });
    var w1 = document.getElementById('smScopeWarn'); if (w1) w1.hidden = true;
    var w2 = document.getElementById('smOptWarn'); if (w2) w2.hidden = true;
    var rg = document.getElementById('smReplaceGroup'); if (rg) rg.hidden = !local;
  }

  function openSearchMenu(open) {
    var menu = document.getElementById('searchMenu');
    if (!menu) return;
    menu.hidden = !open;
    /* ⚠️ 搜索菜单（z-index 45）会**整个盖住**「搜索提示」面板（z-index 40）——
       两者都在 :focus-within 时显示，结果提示文案永远看不到。
       这里同步一个状态类，让 CSS 在菜单打开时把提示隐藏掉（2026-10-06 修）。 */
    var box = document.getElementById('globalSearch') || document.querySelector('.global-search');
    if (box) box.classList.toggle('menu-open', !!open);
    if (open) paintSearchPrefs();
  }

  /* 聚焦搜索框就把全文分片**先拉起来**：精确搜索要扫完 16 片（约 20MB）才完整，
     等用户敲完回车再开始拉就晚了。这里只是把边缘/浏览器缓存焐热，
     失败**无所谓**（真正的加载在 nav-search 里，那边有完整的错误提示）。 */
  /* ------------------------------------------------------------ 主题与字号 */

  function systemDark() {
    try {
      return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
    } catch (e) { return false; }
  }

  function resolvedTheme() {
    return state.theme === 'system' ? (systemDark() ? 'dark' : 'light') : state.theme;
  }

  function applyTheme() {
    var mode = state.theme || 'light';
    var real = resolvedTheme();
    document.documentElement.setAttribute('data-theme', real);
    document.documentElement.setAttribute('data-theme-mode', mode);
    if (themeSelect) themeSelect.value = mode;
    paintFrames();
  }

  function applyFonts() {
    document.documentElement.style.setProperty('--shell-ui-font', (state.fontUi || 16) + 'px');
    document.documentElement.style.fontSize = (state.fontUi || 16) + 'px';
    if (contentRange) contentRange.value = state.fontContent || FONT.contentDefault || 20;
    if (uiRange) uiRange.value = state.fontUi || FONT.uiDefault || 16;
    if (contentOut) contentOut.textContent = (state.fontContent || 20) + 'px';
    if (uiOut) uiOut.textContent = (state.fontUi || 16) + 'px';
    var summary = document.getElementById('menuFontSizeSummary');
    if (summary) summary.textContent = (state.fontContent || 20) + 'px';
    paintFrames();
  }

  function applyNavWidth() {
    var w = Math.max(200, Math.min(560, state.navWidth || 285));
    document.documentElement.style.setProperty('--sidebar-width', w + 'px');
  }

  /* 把主题/字号写进同源 iframe；跨域或未加载完则跳过，不影响主流程 */
  function paintFrames() {
    var real = resolvedTheme();
    var cf = CFG;
    try {
      var nd = navFrame && navFrame.contentDocument;
      if (nd && nd.documentElement) {
        nd.documentElement.setAttribute('data-theme', real);
        nd.documentElement.style.fontSize = (state.fontUi || 16) + 'px';
      }
    } catch (e) {}
    try {
      var cd = contentFrame && contentFrame.contentDocument;
      if (cd && cd.documentElement) {
        cd.documentElement.setAttribute('data-theme', real);
        /* ⚠️ 字号写在 **documentElement(html)** 上，不要写 body.style.fontSize：
           topic.css 里 `html{font-size:var(--topic-font-size)}` + `body{font-size:1rem}`，
           编辑器那些 `.fs-*` 是 rem —— 只有基准落在 html 上，"绝对字号"才成立。
           写 body 会把 1rem 盖成 px，rel 基准就乱了。 */
        cd.documentElement.style.setProperty('--topic-font-size', (state.fontContent || 20) + 'px');
        cd.documentElement.style.fontSize = (state.fontContent || 20) + 'px';
      }
    } catch (e) {}
  }

  /* ------------------------------------------------------------ 路由 */

  function encodePath(p) {
    return String(p || '').split('/').filter(Boolean).map(encodeURIComponent).join('/');
  }

  /* 归一化：反斜杠→斜杠、去掉 ./ 与前导 topics/、去空段与 .. */
  function canonicalTopicPath(value) {
    var path = String(value || '').trim().replace(/\\/g, '/');
    path = path.replace(/^\.\//, '').replace(/^\/+/, '').replace(/^topics\//i, '');
    try { path = decodeURIComponent(path); } catch (e) {}
    /* ⚠️ 历史链接的 `.html` 归一化成 `.htm`：站点页面从 .html 改成 .htm 是因为
       Cloudflare Pages 对存在的 .html 会发 308 且中文 Location 是乱码，
       会把「首页外壳」塞进正文区（详见 tools/build_site.py 的 TOPIC_EXT 注释）。
       这里兜住你手机上已存的旧书签 / 旧 ?page= 链接，不让人再踩一次。 */
    path = path.replace(/\.html$/i, '.htm');
    var parts = path.split('/').filter(function (s) { return s && s !== '.'; });
    if (!parts.length || parts.some(function (s) { return s === '..'; })) return '';
    return parts.map(encodeURIComponent).join('/');
  }

  function getQueryPage() {
    try {
      return new URL(window.location.href).searchParams.get('page') || '';
    } catch (e) {
      var m = /[?&]page=([^&#]*)/i.exec(window.location.search || '');
      if (!m) return '';
      try { return decodeURIComponent(m[1].replace(/\+/g, '%20')); } catch (e2) { return m[1]; }
    }
  }

  function topicUrl(value) {
    var p = canonicalTopicPath(value);
    return p ? 'topics/' + p : '';
  }

  function initialTopicUrl() {
    var requested = getQueryPage();
    var hashAt = requested.indexOf('#');
    var fragment = hashAt >= 0 ? requested.slice(hashAt) : '';
    var raw = hashAt >= 0 ? requested.slice(0, hashAt) : requested;
    var path = canonicalTopicPath(raw) || canonicalTopicPath(CFG.defaultPage || '');
    return path ? 'topics/' + path + fragment : '';
  }

  function updateUrl(relPath, mode) {
    if (!relPath || mode === 'none') return;
    try {
      var href = window.location.pathname + '?page=' + encodePath(relPath);
      if (mode === 'push') window.history.pushState({ page: relPath }, '', href);
      else window.history.replaceState({ page: relPath }, '', href);
    } catch (e) {}
  }

  function navigate(relPath, options) {
    var opt = options || {};
    var target = String(relPath || '').trim();
    if (!target) return false;
    /* ⚠️ 正文页里的 href 现在写成**根相对**（`/topics/x.htm`，2026-10-06 SEO 改动），
       这里统一剥掉开头的 `/`，两种形态都走同一条逻辑。
       2026-10-25：`#片段` 必须先在规范化之前拆出来，否则会被 encodeURIComponent
       编成 %23，iframe 收到的就是「文件名里带 #」的死地址，锚点跳转失效。 */
    var hashAt = target.indexOf('#');
    var fragment = hashAt >= 0 ? target.slice(hashAt) : '';
    var bare = (hashAt >= 0 ? target.slice(0, hashAt) : target).replace(/^\/+/, '');
    var page = /^topics\//.test(bare) ? bare : topicUrl(bare);
    if (!page) return false;
    var url = page + fragment;
    /* ⚠️ 必须转成**绝对地址**再赋给 iframe：正文 iframe 自己就住在 /topics/ 下，
       把 'topics/x.html' 这种相对地址塞进 contentWindow.location.href，浏览器会
       以**当前 iframe 的目录**为基准解析 → /topics/topics/x.html → 404。
       （首次导航时 iframe 还在站点根，所以这个坑只在第二次以后才露出来。）
       基准取 shell 文档（index.htm 在站点根），转出来就是 /topics/x.html。 */
    var absUrl;
    try {
      absUrl = new URL(url, document.baseURI).href;
    } catch (e) {
      absUrl = url;
    }
    var mode = opt.history || 'none';
    historyMode = mode;
    if (isMobile()) closeDrawer();
    /* ⚠️ 换 iframe 地址之前必须先把当前页改过的正文收进 HB.pending：
       iframe 一换地址就是整页重载，页内变量全没了（编辑模式的核心修复）。
       收完顺手刷一下编辑条 —— 否则翻页之后「待保存：N 页」还是上一页的数字。 */
    hbStash();
    hbUpdateBar();
    currentPage = page;
    contentReady = false;
    if (opt.highlight && opt.highlight.length) pendingHighlight = opt.highlight.slice();
    try {
      if (contentFrame.contentWindow) contentFrame.contentWindow.location.href = absUrl;
      else contentFrame.src = absUrl;
    } catch (e) { contentFrame.src = absUrl; }
    updateUrl(url, mode);
    lastNavigate = url;
    announce(CFG.pageTitles && CFG.pageTitles[page] ? CFG.pageTitles[page] : page);
    syncNavCurrent(true);          /* 用户主动跳转 → 展开路径 */
    return true;
  }

  /* 供目录/搜索/索引 iframe 调用（同源）
     reveal 只在用户主动导航时为 true；加载同步、重绘同步都传 false，
     免得目录树一进来就被自动撑开。 */
  window.navigate = navigate;
  window.webhelpNavigate = navigate;

  function bindFrameDismiss(frame) {
    if (!frame) return;
    function attach() {
      try {
        var d = frame.contentWindow && frame.contentWindow.document;
        if (!d || d.__hbSearchDismissBound) return;
        d.__hbSearchDismissBound = true;
        d.addEventListener('pointerdown', function () {
          var sm = document.getElementById('searchMenu');
          if (sm && !sm.hidden) sm.hidden = true;
        }, true);
      } catch (e) {}
    }
    frame.addEventListener('load', attach);
    attach();
  }
  bindFrameDismiss(contentFrame);
  bindFrameDismiss(navFrame);

  function syncNavCurrent(reveal) {
    try {
      if (navFrame && navFrame.contentWindow && navFrame.contentWindow.webhelpSetCurrent) {
        navFrame.contentWindow.webhelpSetCurrent(currentPage, !!reveal);
      }
    } catch (e) {}
    try {
      if (navFrame && navFrame.contentWindow) {
        navFrame.contentWindow.postMessage(
          { type: 'webhelp:search-cur', cur: currentPage || '' }, '*');
      }
    } catch (e) {}
  }

  /* 正文 iframe 里装的是外壳自己吗？（= 这一页线上没找到）
     同源才读得到；读不到一律当「正常页面」，绝不影响正常流程。 */
  function showMissingPageNotice() {
    var doc = null, win = null;
    try {
      win = contentFrame.contentWindow;
      doc = win && win.document;
      if (!doc || !doc.querySelector || !doc.querySelector('.app-header')) return false;
    } catch (e) {
      return false;                     // 跨域/还没准备好 → 不动
    }
    try {
      var missing = (currentPage || '').replace(/^topics\//, '');
      win.document.open();
      win.document.write(
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">' +
        '<link rel="stylesheet" href="../assets/topic.css"></head><body>' +
        '<h1 class="topic-title">这一页没找到</h1>' +
        '<div class="topic-children"><p class="children-label">可能的原因</p><ul>' +
        '<li>链接过期了（本站早期用 <code>.html</code>，现在一律是 <code>.htm</code>）</li>' +
        '<li>或者这条内容被改名 / 移动过</li>' +
        '</ul><p><a href="../all.htm">→ 打开完整目录</a></p></div>' +
        '<p class="topic-source"><span>你刚才想打开：' +
        String(missing).replace(/[<>&]/g, '') + '</span></p>' +
        '</body></html>');
      win.document.close();
    } catch (e) {}
    return true;
  }

  window.webhelpShowMissing = showMissingPageNotice;

  function announce(text) {
    if (liveRegion) liveRegion.textContent = text || '';
  }

  /* ------------------------------------------------------------ 侧栏视图 */

  function setView(view, options) {
    var opt = options || {};
    if (!NAV_VIEWS[view]) view = 'contents';
    currentView = view;
    body.classList.toggle('search-view', view === 'search');
    var label = document.getElementById('sidebarViewLabel');
    if (label) label.hidden = view !== 'search';

    document.querySelectorAll('.sidebar-tabs [role="tab"]').forEach(function (tab) {
      var on = tab.getAttribute('data-view') === view;
      tab.setAttribute('aria-selected', String(on));
      tab.tabIndex = on ? 0 : -1;
    });

    var target = NAV_VIEWS[view].src;
    var want = target.split('?')[0];
    var cur = '';
    try { cur = navFrame.contentWindow.location.pathname.split('/').pop() || ''; } catch (e) {}
    if (cur !== want || (view === 'search' && opt.reload)) {
      // 搜索页要把**整套选项**带过去：匹配方式 + 范围 + 大小写/全字/正则
      navFrame.src = want + (view === 'search'
        ? '?q=' + encodeURIComponent(pendingSearch || '') +
          '&mode=' + encodeURIComponent(searchPrefs.mode) +
          '&scope=' + encodeURIComponent(searchPrefs.scope) +
          '&cur=' + encodeURIComponent(currentPage || '') +
          (searchPrefs.case ? '&case=1' : '') +
          (searchPrefs.whole ? '&whole=1' : '') +
          (searchPrefs.regex ? '&regex=1' : '')
        : '');
    }
    navFrame.title = NAV_VIEWS[view].title;
    if (view !== 'search' && opt.persist !== false) writeState({ tab: view });
    if (opt.openDrawer && isMobile()) openDrawer();
    if (view === 'contents' || view === 'index') setTimeout(function () { syncNavCurrent(false); }, 80);
  }

  function openSearch(query, mode) {
    if (mode) setSearchMode(mode);
    pendingSearch = String(query || '').trim();
    if (pendingSearch) writeState({ lastSearch: pendingSearch });
    setView('search', { persist: false, openDrawer: true, reload: currentView === 'search' });
  }

  /* 「全部替换」：把下拉里那一套（查询/替换/范围/选项）原样交给服务端。
     只在本地有编辑服务时可用（公网那栏是隐藏的）。 */
  function runReplaceAll() {
    if (!HB.api) { hbToast('替换要本地编辑服务（公网是只读的）', true); return; }
    var q = (searchInput && searchInput.value || '').trim();
    var rp = (document.getElementById('smReplace') || {}).value || '';
    if (!q) { hbToast('先在搜索框里填要替换的内容', true); return; }
    if (!window.confirm('把「' + q + '」全部替换成「' + rp + '」？\n范围：' +
        ({ all: '全站', page: '当前页', folder: '本层', subtree: '本层及子层' }[searchPrefs.scope] || '全站') +
        '\n（服务端会先给每个文件留快照，可以在「历史版本」里回退）')) return;
    hbToast('替换中…');
    hbApi('/__edit/replace', {
      query: q, replacement: rp, scope: searchPrefs.scope,
      path: '', regex: !!searchPrefs.regex, case: !!searchPrefs.case,
      whole: !!searchPrefs.whole
    }).then(function (res) {
      if (!res || !res.ok) { hbToast((res && res.error) || '替换失败', true); return; }
      hbToast('已替换 ' + (res.total || 0) + ' 处（' + (res.changed || []).length + ' 个文件），正在刷新…');
      hbReloadAll(900);
    }).catch(function () { hbToast('替换失败：连不上本地编辑服务', true); });
  }

  /* ------------------------------------------------------------ 抽屉与折叠 */

  function isMobile() {
    try { return window.matchMedia('(max-width: 860px)').matches; } catch (e) { return false; }
  }

  function openDrawer() { body.classList.add('drawer-open'); }
  function closeDrawer() { body.classList.remove('drawer-open'); }

  function toggleSidebar() {
    if (isMobile()) {
      if (body.classList.contains('drawer-open')) closeDrawer(); else openDrawer();
      return;
    }
    var collapsed = body.classList.toggle('sidebar-collapsed');
    try { document.getElementById('sidebarToggle').setAttribute('aria-expanded', String(!collapsed)); } catch (e) {}
    if (!collapsed) applyNavWidth();
  }

  function initResizer() {
    if (!resizer) return;
    var dragging = false;
    function onMove(ev) {
      if (!dragging) return;
      var x = (ev.touches ? ev.touches[0].clientX : ev.clientX);
      var w = Math.max(200, Math.min(560, x));
      document.documentElement.style.setProperty('--sidebar-width', w + 'px');
      state.navWidth = w;
      ev.preventDefault();
    }
    function onUp() {
      if (!dragging) return;
      dragging = false;
      resizer.classList.remove('dragging');
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup', onUp);
      document.removeEventListener('touchmove', onMove);
      document.removeEventListener('touchend', onUp);
      writeState({ navWidth: state.navWidth });
    }
    function onDown(ev) {
      dragging = true;
      resizer.classList.add('dragging');
      document.addEventListener('mousemove', onMove);
      document.addEventListener('mouseup', onUp);
      document.addEventListener('touchmove', onMove, { passive: false });
      document.addEventListener('touchend', onUp);
      ev.preventDefault();
    }
    resizer.addEventListener('mousedown', onDown);
    resizer.addEventListener('touchstart', onDown, { passive: false });
    resizer.addEventListener('keydown', function (ev) {
      if (ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight') return;
      var w = (state.navWidth || 285) + (ev.key === 'ArrowLeft' ? -16 : 16);
      state.navWidth = Math.max(200, Math.min(560, w));
      applyNavWidth();
      writeState({ navWidth: state.navWidth });
      ev.preventDefault();
    });
  }

  /* ------------------------------------------------------------ 搜索桥 */

  function applyHighlight(params) {
    try {
      if (contentFrame && contentFrame.contentWindow) {
        contentFrame.contentWindow.postMessage(params, '*');
      }
    } catch (e) {}
  }

  /* 高亮必须等新正文加载完再发，否则消息会打在正在被替换掉的旧文档上 */
  function flushHighlight() {
    if (!contentReady || !pendingHighlight || !pendingHighlight.length) return;
    var words = pendingHighlight;
    pendingHighlight = null;
    applyHighlight({ type: 'webhelp:apply-highlight', words: words });
  }

  /* ------------------------------------------------------------ 事件绑定 */

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  function setupEvents() {
    document.getElementById('sidebarToggle').addEventListener('click', toggleSidebar);
    document.getElementById('sidebarCollapse').addEventListener('click', function () {
      body.classList.add('sidebar-collapsed');
      try { document.getElementById('sidebarToggle').setAttribute('aria-expanded', 'false'); } catch (e) {}
    });
    document.getElementById('sidebarRestore').addEventListener('click', toggleSidebar);
    document.getElementById('drawerBackdrop').addEventListener('click', closeDrawer);

    document.querySelectorAll('.sidebar-tabs [role="tab"]').forEach(function (tab) {
      tab.addEventListener('click', function () { setView(tab.getAttribute('data-view')); });
    });

    var leaveSearch = document.getElementById('leaveSearchButton');
    if (leaveSearch) leaveSearch.addEventListener('click', function () { setView('contents'); });

    document.getElementById('themeButton').addEventListener('click', function () {
      var order = ['light', 'dark', 'system'];
      state.theme = order[(order.indexOf(state.theme) + 1) % order.length];
      writeState({ theme: state.theme });
      applyTheme();
    });

    if (themeSelect) {
      themeSelect.addEventListener('change', function () {
        state.theme = themeSelect.value;
        writeState({ theme: state.theme });
        applyTheme();
      });
    }

    function toggleMenu(el, others) {
      var willOpen = el.hasAttribute('hidden');
      others.forEach(function (o) { o.setAttribute('hidden', ''); });
      if (willOpen) el.removeAttribute('hidden'); else el.setAttribute('hidden', '');
    }

    document.getElementById('fontAdjustButton').addEventListener('click', function () {
      toggleMenu(fontMenu, [moreMenu]);
      var open = !fontMenu.hasAttribute('hidden');
      this.setAttribute('aria-expanded', String(open));
    });

    document.getElementById('moreButton').addEventListener('click', function () {
      toggleMenu(moreMenu, [fontMenu]);
      var open = !moreMenu.hasAttribute('hidden');
      this.setAttribute('aria-expanded', String(open));
    });

    var menuFontAdjust = document.getElementById('menuFontAdjust');
    if (menuFontAdjust) menuFontAdjust.addEventListener('click', function () {
      moreMenu.setAttribute('hidden', '');
      fontMenu.removeAttribute('hidden');
    });

    if (contentRange) contentRange.addEventListener('input', function () {
      state.fontContent = clamp(parseInt(contentRange.value, 10) || 20,
        FONT.contentMin || 14, FONT.contentMax || 48);
      contentOut.textContent = state.fontContent + 'px';
      writeState({ fontContent: state.fontContent });
      paintFrames();
    });

    if (uiRange) uiRange.addEventListener('input', function () {
      state.fontUi = clamp(parseInt(uiRange.value, 10) || 16,
        FONT.uiMin || 12, FONT.uiMax || 24);
      uiOut.textContent = state.fontUi + 'px';
      writeState({ fontUi: state.fontUi });
      applyFonts();
    });

    function doPrint() {
      try {
        contentFrame.contentWindow.focus();
        contentFrame.contentWindow.print();
      } catch (e) { window.print(); }
    }
    var pb = document.getElementById('printButton');
    if (pb) pb.addEventListener('click', doPrint);
    var mp = document.getElementById('menuPrintButton');
    if (mp) mp.addEventListener('click', function () { moreMenu.setAttribute('hidden', ''); doPrint(); });

    if (searchForm) searchForm.addEventListener('submit', function (ev) {
      ev.preventDefault();
      openSearchMenu(false);
      openSearch(searchInput.value);
    });
    /* 搜索选项下拉：点搜索框就展开（用户要求「点击搜索框后下拉的菜单里显示」） */
    var menu = document.getElementById('searchMenu');
    if (menu) {
      menu.addEventListener('mousedown', function (ev) { ev.stopPropagation(); });
      Array.prototype.forEach.call(menu.querySelectorAll('input[name="smMode"]'), function (r) {
        r.addEventListener('change', function () { applySearchMode(this.value); });
      });
      Array.prototype.forEach.call(menu.querySelectorAll('input[name="smScope"], #smCase, #smWhole, #smRegex'),
        function (el) {
          el.addEventListener('change', function () {
            setSearchPrefs({
              scope: (menu.querySelector('input[name="smScope"]:checked') || {}).value || 'all',
              case: !!(document.getElementById('smCase') || {}).checked,
              whole: !!(document.getElementById('smWhole') || {}).checked,
              regex: !!(document.getElementById('smRegex') || {}).checked
            });
            refreshSearchForPrefs();
          });
        });
      var ra = document.getElementById('smReplaceAll');
      if (ra) ra.addEventListener('click', runReplaceAll);
    }
    if (searchInput) {
      searchInput.addEventListener('focus', function () { openSearchMenu(true); });
      searchInput.addEventListener('click', function () { openSearchMenu(true); });
    }
    var mobileSearch = document.getElementById('mobileSearchButton');
    if (mobileSearch) mobileSearch.addEventListener('click', function () {
      pendingSearch = '';
      setView('search', { persist: false, openDrawer: true, reload: currentView === 'search' });
    });

    document.addEventListener('mousedown', function (ev) {
      var t = ev.target;
      if (fontMenu && !fontMenu.hasAttribute('hidden') &&
          !fontMenu.contains(t) && !(t.closest && t.closest('.font-adjust-control'))) {
        fontMenu.setAttribute('hidden', '');
      }
      if (moreMenu && !moreMenu.hasAttribute('hidden') &&
          !moreMenu.contains(t) && !(t.closest && t.closest('#moreButton'))) {
        moreMenu.setAttribute('hidden', '');
      }
      // 搜索选项下拉：点面板外面就收起来
      var sm = document.getElementById('searchMenu');
      if (sm && !sm.hidden && !sm.contains(t) && !(t.closest && t.closest('#globalSearch'))) {
        sm.hidden = true;
      }
    });

    document.addEventListener('keydown', function (ev) {
      var meta = ev.ctrlKey || ev.metaKey;
      if (meta && (ev.key === 'k' || ev.key === 'K')) {
        ev.preventDefault();
        if (searchInput && !isMobile()) { searchInput.focus(); searchInput.select(); }
        else openSearch('');
        return;
      }
      if (ev.key === 'Escape') {
        if (fontMenu) fontMenu.setAttribute('hidden', '');
        if (moreMenu) moreMenu.setAttribute('hidden', '');
        openSearchMenu(false);
        if (body.classList.contains('drawer-open')) closeDrawer();
        return;
      }
      if (meta && ev.key === '\\') { ev.preventDefault(); toggleSidebar(); }
    });

    window.addEventListener('popstate', function () {
      var url = initialTopicUrl();
      if (!url) return;
      historyMode = 'none';
      var mode = 'none';
      currentPage = url;
      try {
        if (contentFrame.contentWindow) contentFrame.contentWindow.location.href = url;
        else contentFrame.src = url;
      } catch (e) { contentFrame.src = url; }
      syncNavCurrent(true);         /* 浏览器前进/后退也算用户操作 */
      void mode;
    });

    /* 搜索页请求：打开某篇 + 高亮 */
    window.addEventListener('message', function (ev) {
      var d = ev && ev.data;
      if (!d || typeof d !== 'object') return;
      if (d.type !== 'webhelp:highlight') return;
      var words = (d.words || []).slice();
      if (!words.length) return;
      var want = d.page ? topicUrl(d.page) : '';
      /* 目标就是当前这篇（没有发生跳转）时，立刻高亮；否则留给 load 之后 */
      if (contentReady && (!want || want === currentPage)) {
        applyHighlight({ type: 'webhelp:apply-highlight', words: words });
      } else {
        pendingHighlight = words;
      }
    });

    if (contentFrame) contentFrame.addEventListener('load', function () {
      paintFrames();
      contentReady = true;
      /* ⚠️ 兜底：如果正文 iframe 里载入的其实是**站点外壳自己**，说明这一页在线上
         根本不存在（Cloudflare Pages 对未知路径回 200 + 首页 index.html）。
         这时绝不能再把它的路径写回 ?page=（会把乱码写进地址栏），
         而是在正文区给一个说得清的面板。 */
      if (showMissingPageNotice()) return;
      syncNavCurrent(false);        /* 首屏加载不展开目录 */
      var url = '';
      var pageUrl = '';
      try {
        var path = contentFrame.contentWindow.location.pathname;
        pageUrl = 'topics/' + decodeURIComponent(path.split('/').pop() || '');
        var hash = contentFrame.contentWindow.location.hash || '';
        url = pageUrl + hash;
      } catch (e) {}
      if (pageUrl && pageUrl !== 'topics/' && pageUrl !== 'topics/index.htm') {
        currentPage = pageUrl;
        if (lastNavigate === url) {
          lastNavigate = '';            // URL 已由 navigate() 写好，不再重复
        } else {
          updateUrl(url, 'replace');    // 首次进入 / 直接打开某个 topic（含 #片段）
        }
      }
      flushHighlight();
      announce(document.title);
      /* 编辑模式下的新页：让 editor.js 直接进可编辑状态（它自己也会问 HB.on，
         这里再推一次是为了「保存后刷新回来」也能立刻可编辑）。 */
      if (HB.on) {
        var ed = hbEditor();
        if (ed && ed.setEditing) { try { ed.setEditing(true); } catch (e) {} }
        hbSyncPageNote();      // 换了页要重新判断「这一页正文能不能改」
      }
    });

    if (navFrame) navFrame.addEventListener('load', function () {
      paintFrames();
      hbNotifyNav();
    });

    try {
      window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', function () {
        if (state.theme === 'system') applyTheme();
      });
    } catch (e) {}
  }

  /* ================================================================ 编辑模式（HB）
     为什么状态放在**外壳**里而不是正文页里：正文 iframe 每翻一页就被
     navigate() 换掉一次地址（= 整页重载），页内变量全丢。用户 2026-09-23 的
     原话是「为什么我不能复制子分级内容粘贴后直接再点击子分级内容复制再粘贴，
     为啥非得就有一个必须保存」，根因就在这里 —— 老实现只能靠「先保存」把内容
     落到磁盘，否则一切换页就没了。

     现在的模型：
       · HB.pending[源md路径] = 这一页改过的正文（切页前 collect() 存进来）
       · HB.ops[]            = 待保存的目录结构改动（左栏拖动/删除/新建的记录）
       · 「保存全部」把两者一起发给 /__edit/save_batch，服务端**一次性**写入 +
         只重建一次，然后整壳刷新。
     ⚠️ HB 必须在 iframe 之前就存在：index.htm 里目录 iframe 在 shell.js 之前
        开始加载，所以 contents.htm 那边做了「立即试一次 + 400ms 再试一次」。 */

  var HB = {
    on: false,
    pending: {},          // 源 md 相对路径 -> {path,html,body_md,title,status,base_mtime,source,dirty}
    ops: [],              // 待保存的目录结构改动 [{op,args,label}]
    api: false,           // /__edit/* 是否可用（只读服务 / 公网 → false）
    draftApi: false,      // 服务端 /__edit/draft 是否可用（旧版服务没有）
    draftCandidate: null, // 开机时读到的草稿（本地或服务端较新的那份）
    draftTimer: 0,
    serverDraftTimer: 0,
    draftWarned: false
  };
  window.HB = HB;
  /* 正文页（editor.js）和目录树（contents.htm）通过 window.parent.HB 反过来调这几个。
     ⚠️ 少暴露一个，那边调起来就是「TypeError: h.xxx is not a function」——
        而目录 iframe 里的拖动是写在 promise 回调里的，异常会被吞掉，
        表现成「拖了半天什么都没发生」，极难查（2026-09-23 就是这么踩的）。 */
  HB.enter = hbEnter;
  HB.exit = hbExit;
  HB.saveAll = hbSaveAll;
  HB.addOp = hbAddOp;
  HB.stash = hbStash;
  HB.updateBar = hbUpdateBar;
  HB.syncPageNote = hbSyncPageNote;
  HB.setSearchMode = setSearchMode;
  HB.getSearchMode = function () { return searchPrefs.mode; };
  HB.getSearchPrefs = function () { return Object.assign({}, searchPrefs); };
  HB.getCurrentPage = function () { return currentPage || ''; };
  HB.openSearch = openSearch;
  HB.exportPending = hbExportPending;
  HB.getDraftInfo = hbGetDraftInfo;

  var editBar = document.getElementById('editBar');
  var editBarCount = document.getElementById('editBarCount');
  var editSaveAllButton = document.getElementById('editSaveAllButton');
  var editExportButton = document.getElementById('editExportButton');
  var editModeButton = document.getElementById('editModeButton');
  var draftBar = document.getElementById('draftBar');
  var draftBarText = document.getElementById('draftBarText');
  var saveFailModal = document.getElementById('saveFailModal');
  var saveFailSummary = document.getElementById('saveFailSummary');
  var saveFailList = document.getElementById('saveFailList');
  var saveFailDraft = document.getElementById('saveFailDraft');
  var saveFailRepair = document.getElementById('saveFailRepair');
  var saveFailForce = document.getElementById('saveFailForce');
  var EDIT_MODE_KEY = (CFG.storagePrefix || 'webhelp.') + 'editmode';
  var DRAFT_KEY = (CFG.storagePrefix || 'webhelp.') + 'hb.draft.v1';

  function hbToast(msg, bad) {
    var t = document.createElement('div');
    t.className = 'hb-shell-toast' + (bad ? ' bad' : '');
    t.textContent = msg;
    document.body.appendChild(t);
    setTimeout(function () { t.classList.add('on'); }, 10);
    setTimeout(function () {
      t.classList.remove('on');
      setTimeout(function () { t.remove(); }, 400);
    }, 3200);
  }

  /* 正文页里的编辑器钩子（editor.js 暴露的 window.HB）。
     ⚠️ 自动生成的目录页（合成节点页）也会暴露一个 editable:false 的存根 ——
     所以「拿到了 HB」不等于「这一页能编辑」，要再看 editable。 */
  function hbEditor() {
    try {
      var w = contentFrame && contentFrame.contentWindow;
      return (w && w.HB) || null;
    } catch (e) { return null; }
  }

  /* 把「这一页正文能不能改」同步到界面上。
     用户 2026-09-23 报的「点编辑没反应」就是撞在自动目录页上：编辑栏出来了、
     正文什么都不发生、一句提示都没有。现在明确说出来。 */
  function hbSyncPageNote() {
    var ed = hbEditor();
    var canEdit = !!(ed && ed.editable !== false);
    HB.pageEditable = canEdit;
    // 提示放在 tooltip 里（编辑栏不再用一整行文字，用户明确说两行按钮太挤）
    var hint = document.getElementById('editBarHint');
    if (hint) {
      hint.title = canEdit
        ? '左栏可直接拖动分级；拖到最下面的垃圾箱就删'
        : '本页是自动生成的目录页（没有源文件），正文改不了；但左栏目录照样能拖动整理';
      hint.classList.toggle('bad', !canEdit);
    }
    return canEdit;
  }

  function hbToken() {
    try { return window.localStorage.getItem('webhelp.edit.token') || ''; } catch (e) { return ''; }
  }

  function hbApi(path, body) {
    var opt = { method: 'GET', headers: {} };
    if (body !== undefined) {
      opt.method = 'POST';
      opt.headers['Content-Type'] = 'application/json';
      opt.body = JSON.stringify(body);
    }
    var tk = hbToken();
    if (tk) opt.headers['X-Edit-Token'] = tk;
    return fetch(path, opt).then(function (r) { return r.json(); });
  }

  function hbEditorHostOK() {
    if (/[?&]edit=1/.test(location.search)) return true;
    if (location.protocol === 'file:') return false;
    var h = location.hostname;
    return h === 'localhost' || h === '127.0.0.1' || h === '::1' || h === '' ||
           /^192\.168\./.test(h) || /^10\./.test(h) ||
           /^172\.(1[6-9]|2\d|3[01])\./.test(h);
  }

  /** 把当前正文页改过的内容收进 HB.pending（切页前 / 保存前 / 看计数时都调） */
  function hbStash() {
    if (!HB.on) return;
    var ed = hbEditor();
    if (!ed || !ed.collect) return;
    var patch = null;
    try { patch = ed.collect(); } catch (e) { return; }
    if (!patch || !patch.path) return;
    if (!patch.dirty) {
      // 没动过这一页就别占着位置，否则每次保存都要重写一遍所有翻过的页
      if (HB.pending[patch.path] && !HB.pending[patch.path].dirty) delete HB.pending[patch.path];
      hbScheduleDraft();
      return;
    }
    HB.pending[patch.path] = patch;
    hbScheduleDraft();
  }

  function hbDirtyCount() {
    hbStash();
    var n = 0;
    for (var k in HB.pending) {
      if (Object.prototype.hasOwnProperty.call(HB.pending, k) && HB.pending[k].dirty) n++;
    }
    return n;
  }

  function hbUpdateBar() {
    if (editBarCount) {
      var n = hbDirtyCount(), m = HB.ops.length;
      var bits = [];
      if (n) bits.push(n + ' 页正文');
      if (m) bits.push(m + ' 项目录改动');
      editBarCount.textContent = bits.length ? ('待保存：' + bits.join(' · ')) : '没有改动';
    }
    if (editSaveAllButton) editSaveAllButton.classList.toggle('hb-armed', hbDirtyCount() > 0 || HB.ops.length > 0);
    if (editExportButton) editExportButton.disabled = !(hbDirtyCount() > 0 || HB.ops.length > 0);
    hbScheduleDraft();
  }

  function hbAddOp(entry) {
    HB.ops.push(entry);
    hbUpdateBar();
  }

  function hbNotifyNav() {
    try {
      var w = navFrame && navFrame.contentWindow;
      if (w && w.hbSetEditMode) w.hbSetEditMode();
    } catch (e) {}
  }

  /* 编辑模式的「一次性续期」标记。
     ⚠️ 只在**保存成功后的自动刷新**之前写，hbBoot 读到就立刻消费掉。
     以前是「进编辑模式就写、永远不删」—— 结果是只要点过一次编辑，
     这个标签页之后每次打开都自动进编辑模式，用户会说「一打开就启用了编辑模式」
     而且一旦哪里卡住就再也退不出来（2026-09-23 实测）。
     现在：手动进入不写标记 → 手动 F5 一律回阅读态；只有「保存后刷新」才续期一次。 */
  function hbFlagSet(on) {
    try {
      if (on) window.sessionStorage.setItem(EDIT_MODE_KEY, '1');
      else window.sessionStorage.removeItem(EDIT_MODE_KEY);
    } catch (e) {}
  }

  function hbEnter(silent) {
    if (HB.on) return;
    HB.on = true;
    body.classList.add('hb-editing');
    if (editBar) editBar.hidden = false;
    if (editModeButton) editModeButton.hidden = true;
    hbNotifyNav();
    try { hbUpdateBar(); } catch (e) {}
    var ed = hbEditor();
    if (ed && ed.setEditing) { try { ed.setEditing(true); } catch (e) {} }
    var canEdit = hbSyncPageNote();
    if (!silent) {
      hbToast(canEdit
        ? '编辑模式：随便翻页随便改，最后点一次「保存全部」才落盘'
        : '这一页是自动生成的目录页（没有源文件），正文改不了；左栏目录照样能拖动整理',
        !canEdit);
    }
  }

  function hbReloadAll(delay) {
    setTimeout(function () { window.location.reload(); }, delay || 700);
  }

  /* 退出编辑。⚠️ 这个函数**永远不能变成静默无效** ——
     它是用户唯一的出口。所以「有没有未保存改动」的判断整段包在 try/catch 里，
     就算读正文 iframe 时抛异常，也照样清状态、删标记、刷新。 */
  function hbExit() {
    if (!HB.on) return;
    var dirty = 0;
    try { dirty = hbDirtyCount(); } catch (e) { dirty = 0; }
    if ((dirty || HB.ops.length) &&
        !window.confirm('还有没保存的改动，退出编辑会全部丢掉。确定退出？')) return;
    hbClearDrafts();
    HB.on = false;
    HB.pending = {};
    HB.ops = [];
    hbFlagSet(false);
    window.location.reload();
  }

  /* 放弃改动：留在编辑模式（这是有意的），但**删掉续期标记**，
     这样用户之后自己按 F5 就会回到阅读态。 */
  function hbDiscard() {
    if (!window.confirm('放弃全部未保存的改动？目录上拖过的改动也会一起撤销。')) return;
    hbClearDrafts();
    HB.pending = {};
    HB.ops = [];
    hbFlagSet(false);
    window.location.reload();
  }

  function hbUndoOp() {
    if (!HB.ops.length) { hbToast('没有可撤销的目录改动'); return; }
    var last = HB.ops.pop();
    hbUpdateBar();
    /* 撤销的实现是「弹掉最后一个 op + 重载目录 iframe」：目录 iframe 会从磁盘上的
       树重建，再把剩下的 op 依序重放（contents.htm 的 replayOps）。没有逆操作，
       也就不会出现「DOM 和 op 序列对不上」的状态。 */
    try {
      if (navFrame && navFrame.contentWindow) navFrame.contentWindow.location.reload();
    } catch (e) { if (navFrame) navFrame.src = NAV_VIEWS[currentView].src; }
    hbToast('已撤销：' + (last.label || last.op));
  }

  /* ---------------------------------------------------------------- 草稿与留痕
     2026-10-23 事故：批量保存被校验拦住后，27 页改动只存在 HB.pending 里，
     刷新/关标签就全没了；服务端也把整包请求直接丢弃。
     现在三层兜底：
       1) 本地 localStorage（1.2s 防抖，pagehide 同步冲刷）；
       2) 服务端 work/edit-drafts/autosave.json（6s 防抖，端点不存在就静默降级）；
       3) 失败时服务端写 pages/ + report.json + report.md 的「失败包」。
     恢复入口是左下角的草稿条；不自动恢复、不自动进编辑模式。 */

  function hbDraftHasContent(d) {
    if (!d) return false;
    var pending = d.pending || {};
    for (var k in pending) {
      if (Object.prototype.hasOwnProperty.call(pending, k) && pending[k] && pending[k].dirty) return true;
    }
    return !!(d.ops && d.ops.length);
  }

  function hbDraftPayload() {
    var pending = {};
    for (var k in HB.pending) {
      if (Object.prototype.hasOwnProperty.call(HB.pending, k)) pending[k] = HB.pending[k];
    }
    return { v: 1, ts: Date.now(), pending: pending, ops: HB.ops.slice() };
  }

  function hbLocalReadDraft() {
    try {
      var raw = window.localStorage.getItem(DRAFT_KEY);
      if (!raw) return null;
      var d = JSON.parse(raw);
      if (!d || d.v !== 1 || !d.pending || typeof d.pending !== 'object') return null;
      d.ops = Array.isArray(d.ops) ? d.ops : [];
      return d;
    } catch (e) { return null; }
  }

  function hbLocalClearDraft() {
    try { window.localStorage.removeItem(DRAFT_KEY); } catch (e) {}
  }

  function hbLocalSaveDraft() {
    if (!HB.on) return;
    var data = hbDraftPayload();
    if (!hbDraftHasContent(data)) { hbLocalClearDraft(); return; }
    try {
      window.localStorage.setItem(DRAFT_KEY, JSON.stringify(data));
    } catch (e) {
      if (!HB.draftWarned) {
        HB.draftWarned = true;
        hbToast('浏览器本地存储已满，草稿没能写进 localStorage；请点「导出改动」', true);
      }
    }
  }

  function hbServerSaveDraft() {
    if (!HB.on || !HB.draftApi || !hbDraftHasContent(HB)) return;
    var items = [];
    for (var k in HB.pending) {
      if (!Object.prototype.hasOwnProperty.call(HB.pending, k)) continue;
      var p = HB.pending[k];
      if (!p.dirty) continue;
      items.push({
        path: p.path, html: p.source ? null : p.html, body_md: p.source ? p.body_md : null,
        title: p.title, status: p.status, base_mtime: p.base_mtime, source: p.source
      });
    }
    var body = { items: items, ops: HB.ops };
    try {
      if (JSON.stringify(body).length > 12 * 1024 * 1024) {
        hbToast('改动太大，服务端自动草稿跳过；已保存在浏览器本地', true);
        return;
      }
    } catch (e) { return; }
    hbApi('/__edit/draft', body).then(function (r) {
      if (!r || !r.ok) HB.draftApi = false;   // 旧版服务没有这个端点：静默降级
    }).catch(function () {});
  }

  function hbClearServerDraft() {
    if (!HB.draftApi) return;
    try {
      var headers = { 'Content-Type': 'application/json' };
      var tk = hbToken();
      if (tk) headers['X-Edit-Token'] = tk;
      fetch('/__edit/draft', {
        method: 'POST', headers: headers,
        body: JSON.stringify({ clear: true }), keepalive: true
      }).catch(function () {});
    } catch (e) {}
  }

  function hbClearDrafts() {
    hbLocalClearDraft();
    if (HB.draftTimer) { clearTimeout(HB.draftTimer); HB.draftTimer = 0; }
    if (HB.serverDraftTimer) { clearTimeout(HB.serverDraftTimer); HB.serverDraftTimer = 0; }
    hbClearServerDraft();
    HB.draftCandidate = null;
    hbDraftHide();
  }

  function hbScheduleDraft() {
    if (!HB.on) return;
    if (HB.draftTimer) clearTimeout(HB.draftTimer);
    HB.draftTimer = setTimeout(function () {
      HB.draftTimer = 0;
      hbLocalSaveDraft();
    }, 1200);
    if (HB.draftApi && !HB.serverDraftTimer) {
      HB.serverDraftTimer = setTimeout(function () {
        HB.serverDraftTimer = 0;
        hbServerSaveDraft();
      }, 6000);
    }
  }

  function hbExportPayload(payload) {
    var data = payload || hbDraftPayload();
    if (!hbDraftHasContent(data)) { hbToast('没有可导出的改动'); return; }
    data.exported_at = new Date().toISOString();
    data.exported_from = location.href;
    var n = 0;
    for (var k in data.pending) {
      if (Object.prototype.hasOwnProperty.call(data.pending, k) && data.pending[k].dirty) n++;
    }
    var blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = 'hb-pending-' + new Date().toISOString().replace(/[:.]/g, '-') + '.json';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 2000);
    hbToast('已导出改动 JSON（' + n + ' 页正文、' + (data.ops || []).length + ' 项目录改动）');
  }

  function hbExportPending() {
    if (!hbDraftHasContent(HB)) { hbToast('没有可导出的改动'); return; }
    hbLocalSaveDraft();
    hbExportPayload(hbDraftPayload());
  }

  function hbGetDraftInfo() {
    var local = hbLocalReadDraft();
    return {
      local: local ? { ts: local.ts, pages: hbDraftHasContent(local) } : null,
      candidate: HB.draftCandidate ? { ts: HB.draftCandidate.ts, pages: hbDraftHasContent(HB.draftCandidate) } : null,
      server: !!HB.draftApi
    };
  }

  function hbDraftHide() {
    if (draftBar) draftBar.hidden = true;
  }

  function hbDraftShow(draft, source) {
    if (!draft || !hbDraftHasContent(draft)) return;
    HB.draftCandidate = draft;
    HB.draftSource = source || 'local';
    var pages = 0, ops = (draft.ops || []).length;
    for (var k in draft.pending) {
      if (Object.prototype.hasOwnProperty.call(draft.pending, k) && draft.pending[k].dirty) pages++;
    }
    var when = draft.ts ? new Date(draft.ts).toLocaleString() : '时间未知';
    if (draftBarText) {
      draftBarText.textContent = '发现 ' + pages + ' 页未保存草稿（' + when + '）' +
        (ops ? ' · ' + ops + ' 项目录改动' : '') +
        (HB.on ? ' · 当前已在编辑模式' : '');
    }
    if (draftBar) draftBar.hidden = false;
  }

  function hbDraftRestore() {
    var d = HB.draftCandidate;
    if (!d) { hbToast('没有可恢复的草稿', true); return; }
    if (!HB.api) { hbToast('编辑服务还没连上，等页面底部出现「✎ 编辑」后再点恢复', true); return; }
    if (HB.on && !window.confirm('把草稿合并到当前未保存的改动？同一页以当前内容为准。')) return;
    var pending = {}, k;
    for (k in d.pending) {
      if (Object.prototype.hasOwnProperty.call(d.pending, k)) pending[k] = d.pending[k];
    }
    for (k in HB.pending) {
      if (Object.prototype.hasOwnProperty.call(HB.pending, k)) pending[k] = HB.pending[k];
    }
    HB.pending = pending;
    var ops = (d.ops || []).slice();
    if (HB.ops && HB.ops.length) ops = ops.concat(HB.ops);
    HB.ops = ops;
    HB.draftCandidate = null;
    hbDraftHide();
    if (!HB.on) {
      hbEnter();          // setEditing(true) 会把当前页的 pending 自动贴回去
    } else {
      hbUpdateBar();
      var ed = hbEditor();
      if (ed && ed.restore && ed.path && HB.pending[ed.path]) {
        try { ed.restore(HB.pending[ed.path]); } catch (e) {}
      }
      hbToast('已把草稿合并到当前编辑');
    }
    hbScheduleDraft();
  }

  function hbDraftDiscard() {
    if (!window.confirm('丢弃这份未保存的草稿？丢弃后只能从导出文件或 work/edit-drafts 里找。')) return;
    hbClearDrafts();
    hbToast('已丢弃草稿');
  }

  function hbSaveFailHide() {
    if (saveFailModal) saveFailModal.hidden = true;
  }

  function hbSaveFailShow(r) {
    r = r || {};
    var errs = r.errors || [];
    var lines = [];
    if (errs.length) {
      errs.slice(0, 8).forEach(function (e) {
        var line = e.line ? (' 第 ' + e.line + ' 行') : '';
        lines.push('· ' + (e.title || e.path || '未知页面') + line + '：' + (e.error || '未知错误'));
        if (e.preview) lines.push('   标题：' + e.preview);
      });
      if (errs.length > 8) lines.push('…还有 ' + (errs.length - 8) + ' 页');
    } else {
      lines.push(r.error || '未知错误');
    }
    if (saveFailSummary) {
      saveFailSummary.textContent = r.error || '保存没有生效，改动还在浏览器里。';
    }
    if (saveFailList) saveFailList.textContent = lines.join('\n');
    if (saveFailDraft) {
      saveFailDraft.textContent = r.draft_dir
        ? ('服务端草稿与报告：' + r.draft_dir)
        : '浏览器本地草稿已保存；也可以点「导出改动 JSON」把改动带走。';
    }
    var canRepair = false;
    var hasConflict = false;
    errs.forEach(function (e) {
      if (e.error_kind === 'heading_bloat' || (e.headings && e.headings.length)) canRepair = true;
      if (e.conflict) hasConflict = true;
    });
    if (saveFailRepair) saveFailRepair.disabled = !canRepair;
    // 409 是「磁盘文件已经变了」，强存会再撞一次同样的 409；这时只该导出/刷新，不该覆盖。
    if (saveFailForce) saveFailForce.disabled = !errs.length || hasConflict;
    if (saveFailModal) saveFailModal.hidden = false;
  }

  function hbErrorsRepairable(r) {
    var errs = (r && r.errors) || [];
    if (!errs.length) return false;
    return errs.every(function (e) {
      return !e.conflict && (e.error_kind === 'heading_bloat' ||
        (e.headings && e.headings.length));
    });
  }

  function hbSaveAll(opts) {
    opts = opts || {};
    if (!HB.on) { hbToast('现在不在编辑模式（先点顶栏的「✎ 编辑」）', true); return; }
    hbSaveFailHide();
    // ⚠️ 收集/刷新计数都可能抛（要读正文 iframe），但**不能因此让整个保存静默失效**
    try { hbStash(); } catch (e) {}
    try { hbUpdateBar(); } catch (e) {}
    var items = [];
    for (var k in HB.pending) {
      if (!Object.prototype.hasOwnProperty.call(HB.pending, k)) continue;
      var p = HB.pending[k];
      if (!p.dirty) continue;
      items.push({
        path: p.path,
        html: p.source ? null : p.html,
        body_md: p.source ? p.body_md : null,
        title: p.title,
        status: p.status,
        base_mtime: p.base_mtime,
        // 服务端 _prepare_save 收到的是整个 item，所以 force/repair 放这里就能生效。
        // 旧版服务会忽略这两个字段（行为退回原来的「失败就拒绝」），不会写坏东西。
        force: !!opts.force,
        repair: !!opts.repair
      });
    }
    if (!items.length && !HB.ops.length) { hbToast('没有要保存的改动'); return; }
    hbToast((opts.repair ? '自动修复并重存…' : opts.force ? '按现状强存…' : '保存中…') +
            '（正文 ' + items.length + ' 页、目录 ' + HB.ops.length + ' 项）');
    hbApi('/__edit/save_batch', { items: items, ops: HB.ops }).then(function (r) {
      if (!r || !r.ok) {
        /* 「保存都要生效」：标题结构类错误先自动 repair 一次，用户不用看懂弹窗。
           只有自动修完仍失败、或 409 / front matter 硬错误，才弹窗让人接手。 */
        if (!opts.repair && !opts.force && !opts._retried && hbErrorsRepairable(r)) {
          hbToast('检测到标题结构异常，正在自动修复并重存…');
          return hbSaveAll({ repair: true, _retried: true });
        }
        // 先把改动钉在两处，再弹窗 —— 顺序不能反：弹窗一出现用户就可能刷新。
        hbLocalSaveDraft();
        hbServerSaveDraft();
        hbSaveFailShow(r || {});
        hbToast('保存失败，改动已留草稿；看弹窗里的报告', true);
        return;
      }
      HB.pending = {};
      HB.ops = [];
      hbClearDrafts();
      hbUpdateBar();
      var sec = (r.rebuild && r.rebuild.sec) ? r.rebuild.sec + ' 秒' : '瞬间';
      var extra = '';
      if (r.repair_fixes && r.repair_fixes.length) extra = '，自动修复 ' + r.repair_fixes.length + ' 处标题';
      if (r.forced) extra += '，含确认强存';
      hbToast('已保存 ' + r.saved + ' 页正文、' + r.ops + ' 项目录改动' + extra +
              '（重建 ' + sec + '），正在刷新…');
      hbFlagSet(true);        // 只给紧随其后的这次刷新续期，刷新后自动回到编辑模式
      hbReloadAll(800);
    }).catch(function () {
      hbLocalSaveDraft();
      hbSaveFailShow({ error: '连不上本地编辑服务；改动已保存在浏览器本地草稿里。' });
      hbToast('保存失败：连不上本地编辑服务', true);
    });
  }

  /* 服务端 autosave 存的是「请求里的 items」，和外壳内存里的 pending 形状不同，
     这里翻成同一套 patch，恢复条/合并逻辑才能复用。 */
  function hbPendingFromServer(d) {
    var pending = {};
    (d && d.items ? d.items : []).forEach(function (it) {
      if (!it || !it.path) return;
      pending[it.path] = {
        path: it.path,
        title: it.title || '',
        status: it.status || '',
        base_mtime: it.base_mtime,
        source: !!it.source,
        dirty: true,
        html: it.source ? null : (it.html || ''),
        body_md: it.source ? (it.body_md || '') : null
      };
    });
    return { v: 1, ts: (d && d.ts) || 0, pending: pending, ops: (d && d.ops) || [] };
  }

  function hbLoadServerDraft(localDraft) {
    if (!HB.draftApi) return;
    hbApi('/__edit/draft').then(function (r) {
      var d = r && r.draft;
      if (!d) return;
      var cand = hbPendingFromServer(d);
      if (!hbDraftHasContent(cand)) return;
      if (!localDraft || (+cand.ts || 0) > (+localDraft.ts || 0)) hbDraftShow(cand, 'server');
    }).catch(function () {});
  }

  function hbBoot() {
    var btn = editModeButton;
    if (!btn) return;
    /* 编辑条上的按钮先接上（它们只在编辑模式里可见，接早接晚无所谓，
       但必须在 hbBoot 提前 return 之前接好，否则公网下这几个按钮永远没反应）。 */
    var undoBtn = document.getElementById('editUndoButton');
    if (undoBtn) undoBtn.addEventListener('click', hbUndoOp);
    if (editExportButton) editExportButton.addEventListener('click', hbExportPending);
    /* 回收站：真正的 UI 在目录 iframe 里（那边已经有 ctx-* 对话框样式），
       这里只负责转发一次点击。 */
    var trashBtn = document.getElementById('editTrashButton');
    if (trashBtn) trashBtn.addEventListener('click', function () {
      try {
        var w = document.getElementById('navFrame').contentWindow;
        if (w && typeof w.hbOpenTrash === 'function') w.hbOpenTrash();
        else hbToast('目录还没加载好，稍后再试', true);
      } catch (e) { hbToast('打不开回收站：' + (e && e.message ? e.message : e), true); }
    });
    var discardBtn = document.getElementById('editDiscardButton');
    if (discardBtn) discardBtn.addEventListener('click', hbDiscard);
    var exitBtn = document.getElementById('editExitButton');
    if (exitBtn) exitBtn.addEventListener('click', hbExit);
    if (editSaveAllButton) editSaveAllButton.addEventListener('click', function () { hbSaveAll(); });

    /* 保存失败弹窗 / 草稿条：这些不依赖编辑服务，先接上。 */
    var failClose = document.getElementById('saveFailClose');
    if (failClose) failClose.addEventListener('click', hbSaveFailHide);
    var failExport = document.getElementById('saveFailExport');
    if (failExport) failExport.addEventListener('click', hbExportPending);
    if (saveFailRepair) saveFailRepair.addEventListener('click', function () {
      hbSaveFailHide();
      hbSaveAll({ repair: true });
    });
    if (saveFailForce) saveFailForce.addEventListener('click', function () {
      if (!window.confirm('确认按现状强存？标题里的整段正文会原样保留，check.py 之后仍会报问题。')) return;
      hbSaveFailHide();
      hbSaveAll({ force: true });
    });
    var draftRestore = document.getElementById('draftRestoreButton');
    if (draftRestore) draftRestore.addEventListener('click', hbDraftRestore);
    var draftExport = document.getElementById('draftExportButton');
    if (draftExport) draftExport.addEventListener('click', function () {
      if (HB.draftCandidate) hbExportPayload(HB.draftCandidate);
      else hbExportPending();
    });
    var draftDiscard = document.getElementById('draftDiscardButton');
    if (draftDiscard) draftDiscard.addEventListener('click', hbDraftDiscard);

    if (!hbEditorHostOK()) return;          // 公网：一个请求都不发
    var localDraft = hbLocalReadDraft();
    if (localDraft && hbDraftHasContent(localDraft)) hbDraftShow(localDraft, 'local');

    hbApi('/__edit/ping').then(function (r) {
      if (!r || !r.ok) return;
      HB.api = r.edit_ok !== false;
      HB.draftApi = !!(r.caps && r.caps.draft);
      btn.hidden = !HB.api;
      paintSearchPrefs();          // 公网/本地决定「范围/正则/替换」能不能用
      btn.addEventListener('click', function () {
        /* ⚠️ 一定要包 try/catch：这是用户唯一的入口，抛异常就等于「点了没反应」，
           而这个词已经让用户报过一次障了（2026-09-23）。 */
        try { if (HB.on) hbExit(); else hbEnter(); }
        catch (err) { hbToast('切换编辑模式出错：' + (err && err.message ? err.message : err), true); }
      });
      /* 「一次性续期」：只有**保存成功之后的那一次刷新**才自动回到编辑模式。
         读到就立刻删掉 —— 所以用户之后自己按 F5、或者关掉重开，一律回阅读态。
         （以前是「进过编辑模式就永远记住」，一旦哪里卡住就再也退不出来。） */
      var want = false;
      try {
        want = window.sessionStorage.getItem(EDIT_MODE_KEY) === '1';
        if (want) window.sessionStorage.removeItem(EDIT_MODE_KEY);
      } catch (e) {}
      if (want && HB.api) hbEnter(true);
      hbLoadServerDraft(localDraft);
    }).catch(function () { /* 只读服务：保持纯阅读 */ });

    document.addEventListener('keydown', function (ev) {
      if (!(ev.ctrlKey || ev.metaKey)) return;
      var k = (ev.key || '').toLowerCase();
      if (k === 's' && HB.on) { ev.preventDefault(); hbSaveAll(); }
      if (k === 'e') { ev.preventDefault(); HB.on ? hbExit() : hbEnter(); }
    });
    window.addEventListener('beforeunload', function (ev) {
      try { hbLocalSaveDraft(); } catch (e) {}
      var d = 0;
      try { d = hbDirtyCount(); } catch (e) { d = 0; }
      if (HB.on && (d || HB.ops.length)) { ev.preventDefault(); ev.returnValue = ''; }
    });
    /* pagehide 是手机/关标签最后能同步执行的时机：localStorage 写入是同步的，
       所以这里一定能把「最后一次改动」钉住。 */
    window.addEventListener('pagehide', function () {
      try { hbLocalSaveDraft(); } catch (e) {}
    });
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'hidden') {
        try { hbLocalSaveDraft(); } catch (e) {}
      }
    });
    /* 目录 iframe 里的编辑器窗口（正文页）改完东西会 postMessage 过来报数 */
    window.addEventListener('message', function (ev) {
      var d = ev && ev.data;
      if (!d || typeof d !== 'object') return;
      if (d.type === 'webhelp:hb-dirty' || d.type === 'webhelp:hb-ops') hbUpdateBar();
      if (d.type === 'webhelp:hb-save-all') hbSaveAll();
    });
  }

  /* ================================================================ 自动互链的「返回」
     正文页里的 a[data-hbref] 由 topic-bridge.js 拦下来交给这里，所以外壳
     知道「从哪一页、滚到哪儿来的」，返回时能连滚动位置一起还原。

     ⚠️ 用户 2026-09-24 改了口径：**返回键不许自动消失**。
        「点击超链接跳跃后，返回的按钮改为不消失，只能点小叉消掉，让用户可以随时回去」。
        上一版是 `setTimeout(refBackHide, 5000)`——跳过去才看两眼，返回键就没了，
        读者只能靠浏览器后退键（在 iframe 外壳里还不一定好使）。
        现在只在两种情况下消失：① 点了返回；② 点了小叉。 */
  var refBack = document.getElementById('refBack');
  var refBackGo = document.getElementById('refBackGo');
  var refBackLabel = document.getElementById('refBackLabel');
  var refBackClose = document.getElementById('refBackClose');
  var REFBACK = { from: '', scroll: 0, label: '' };

  function refBackHide() {
    if (!refBack) return;
    refBack.classList.remove('on');
    setTimeout(function () {
      if (refBack && !refBack.classList.contains('on')) refBack.hidden = true;
    }, 280);
  }

  function refBackShow() {
    if (!refBack) return;
    refBack.hidden = false;
    if (refBackLabel) refBackLabel.textContent = REFBACK.label || '刚才那一页';
    try { requestAnimationFrame(function () { refBack.classList.add('on'); }); }
    catch (e) { refBack.classList.add('on'); }
    // 这里**故意不设**自动隐藏定时器，见上面的注释。
  }

  function navigateRef(url, label) {
    if (!url) return;
    var from = currentPage;
    var y = 0;
    /* 2026-11-21 第八十二轮反馈：右下角「↩ 返回」要显示**跳转前来时那一页的页面名**，
       让读者知道点回去会落到哪；旧版 label 取的是被点链接的文字（= 目标页名），
       于是浮条上看到的永远是「现在的页面名」。锚点兜底仍用链接文字。 */
    var fromTitle = '';
    try {
      var doc = contentFrame.contentDocument;
      var h1 = doc && doc.querySelector('h1.topic-title');
      fromTitle = (h1 && h1.textContent ? h1.textContent : (doc && doc.title) || '').trim();
    } catch (e) {}
    navigate(url, { history: 'push' });
    var pageOnly = String(url).split('#')[0];
    if (!from || from === pageOnly) return;
    REFBACK.from = from;
    REFBACK.scroll = y;
    REFBACK.label = String(fromTitle || label || '').slice(0, 40);
    refBackShow();
  }

  function refBackReturn() {
    if (!REFBACK.from) { refBackHide(); return; }
    var target = REFBACK.from, y = REFBACK.scroll;
    navigate(target, { history: 'push' });
    // 等正文加载完再把滚动位置放回去（最多试 ~1.6 秒）
    var tries = 0;
    var t = setInterval(function () {
      tries++;
      if (contentReady || tries > 20) {
        clearInterval(t);
        try { contentFrame.contentWindow.scrollTo(0, y); } catch (e) {}
      }
    }, 80);
    refBackHide();
  }

  if (refBackGo) refBackGo.addEventListener('click', refBackReturn);
  if (refBackClose) refBackClose.addEventListener('click', refBackHide);
  HB.navigateRef = navigateRef;

  /* ================================================================ 错误反馈
     用户 2026-09-23 的要求：随手看到问题就报，**公网也要能报**
     （「我一般都在公网上看，没那闲工夫让家里电脑挂着我来查」）。

     所以这里有两条件路，运行时自己挑：
       · 本地跑 preview_server → POST /__edit/feedback，直接落盘 work/feedback/inbox/
       · 公网静态托管         → POST /api/feedback（Cloudflare Pages Function + KV，
                                 见 functions/api/feedback.js），我随时能读
     无论走哪条，提交前都会先写进 localStorage 的「反馈箱」；提交成功才出队。
     失败就留在箱里，顶栏按钮上挂个红点数字，可以「复制」出来贴给我，也能重发。 */

  var FB_KEY = (CFG.storagePrefix || 'webhelp.') + 'feedback.queue';
  var FB_DRAFT = (CFG.storagePrefix || 'webhelp.') + 'feedback.draft';
  var feedbackButton = document.getElementById('feedbackButton');
  var feedbackCount = document.getElementById('feedbackCount');

  function fbQueue() {
    try {
      var q = JSON.parse(window.localStorage.getItem(FB_KEY) || '[]');
      return Array.isArray(q) ? q : [];
    } catch (e) { return []; }
  }

  function fbSaveQueue(q) {
    try { window.localStorage.setItem(FB_KEY, JSON.stringify(q.slice(-50))); } catch (e) {}
    fbBadge();
  }

  function fbBadge() {
    if (!feedbackCount) return;
    var n = fbQueue().length;
    feedbackCount.hidden = n === 0;
    feedbackCount.textContent = n ? String(n) : '';
  }

  function fbDraft(text) {
    try {
      if (text === undefined) return window.localStorage.getItem(FB_DRAFT) || '';
      if (text) window.localStorage.setItem(FB_DRAFT, text);
      else window.localStorage.removeItem(FB_DRAFT);
    } catch (e) {}
    return '';
  }

  function fbMask(className) {
    var m = document.createElement('div');
    m.className = 'fb-mask ' + (className || '');
    document.body.appendChild(m);
    return m;
  }

  function fbBox(mask, title) {
    var b = document.createElement('div');
    b.className = 'fb-dialog';
    var h = document.createElement('h3');
    h.textContent = title;
    b.appendChild(h);
    mask.appendChild(b);
    mask.addEventListener('mousedown', function (e) { if (e.target === mask) mask.remove(); });
    return b;
  }

  function fbBtn(row, label, cls, fn) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'fb-btn' + (cls ? ' ' + cls : '');
    b.textContent = label;
    b.addEventListener('click', fn);
    row.appendChild(b);
    return b;
  }

  /** 发送一条反馈：先入队保底，成功再出队。 */
  function fbSend(payload, qid, done) {
    var send;
    if (HB.api) {
      send = hbApi('/__edit/feedback', payload);            // 本地：直接落盘
    } else {
      send = fetch('api/feedback', {                        // 公网：Pages Function + KV
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }).then(function (r) { return r.json(); });
    }
    send.then(function (r) {
      if (!r || !r.ok) throw new Error((r && (r.msg || r.error)) || '服务端没接受');
      fbSaveQueue(fbQueue().filter(function (x) { return x.qid !== qid; }));
      done(true, r);
    }).catch(function (err) {
      done(false, err);
    });
  }

  function fbEnqueue(payload) {
    var q = fbQueue();
    // 去重：发送失败后反复重试曾把同一条内容堆进队列几十份（第三十二轮 24 条重复）。
    // 同 page+quote+reason 视为同一条，直接复用已有条目。
    for (var i = 0; i < q.length; i++) {
      if (q[i].page === payload.page && q[i].quote === payload.quote &&
          q[i].reason === payload.reason) {
        return q[i].qid;
      }
    }
    var qid = 'q' + Date.now() + Math.floor(Math.random() * 1000);
    q.push(Object.assign({ qid: qid }, payload));
    fbSaveQueue(q);
    return qid;
  }

  function openFeedback(info) {
    var quote = String((info && info.quote) || '').trim();
    var pageUrl = currentPage || (info && info.page) || '';
    var pageTitle = '';
    try {
      pageTitle = (window.SITE_CONFIG && window.SITE_CONFIG.pageTitles &&
                   window.SITE_CONFIG.pageTitles[pageUrl]) || '';
      if (!pageTitle) pageTitle = contentFrame.contentDocument.title || '';
    } catch (e) { pageTitle = (info && info.title) || ''; }

    // 打开弹窗时先收起正文里的选中气泡
    try {
      if (contentFrame.contentWindow.hbHideFeedbackBubble) {
        contentFrame.contentWindow.hbHideFeedbackBubble();
      }
    } catch (e) {}

    var mask = fbMask();
    var box = fbBox(mask, '报告这一页的问题');

    // 「原文」这一行只在**从正文选中文字**打开时出现；从右上角按钮打开就没有它
    var quoteEl = null;
    if (quote) {
      var lab0 = document.createElement('label');
      lab0.className = 'fb-label';
      lab0.textContent = '原文（选中的那一段，只读）';
      box.appendChild(lab0);
      quoteEl = document.createElement('div');
      quoteEl.className = 'fb-quote';
      quoteEl.textContent = quote;
      box.appendChild(quoteEl);
    }

    var meta = document.createElement('div');
    meta.className = 'fb-meta';
    meta.textContent = '页面：' + (pageTitle ? pageTitle + '（' + pageUrl + '）' : pageUrl);
    box.appendChild(meta);

    var lab1 = document.createElement('label');
    lab1.className = 'fb-label';
    lab1.textContent = '错误原因（必填）';
    box.appendChild(lab1);
    var reason = document.createElement('textarea');
    reason.className = 'fb-input';
    reason.rows = 3;
    reason.placeholder = '哪里不对？比如「这段译文漏了一句」「这个数字和原文不符」';
    box.appendChild(reason);

    var lab2 = document.createElement('label');
    lab2.className = 'fb-label';
    lab2.textContent = '修改建议（选填）';
    box.appendChild(lab2);
    var suggest = document.createElement('textarea');
    suggest.className = 'fb-input';
    suggest.rows = 2;
    suggest.placeholder = '建议改成什么？（留空也行）';
    box.appendChild(suggest);

    var hint = document.createElement('div');
    hint.className = 'fb-hint';
    hint.textContent = '不用现在就改，我会把它收进收件箱，之后统一处理。';
    box.appendChild(hint);

    var row = document.createElement('div');
    row.className = 'fb-row';
    fbBtn(row, '取消', '', function () { mask.remove(); });
    var sendBtn = fbBtn(row, '发送', 'primary', function () {
      var r = reason.value.trim();
      if (!r) { reason.focus(); hint.textContent = '请先填写「错误原因」。'; hint.className = 'fb-hint bad'; return; }
      var payload = {
        page: pageUrl,
        page_title: pageTitle,
        quote: quote,
        reason: r,
        suggest: suggest.value.trim()
      };
      var qid = fbEnqueue(payload);
      sendBtn.disabled = true;
      sendBtn.textContent = '发送中…';
      fbSend(payload, qid, function (ok, res) {
        if (ok) {
          fbDraft('');
          mask.remove();
          hbToast('已收到（编号 ' + (res.id || qid) + '），谢谢！');
        } else {
          sendBtn.disabled = false;
          sendBtn.textContent = '重试发送';
          var waitTxt = '';
          if (res && res.retry_after) {
            var m = Math.ceil(res.retry_after / 60);
            waitTxt = '，约 ' + m + ' 分钟后点「重试发送」即可';
          }
          hint.textContent = '发送失败（' + (res && res.message ? res.message : res) +
            '）—— 内容已经存进「反馈箱」，不会丢' + waitTxt + '，也可以复制给我。';
          hint.className = 'fb-hint bad';
          fbBadge();
        }
      });
    });
    box.appendChild(row);

    var foot = document.createElement('div');
    foot.className = 'fb-foot';
    var boxBtn = document.createElement('button');
    boxBtn.type = 'button';
    boxBtn.className = 'fb-link';
    boxBtn.textContent = '反馈箱（' + fbQueue().length + '）';
    boxBtn.addEventListener('click', function () { mask.remove(); openFeedbackBox(); });
    foot.appendChild(boxBtn);
    box.appendChild(foot);

    // 草稿边打边存：误关弹窗、断网、刷新都不会丢刚写的原因
    var drafts = { reason: '', suggest: '' };
    try { drafts = JSON.parse(fbDraft() || '{}') || drafts; } catch (e) {}
    if (drafts.reason) reason.value = drafts.reason;
    if (drafts.suggest) suggest.value = drafts.suggest;
    var saveDraft = function () {
      fbDraft(JSON.stringify({ reason: reason.value, suggest: suggest.value }));
    };
    reason.addEventListener('input', saveDraft);
    suggest.addEventListener('input', saveDraft);

    reason.focus();
  }

  function openFeedbackBox() {
    var q = fbQueue();
    var mask = fbMask();
    var box = fbBox(mask, '反馈箱（' + q.length + ' 条待送出）');
    if (!q.length) {
      var p = document.createElement('p');
      p.className = 'fb-hint';
      p.textContent = '没有积压的反馈 —— 之前发的都已经送到收件箱了。';
      box.appendChild(p);
    }
    var ta = null;
    if (q.length) {
      var p0 = document.createElement('p');
      p0.className = 'fb-hint';
      p0.textContent = '这些还没成功送达。点「重发」再试一次，或者「复制全部」直接贴给我。';
      box.appendChild(p0);
      ta = document.createElement('textarea');
      ta.className = 'fb-input';
      ta.rows = 6;
      ta.readOnly = true;
      ta.value = q.map(function (x) {
        return '【' + (x.page_title || x.page || '') + '】\n原文：' + (x.quote || '（无）') +
               '\n错误原因：' + (x.reason || '') + '\n修改建议：' + (x.suggest || '（无）');
      }).join('\n\n');
      box.appendChild(ta);
    }
    var row = document.createElement('div');
    row.className = 'fb-row';
    if (q.length) {
      fbBtn(row, '复制全部', '', function () {
        ta.removeAttribute('readonly');
        ta.select();
        try { document.execCommand('copy'); } catch (e) {}
        ta.setAttribute('readonly', 'readonly');
        hbToast('已复制到剪贴板');
      });
      fbBtn(row, '重发', 'primary', function () {
        // 全量重发：逐条把队列里所有反馈发完（旧版只发第一条，曾积压几十条）
        var q = fbQueue();
        var idx = 0, fail = 0;
        var step = function () {
          if (idx >= q.length) {
            if (fail) { hbToast('有 ' + fail + ' 条没发出去，其余已送达', true); }
            else { hbToast('重发成功，共 ' + q.length + ' 条'); }
            mask.remove();
            openFeedbackBox();
            return;
          }
          var one = q[idx++];
          fbSend(one, one.qid, function (ok) { if (!ok) fail++; setTimeout(step, 300); });
        };
        step();
      });
      fbBtn(row, '清空', 'danger', function () {
        if (!window.confirm('清空反馈箱？里面的内容会**永久消失**。')) return;
        fbSaveQueue([]);
        mask.remove();
      });
    }
    fbBtn(row, '关闭', '', function () { mask.remove(); });
    box.appendChild(row);
  }

  if (feedbackButton) {
    feedbackButton.addEventListener('click', function () { openFeedback({}); });
  }
  HB.openFeedback = openFeedback;
  HB.openFeedbackBox = openFeedbackBox;

  /* ------------------------------------------------------------ 启动 */

  function init() {
    applyTheme();
    applyFonts();
    applyNavWidth();
    setupEvents();
    hbBoot();
    fbBadge();
    paintSearchPrefs();

    if (FEAT.search === false && searchForm) searchForm.style.display = 'none';
    if (FEAT.print === false) {
      var pb = document.getElementById('printButton'); if (pb) pb.style.display = 'none';
      var mp = document.getElementById('menuPrintButton'); if (mp) mp.parentNode.removeChild(mp);
    }
    if (FEAT.indexTab === false) {
      var it = document.getElementById('tabIndex');
      if (it && it.parentNode) it.parentNode.removeChild(it);
      if (currentView === 'index') currentView = 'contents';
    }
    if (FEAT.bookmarkTab === false) {
      var bt = document.getElementById('tabBookmark');
      if (bt && bt.parentNode) bt.parentNode.removeChild(bt);
    }

    var initial = initialTopicUrl();
    if (initial) contentFrame.src = initial;
    else contentFrame.src = 'all.htm';

    var savedTab = state.tab || 'contents';
    if (NAV_VIEWS[savedTab] && savedTab !== 'search') setView(savedTab, { persist: false });
    else setView('contents', { persist: false });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  /* PWA：注册 service worker（手机上「添加到主屏幕」+ 断网看已读页面）。
     ⚠️ 只有 http/https 才能注册 —— file:// 直接打开时会抛错，所以要先判协议。 */
  if ('serviceWorker' in navigator && /^https?:$/.test(location.protocol) && !isLocalHost()) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('sw.js').catch(function () { /* 静默失败即可 */ });
    });
  }

  /* ⚠️ 本地预览**不注册 service worker**。
     离线缓存是给手机上读公网站点用的；在本地这个「改了就要立刻看见」的场景里，
     SW 的 stale-while-revalidate 会让人拿到上一版的 editor.js / shell.js
     （那两个文件以前还不在 SW 的 CORE 列表里），查半天以为是代码没生效。
     用户 2026-09-23 报的「点击编辑没反应」就有一半嫌疑在这儿。 */
  function isLocalHost() {
    var h = location.hostname;
    return h === 'localhost' || h === '127.0.0.1' || h === '::1' || h === '[::1]' || h === '';
  }
})();
