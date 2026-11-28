/* 正文预涂：在外壳注入样式之前，先把已保存的主题与字号恢复出来。
   单篇直接打开（不经过 index.htm）时也靠它保证观感一致。 */
(function () {
  var KEY = '{{STORAGE_PREFIX}}state';
  var root = document.documentElement;
  try {
    var raw = window.localStorage.getItem(KEY);
    var s = raw ? JSON.parse(raw) : {};
    var mode = s.theme || '{{DEFAULT_THEME}}';
    var dark = mode === 'dark' ||
      (mode === 'system' && window.matchMedia &&
       window.matchMedia('(prefers-color-scheme: dark)').matches);
    root.setAttribute('data-theme', dark ? 'dark' : 'light');
    if (s.fontContent) {
      root.style.setProperty('--topic-font-size', s.fontContent + 'px');
      if (document.body) document.body.style.fontSize = s.fontContent + 'px';
    }
  } catch (e) {}
  document.addEventListener('DOMContentLoaded', function () {
    try {
      var raw = window.localStorage.getItem(KEY);
      var s = raw ? JSON.parse(raw) : {};
      if (s.fontContent && document.body) document.body.style.fontSize = s.fontContent + 'px';
    } catch (e) {}
  });
})();
