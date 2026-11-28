/* 不全书 · 站内编辑器（正文页侧）
 *
 * 由 render_topic 在 features.edit 开启时注入。职责：
 *   · 正文页的所见即所得编辑（contenteditable）+ Markdown 源码切换
 *   · 浮动工具条（保存/撤销/重做/格式/标题/标记已核对/历史）
 *   · 保存走 /__edit/save（服务端做 HTML→MD 转换与校验），成功后刷新本页
 *   · 只读降级：/__edit/ping 失败（例如用了只读服务打开）时只提示、不注入
 *
 * 编辑区**不含** <h1 class="topic-title"> 与 <footer class="topic-source">：
 * 前者由工具条上的标题输入框承载，后者是构建生成的来源脚注。
 */
(function () {
  "use strict";

  var article = document.querySelector("article.topic");
  if (!article) return;
  var PATH = article.getAttribute("data-path") || "";
  var ID = article.getAttribute("data-id") || "";

  /* 构建时自动补的「下级页面」节点（合成目录页）**没有源文件**，构建给它写的
     data-path 是空串 —— 这种页面正文改不了。
     ⚠️ 但**不能就这样 return**：外壳（shell.js）必须能问出「这一页能不能编辑」。
     以前这里直接 return，正文页里连 window.HB 都没有，外壳只能一脸茫然 ——
     用户 2026-09-23 报的「点击编辑没反应」就是撞在这 35 个页面上
     （编辑栏出来了、正文什么都不发生、也没有任何提示）。
     所以先暴露一个只读存根，把 editable:false 明确告诉外壳。 */
  if (!PATH) {
    window.HB = {
      path: "", id: ID, editable: false,
      isEditing: function () { return false; },
      isDirty: function () { return false; },
      collect: function () { return null; },
      restore: function () {},
      setEditing: function () {}
    };
    return;
  }

  var STATE = {
    editing: false, source: false, dirty: false,
    title: "", status: "", mtime: 0, toolbar: null, ta: null,
  };

  /* 进编辑模式那一刻的正文快照：collectPatch() 靠它判断「到底改没改过」。
     普通打字不经过 execCommand，也就不会调 markDirty()，只能靠内容比对。 */
  var ORIG_HTML = null;
  var ORIG_SOURCE = null;

  // ---------------------------------------------------------------- 基础

  // 局域网模式（preview_server --lan）下写操作需要口令；口令存 localStorage，
  // 只在浏览器本地，不回传服务端任何别的东西。
  var TOKEN_KEY = "webhelp.edit.token";
  var TOKEN_HEADER = "X-Edit-Token";

  function getToken() {
    try { return localStorage.getItem(TOKEN_KEY) || ""; } catch (e) { return ""; }
  }

  function setToken(v) {
    try { localStorage.setItem(TOKEN_KEY, v || ""); } catch (e) {}
  }

  /* 站内编辑只在本地/局域网服务上存在：公网静态托管没有 /__edit/*。
     公网访问时不发任何探测请求（否则每页一个 404），页面自动退化为纯只读。
     隧道映射公网域名时可加 ?edit=1 强制启用。 */
  function editHostOK() {
    if (/[?&]edit=1/.test(location.search)) return true;
    if (location.protocol === 'file:') return false;
    var h = location.hostname;
    return h === 'localhost' || h === '127.0.0.1' || h === '::1' || h === '' ||
           /^192\.168\./.test(h) || /^10\./.test(h) ||
           /^172\.(1[6-9]|2\d|3[01])\./.test(h);
  }

  function api(endpoint, body) {
    var opt = { method: "GET", headers: {} };
    if (body !== undefined) {
      opt.method = "POST";
      opt.headers["Content-Type"] = "application/json";
      opt.body = JSON.stringify(body);
    }
    var tk = getToken();
    if (tk) opt.headers[TOKEN_HEADER] = tk;
    return fetch("/__edit/" + endpoint, opt).then(function (r) {
      return r.json().catch(function () { return { ok: false, error: "HTTP " + r.status }; });
    });
  }

  /** 手机上没口令时：页面只读，但给一个入口，输一次口令就能编辑。 */
  function askToken() {
    var v = window.prompt("输入编辑口令（启动服务时终端里打印的 4 位数字）：", "");
    if (v === null) return;
    v = String(v).trim();
    if (!v) return;
    setToken(v);
    api("ping").then(function (r) {
      if (r && r.ok && r.edit_ok) {
        location.reload();
      } else {
        toast("口令不对，再试一次", true);
        setToken("");
      }
    });
  }

  function injectEnableButton() {
    var btn = document.createElement("button");
    btn.className = "hb-editbtn";
    btn.type = "button";
    btn.textContent = "✎ 启用编辑";
    btn.title = "输入口令后即可在手机上编辑本页";
    btn.addEventListener("click", askToken);
    document.body.appendChild(btn);
  }

  function toast(msg, bad) {
    var t = document.createElement("div");
    t.className = "hb-toast" + (bad ? " hb-toast-bad" : "");
    t.textContent = msg;
    document.body.appendChild(t);
    setTimeout(function () { t.classList.add("on"); }, 10);
    setTimeout(function () { t.classList.remove("on"); setTimeout(function () { t.remove(); }, 400); }, 3200);
  }

  function editableRegion() {
    // 标题与脚注之外的全部内容 —— 但**构建生成的块不算正文**：
    //   · h1.topic-title  标题由工具条的标题框承载
    //   · footer.topic-source  来源/待核对/含小节，构建生成
    //   · nav.pager  上一页 / 下一页，构建生成
    // ⚠️ nav.pager 曾经没被排除（2026-09-23 事故）：保存时它跟着进 md 正文，
    //    于是每保存一次就往正文末尾追加「‹上一页 ›下一页」的链接文本。
    function skipNode(n) {
      if (n.nodeType !== 1) return false;
      if (n.matches("h1.topic-title") || n.matches("footer.topic-source") ||
          n.matches("nav.pager")) return true;
      return !!(n.classList && (n.classList.contains("hb-toolbar") ||
                                n.classList.contains("hb-editbtn")));
    }
    var region = article.querySelector(".hb-region");
    if (region) return region;
    region = document.createElement("div");
    region.className = "hb-region";
    var kids = [].slice.call(article.childNodes);
    /* ⚠️ 编辑区必须**插回第一个可编辑元素的原位置**，不能一律插到 footer 前面。
       构建出来的顺序是 `H1 → 正文 → nav.pager → footer`；如果插在 footer 前，
       而 nav.pager 也在 footer 前，body 又被搬进 region，编辑态就变成
       `H1 → 翻页 → 正文 → 待核对` —— **一进编辑态「上一页/下一页」就跑到正文上面去了**
       （用户 2026-09-23 原话：「前一页后一页是放在正文之后，不是之前！」）。

       算法：找**第一个可编辑的「元素」**（必须跳过元素之间的空白文本节点，
       否则会挑中空白文本、ref 落到 <h1> 上，region 跑到标题前面去 —— 这是第一版的 bug），
       再从它往后找**第一个「不搬走」的元素**当锚点。典型页面里那个锚点正是 nav.pager。 */
    var ref = null;
    for (var i = 0; i < kids.length; i++) {
      if (kids[i].nodeType !== 1 || skipNode(kids[i])) continue;
      for (var j = i + 1; j < kids.length; j++) {
        if (kids[j].nodeType === 1 && skipNode(kids[j])) { ref = kids[j]; break; }
      }
      break;
    }
    kids.forEach(function (n) {
      if (skipNode(n)) return;
      region.appendChild(n);
    });
    if (ref && ref.parentNode === article) article.insertBefore(region, ref);
    else article.appendChild(region);
    return region;
  }

  // ---------------------------------------------------------------- 工具条

  function cmd(name, val) {
    document.execCommand(name, false, val || null);
    markDirty();
  }

  /* 纯文本 → 段落 HTML。空行分段，段内换行用 <br>。
     为什么不交给浏览器默认行为：Chromium 会把换行插成裸 <div>，落在编辑器
     自己的「空行」标记周围时结构会变得没法预测（用户报过重叠与丢字）。 */
  function textToBlocks(text) {
    var esc = function (s) {
      return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;")
                      .replace(/>/g, "&gt;");
    };
    return String(text).replace(/\r\n?/g, "\n").split(/\n{2,}/)
      .map(function (para) {
        return "<p>" + esc(para).replace(/\n/g, "<br>") + "</p>";
      }).join("");
  }

  function buildToolbar() {
    var bar = document.createElement("div");
    bar.className = "hb-toolbar";
    bar.hidden = true;
    var btn = function (label, title, fn, cls) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "hb-btn" + (cls ? " " + cls : "");
      b.innerHTML = label;
      b.title = title;
      b.addEventListener("mousedown", function (e) { e.preventDefault(); });  // 保住选区
      b.addEventListener("click", fn);
      bar.appendChild(b);
      return b;
    };
    var sep = function () {
      var s = document.createElement("span");
      s.className = "hb-sep";
      bar.appendChild(s);
    };

    // 标题输入框
    var title = document.createElement("input");
    title.className = "hb-title";
    title.title = "条目标题（保存后目录树同步更新）";
    title.value = STATE.title;
    title.addEventListener("input", markDirty);
    bar.appendChild(title);
    sep();

    /* 当前块级格式指示：光标在哪就显示「正文 / H2 / H3 / 引用…」。
       为什么要有：2026-09-23 用户报「取消了加粗，保存后看着还是加粗的」——
       真实原因是段首退格把整段并进了上面的 <h4>，而 topic.css 给所有标题
       都写了 font-weight:700，于是怎么取消加粗都还是加粗。
       有个指示器就能一眼看出「我其实在编辑标题」。 */
    var fmt = document.createElement("span");
    fmt.className = "hb-fmt";
    fmt.title = "光标所在的块级格式";
    fmt.textContent = "正文";
    bar.appendChild(fmt);
    STATE.fmt = fmt;
    sep();

    /* 字符格式按钮要能"亮起来"（Word 的按钮就是会亮的）——
       统一登记到 FMTBTNS，由 syncFormatState() 统一刷选中态。 */
    var FMTBTNS = [];
    var fmtBtn = function (label, title, key, fn, cls) {
      var b = btn(label, title, fn, cls);
      b.setAttribute("data-fmt", key);
      FMTBTNS.push(b);
      return b;
    };
    STATE.fmtBtns = FMTBTNS;

    fmtBtn("<b>B</b>", "加粗（Ctrl+B）", "strong", function () { cmd("bold"); });
    fmtBtn("<i>I</i>", "斜体（Ctrl+I）", "em", function () { cmd("italic"); });
    fmtBtn("<u>U</u>", "下划线", "u", function () { toggleInlineTag("u", FS_RANGE); });
    fmtBtn("<s>S</s>", "删除线", "del", function () { cmd("strikeThrough"); });
    fmtBtn("X&sup2;", "上标", "sup", function () { toggleInlineTag("sup", FS_RANGE); });
    fmtBtn("X&sub2;", "下标", "sub", function () { toggleInlineTag("sub", FS_RANGE); });

    /* 高亮（Word 的「突出显示」）：翻译/校对时标"这条我不确定"用 */
    var hlSel = document.createElement("select");
    hlSel.className = "hb-hl";
    hlSel.title = "高亮选中的文字（校对标记用）";
    [["", "高亮"], ["hl-yellow", "黄"], ["hl-green", "绿"], ["hl-red", "红"], ["none", "去掉高亮"]]
      .forEach(function (it) {
        var o = document.createElement("option");
        o.value = it[0];
        o.textContent = it[1];
        hlSel.appendChild(o);
      });
    hlSel.addEventListener("mousedown", saveRangeFromSelection);
    hlSel.addEventListener("change", function () {
      var v = this.value;
      this.value = "";
      if (!v) return;
      restoreSelection(FS_RANGE);                       // 先把选区放回去再应用（点 select 会失焦收起选区）
      applyHighlight(v === "none" ? null : v, FS_RANGE);
      FS_RANGE = null;                                  // 用完即弃，防止下一次操作串到旧选区
    });
    bar.appendChild(hlSel);
    sep();

    /* 格式刷：单击刷一次，双击锁定连续刷（Word 的行为） */
    var pb = btn("&#129533;", "格式刷：选中源文字后单击本按钮，再点击/拖选目标文字；双击锁定连续刷（Esc 退出）",
                 function () { armPainter(false); }, "hb-painter");
    pb.addEventListener("dblclick", function (e) { e.preventDefault(); armPainter(true); });
    btn("⌫格式", "清除选中文字的行内格式（链接保留）", function () { clearFormat(FS_RANGE); FS_RANGE = null; });
    sep();

    /* ---- 段落格式 ---- */
    btn("H2", "二级标题", function () { cmd("formatBlock", "<h2>"); });
    btn("H3", "三级标题", function () { cmd("formatBlock", "<h3>"); });
    btn("H4", "四级标题", function () { cmd("formatBlock", "<h4>"); });
    btn("¶", "正文段落（把标题变回普通段落用这个）",
        function () { cmd("formatBlock", "<p>"); });
    sep();

    /* 字号：只作用于**选中的文字**，用 <span class="fs-NN"> 承载。
       ⚠️ 是**绝对**字号（CSS 用 rem）：同一个档位在正文段落、p.bhead、h3 里
          都是同一个像素大小 —— 这样才能把两种标题调成一样大（用户 2026-09-23 报的就是这个）。
       下拉框会显示光标处**当前**的字号。 */
    var fsSel = document.createElement("select");
    fsSel.className = "hb-fs";
    fsSel.title = "选中文字的字号（绝对字号：同一档位在任何元素上一样大）";
    // 2026-10-11 第三十一轮：中文字号（Word/WPS 口径），NN = pt×10。
    // 基准：小三 15pt = 20px = 正文默认；正文基准 1rem = 20px。
    [["", "字号"], ["fs-90", "小五"], ["fs-105", "五号"], ["fs-120", "小四"],
     ["fs-150", "小三（正文）"], ["fs-160", "三号"], ["fs-180", "小二"],
     ["fs-220", "二号"], ["fs-240", "小一"], ["fs-260", "一号"]]
      .forEach(function (it) {
        var o = document.createElement("option");
        o.value = it[0];
        o.textContent = it[1];
        fsSel.appendChild(o);
      });
    // 点下拉会让 contenteditable 失焦，选区可能被浏览器收起 → 按下时先把 range 存下来
    fsSel.addEventListener("mousedown", saveRangeFromSelection);
    fsSel.addEventListener("change", function () {
      var v = this.value;
      if (v) {
        restoreSelection(FS_RANGE);
        applyFontSize(v, FS_RANGE);
      }
      FS_RANGE = null;
    });
    bar.appendChild(fsSel);
    STATE.fsSel = fsSel;
    btn("A&minus;", "缩小字号", function () { stepFontSize(-1, FS_RANGE); FS_RANGE = null; });
    btn("A&plus;", "放大字号", function () { stepFontSize(+1, FS_RANGE); FS_RANGE = null; });
    sep();

    btn("•&nbsp;列表", "无序列表", function () { cmd("insertUnorderedList"); });
    btn("1.&nbsp;列表", "有序列表", function () { cmd("insertOrderedList"); });
    btn("&ldquo;&rdquo;", "引用块", function () { cmd("formatBlock", "<blockquote>"); });
    btn("&lt;/&gt;", "代码块", function () { cmd("formatBlock", "<pre>"); });
    btn("表格", "插入表格（先在这里选行列数）", function () { insertTable(); });
    /* 表格行列操作：只在光标位于表格里时才出现（Word 也是上下文相关） */
    ["addRow:＋行", "addCol:＋列", "delRow:－行", "delCol:－列"].forEach(function (spec) {
      var p = spec.split(":");
      var b = btn(p[1], "在光标所在的表格里" + p[1], function () { tableOp(p[0]); }, "hb-tblop");
      b.hidden = true;
      if (!STATE.tblBtns) STATE.tblBtns = [];
      STATE.tblBtns.push(b);
    });
    btn("链接", "插入 / 编辑 / 移除链接（Ctrl+K）", function () { insertLink(); });
    btn("空行", "在光标处插入一个空行（段落之间的留白，会保存住）",
        function () { insertGap(); });
    btn("分隔线", "插入一条分隔线", function () { cmd("insertHorizontalRule"); });
    sep();
    btn("&#9662;&nbsp;页面", "页面操作：新建 / 移动 / 排序 / 删除", function () {
      showPageMenu(this);
    }, "hb-pagebtn");
    sep();
    btn("源码", "切换到 Markdown 源码", function () { toggleSource(true); }, "hb-toggle");
    btn("查找替换", "查找 / 替换（Ctrl+H）", function () { showFindReplace(); });
    btn("&#8635;", "撤销（Ctrl+Z）", function () { cmd("undo"); });
    btn("&#8634;", "重做（Ctrl+Y）", function () { cmd("redo"); });
    sep();
    var chk = document.createElement("label");
    chk.className = "hb-check";
    chk.innerHTML = '<input type="checkbox" id="hb-reviewed"> 标记为已核对';
    bar.appendChild(chk);
    btn("历史", "历史版本", function () { showHistory(); });
    /* ⚠️ 这里**故意没有「保存」和「退出」**：它们在外壳的编辑栏上
       （💾 保存全部 / 退出编辑）。同一件事两个按钮，用户 2026-09-23 明确说重复。
       正文工具条从此只干排版这一件事（Word 的 ribbon 也不放保存/退出）。 */
    return bar;
  }

  /** 点下拉/按钮之前把当前选区存下来（点 <select> 会让 contenteditable 失焦） */
  function saveRangeFromSelection() {
    var sel = window.getSelection();
    if (sel && sel.rangeCount && !sel.getRangeAt(0).collapsed) {
      FS_RANGE = sel.getRangeAt(0).cloneRange();
    }
  }

  function insertTable() {
    /* 行列数让用户填（以前写死 3×3，Word 是拖格子/填数量）。
       接受 3×3 / 3x3 / 3*3 三种写法，默认 3×3。 */
    var v = window.prompt("表格大小（行×列）：", "3×3");
    if (v === null) return;
    var m = String(v).replace(/[Xx*×]/g, "×").match(/(\d+)\s*×\s*(\d+)/);
    var R = m ? Math.max(1, Math.min(20, parseInt(m[1], 10))) : 3;
    var C = m ? Math.max(1, Math.min(12, parseInt(m[2], 10))) : 3;
    var rows = "", i, j;
    rows += "<thead><tr>";
    for (j = 0; j < C; j++) rows += "<th>列" + (j + 1) + "</th>";
    rows += "</tr></thead><tbody>";
    for (i = 0; i < R; i++) {
      rows += "<tr>";
      for (j = 0; j < C; j++) rows += "<td>&nbsp;</td>";
      rows += "</tr>";
    }
    rows += "</tbody>";
    cmd("insertHTML", "<table class=\"hb-new-table\">" + rows + "</table><p>&nbsp;</p>");
  }

  function insertLink() {
    // 选中已有链接时，「插入链接」= 编辑它；再点一次空地址 = 移除链接
    var existing = null;
    var sel = window.getSelection();
    if (sel && sel.anchorNode) {
      var n = sel.anchorNode;
      if (n.nodeType === 3) n = n.parentNode;
      if (n && n.closest) existing = n.closest("a");
    }
    var text = (sel && sel.toString()) || (existing ? existing.textContent : "");
    var current = existing ? (existing.getAttribute("href") || "") : "";
    var href = window.prompt(
      (existing ? "编辑链接地址（留空 = 移除链接）" : "链接地址") +
      "：\n站内条目可直接填条目 id（如 HB0401-角色设计）或 topics/xxx.htm；外链填完整网址。",
      current);
    if (href === null) return;
    href = String(href).trim();
    if (existing) {
      if (!href) { existing.parentNode.removeChild(existing); markDirty(); return; }
      existing.setAttribute("href", normalizeHref(href));
      markDirty();
      return;
    }
    if (!href) return;
    var label = text || href;
    cmd("insertHTML", '<a href="' + normalizeHref(href).replace(/"/g, "&quot;") + '">' +
        label.replace(/</g, "&lt;") + "</a>");
  }

  /* 站内条目只填 id 也能用：统一补成站点约定的 `topics/<id>.htm`（构建时再改回 .md） */
  function normalizeHref(h) {
    if (/^(https?:|mailto:|#|\.\.\/)/i.test(h)) return h;
    if (/\.html?$/.test(h)) return h.replace(/\.html?$/i, ".htm").replace(/^topics\//i, "topics/");
    if (/^topics\//i.test(h)) return h;
    if (/^[\w\u4e00-\u9fff][\w\u4e00-\u9fff.\-%（）()]*$/.test(h)) return "topics/" + h + ".htm";
    return h;
  }

  /* 插入一个「空行」：写成一个显式的间隔块，构建时渲染成一段留白。
     ⚠️ 用户在 Word 里习惯按两下回车，contenteditable 会产生 `<p><br></p>`，
     原来的 md_conv 把它当空块整个丢掉 → 「空一行保存后没变化」。
     现在两边都收敛到同一个 `<div class="hb-gap">`：手打空行会发生成它，按钮也插它。

     ⚠️ 尾巴上那个 `<p><br></p>` **不能删** —— 它是给**光标落脚**用的，
        没有它用户点完「空行」就没地方打字了。
        它保存时也会变成 GAP_HTML，所以「点一次空行 = 两个空行」这个毛病
        改在 **`md_conv`**：保存时把**连续的 GAP_HTML 折叠成一个**
        （见 `md_conv.html_to_markdown` 里那段注释，2026-09-24）。 */
  function insertGap() {
    cmd("insertHTML", '<div class="hb-gap"></div><p><br></p>');
  }

  /* ==================================================== 行内格式引擎（Word 式）
     Word 的三条行为，老实现一条都没做到，这里统一重写：
       1. **字号是绝对的** —— 用 rem 类（topic.css），所以同一个类在 p.bhead、h3、
          正文段落里是同一个像素大小；用户才能把两种标题调成一样大。
       2. **应用完选区还在** —— 用 DOM 的 extractContents/insertNode，不再走
          execCommand("insertHTML")（后者会把选区吃掉，每次都要重选）。
       3. **跨多个段落时逐段处理，绝不合并** —— 老的守卫比的是标签名
          （blockAncestor 返回 "p"/"h3"），两段 <p> 会被判成"同一块"，
          然后 insertHTML 把两段合成一段，结构就毁了（2026-09-23 用户报障）。

     字号 / 高亮 / 下划线 / 上下标 / 格式刷 / 清除格式 全部走这一套。 */

  var FS_RANGE = null;          // 点下拉/按钮之前存下来的选区（点下拉会让 contenteditable 失焦）
  var PAINTER = null;           // 格式刷：{fmt:{...}, locked:bool}

  var SIZE_STEPS = ["fs-90", "fs-105", "fs-120", "fs-150", "fs-160", "fs-180", "fs-220", "fs-240", "fs-260"];
  /* 全部行内格式选择器（clearFormat/applyCapturedFormat 共用；加新档位两处都要记得） */
  var FS_SELECTORS = ["fs-90", "fs-105", "fs-120", "fs-135", "fs-150", "fs-160", "fs-172",
                      "fs-180", "fs-195", "fs-220", "fs-225", "fs-240", "fs-260"]
                      .map(function (c) { return "span." + c; });
  var INLINE_FORMAT_SELECTORS = FS_SELECTORS.concat(
    ["span.hl-yellow", "span.hl-green", "span.hl-red",
     "strong", "b", "em", "i", "u", "del", "s", "sup", "sub"]);
  var FS_LABELS = { "fs-90": "小五", "fs-105": "五号", "fs-120": "小四", "fs-135": "13.5pt",
                    "fs-150": "小三", "fs-160": "三号", "fs-172": "17.25pt", "fs-180": "小二",
                    "fs-195": "19.5pt", "fs-220": "二号", "fs-225": "22.5pt", "fs-240": "小一",
                    "fs-260": "一号" };
  var HL_CLASSES = ["hl-yellow", "hl-green", "hl-red"];

  /* 取当前要作用的选区。
     ⚠️ **优先用实时选区**：FS_RANGE 是"点下拉之前"存下来的副本，用户接着点了别的
        按钮之后它还留着 —— 直接用它会作用到上一次选的地方（2026-09-23 实测：
        点「清除格式」把另一段的格式清掉了，用户看着就是"点错了地方"）。
     只有在实时选区不可用（点 <select> 导致 contenteditable 失焦、选区被浏览器收起）时，
     才退回那个存下来的副本。 */
  function selectionRange(saved) {
    var sel = window.getSelection();
    var live = (sel && sel.rangeCount) ? sel.getRangeAt(0) : null;
    if (live && !live.collapsed) {
      try {
        if (editableRegion().contains(live.commonAncestorContainer)) return live;
      } catch (e) {}
    }
    return saved || live;
  }

  function restoreSelection(range) {
    var sel = window.getSelection();
    if (!range || !sel) return;
    try {
      editableRegion().focus();
      sel.removeAllRanges();
      sel.addRange(range);
    } catch (e) {}
  }

  /** 光标/选区所在的**块级元素本身**（不是标签名 —— 老实现就是在这里坏的） */
  function blockOf(node) {
    var n = node && node.nodeType === 3 ? node.parentNode : node;
    while (n && n !== article) {
      var tag = (n.nodeName || "").toLowerCase();
      if (BLOCK_LABEL[tag]) return n;
      n = n.parentNode;
    }
    return null;
  }

  /** 选区覆盖到的所有**最内层**块级元素（按文档顺序） */
  function blocksInRange(range) {
    var region = editableRegion();
    var all = region.querySelectorAll("p,h1,h2,h3,h4,h5,h6,li,blockquote,pre,td,th");
    var out = [];
    for (var i = 0; i < all.length; i++) {
      var el = all[i];
      // 只取最内层：li 里还有 p 时，处理 p 就够了
      if (el.querySelector("p,h1,h2,h3,h4,h5,h6,li,blockquote,pre,td,th")) continue;
      var hit = true;
      try { hit = range.intersectsNode(el); } catch (e) { hit = false; }
      if (hit) out.push(el);
    }
    return out;
  }

  function intersectionRange(full, block, isFirst, isLast) {
    var r = document.createRange();
    r.selectNodeContents(block);
    if (isFirst) { try { r.setStart(full.startContainer, full.startOffset); } catch (e) {} }
    if (isLast) { try { r.setEnd(full.endContainer, full.endOffset); } catch (e) {} }
    return r;
  }

  /** 选区里有没有「整个包着它」的某类 span（改类名比再套一层更符合直觉） */
  function enclosingSpan(range, test) {
    var n = range.startContainer;
    if (n.nodeType === 3) n = n.parentNode;
    while (n && n !== article) {
      if (n.nodeType === 1 && n.tagName === "SPAN") {
        var cls = (n.getAttribute("class") || "").split(/\s+/);
        for (var i = 0; i < cls.length; i++) {
          if (test(cls[i])) {
            if (n.contains(range.endContainer)) return { el: n, cls: cls[i] };
            return null;
          }
        }
      }
      n = n.parentNode;
    }
    return null;
  }

  function unwrapNode(el) {
    var p = el.parentNode;
    if (!p) return;
    while (el.firstChild) p.insertBefore(el.firstChild, el);
    p.removeChild(el);
    p.normalize();
  }

  /** 把选区里所有指定选择器的元素解包（保留文字与链接）。
      ⚠️ 先**收集全部**命中的元素再统一解包，并且**从深到浅** —— 嵌套的同名 span
      （格式刷叠加时会产生）必须一次全解掉，否则点一次只掉一层。 */
  function elemDepth(el) {
    var d = 0, n = el;
    while (n && n !== article) { d++; n = n.parentNode; }
    return d;
  }

  function unwrapInRange(range, selector) {
    var blocks = blocksInRange(range);
    var hits = [];
    blocks.forEach(function (b) {
      var found = b.querySelectorAll(selector);
      for (var i = 0; i < found.length; i++) {
        var hit = true;
        try { hit = range.intersectsNode(found[i]); } catch (e) { hit = false; }
        if (hit) hits.push(found[i]);
      }
    });
    // 选区本身就正好是那个元素（selectNodeContents 到 span 上）
    var sc = range.startContainer;
    if (sc && sc.nodeType === 1 && sc.matches && sc.matches(selector) && hits.indexOf(sc) < 0) {
      hits.push(sc);
    }
    hits.sort(function (a, b) { return elemDepth(b) - elemDepth(a); });
    var n = 0;
    hits.forEach(function (el) { if (el.parentNode) { unwrapNode(el); n++; } });
    return n;
  }

  /**
   * 把选区逐块包进 <kind class=cls>；kind 可以是 span/strong/em/u/del/sup/sub。
   * 返回包好的元素数组（用来还原选区）。**绝不跨块 insertHTML，所以不会合并段落。**
   */
  function wrapSelection(range, kind, cls) {
    var blocks = blocksInRange(range);
    if (!blocks.length) return [];
    var parts = [];
    for (var i = 0; i < blocks.length; i++) {
      parts.push(intersectionRange(range, blocks[i], i === 0, i === blocks.length - 1));
    }
    var made = [];
    parts.forEach(function (pr) {
      if (pr.collapsed) return;
      var el = document.createElement(kind);
      if (cls) el.setAttribute("class", cls);
      try { el.appendChild(pr.extractContents()); } catch (e) { return; }
      if (!el.textContent && !el.querySelector("img,br")) return;
      try { pr.insertNode(el); } catch (e) { return; }
      // 防套娃：父级已经是同类 span（如 fs-130）就把自己解掉，内容并进父级
      var par = el.parentNode;
      if (cls && par && par.nodeType === 1 && par.classList && par.classList.contains(cls)) {
        unwrapNode(el);
        made.push(par);
        return;
      }
      made.push(el);
    });
    if (made.length) {
      var r2 = document.createRange();
      try {
        r2.setStart(made[0], 0);
        var last = made[made.length - 1];
        r2.setEnd(last, last.childNodes.length);
        restoreSelection(r2);
      } catch (e) {}
    }
    return made;
  }

  /** 选区归一化：能用 execCommand 的（粗体/斜体）走它，其余走 DOM */
  function applyInline(kind, cls, savedRange, opts) {
    opts = opts || {};
    if (!STATE.editing || STATE.source) { toast("先在编辑模式里选中文字", true); return false; }
    var region = editableRegion();
    var range = selectionRange(savedRange);
    if (!range) return false;
    if (range.collapsed) { toast("先选中要改格式的文字", true); return false; }
    if (!region.contains(range.commonAncestorContainer)) { toast("选中范围不在正文里", true); return false; }
    restoreSelection(range);                       // 点下拉之后浏览器可能已经把选区收了
    range = window.getSelection().rangeCount ? window.getSelection().getRangeAt(0) : range;

    // 「改类名」而不是再套一层：选区整个包在同类 span 里时
    if (opts.replaceClass) {
      var hit = enclosingSpan(range, opts.replaceClass);
      if (hit) {
        if (opts.classWhenMatch) hit.el.setAttribute("class", opts.classWhenMatch);
        else { unwrapNode(hit.el); }
        markDirty(); syncFormatState();
        return true;
      }
      if (opts.onlyIfWrapped) return false;
    }
    var made = wrapSelection(range, kind, cls);
    if (!made.length) return false;
    markDirty();
    syncFormatState();
    if (opts.msg) toast(opts.msg);
    return true;
  }

  /* ------------------------------------------------------------ 字号（绝对） */

  function applyFontSize(cls, savedRange) {
    if (cls === "fs-150") {
      // 「正文 100%」= 把字号 span 去掉，回到元素本来的大小（这就是"恢复原来的样子"）
      return applyInline("span", null, savedRange, {
        replaceClass: function (c) { return /^fs-\d{2,3}$/.test(c); },
        onlyIfWrapped: true,
        msg: "已恢复元素本来的字号"
      });
    }
    return applyInline("span", cls, savedRange, {
      replaceClass: function (c) { return /^fs-\d{2,3}$/.test(c); },
      classWhenMatch: cls,
      msg: "字号已设为 " + (FS_LABELS[cls] || cls) + "（绝对字号）"
    });
  }

  /** 当前选区实际生效的字号（折算成最接近的档位），下拉框要显示它 */
  function currentFontSizeClass() {
    var sel = window.getSelection();
    if (!sel || !sel.rangeCount) return "";
    var node = sel.getRangeAt(0).startContainer;
    if (node.nodeType === 3) node = node.parentNode;
    if (!node || !article.contains(node)) return "";
    // 先看有没有显式的 fs-*
    var n = node, explicit = "";
    while (n && n !== article) {
      var cls = (n.nodeType === 1 && n.getAttribute) ? (n.getAttribute("class") || "") : "";
      var m = /(?:^|\s)(fs-\d{2,3})(?:\s|$)/.exec(cls);
      if (m) { explicit = m[1]; break; }
      n = n.parentNode;
    }
    if (explicit) return explicit;
    // 没有就按**计算值**折算（这样"正文/大/特大"的下拉能反映现状）
    var cur = parseFloat(getComputedStyle(node).fontSize) || 16;
    // 中文字号体系：NN = pt×10，1pt = 4/3px → 目标 px = NN×2/15。按像素差就近折算。
    var best = SIZE_STEPS[0], bestD = 1e9;
    SIZE_STEPS.concat(["fs-135", "fs-172", "fs-195", "fs-225"]).forEach(function (c) {
      var px = parseInt(c.slice(3), 10) * 2 / 15;
      var d = Math.abs(px - cur);
      if (d < bestD) { bestD = d; best = c; }
    });
    return bestD < 1.5 ? best : "";
  }

  function stepFontSize(dir, savedRange) {
    var cur = currentFontSizeClass() || "fs-150";
    var i = SIZE_STEPS.indexOf(cur);
    if (i < 0) i = 1;
    var j = Math.max(0, Math.min(SIZE_STEPS.length - 1, i + dir));
    if (j === i) { toast(dir > 0 ? "已经是最大档" : "已经是最小档"); return; }
    applyFontSize(SIZE_STEPS[j], savedRange);
  }

  /* ------------------------------------------------------------ 高亮 / 下划线 / 上下标 */

  function applyHighlight(cls, savedRange) {
    if (!cls) {
      return applyInline("span", null, savedRange, {
        replaceClass: function (c) { return HL_CLASSES.indexOf(c) >= 0; },
        onlyIfWrapped: true,
        msg: "已去掉高亮"
      });
    }
    return applyInline("span", cls, savedRange, {
      replaceClass: function (c) { return HL_CLASSES.indexOf(c) >= 0; },
      classWhenMatch: cls
    });
  }

  /** 下划线 / 上标 / 下标 是**开关**（Word 也是这样）：已经在里面就取消 */
  function toggleInlineTag(tag, savedRange) {
    var r = selectionRange(savedRange);
    if (!r || r.collapsed) { toast("先选中文字", true); return; }
    var inside = false;
    var n = r.startContainer;
    if (n.nodeType === 3) n = n.parentNode;
    while (n && n !== article) {
      if (n.nodeType === 1 && (n.nodeName || "").toLowerCase() === tag && n.contains(r.endContainer)) {
        inside = true;
        break;
      }
      n = n.parentNode;
    }
    restoreSelection(r);
    if (inside) {
      var cur = window.getSelection();
      if (cur && cur.rangeCount) unwrapInRange(cur.getRangeAt(0), tag);
      markDirty();
      syncFormatState();
      return;
    }
    applyInline(tag, null, savedRange);
  }

  /* ------------------------------------------------------------ 清除格式 */

  function clearFormat(savedRange) {
    if (!STATE.editing || STATE.source) { toast("先在编辑模式里选中文字", true); return; }
    var region = editableRegion();
    var range = selectionRange(savedRange);
    if (!range) return;
    if (range.collapsed) { toast("先选中要清除格式的文字", true); return; }
    if (!region.contains(range.commonAncestorContainer)) { toast("选中范围不在正文里", true); return; }
    restoreSelection(range);
    range = window.getSelection().getRangeAt(0);
    var n = 0;
    // ⚠️ 只解行内格式，**链接（<a>）保留** —— 清格式不该把链接清没
    ["span.fs-90", "span.fs-100", "span.fs-105", "span.fs-115", "span.fs-120", "span.fs-130",
     "span.fs-135", "span.fs-150", "span.fs-160", "span.fs-172", "span.fs-180", "span.fs-195",
     "span.fs-220", "span.fs-225", "span.fs-240", "span.fs-260",
     "span.hl-yellow", "span.hl-green", "span.hl-red",
     "strong", "b", "em", "i", "u", "del", "s", "sup", "sub"].forEach(function (sel) {
      n += unwrapInRange(range, sel);
    });
    markDirty();
    syncFormatState();
    toast(n ? ("已清除 " + n + " 处行内格式（链接保留）") : "这一段本来就没有行内格式");
  }

  /* ------------------------------------------------------------ 格式刷
     Word 的行为：单击 = 刷一次；**双击 = 锁定**，可以连续刷多处，Esc 或再点按钮退出。 */

  function captureFormat(range) {
    var node = range.startContainer;
    if (node.nodeType === 3) node = node.parentNode;
    var f = { size: "", hl: "", tags: {} };
    var n = node;
    while (n && n !== article) {
      if (n.nodeType === 1) {
        var tag = (n.nodeName || "").toLowerCase();
        var cls = (n.getAttribute("class") || "").split(/\s+/);
        cls.forEach(function (c) {
          if (/^fs-\d{2,3}$/.test(c) && !f.size) f.size = c;
          if (HL_CLASSES.indexOf(c) >= 0 && !f.hl) f.hl = c;
        });
        if (tag === "strong" || tag === "b") f.tags.strong = 1;
        if (tag === "em" || tag === "i") f.tags.em = 1;
        if (tag === "u") f.tags.u = 1;
        if (tag === "del" || tag === "s") f.tags.del = 1;
        if (tag === "sup") f.tags.sup = 1;
        if (tag === "sub") f.tags.sub = 1;
      }
      n = n.parentNode;
    }
    if (!f.size) f.size = currentFontSizeClass() || "fs-150";
    return f;
  }

  function applyCapturedFormat(f, range) {
    // 先清掉选区里的行内格式，再按抄来的样式重铺 —— 这才是"格式刷"（复制样式，不是叠加）
    var plain = (!f.hl && !f.tags.strong && !f.tags.em && !f.tags.u && !f.tags.del && !f.tags.sup && !f.tags.sub
                 && f.size === "fs-150");
    if (plain) toast("源文字没有特殊格式：已清除目标选区的行内格式");
    INLINE_FORMAT_SELECTORS.forEach(function (sel) {
      unwrapInRange(range, sel);
    });
    if (f.size && f.size !== "fs-150") applyInline("span", f.size, range);
    if (f.hl) applyInline("span", f.hl, range);
    ["strong", "em", "u", "del", "sup", "sub"].forEach(function (t) {
      if (f.tags[t]) applyInline(t, null, range);
    });
    markDirty();
    syncFormatState();
  }

  /** 光标所在处的「词范围」（格式刷单击目标词时用；仿 Word 的词扩展）。
      拉丁按连续词、中文/标点按单字；找不到（光标不在文字里）返回 null。 */
  function wordRangeAt(range) {
    var node = range.startContainer;
    if (node.nodeType !== 3) {
      var tw = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
      var t = tw.nextNode();
      if (!t || !t.textContent.length) return null;
      var rr0 = document.createRange();
      rr0.selectNodeContents(t);
      return rr0;
    }
    var text = node.textContent, off = range.startOffset;
    if (!text || !text.length) return null;
    function isWordChar(ch) { return /[\w'\u2019\-]/.test(ch); }
    var a = off, b = off;
    if (isWordChar(text[a] || "")) {
      while (a > 0 && isWordChar(text[a - 1])) a--;
      while (b < text.length && isWordChar(text[b])) b++;
    } else { a = off; b = Math.min(off + 1, text.length); }
    var rr = document.createRange();
    rr.setStart(node, a);
    rr.setEnd(node, Math.max(b, a + 1));
    return rr;
  }

  function armPainter(lock) {
    var sel = window.getSelection();
    if (!sel || !sel.rangeCount) { toast("先把光标放在要「抄样式」的那段文字里", true); return; }
    var r = sel.getRangeAt(0);
    if (r.collapsed) {
      // Word 行为：光标落在一个词上时点格式刷 = 抄这个词所在处的格式
      r = wordRangeAt(r);
      if (!r) { toast("先把光标放在要「抄样式」的那段文字里", true); return; }
    }
    PAINTER = { fmt: captureFormat(r), locked: !!lock };
    paintPainterBtn();
    toast(lock
      ? "格式刷已锁定：连续刷，按 Esc 或再点一次退出"
      : "格式刷已就绪：选中要套用的文字即可（双击按钮可锁定连刷）");
  }

  function paintPainterBtn() {
    var b = document.querySelector(".hb-painter");
    if (b) b.classList.toggle("on", !!PAINTER);
  }

  /* ------------------------------------------------------------ 表格 */

  function tableFromNode(node) {
    var n = node && node.nodeType === 3 ? node.parentNode : node;
    while (n && n !== article) {
      if (n.nodeType === 1 && n.tagName === "TABLE") return n;
      n = n.parentNode;
    }
    return null;
  }

  function tableOp(kind) {
    var sel = window.getSelection();
    var tbl = sel && sel.rangeCount ? tableFromNode(sel.getRangeAt(0).startContainer) : null;
    if (!tbl) { toast("先把光标放到表格里", true); return; }
    var rows = tbl.querySelectorAll("tr");
    if (!rows.length) return;
    var cur = tableFromNode(sel.getRangeAt(0).startContainer);
    var cell = null;
    var n = sel.getRangeAt(0).startContainer;
    while (n && n !== tbl) {
      if (n.nodeType === 1 && /^(TD|TH)$/.test(n.tagName)) { cell = n; break; }
      n = n.parentNode;
    }
    var idx = cell ? Array.prototype.indexOf.call(cell.parentNode.children, cell) : 0;
    if (kind === "addRow") {
      var tr = document.createElement("tr");
      var cols = rows[rows.length - 1].children.length || 1;
      for (var i = 0; i < cols; i++) {
        var td = document.createElement("td");
        td.innerHTML = "&nbsp;";
        tr.appendChild(td);
      }
      (cell ? cell.parentNode : rows[rows.length - 1]).parentNode.insertBefore(tr, (cell ? cell.parentNode : rows[rows.length - 1]).nextSibling);
    } else if (kind === "delRow") {
      if (rows.length <= 1) { toast("只剩一行了", true); return; }
      (cell ? cell.parentNode : rows[rows.length - 1]).remove();
    } else if (kind === "addCol") {
      rows.forEach(function (r) {
        var ref = r.children[Math.min(idx, r.children.length - 1)];
        if (!ref) return;
        var c = document.createElement(ref.tagName === "TH" ? "th" : "td");
        c.innerHTML = "&nbsp;";
        ref.parentNode.insertBefore(c, ref.nextSibling);
      });
    } else if (kind === "delCol") {
      if (rows[0].children.length <= 1) { toast("只剩一列了", true); return; }
      rows.forEach(function (r) {
        var c = r.children[Math.min(idx, r.children.length - 1)];
        if (c) c.remove();
      });
    }
    markDirty();
    syncFormatState();
  }

  // ---------------------------------------------------------------- 页面菜单

  var IMAP = null;                       // id-map 缓存：{id: {url,title,category,order,status}}

  function loadIMap(cb) {
    if (IMAP) { cb(IMAP); return; }
    fetch("/id-map.json", { cache: "force-cache" })
      .then(function (r) { return r.json(); })
      .then(function (d) { IMAP = d || {}; cb(IMAP); })
      .catch(function () { IMAP = {}; cb(IMAP); });
  }

  /** 本条目所在的**层级路径**（= 目录树里的分类），从 article 的 data-path 推。
      data-path 形如 `content/武术/第一章 历史/MA0301-xxx.md`，去掉前缀与文件名即可。 */
  function catOfPath() {
    var p = String(PATH || "").replace(/^content[\\/]/, "").replace(/\\/g, "/");
    var i = p.lastIndexOf("/");
    return i < 0 ? "" : p.slice(0, i);
  }

  /** 同层兄弟（按 order 排序），来自 id-map。 */
  function siblings(cat, cb) {
    loadIMap(function (m) {
      var out = [];
      for (var k in m) {
        if (!Object.prototype.hasOwnProperty.call(m, k)) continue;
        if ((m[k].category || "") === cat) out.push({ id: k, title: m[k].title || k, order: m[k].order || 0 });
      }
      out.sort(function (a, b) { return a.order - b.order; });
      cb(out);
    });
  }

  /** 所有可作目标的层级路径 + 顶层分类。 */
  function allCats(cb) {
    loadIMap(function (m) {
      var seen = {}, cats = [], tops = [];
      for (var k in m) {
        var parts = (m[k].category || "").split("/").filter(Boolean);
        if (parts.length && tops.indexOf(parts[0]) < 0) tops.push(parts[0]);
        for (var i = 1; i <= parts.length; i++) {
          var sub = parts.slice(0, i).join("/");
          if (sub && !seen[sub]) { seen[sub] = 1; cats.push(sub); }
        }
      }
      cats.sort(); tops.sort();
      cb(cats, tops);
    });
  }

  function structureAct(op, args, okMsg) {
    toast("执行中…");
    api("structure", Object.assign({ op: op }, args)).then(function (r) {
      if (!r.ok) { toast(r.error || "操作失败", true); return; }
      toast(okMsg || "完成");
      setTimeout(reloadShell, 600);
    });
  }

  function reloadShell() {
    try { window.parent.location.reload(); } catch (e) { location.reload(); }
  }

  function askText(title, def, cb) {
    var v = window.prompt(title, def || "");
    if (v === null) return;
    v = String(v).trim();
    if (!v) return;
    cb(v);
  }

  function pickCat(title, exclude, cb) {
    allCats(function (cats, tops) {
      var mask = document.createElement("div");
      mask.className = "hb-mask";
      var box = document.createElement("div");
      box.className = "hb-dialog";
      box.innerHTML = "<h3></h3>";
      box.querySelector("h3").textContent = title;
      var sel = document.createElement("select");
      sel.className = "hb-select";
      var add = function (label, val, indent) {
        var o = document.createElement("option");
        o.value = val;
        o.textContent = (indent ? "　".repeat(indent) : "") + label;
        sel.appendChild(o);
      };
      add("（顶层 · 独立成页）", "\u0000");
      tops.forEach(function (t) { add(t, t, 0); });
      cats.forEach(function (c) {
        if (c.indexOf("/") < 0) return;                  // 顶层已单独加过
        if (c === exclude || c.indexOf(exclude + "/") === 0) return;  // 不能移动到自己的子树里
        add(c.split("/").pop(), c, c.split("/").length - 1);
      });
      box.appendChild(sel);
      var row = document.createElement("div");
      row.className = "hb-row";
      var ok = document.createElement("button");
      ok.type = "button"; ok.className = "hb-btn"; ok.textContent = "确定";
      var cancel = document.createElement("button");
      cancel.type = "button"; cancel.className = "hb-btn"; cancel.textContent = "取消";
      ok.onclick = function () {
        var v = sel.value;
        document.body.removeChild(mask);
        cb(v === "\u0000" ? topOf(catOfPath()) : v);
      };
      cancel.onclick = function () { document.body.removeChild(mask); };
      row.appendChild(ok); row.appendChild(cancel);
      box.appendChild(row);
      mask.appendChild(box);
      document.body.appendChild(mask);
    });
  }

  function topOf(cat) { return String(cat || "").split("/")[0] || ""; }

  function showPageMenu(anchor) {
    var old = document.querySelector(".hb-menu");
    if (old) { old.parentNode.removeChild(old); return; }
    var menu = document.createElement("div");
    menu.className = "hb-menu";
    var CAT = catOfPath();
    var item = function (label, fn, danger) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "hb-menu-item" + (danger ? " hb-danger" : "");
      b.textContent = label;
      b.addEventListener("click", function () {
        menu.parentNode.removeChild(menu);
        fn();
      });
      menu.appendChild(b);
    };

    item("新建同级页面…", function () {
      askText("新页面的标题（与「" + STATE.title + "」同级）：", "", function (t) {
        structureAct("newPage", { parent_cat: CAT, title: t, after_id: ID },
                     "已新建「" + t + "」");
      });
    });
    item("新建子页面…", function () {
      askText("子页面的标题（将挂在「" + STATE.title + "」之下）：", "", function (t) {
        // 子页要挂在「本页标题」这一层下 —— 缺 node_page 页时服务端会补
        structureAct("newPage", { parent_cat: CAT + "/" + STATE.title, title: t },
                     "已新建「" + t + "」");
      });
    });
    item("移动到其他层级…", function () {
      pickCat("把「" + STATE.title + "」移动到：", CAT, function (target) {
        structureAct("moveNode", { id: ID, target_cat: target, with_subtree: true }, "已移动");
      });
    });
    item("移到顶层（独立成页）", function () {
      structureAct("moveNode", { id: ID, target_cat: topOf(CAT), with_subtree: true },
                   "已移到顶层");
    });
    item("上移", function () {
      siblings(CAT, function (sibs) { reorderBy(sibs, -1); });
    });
    item("下移", function () {
      siblings(CAT, function (sibs) { reorderBy(sibs, +1); });
    });
    item("删除本页…", function () {
      // ⚠️ **踩过的坑（2026-09-24 事故）**：这里曾经**无条件**发
      //    `with_subtree: true`，而服务端 `_do_structure` 见到它就把 id
      //    **按 category 扩展成整棵子树**。于是「删除本页」删掉一张普通页面时，
      //    只要它的 category 恰好是个顶层分类（例如 `SP系统（稳定点）`），
      //    整本书就被端走了 —— 实测一次干掉了 SP 目录下 8 个文件。
      //    现在：**只有真正的文件夹页**（node_page 且同层有子条目）才带这个参数；
      //    叶子页一律只发自己的 id。服务端另有同款防线（对叶子忽略 with_subtree）。
      loadIMap(function (m) {
        var me = m[ID] || {};
        var kids = [];
        for (var k in m) {
          if (k === ID) continue;
          if ((m[k].category || "") === CAT) kids.push(k);
        }
        var isFolder = !!me.node_page && kids.length > 0;
        var msg = isFolder
          ? "「" + STATE.title + "」是一个**层级页**（下面还有 " + kids.length +
            " 个子条目）。\n\n" +
            "· 「删除整个层级」= 它自己 + " + kids.length + " 个子条目，全部移入 work/trash\n" +
            "· 「只清空正文」= 保留层级和子条目，只把这一页的正文清掉\n\n" +
            "选哪个？（取消后再从右键菜单里选）"
          : "确定删除「" + STATE.title + "」？\n（会移入 work/trash，可在回收站里找回）";
        var args = isFolder
          ? null                       // 文件夹页走下面的二选一对话框
          : { op: "delete", ids: [ID] };
        var go = function (a, tip) {
          api("structure", a).then(function (r) {
            if (!r.ok) { toast(r.error || "删除失败", true); return; }
            toast(tip);
            setTimeout(function () {
              try { window.top.location.href = "index.htm"; } catch (e) { location.href = "index.htm"; }
            }, 600);
          });
        };
        if (!isFolder) {
          if (!window.confirm(msg)) return;
          go(args, "已删除（可在回收站找回）");
          return;
        }
        if (window.confirm(msg)) {
          go({ op: "delete", ids: [ID], with_subtree: true }, "已删除整个层级（可在回收站找回）");
        } else if (window.confirm("那就**只清空这一页的正文**？\n层级「" + STATE.title +
                                  "」和它下面的 " + kids.length + " 个子条目都会保留。")) {
          go({ op: "clearPage", id: ID }, "已清空正文（层级保留）");
        }
      });
    }, true);

    document.body.appendChild(menu);
    var r = anchor.getBoundingClientRect();
    menu.style.left = Math.max(8, Math.min(r.left, window.innerWidth - menu.offsetWidth - 8)) + "px";
    menu.style.top = (r.bottom + 4) + "px";
    setTimeout(function () {
      document.addEventListener("click", function close() {
        document.removeEventListener("click", close);
        if (menu.parentNode) menu.parentNode.removeChild(menu);
      });
    }, 0);
  }

  function reorderBy(sibs, dir) {
    var at = -1;
    for (var i = 0; i < sibs.length; i++) if (sibs[i].id === ID) { at = i; break; }
    if (at < 0) { toast("没在 id-map 里找到这一条", true); return; }
    var to = at + dir;
    if (to < 0 || to >= sibs.length) { toast(dir < 0 ? "已经是第一个" : "已经是最后一个"); return; }
    var arr = sibs.slice();
    var t = arr[at]; arr[at] = arr[to]; arr[to] = t;
    structureAct("reorder", { order_ids: arr.map(function (x) { return x.id; }) }, "顺序已更新");
  }

  // ---------------------------------------------------------------- 块级格式指示

  var BLOCK_LABEL = { p: "正文", h1: "标题 H1", h2: "标题 H2", h3: "标题 H3",
                      h4: "标题 H4", h5: "标题 H5", h6: "标题 H6",
                      blockquote: "引用块", pre: "代码块", li: "列表项" };

  function blockAncestor(node) {
    var n = node;
    while (n && n !== article) {
      var tag = (n.nodeName || "").toLowerCase();
      if (BLOCK_LABEL[tag]) return tag;
      n = n.parentNode;
    }
    return "p";
  }

  function syncFormatState() {
    var out = STATE.fmt;
    if (!out) return;
    var sel = window.getSelection();
    var node = (sel && sel.rangeCount) ? sel.getRangeAt(0).startContainer : null;
    if (node && node.nodeType === 3) node = node.parentNode;
    if (!node || !article.contains(node)) {
      out.textContent = "正文";
      out.classList.remove("hb-fmt-head");
      paintFmtButtons(null);
      return;
    }
    var tag = blockAncestor(node);
    out.textContent = BLOCK_LABEL[tag] || "正文";
    out.classList.toggle("hb-fmt-head", /^h[1-6]$/.test(tag));
    paintFmtButtons(node);
  }

  /* 字符格式按钮的**选中态**（Word 的按钮会亮起来）+ 字号下拉显示**当前值**
     + 表格行列按钮只在光标位于表格里时出现。 */
  function paintFmtButtons(node) {
    var act = {};
    var inTable = false;
    if (node) {
      var n = node;
      while (n && n !== article) {
        if (n.nodeType === 1) {
          var t = (n.nodeName || "").toLowerCase();
          var cls = (n.getAttribute("class") || "").split(/\s+/);
          if (t === "strong" || t === "b") act.strong = true;
          if (t === "em" || t === "i") act.em = true;
          if (t === "u") act.u = true;
          if (t === "del" || t === "s") act.del = true;
          if (t === "sup") act.sup = true;
          if (t === "sub") act.sub = true;
          if (t === "table") inTable = true;
        }
        n = n.parentNode;
      }
      // execCommand 的斜体/加粗在光标处可能没有对应标签，用 queryCommandState 兜
      try { act.strong = act.strong || document.queryCommandState("bold"); } catch (e) {}
      try { act.em = act.em || document.queryCommandState("italic"); } catch (e) {}
      try { act.del = act.del || document.queryCommandState("strikeThrough"); } catch (e) {}
    }
    (STATE.fmtBtns || []).forEach(function (b) {
      b.classList.toggle("on", !!act[b.getAttribute("data-fmt")]);
    });
    (STATE.tblBtns || []).forEach(function (b) { b.hidden = !inTable; });
    if (STATE.fsSel) {
      var cur = (node && !STATE.source) ? currentFontSizeClass() : "";
      STATE.fsSel.value = cur || "";
    }
  }

  // ---------------------------------------------------------------- 源码模式

  function toggleSource(on) {
    var region = editableRegion();
    if (on) {
      api("meta?path=" + encodeURIComponent(PATH)).then(function (r) {
        if (!r.ok) { toast(r.error || "读取源码失败", true); return; }
        STATE.ta = document.createElement("textarea");
        STATE.ta.className = "hb-source";
        STATE.ta.value = r.body_md;
        STATE.ta.addEventListener("input", markDirty);
        ORIG_SOURCE = r.body_md;      // 源码模式的「磁盘基准」，collectPatch 靠它判 dirty
        region.style.display = "none";
        region.parentNode.insertBefore(STATE.ta, region);
        STATE.source = true;
        var b = document.querySelector(".hb-toggle");
        if (b) { b.textContent = "所见即所得"; b.title = "切回所见即所得"; }
      });
    } else {
      var ta = STATE.ta;
      if (ta && ta.parentNode) ta.parentNode.removeChild(ta);
      STATE.ta = null;
      region.style.display = "";
      STATE.source = false;
      var tb = document.querySelector(".hb-toggle");
      if (tb) { tb.textContent = "源码"; tb.title = "切换到 Markdown 源码"; }
    }
  }

  // ---------------------------------------------------------------- 查找 / 替换

  var FIND = { panel: null, hits: [], idx: -1, query: "", opts: {} };

  function findOpts() {
    var p = FIND.panel;
    return {
      query: p.querySelector(".hb-fq").value,
      replacement: p.querySelector(".hb-fr").value,
      scope: p.querySelector(".hb-fscope").value,
      regex: p.querySelector(".hb-fre").checked,
      case: p.querySelector(".hb-fcase").checked,
      whole: p.querySelector(".hb-fwhole").checked,
    };
  }

  function showFindReplace() {
    if (FIND.panel) { FIND.panel.hidden = false; FIND.panel.querySelector(".hb-fq").focus(); return; }
    var p = document.createElement("div");
    p.className = "hb-find";
    p.innerHTML =
      '<div class="hb-frow">' +
      '  <input class="hb-fq" placeholder="查找" title="查找内容">' +
      '  <input class="hb-fr" placeholder="替换为">' +
      '  <button type="button" class="hb-btn hb-findgo">查找</button>' +
      '  <button type="button" class="hb-btn hb-fclose" title="关闭">×</button>' +
      '</div>' +
      '<div class="hb-frow hb-fopts">' +
      '  <select class="hb-fscope" title="范围">' +
      '    <option value="page">当前页</option>' +
      '    <option value="folder">本层（同级）</option>' +
      '    <option value="subtree">本层及子层</option>' +
      '    <option value="all">全站</option>' +
      '  </select>' +
      '  <label><input type="checkbox" class="hb-fcase">区分大小写</label>' +
      '  <label><input type="checkbox" class="hb-fre">正则</label>' +
      '  <label><input type="checkbox" class="hb-fwhole">全字匹配</label>' +
      '  <span class="hb-fcount"></span>' +
      '</div>' +
      '<div class="hb-frow hb-facts">' +
      '  <button type="button" class="hb-btn hb-fprev">上一个</button>' +
      '  <button type="button" class="hb-btn hb-fnext">下一个</button>' +
      '  <button type="button" class="hb-btn hb-frepone">替换当前页</button>' +
      '  <button type="button" class="hb-btn hb-frepall">全部替换</button>' +
      '</div>' +
      '<ol class="hb-fresults"></ol>';
    document.body.appendChild(p);
    FIND.panel = p;

    p.querySelector(".hb-fclose").onclick = function () { p.hidden = true; };
    p.querySelector(".hb-findgo").onclick = runFind;
    p.querySelector(".hb-fq").addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); runFind(); }
    });
    p.querySelector(".hb-fnext").onclick = function () { gotoHit(FIND.idx + 1); };
    p.querySelector(".hb-fprev").onclick = function () { gotoHit(FIND.idx - 1); };
    p.querySelector(".hb-frepone").onclick = function () { runReplace([ID]); };
    p.querySelector(".hb-frepall").onclick = function () { runReplace(null); };
    p.querySelector(".hb-fq").focus();
  }

  function gotoHit(i) {
    if (!FIND.hits.length) return;
    if (i >= FIND.hits.length) i = 0;
    if (i < 0) i = FIND.hits.length - 1;
    FIND.idx = i;
    var h = FIND.hits[i];
    var list = FIND.panel.querySelectorAll(".hb-fresults li");
    [].forEach.call(list, function (li, k) { li.classList.toggle("on", k === i); });
    if (h.path !== PATH) {
      // 命中别的条目 → 交给外壳导航（带高亮词，复用 shell 的 highlight 机制）
      // ⚠️ shell 的 canonicalTopicPath 不会补扩展名，必须把 `topics/xxx.html` 原样传。
      var page = h.url || "";
      if (window.parent && typeof window.parent.navigate === "function") {
        window.parent.navigate(page, { highlight: FIND.query, history: "push" });
      } else if (window.parent) {
        window.parent.location.search = "?page=" + encodeURIComponent(page);
      }
      return;
    }
    highlightInPage(FIND.query, i);
  }

  function highlightInPage(term, nth) {
    // 复用 topic-bridge 的高亮：外壳有 applyHighlight 时优先走它（会滚动定位）
    var region = editableRegion();
    region.querySelectorAll("mark.hb-hit").forEach(function (m) {
      var t = document.createTextNode(m.textContent);
      m.parentNode.replaceChild(t, m);
    });
    if (!term) return;
    var re;
    try {
      re = new RegExp(term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi");
    } catch (e) { return; }
    var walker = document.createTreeWalker(region, NodeFilter.SHOW_TEXT, null);
    var node, n = 0, first = null;
    while ((node = walker.nextNode())) {
      if (!node.nodeValue || !re.test(node.nodeValue)) { re.lastIndex = 0; continue; }
      re.lastIndex = 0;
      var frag = document.createDocumentFragment();
      var s = node.nodeValue, last = 0, m;
      while ((m = re.exec(s))) {
        frag.appendChild(document.createTextNode(s.slice(last, m.index)));
        var mk = document.createElement("mark");
        mk.className = "hb-hit";
        mk.textContent = m[0];
        frag.appendChild(mk);
        last = m.index + m[0].length;
        if (m[0].length === 0) re.lastIndex++;
      }
      frag.appendChild(document.createTextNode(s.slice(last)));
      node.parentNode.replaceChild(frag, node);
      n++;
    }
    var marks = region.querySelectorAll("mark.hb-hit");
    if (marks[nth % Math.max(1, marks.length)]) {
      marks[nth % marks.length].scrollIntoView({ block: "center" });
      marks[nth % marks.length].classList.add("hb-hit-on");
    }
  }

  function runFind() {
    var o = findOpts();
    if (!o.query) { toast("请输入查找内容", true); return; }
    FIND.query = o.query;
    FIND.opts = o;
    toast("查找中…");
    api("find", { query: o.query, scope: o.scope, path: PATH,
                  regex: o.regex, case: o.case, whole: o.whole }).then(function (r) {
      if (!r.ok) { toast(r.error || "查找失败", true); return; }
      FIND.hits = r.matches || [];
      FIND.idx = -1;
      var list = FIND.panel.querySelector(".hb-fresults");
      list.innerHTML = "";
      var cnt = FIND.panel.querySelector(".hb-fcount");
      cnt.textContent = "命中 " + (r.count || 0) + " 处" +
        (r.truncated ? "（已截断，请缩小范围）" : "");
      if (!FIND.hits.length) return;
      FIND.hits.slice(0, 200).forEach(function (h, i) {
        var li = document.createElement("li");
        li.innerHTML = '<span class="hb-fr-id"></span> <span class="hb-fr-snip"></span>';
        li.querySelector(".hb-fr-id").textContent = h.title || h.id;
        li.querySelector(".hb-fr-snip").textContent = h.snippet || "";
        li.title = (h.path || "") + " 第 " + h.line + " 行";
        li.onclick = function () { gotoHit(i); };
        list.appendChild(li);
      });
      // ⚠️ 命中在别的条目时**不要自动跳**：一跳转就把当前页换掉了，
      //    用户还没看清结果列表。只在本页命中时自动定位高亮。
      if (FIND.hits[0].path === PATH) gotoHit(0);
      else {
        FIND.idx = 0;
        var first = list.querySelector("li");
        if (first) first.classList.add("on");
      }
    });
  }

  function runReplace(onlyIds) {
    var o = findOpts();
    if (!o.query) { toast("请输入查找内容", true); return; }
    var scopeLabel = { page: "当前页", folder: "本层", subtree: "本层及子层", all: "全站" }[o.scope];
    var what = onlyIds ? "当前页" : scopeLabel;
    if (!window.confirm("确定把【" + what + "】范围内的「" + o.query + "」替换为「" +
                        o.replacement + "」？\n（替换前会自动快照，可在「历史」里恢复）")) return;
    toast("替换中…");
    api("replace", {
      query: o.query, replacement: o.replacement, scope: o.scope, path: PATH,
      regex: o.regex, case: o.case, whole: o.whole, ids: onlyIds,
    }).then(function (r) {
      if (!r.ok) { toast(r.error || "替换失败", true); return; }
      if (!r.total) { toast("没有匹配，未改动任何文件"); return; }
      toast("已替换 " + r.total + " 处（涉及 " + r.changed.length + " 个条目），正在刷新…");
      setTimeout(function () {
        if (r.changed.length > 1 && window.parent) window.parent.location.reload();
        else location.reload();
      }, 700);
    });
  }

  // ---------------------------------------------------------------- 手机校对条
  //
  // 手机上最主要的动作是「翻着看、顺手标一下」：富文本工具条在窄屏上用起来别扭，
  // 所以专门做一条底部固定栏：上一条 / ✓ 已核对 / ⚠ 有问题 / 下一条 + 进度。
  // 上下条的顺序取 id-map 的 `seq`（全书朗读顺序），order 只保证同分类内有序。
  // 标记走 /__edit/mark —— 只改 front matter，绝不碰正文。

  var NAV = null;

  function loadNav(cb) {
    if (NAV) { cb(); return; }
    fetch("/id-map.json", { cache: "force-cache" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        var list = [], reviewed = 0;
        for (var k in d) {
          if (!Object.prototype.hasOwnProperty.call(d, k)) continue;
          var rec = d[k] || {};
          var it = { id: k, url: rec.url || "", title: rec.title || "",
                     status: rec.status || "", seq: rec.seq || 0 };
          list.push(it);
          if (it.status === "reviewed") reviewed++;
        }
        list.sort(function (a, b) { return a.seq - b.seq; });
        NAV = { list: list, reviewed: reviewed, total: list.length };
        cb();
      })
      .catch(function () { NAV = { list: [], reviewed: 0, total: 0 }; cb(); });
  }

  function navIndex() {
    if (!NAV) return -1;
    for (var i = 0; i < NAV.list.length; i++) {
      if (NAV.list[i].id === ID) return i;
    }
    return -1;
  }

  function proofProgress() {
    var out = document.querySelector(".hb-progress");
    if (!out) return;
    if (!NAV) { out.textContent = ""; return; }
    out.textContent = "已核对 " + NAV.reviewed + " / " + NAV.total;
  }

  function setProofDone(done) {
    var bar = document.querySelector(".hb-proof");
    if (!bar) return;
    bar.classList.toggle("hb-proof-done", !!done);
    var ok = bar.querySelector(".hb-ok");
    if (ok) ok.textContent = done ? "✓ 已核对（点击撤销）" : "✓ 已核对";
  }

  function buildProofBar() {
    if (document.querySelector(".hb-proof")) return;
    var bar = document.createElement("div");
    bar.className = "hb-proof";
    var mk = function (cls, label, title, fn) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "hb-pbtn " + cls;
      b.textContent = label;
      b.title = title;
      b.addEventListener("click", fn);
      bar.appendChild(b);
      return b;
    };
    var go = function (delta) {
      loadNav(function () {
        var i = navIndex();
        if (i < 0) { toast("没在 id-map 里找到这一条", true); return; }
        var j = i + delta;
        if (j < 0 || j >= NAV.list.length) { toast(delta < 0 ? "已经是第一条" : "已经是最后一条"); return; }
        var target = NAV.list[j];
        if (window.parent && typeof window.parent.navigate === "function") {
          window.parent.navigate(target.url, { history: "push" });
        } else {
          location.href = target.url;
        }
      });
    };
    mk("hb-prev", "‹ 上一条", "回到上一条", function () { go(-1); });
    mk("hb-ok", "✓ 已核对", "标记为已核对（再点一次撤销）", function () {
      var done = !bar.classList.contains("hb-proof-done");
      toast("标记中…");
      api("mark", { path: PATH, status: done ? "reviewed" : "draft" }).then(function (r) {
        if (!r.ok) { toast(r.error || "标记失败", true); return; }
        setProofDone(done);
        STATE.status = done ? "reviewed" : "draft";
        if (NAV) NAV.reviewed += done ? 1 : -1;
        proofProgress();
        toast(done ? "已标记为已核对" : "已撤销（回到待核对）");
      });
    });
    mk("hb-bad", "⚠ 有问题", "记一句问题，回头改", function () {
      var v = window.prompt("这条有什么问题？（会写进 notes，正文不动）", "");
      if (v === null) return;
      v = String(v).trim();
      if (!v) return;
      toast("记录中…");
      api("mark", { path: PATH, note: v }).then(function (r) {
        if (!r.ok) { toast(r.error || "记录失败", true); return; }
        toast("已记下：" + v);
      });
    });
    mk("hb-next", "下一条 ›", "继续下一条", function () { go(1); });
    var sp = document.createElement("span");
    sp.className = "hb-progress";
    bar.appendChild(sp);
    document.body.appendChild(bar);
    setProofDone(STATE.status === "reviewed");
    loadNav(proofProgress);
  }

  // ---------------------------------------------------------------- 保存 / 历史

  function collectHtml() {
    var region = editableRegion().cloneNode(true);
    // 工具条等不属于正文
    region.querySelectorAll(".hb-toolbar,.hb-editbtn,.hb-toast,.hb-source").forEach(function (n) { n.remove(); });
    // 剪贴板会带 <!--StartFragment--> 之类注释；旧的 md_conv 会把它当正文写进文件
    var walker = document.createTreeWalker(region, NodeFilter.SHOW_COMMENT, null, false);
    var comments = [];
    while (walker.nextNode()) comments.push(walker.currentNode);
    comments.forEach(function (n) { n.remove(); });

    /* 兜底归一化 1：标题里不能有块级子节点。
       光标在 h4 里粘贴整段时，Chromium 会把原 h4 拆成两个外层 h4、把 <p> 塞进第一个。
       以前 collectHtml 原样交出去 → md_conv 把整段拍进标题行 → 保存被拒。 */
    var heads = [].slice.call(region.querySelectorAll("h1,h2,h3,h4,h5,h6"));
    heads.forEach(function (h) {
      var blocks = directBlockChildren(h);
      if (!blocks.length) return;
      var next = h.nextSibling;
      blocks.forEach(function (b) { h.parentNode.insertBefore(b, next); });
      if (!h.textContent.trim() && !h.querySelector("img,video")) h.remove();
    });

    /* 兜底归一化 2：段首退格把「标题 + 正文」拍成一行长标题时，按编辑前的旧标题前缀拆开。
       服务端也会拆，但编辑器先拆一遍，用户下一次保存拿到的 HTML 就已经是干净的。 */
    splitFlatMergedHeadings(region);

    return region.innerHTML;
  }

  /* ---------------------------------------------------------------- 标题结构守卫
     2026-10-23 事故：在 h4 里粘贴块级内容、或段首退格合并，会把整段正文变成标题。
     h1..h6 在 topic.css 里永远 font-weight:700，用户看不出来，直到保存报错。 */

  var HEAD_BLOCK_TAGS = { P: 1, DIV: 1, UL: 1, OL: 1, LI: 1, BLOCKQUOTE: 1, PRE: 1,
                          TABLE: 1, FIGURE: 1, HR: 1, H1: 1, H2: 1, H3: 1, H4: 1, H5: 1, H6: 1 };
  var HEADING_TAG_RE = /^H[1-6]$/;

  function directBlockChildren(el) {
    var out = [];
    for (var i = 0; i < el.children.length; i++) {
      if (HEAD_BLOCK_TAGS[el.children[i].tagName]) out.push(el.children[i]);
    }
    return out;
  }

  function headingOfNode(node) {
    var n = node && node.nodeType === 3 ? node.parentNode : node;
    var region = editableRegion();
    while (n && n !== region) {
      if (HEADING_TAG_RE.test(n.nodeName || "")) return n;
      n = n.parentNode;
    }
    return null;
  }

  function insertBlocksAfter(el, html) {
    if (!el || !el.parentNode) return;
    var tmp = document.createElement("div");
    tmp.innerHTML = html;
    var parent = el.parentNode;
    var next = el.nextSibling;
    var first = tmp.firstChild;
    while (tmp.firstChild) parent.insertBefore(tmp.firstChild, next);
    markDirty();
    if (first) {
      try {
        var r = document.createRange();
        r.selectNodeContents(first);
        r.collapse(true);
        var sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(r);
      } catch (e) {}
    }
  }

  function originalHeadingEntries() {
    var out = [];
    if (!ORIG_HTML) return out;
    var tmp = document.createElement("div");
    tmp.innerHTML = ORIG_HTML;
    [].slice.call(tmp.querySelectorAll("h1,h2,h3,h4,h5,h6")).forEach(function (h) {
      var text = (h.textContent || "").trim();
      var norm = text.replace(/\s+/g, "");
      if (norm.length >= 4) out.push({ tag: h.tagName, text: text, norm: norm });
    });
    out.sort(function (a, b) { return b.norm.length - a.norm.length; });
    return out;
  }

  /** 在 cur 里按「忽略空白」匹配 oldNorm 前缀，返回前缀之后剩下的原文（保留空格）。 */
  function stripNormPrefix(cur, oldNorm) {
    var i = 0, j = 0;
    while (i < cur.length && j < oldNorm.length) {
      if (/\s/.test(cur[i])) { i++; continue; }
      if (cur[i] !== oldNorm[j]) return null;
      i++; j++;
    }
    return j === oldNorm.length ? cur.slice(i).replace(/^\s+/, "") : null;
  }

  function splitFlatMergedHeadings(region) {
    var olds = originalHeadingEntries();
    var heads = [].slice.call(region.querySelectorAll("h1,h2,h3,h4,h5,h6"));
    heads.forEach(function (h) {
      // 有块级子节点的已在前面处理过，这里只看「一整行」的标题
      if (directBlockChildren(h).length) return;
      var text = (h.textContent || "").trim();
      var norm = text.replace(/\s+/g, "");
      if (norm.length < 24) return;
      var rest = null, old = null, newHeading = null;
      for (var i = 0; i < olds.length; i++) {
        if (norm.indexOf(olds[i].norm) === 0) {
          rest = stripNormPrefix(text, olds[i].norm);
          old = olds[i];
          break;
        }
      }
      if (!rest && text.length >= 60) {
        // 没有旧标题可依时，退而求其次：在第一个句末标点后拆（和服务端 repair 同一口径）。
        // 注意 exec 作用在 slice 上，m.index 是切片内下标，必须加回 from 才是原文位置。
        var from = 0, cut = -1;
        while (from < text.length) {
          var m = /[。！？]/.exec(text.slice(from));
          if (!m) break;
          var idx = from + m.index;
          if (idx >= 20) { cut = idx; break; }
          from = idx + 1;
        }
        if (cut >= 0) {
          rest = text.slice(cut + 1).trim();
          newHeading = text.slice(0, cut + 1);
        }
      }
      if (!rest || rest.replace(/\s+/g, "").length < 24) return;
      if (old) h.textContent = old.text;
      else if (newHeading) h.textContent = newHeading;
      var p = document.createElement("p");
      p.textContent = rest;
      h.parentNode.insertBefore(p, h.nextSibling);
    });
  }

  /* ------------------------------------------------------------ 退格合并守卫
     段首退格 / 标题末尾 Delete 会让浏览器把标题和正文合成一个元素：
     合并后仍是 h4 时，标题变粗、整段进标题；合并成 p 时正文从标题里掉出来。
     两种情况都先转成普通段落，再让光标落在接缝处。 */

  function isHeadingEl(el) {
    return !!el && HEADING_TAG_RE.test(el.tagName || "");
  }

  function blockEl(node) {
    var n = node && node.nodeType === 3 ? node.parentNode : node;
    var region = editableRegion();
    while (n && n !== region) {
      if (n.nodeType === 1 && /^(P|DIV|H[1-6])$/.test(n.tagName)) return n;
      n = n.parentNode;
    }
    return null;
  }

  function blockIsEmpty(el) {
    return !(el.textContent || "").trim() && !el.querySelector("img,video,hr");
  }

  function caretAtBlockEdge(block, atEnd) {
    var sel = window.getSelection();
    if (!sel || !sel.rangeCount) return false;
    var r = sel.getRangeAt(0);
    if (!r.collapsed || !block.contains(r.startContainer)) return false;
    var probe = r.cloneRange();
    probe.selectNodeContents(block);
    if (atEnd) probe.setStart(r.startContainer, r.startOffset);
    else probe.setEnd(r.startContainer, r.startOffset);
    return probe.toString().length === 0;
  }

  function placeCaret(el, atEnd) {
    try {
      var r = document.createRange();
      r.selectNodeContents(el);
      r.collapse(!!atEnd);
      var sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(r);
    } catch (e) {}
  }

  /** 把相邻的标题和普通块合成一个普通段落（文字全保留，标题不再是标题）。 */
  function mergeHeadingPair(a, b) {
    if (!a || !b || !a.parentNode || a.parentNode !== b.parentNode) return false;
    var p = document.createElement("p");
    while (a.firstChild) p.appendChild(a.firstChild);
    var aHas = !!(p.textContent || "").trim();
    var bHas = !!(b.textContent || "").trim();
    if (aHas && bHas) p.appendChild(document.createTextNode(" "));
    var marker = null;
    if (bHas) {
      marker = document.createTextNode("\u200b");
      p.appendChild(marker);
    }
    while (b.firstChild) p.appendChild(b.firstChild);
    a.parentNode.insertBefore(p, a);
    a.parentNode.removeChild(a);
    b.parentNode.removeChild(b);
    if (marker && marker.parentNode) {
      var r = document.createRange();
      r.setStartBefore(marker);
      r.collapse(true);
      var sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(r);
      marker.parentNode.removeChild(marker);
    } else {
      placeCaret(p, true);
    }
    markDirty();
    toast("标题和正文合并成了普通段落", false);
    return true;
  }

  function guardHeadingMerge(backward) {
    var sel = window.getSelection();
    if (!sel || !sel.rangeCount) return false;
    var r = sel.getRangeAt(0);
    if (!r.collapsed) return false;
    var block = blockEl(r.startContainer);
    if (!block || !/^(P|DIV|H[1-6])$/.test(block.tagName)) return false;
    var sib = backward ? block.previousElementSibling : block.nextElementSibling;
    if (!sib) return false;
    var bh = isHeadingEl(block), sh = isHeadingEl(sib);
    if (bh === sh) return false;
    var plain = bh ? sib : block;
    if (!/^(P|DIV)$/.test(plain.tagName)) return false;
    if (backward && !caretAtBlockEdge(block, false)) return false;
    if (!backward && !caretAtBlockEdge(block, true)) return false;

    var head = bh ? block : sib;
    if (blockIsEmpty(plain)) {
      plain.parentNode.removeChild(plain);
      placeCaret(head, backward);
      markDirty();
      toast("空段落已删除", false);
      return true;
    }
    return mergeHeadingPair(backward ? sib : block, backward ? block : sib);
  }

  function markDirty() {
    if (!STATE.dirty) {
      STATE.dirty = true;
      var b = document.querySelector(".hb-save");
      if (b) b.classList.add("hb-dirty");
    }
    notifyShell();
  }

  /* 外壳的编辑条要显示「待保存：N 页」，但它看不见本 iframe 里的 STATE.dirty。
     postMessage 每敲一个字都发太吵 → 合并成 500ms 一次。 */
  var NOTIFY_TIMER = 0;
  function notifyShell() {
    if (NOTIFY_TIMER) return;
    NOTIFY_TIMER = setTimeout(function () {
      NOTIFY_TIMER = 0;
      try {
        if (window.parent && window.parent.postMessage) {
          window.parent.postMessage({ type: "webhelp:hb-dirty", path: PATH }, "*");
        }
      } catch (e) {}
    }, 500);
  }

  function parentHB() {
    try { return (window.parent && window.parent.HB) || null; } catch (e) { return null; }
  }

  /* ---------------------------------------------------------------- 对外钩子
     外壳（shell.js）靠这几个钩子实现「跨页累积、最后一次性保存」：
       collect()      把本页的改动交出去（切页前 / 点保存前由外壳调用）
       restore(p)     把外壳里暂存的改动贴回编辑区（切回来时看到自己改过的样子）
       setEditing(on) 进 / 出编辑态
       openFind()     打开查找替换
     ⚠️ 这是本轮编辑器重做的地基：老实现每页各自为政、退出即 location.reload()，
        所以用户必须在切页前先把当前页存掉。 */
  function collectPatch() {
    var html = null, body = null;
    if (STATE.editing) {
      if (STATE.source) body = STATE.ta ? STATE.ta.value : "";
      else html = collectHtml();
    }
    /* dirty 的判定是「和进编辑模式那一刻比，内容变了没有」。
       ⚠️ 不能只看 STATE.dirty：那个标志只在 execCommand / 工具条按钮里置位，
          **用户直接敲键盘打字是不经过它的**（contenteditable 的原生输入），
          于是「打了字 → 翻页」会被判成没改过、直接丢掉（2026-09-23 实测）。 */
    var changed = STATE.dirty;
    if (STATE.editing) {
      if (STATE.source) changed = changed || body !== (ORIG_SOURCE === null ? body : ORIG_SOURCE);
      else changed = changed || html !== (ORIG_HTML === null ? html : ORIG_HTML);
    }
    var patch = {
      path: PATH,
      id: ID,
      title: (document.querySelector(".hb-title") || {}).value || STATE.title || "",
      status: "",
      base_mtime: STATE.mtime,
      source: !!STATE.source,
      dirty: !!changed,
      html: html,
      body_md: body
    };
    if (!STATE.editing) return patch;
    var chk = document.getElementById("hb-reviewed");
    if (chk && chk.checked) patch.status = "reviewed";
    return patch;
  }

  function restorePatch(p) {
    if (!p || p.path !== PATH || !STATE.editing) return;
    if (p.source) {
      toggleSource(true);
      if (STATE.ta) STATE.ta.value = p.body_md || "";
    } else {
      if (STATE.source) toggleSource(false);
      editableRegion().innerHTML = p.html || "";
    }
    var t = document.querySelector(".hb-title");
    if (t && p.title) t.value = p.title;
    STATE.dirty = !!p.dirty;
    var b = document.querySelector(".hb-save");
    if (b) b.classList.toggle("hb-dirty", STATE.dirty);
    syncFormatState();
  }

  function applyPendingFromShell() {
    var hb = parentHB();
    if (!hb || !hb.on) return;
    /* ⚠️ 必须**自己**进编辑态：外壳是在正文 iframe 的 load 事件里调 setEditing(true)，
       而那一刻 boot() 可能还没跑完（工具条都还没建出来）—— 那次调用落在空气上，
       STATE.editing 却已经是 true，后面再调就被 `if (on === STATE.editing) return` 挡掉，
       结果工具条永远 hidden。放在这里（boot 末尾）兜住。 */
    if (!STATE.editing) setEditing(true);
    var p = hb.pending && hb.pending[PATH];
    if (p) restorePatch(p);
  }

  function saveOrSaveAll() {
    var hb = parentHB();
    if (hb && hb.on && hb.saveAll) { hb.saveAll(); return; }
    save();
  }

  function exitEditMode() {
    var hb = parentHB();
    if (hb && hb.on && hb.exit) { hb.exit(); return; }
    setEditing(false);
  }

  window.HB = {
    path: PATH,
    id: ID,
    editable: true,          // 外壳据此判断「这一页正文能不能改」（见文件头的只读存根）
    isEditing: function () { return STATE.editing; },
    isDirty: function () { return !!STATE.dirty; },
    collect: collectPatch,
    restore: restorePatch,
    setEditing: function (on) {
      setEditing(!!on);
      if (on) applyPendingFromShell();
    },
    openFind: function () { showFindReplace(); }
  };

  function save(force) {
    if (!STATE.editing) return;
    var payload = {
      path: PATH,
      html: STATE.source ? null : collectHtml(),
      body_md: STATE.source ? (STATE.ta ? STATE.ta.value : null) : null,
      title: (document.querySelector(".hb-title") || {}).value || "",
      base_mtime: STATE.mtime,
    };
    if (force) payload.force = true;
    if (!payload.html && payload.body_md === null) { toast("没有可保存的内容", true); return; }
    var statusChk = document.getElementById("hb-reviewed");
    if (statusChk && statusChk.checked) payload.status = "reviewed";

    toast("保存中…");
    api("save", payload).then(function (r) {
      if (!r.ok) {
        // 服务端体检拦下（最常见：段首退格把整段并进了标题）→ 让用户能确认后强存
        var bloat = r.heading_bloat;
        if (bloat && bloat.length && !force) {
          var sure = window.confirm(
            "这条正文有 " + bloat.length + " 个「标题」其实是一整段正文：\n\n" +
            bloat.slice(0, 3).map(function (s) { return "· " + s; }).join("\n") +
            "\n\n多半是在段首按了退格，浏览器把段落并进了上面的标题 —— " +
            "标题样式永远是粗体，所以「取消加粗」看着没变。\n" +
            "建议：点工具条上的「¶ 正文段落」，或用「源码」模式把那几行的 # 去掉。\n\n" +
            "仍要按现状保存吗？");
          if (sure) save(true);
          else toast("已取消保存，请先修好标题", true);
          return;
        }
        toast(r.error || "保存失败", true);
        return;
      }
      STATE.dirty = false;
      var msgs = [];
      if (r.warnings && r.warnings.length) msgs.push(r.warnings.join("；"));
      if (r.title_changed) msgs.push("标题已更新，目录树已同步");
      var sec = r.rebuild && r.rebuild.sec ? r.rebuild.sec + " 秒" : "瞬间";
      toast("已保存并本地重建（" + sec + "）" +
            (msgs.length ? "：" + msgs.join("；") : "") + "，正在刷新…");
      setTimeout(function () {
        if (r.title_changed) window.parent.location.reload();   // 目录树变了 → 整壳刷新
        else location.reload();                                  // 只刷本页
      }, 600);
    });
  }

  function showHistory() {
    api("backups?path=" + encodeURIComponent(PATH)).then(function (r) {
      if (!r.ok) { toast(r.error || "读取历史失败", true); return; }
      var mask = document.createElement("div");
      mask.className = "hb-mask";
      var box = document.createElement("div");
      box.className = "hb-dialog";
      box.innerHTML = "<h3>历史版本</h3>";
      if (!r.backups.length) {
        box.innerHTML += "<p class='hb-muted'>这个条目还没有历史快照（每次保存都会自动留一份）。</p>";
      } else {
        var list = document.createElement("div");
        list.className = "hb-backup-list";
        r.backups.forEach(function (b) {
          var row = document.createElement("div");
          row.className = "hb-backup-row";
          row.innerHTML = "<span>" + b.ts + "（" + Math.round(b.bytes / 102.4) / 10 + " KB）</span>";
          var btnRestore = document.createElement("button");
          btnRestore.textContent = "恢复";
          btnRestore.addEventListener("click", function () {
            if (!window.confirm("用 " + b.ts + " 的版本覆盖当前内容？当前内容会先自动快照。")) return;
            api("restore", { path: PATH, ts: b.ts }).then(function (rr) {
              if (rr.ok) location.reload();
              else toast(rr.error || "恢复失败", true);
            });
          });
          row.appendChild(btnRestore);
          list.appendChild(row);
        });
        box.appendChild(list);
      }
      var close = document.createElement("button");
      close.textContent = "关闭";
      close.className = "hb-btn";
      close.addEventListener("click", function () { mask.remove(); });
      box.appendChild(close);
      mask.appendChild(box);
      document.body.appendChild(mask);
    });
  }

  // ---------------------------------------------------------------- 开关

  /* 把 STATE.editing 落到 DOM 上。单独拆出来是因为**工具条可能还没建出来**：
     外壳会在正文 iframe 的 load 事件里直接调 setEditing(true)，那一刻 boot() 里的
     buildToolbar() 还没跑 → 那次调用只能改到 STATE，工具条永远是 hidden。
     boot() 末尾再调一次这个函数把界面补齐。 */
  function syncEditingUI() {
    var on = STATE.editing;
    var region = editableRegion();
    region.contentEditable = on ? "true" : "false";
    article.classList.toggle("hb-editing", on);
    document.body.classList.toggle("hb-toolbar-on", on);
    var bar = document.querySelector(".hb-toolbar");
    if (bar) bar.hidden = !on;
    var h1 = article.querySelector("h1.topic-title");
    if (h1) h1.style.display = on ? "none" : "";
  }

  function setEditing(on) {
    if (on === STATE.editing) return;
    if (!on && STATE.dirty && !window.confirm("有未保存的修改，确定退出？")) return;
    STATE.editing = on;
    syncEditingUI();
    if (!on && STATE.source) toggleSource(false);
    if (on) {
      // 记下「磁盘上的样子」：dirty 判定与「放弃修改」都拿它当基准
      ORIG_HTML = editableRegion().innerHTML;
      ORIG_SOURCE = null;
    }
    if (!on) {
      // 退出编辑：恢复成磁盘上的版本。
      // ⚠️ 外壳还在编辑模式里时**不能**自己重载 —— 外壳会整页刷新，而且
      //    HB.pending 里还压着别的页没保存的改动。
      var hbp = parentHB();
      if (!(hbp && hbp.on)) location.reload();
    }
  }

  function boot() {
    if (!editHostOK()) return;                    // 公网站点：一个请求都不发
    api("ping").then(function (r) {
      if (!r || !r.ok) return;                    // 只读服务：什么都不注入
      // 局域网模式没口令 → edit_ok=false：页面仍可看可搜，只是不能改
      if (r.edit_ok === false) { injectEnableButton(); return; }
      return api("meta?path=" + encodeURIComponent(PATH)).then(function (m) {
        if (!m.ok) {
          if (m.need_token) injectEnableButton();
          return;
        }
        STATE.title = m.meta.title || "";
        STATE.status = m.meta.status || "";
        STATE.mtime = m.mtime;

        var toolbar = buildToolbar();
        // ⚠️ 必须是 body 的**第一个子元素**：`.hb-toolbar` 用的是 `position:sticky; top:0`，
        //    粘性定位只能「粘在它自己所在的文档流位置往上滚时」生效。以前放在 body 末尾
        //    （appendChild），于是工具条永远待在页面最下面、选完文字得先滚到底才能按按钮
        //    （用户 2026-09-23 原话：「你把操作台放在最下面…每次都要翻来浪费时间」）。
        document.body.insertBefore(toolbar, document.body.firstChild);
        STATE.toolbar = toolbar;

        /* ⚠️ 这里**故意不放任何浮动按钮**：
           · 「✎ 编辑本页」已由外壳统一开关（顶栏「✎ 编辑」/ Ctrl+E）；
           · 「🔍 查找」也已并进顶栏搜索（精确 / 模糊两模式）——
             用户 2026-09-23：「把右下角的查找功能合并到最上方的搜索里，右下角这个就不需要了」。
           编辑态里要查找/替换，用工具条上的「查找替换」（Ctrl+H），能力没丢。 */

        var region = editableRegion();
        /* 粘贴统一走白名单管线。
           ⚠️ 三条经验（都是用户报过的问题）：
             1) 富文本要净化：Word/网页粘进来会带 <o:p>、style、class 一堆脏标签；
             2) **纯文本也要接管**：让浏览器自己插，Chromium 会按换行生成 <div>，
                落在「空行」标记旁边时就变成莫名其妙的结构（还可能被当成空块丢掉）
                —— 用户 2026-09-23：「粘贴后后面的文字会重叠 / 保存后粘贴的内容丢失」；
             3) 字号 span 的 class 属于我们要保留的少数属性之一。 */
        region.addEventListener("paste", function (e) {
          if (!STATE.editing || STATE.source) return;
          var cd = (e.clipboardData || window.clipboardData);
          if (!cd) return;
          // 代码块里粘贴要保持原样，不要插 <p>
          if (blockAncestor(window.getSelection() && window.getSelection().anchorNode) === "pre") return;
          var html = cd.getData("text/html");
          var text = cd.getData("text/plain");
          e.preventDefault();
          if (!html) {
            if (!text) return;
            var hOnly = headingOfNode(window.getSelection() && window.getSelection().anchorNode);
            if (hOnly && /\n/.test(text)) {
              insertBlocksAfter(hOnly, textToBlocks(text));
              if (!hOnly.textContent.trim()) hOnly.remove();
              toast("标题里放不下整段内容，已插到标题下面", true);
              return;
            }
            cmd("insertHTML", textToBlocks(text));
            return;
          }
          var box = document.createElement("div");
          box.innerHTML = html;
          var OK = { P:1, BR:1, B:1, STRONG:1, I:1, EM:1, U:1, S:1, STRIKE:1, DEL:1,
                     H1:1, H2:1, H3:1, H4:1, UL:1, OL:1, LI:1, BLOCKQUOTE:1,
                     TABLE:1, THEAD:1, TBODY:1, TR:1, TD:1, TH:1, A:1, CODE:1, PRE:1,
                     SPAN:1, DIV:1, SUP:1, SUB:1 };
          (function walk(node) {
            [].slice.call(node.children).forEach(function (ch) {
              walk(ch);
              if (!OK[ch.tagName]) {                   // 非白名单：用孩子顶替
                while (ch.firstChild) ch.parentNode.insertBefore(ch.firstChild, ch);
                ch.parentNode.removeChild(ch);
                return;
              }
              [].slice.call(ch.attributes).forEach(function (at) {
                // 只留链接的 href 与 span 的字号类；style/class/id 等一律剥
                if (ch.tagName === "A" && at.name === "href") return;
                if (ch.tagName === "SPAN" && at.name === "class") {
                  var m = /(?:^|\s)(fs-\d{2,3})(?:\s|$)/.exec(at.value || "");
                  if (m) ch.setAttribute("class", m[1]);
                  else ch.removeAttribute("class");
                  return;
                }
                ch.removeAttribute(at.name);
              });
              if (ch.tagName === "A" && /^javascript:/i.test(ch.getAttribute("href") || "")) {
                ch.removeAttribute("href");
              }
            });
          })(box);
          // 净化后可能是「光秃秃的一串文本」（源里没有块级标签）→ 也补成段落
          var hasBlock = /<(p|h[1-6]|ul|ol|table|blockquote|pre|div|figure|hr)\b/i.test(box.innerHTML);
          var hPaste = headingOfNode(window.getSelection() && window.getSelection().anchorNode);
          /* 2026-10-23 事故：光标停在 h4 里时粘贴整段 Word/网页内容，Chromium 会把原 h4
             拆成两个外层 h4、把 <p> 塞进第一个 → md_conv 把整段拍进标题行、保存被拒。
             标题里只接受「单行纯文字」；带块级标签或换行的一律挪到标题下面。 */
          if (hPaste && (hasBlock || /\n/.test(text))) {
            var moved = hasBlock ? box.innerHTML : textToBlocks(box.textContent || text);
            insertBlocksAfter(hPaste, moved);
            if (!hPaste.textContent.trim()) hPaste.remove();
            toast("标题里放不下整段内容，已插到标题下面", true);
            return;
          }
          if (!hasBlock) {
            cmd("insertHTML", textToBlocks(box.textContent || ""));
            return;
          }
          // 空行标记（<div class="hb-gap">）不能被净化逻辑吃掉
          cmd("insertHTML", box.innerHTML);
        });

        /* 光标正好在「标题 / 正文」接缝上按退格或 Delete 时，先接管。
           浏览器原生会把两块并成一个元素（往往还是 h4），标题就变粗、整段进标题；
           我们改成合成普通 <p>，文字一个字不丢，标题不再冒充正文。 */
        region.addEventListener("beforeinput", function (e) {
          if (!STATE.editing || STATE.source || !e) return;
          if (e.inputType === "deleteContentBackward") {
            if (guardHeadingMerge(true)) e.preventDefault();
          } else if (e.inputType === "deleteContentForward") {
            if (guardHeadingMerge(false)) e.preventDefault();
          }
        });

        window.addEventListener("keydown", function (e) {
          if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
            e.preventDefault();
            if (STATE.editing) saveOrSaveAll();
          }
          if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "e") {
            e.preventDefault();
            var hb = parentHB();
            if (hb && hb.enter) { if (hb.on) hb.exit(); else hb.enter(); }
            else setEditing(!STATE.editing);
          }
          if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "h") {
            e.preventDefault();
            showFindReplace();
          }
          if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
            e.preventDefault();
            if (STATE.editing) insertLink();
          }
          if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
            // 编辑态下接管 Ctrl+F（浏览态留给浏览器自带的查找）
            if (STATE.editing) { e.preventDefault(); showFindReplace(); }
          }
          if (e.key === "Escape" && STATE.editing) {
            // 格式刷锁定态下 Esc 先卸格式刷（Word 也是这样），别直接退出编辑
            if (PAINTER) { PAINTER = null; paintPainterBtn(); toast("已退出格式刷"); return; }
            // 外壳在编辑模式里时，Esc 不负责退出（退出＝整壳刷新，由外壳统一做）
            var hbe = parentHB();
            if (!(hbe && hbe.on)) setEditing(false);
          }
        });
        window.addEventListener("beforeunload", function (e) {
          // 编辑模式下换页是常态，别弹「确定离开吗」；外壳自己有 beforeunload 把关
          var hbu = parentHB();
          if (STATE.dirty && !(hbu && hbu.on)) { e.preventDefault(); e.returnValue = ""; }
        });
        document.addEventListener("selectionchange", function () {
          if (STATE.editing && !STATE.source) syncFormatState();
        });
        /* 格式刷：刷完一次就卸下（除非双击锁定） */
        region.addEventListener("mouseup", function () {
          if (!PAINTER) return;
          setTimeout(function () {
            var sel = window.getSelection();
            if (!sel || !sel.rangeCount) return;
            var r = sel.getRangeAt(0);
            // Word 行为：目标端单击（选区收起）→ 扩展到点击处的词再刷。
            // 旧版这里直接 return —— 用户单击目标就是「格式刷没有任何效果」的根因。
            if (r.collapsed) {
              var wr = wordRangeAt(r);
              if (!wr) { toast("格式刷待命中：拖选（或点击）要套用的文字", true); return; }
              r = wr;
            }
            if (!editableRegion().contains(r.commonAncestorContainer)) return;
            applyCapturedFormat(PAINTER.fmt, r);
            if (!PAINTER.locked) { PAINTER = null; paintPainterBtn(); }
          }, 0);
        });
        /* 普通打字走的是 contenteditable 的原生输入，不经过 execCommand，
           所以必须单独听 input —— 否则「打了字」不算改动（见 collectPatch 的注释）。 */
        region.addEventListener("input", function () {
          if (STATE.editing && !STATE.source) { markDirty(); syncFormatState(); }
        });
        region.addEventListener("keyup", syncFormatState);
        region.addEventListener("mouseup", syncFormatState);

        /* 手机校对条：能编辑（有口令）时才出现 */
        buildProofBar();

        /* ⚠️ 把编辑态重新落到界面上：外壳可能在本 iframe 的 load 事件里就已经调过
           setEditing(true)，那时工具条还没建出来（见 syncEditingUI 的注释）。 */
        syncEditingUI();

        /* 与外壳同步：外壳已经处于编辑模式（比如「保存全部」后整壳刷新回来）
           → 本页直接进可编辑态，并把外壳里暂存的改动贴回来。 */
        applyPendingFromShell();
        setTimeout(applyPendingFromShell, 250);
      });
    });
  }

  boot();
})();
