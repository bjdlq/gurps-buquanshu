#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""HTML ↔ Markdown 双向转换（站内编辑器专用）。

为什么自己写、不用 turndown 之类的库：
  · 站点正文是 `build_site.make_markdown()`（commonmark+table+strikethrough）渲染出来的，
    标签集合**封闭且已知** —— 自建递归 walker 才能保证确定性、零噪声；
  · 站内链接 `topics/{id}.html#f` 还原成 `{相对路径}.md#f` 需要 id-map 与
    「源文件所在目录」这两份服务端上下文，放浏览器里做不现实。

入口：
  html_to_markdown(html, src_path, id_map)   渲染后的正文 HTML → Markdown
  sanitize_dom(html)                          清洗粘贴进来的富文本（Word/网页）
"""

from __future__ import annotations

import os
import re
from copy import deepcopy
from urllib.parse import unquote

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

# 所见即所得模式下允许保留的标签（其余在 sanitize 时剥壳留文本）
ALLOWED_TAGS = {"p", "h1", "h2", "h3", "h4", "h5", "h6",
                "ul", "ol", "li", "blockquote", "pre", "code",
                "table", "thead", "tbody", "tr", "th", "td",
                "strong", "b", "em", "i", "del", "s", "u", "a", "img", "hr", "br",
                "span", "div", "sup", "sub"}
# 允许保留的属性（其余一律丢弃 —— Word 粘贴会带进几十个样式属性）
ALLOWED_ATTRS = {"a": {"href", "title"}, "img": {"src", "alt", "title", "width", "height"},
                 "td": {"align"}, "th": {"align"},
                 # span 只为「选中一段文字单独设字号」存在，class 收完还要再过滤一遍，
                 # 只留 fs-NN（见 sanitize_dom 末尾）。
                 "span": {"class"},
                 # gbox 的外壳类名要留住（粘贴/编辑往返），过滤后只认 GBOX_CLASSES
                 "div": {"class"}, "p": {"class"}}

# 站内条目链接：`topics/<id>.htm`（现用）与 `.html`（历史/手写）都要认，
# 反向转 Markdown 时统一还原成 `<id>.md`。
_TOPIC_HREF_RE = re.compile(r"^(?:\.\./)*(?:topics/)?(?P<id>[^/]+?)\.html?(?:#(?P<frag>\S+))?$",
                            re.I)
_SRC_PREFIX_RE = re.compile(r"^(?:\.\./)+")
# 「以标点收尾」的加粗/斜体：还原成 Markdown 会**不成立**（见 _emph_md），改用内联 HTML。
# 只认 Unicode 标点区，且排除中文顿号之类的常见句读也一并算。
_PUNCT_TAIL = re.compile(r"[：:，,。、；;！!？?）)】\]」』》〉…—\-–%]$")
# 开头的标点同样会让 CommonMark 判定分隔符不是「左翼」：`把**+5**加`
# 里 `**` 前面是汉字、后面是 `+`（标点）→ 不成立，保存后页面上直接显示星号。
# 这类加粗改走 `<strong>` 内联 HTML（第八十一轮 WA162/WA165 反馈实测）。
_PUNCT_HEAD = re.compile(r"^[：:，,。、；;！!？?（(【\[「『《〈…—\-–%$+]")

# 编辑器里给「选中的一段文字」单独设字号（Word 式）。Markdown 表达不了字号，
# 所以按内联 HTML `<span class="fs-115">…</span>` 原样往返（构建时 markdown-it 开了
# html=True，会放行）。类名对应的具体字号在 templates/topic.css 里定义 ——
# 那边增删条目时这里的范围要跟着看，check.py 也会核对。
_FS_CLASS_RE = re.compile(r"^fs-(\d{2,3})$")
# 2026-10-11 第三十一轮：中文字号体系 NN=pt×10（小五 90 ~ 一号 260；迁移档 135/172/195/225 含内）
_FS_MIN, _FS_MAX = 80, 300

# 高亮（Word 的「突出显示」）：同样是 Markdown 表达不了的东西 → 内联 HTML 往返。
_HL_CLASS_RE = re.compile(r"^hl-(yellow|green|red)$")
# 修正因子条目的「价值/价格」小标签（第五十四轮）：不是字号，但同样是 Markdown 表达不了
# 的行内样式；只允许这一个类名，避免把 Word 粘进来的任意 class 存进 md。
_MOD_CLASS_RE = re.compile(r"^mod-value$")


def is_fs_class(cls: str) -> bool:
    """`fs-115` 这类字号类名，且比例在合理范围内（防止手写出 `fs-9999`）。"""
    m = _FS_CLASS_RE.match(cls or "")
    return bool(m) and _FS_MIN <= int(m.group(1)) <= _FS_MAX


def is_hl_class(cls: str) -> bool:
    return bool(_HL_CLASS_RE.match(cls or ""))


def is_mod_class(cls: str) -> bool:
    return bool(_MOD_CLASS_RE.match(cls or ""))


# ---------------------------------------------------------------- 清洗

def sanitize_dom(html: str) -> str:
    """把粘贴进来的富文本洗成白名单内的标签 + 属性。

    Word/网页粘贴会带 `<o:p>`、`style="…"`、`class="MsoNormal"` 之类几十个噪声，
    全部剥掉；不在白名单里的标签（script/iframe/font…）剥壳留文本。
    """
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup.find_all(True):
        name = (tag.name or "").lower()
        if name not in ALLOWED_TAGS:
            tag.unwrap()                       # 剥壳留文本（含 script/style 的内容）
            continue
        keep = ALLOWED_ATTRS.get(name)
        if keep is None:
            tag.attrs = {}
        else:
            tag.attrs = {k: v for k, v in tag.attrs.items() if k in keep}
    # span 只放行「字号类」：Word 粘进来会带 MsoNormal 之类的 class，
    # 留着会在保存时被当成未知类写进 md。
    for span in soup.find_all("span"):
        cls = [c for c in (span.get("class") or []) if is_fs_class(c) or is_hl_class(c) or is_mod_class(c)]
        if cls:
            span["class"] = cls
        else:
            span.attrs.pop("class", None)
    # div/p 的 class 只留 gbox 系列，Word 的 MsoNormal 之类一律剥掉
    for block in soup.find_all(["div", "p"]):
        cls = [c for c in (block.get("class") or []) if _is_gbox_class(c)]
        if cls:
            block["class"] = cls
        else:
            block.attrs.pop("class", None)
    return str(soup)


# ---------------------------------------------------------------- 工具

def _inline_text(node) -> str:
    """行内文本，转义 Markdown 结构字符（`\\ ` * _ [ ] <）。"""
    out: list[str] = []
    for ch in str(node):
        if ch in "\\`*_[]<":
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def _is_tag(node, *names: str) -> bool:
    return isinstance(node, Tag) and (node.name or "").lower() in names


# 编辑器里插入的「空行」：Markdown 本身表达不了空段落，写成一个显式的间隔块。
# 用户 2026-09-23：「我在一页里让两个相对独立的部分隔开，空一行，保存后都没变化」
#   —— 因为 contenteditable 里的空段落是 `<p><br></p>`，取文本后为空就被整个丢掉了。
# 现在手打空行会发生成它、工具条的「空行」按钮也插它，两边收敛到同一个标记，
# 且往返幂等（`div.hb-gap` 读进来还是它）。
GAP_HTML = '<div class="hb-gap"></div>'


def _is_gap_div(node) -> bool:
    """只有**空的** hb-gap 才是「空行」标记。

    ⚠️ 2026-09-23 事故：老版本只认 class、不看内容，于是用户把文字粘进编辑区的
    空白块里再保存时，`_convert_block` 把整块换成了空的 GAP_HTML —— 粘进去的字
    **静默消失**（用户原话：「粘贴后保存，粘贴的内容会丢失」）。
    现在有内容就按普通容器处理，里面的文字照常转成段落。
    """
    return (_is_tag(node, "div") and "hb-gap" in (node.get("class") or [])
            and _is_empty_block(node))


def _is_empty_block(node) -> bool:
    """块里既没文字也没图片/表格/分隔线 → 是一个「空行」。"""
    if not isinstance(node, Tag):
        return False
    if node.find(["img", "table", "hr"]):
        return False
    return not node.get_text().strip()


# ---------------------------------------------------------------- gbox 保真
# 2026-11-20 第八十一轮 8.0y-e：gbox 是「规则框」的语义容器，框内常常是
# table（武器表/数据表）。旧 converter 把 div 当普通容器递归 → 框内表格被
# 转成 GFM 管道表、`<div class="gbox">` / `<p class="gbox-title">` 外壳全丢，
# 编辑器保存一次就把规则框打散成正文。这里整棵子树原样 HTML 序列化，只保
# 留 gbox 类名与表格必要属性，剥掉 contenteditable/data-*/style 之类噪声。

GBOX_CLASSES = {"gbox", "gbox-title", "gbox-note"}


def _is_gbox_class(c: str) -> bool:
    """gbox 主类 + 变体（gbox-plain / gbox-optional …）都要留住。"""
    return c == "gbox" or (c or "").startswith("gbox-")
_GBOX_ATTRS = {
    "div": {"class"}, "p": {"class"},
    "a": {"href", "title"}, "img": {"src", "alt", "title"},
    "td": {"colspan", "rowspan", "align"}, "th": {"colspan", "rowspan", "align"},
}


def _is_gbox(node) -> bool:
    return (_is_tag(node, "div") and "gbox" in (node.get("class") or [])
            and not _is_empty_block(node))


def _serialize_gbox(node) -> str:
    """gbox 整块 → 原样 HTML（框内 p/strong/em/ul/table 全部保留）。"""
    clone = deepcopy(node)
    for tag in [clone] + clone.find_all(True):
        name = (tag.name or "").lower()
        keep = _GBOX_ATTRS.get(name, set())
        attrs = {}
        for k, v in tag.attrs.items():
            if k not in keep:
                continue
            if k == "class":
                cls = [c for c in (v if isinstance(v, list) else str(v).split())
                       if _is_gbox_class(c)]
                if cls:
                    attrs["class"] = cls
            else:
                attrs[k] = v
        tag.attrs = attrs
    html = str(clone)
    # 统一 br 写法；contenteditable 有时把空段落写成 `<p><br/></p>`，保留即可
    html = html.replace("<br/>", "<br>").replace("<br />", "<br>")
    return html.strip()



def _md_link(href: str, text: str, src_path: str, id_map: dict) -> str:
    """把渲染后的 href 还原成 Markdown 链接（站内链接转回 .md 相对路径）。"""
    href = (href or "").strip()
    m = _TOPIC_HREF_RE.match(unquote(href))
    if m and id_map:
        tid = m.group("id")
        rec = id_map.get(tid)
        if rec:
            frag = f"#{m.group('frag')}" if m.group("frag") else ""
            target = rec["path"]                       # 形如 content/恐怖/第一章/xxx.md
            base_dir = os.path.dirname(src_path) or "."
            rel = os.path.relpath(target, base_dir).replace("\\", "/")
            return f"[{text}]({rel}{frag})"
    if href.startswith(("http://", "https://", "mailto:")):
        return f"[{text}]({href})"
    # 未知站内链接（id-map 里没有）：保守起见原样保留，转换器会补 warning
    return f"[{text}]({href})"


def _emph_md(tag: str, inner: str, mark: str) -> str:
    """把 `<strong>/<em>` 还原成 Markdown —— 但**保证还原出来的还能再解析回来**。

    ⚠️ CommonMark 的收尾分隔符必须是「右翼」的：`**名字：**正文` 里收尾的 `**`
    前面是标点、后面是汉字 → **不构成右翼** → 整串当普通文字输出，
    页面上直接显示成 `**名字：**正文`（2026-09-23 踩过：
    优劣势的「因子名 + 冒号」加粗，415 处全都没渲染出来）。
    这种情况改输出 `<strong>…</strong>` 内联 HTML（构建时 markdown-it 原样放行），
    保证「编辑器保存 → 再渲染」不会把加粗弄丢。
    """
    if not inner:
        return ""
    # inner 里已经带了内联 HTML（例如 <span class="fs-115">…</span>）时也必须走
    # 内联 HTML：否则收尾的 `**` 前面是 `>`、后面是汉字 → CommonMark 判定它不是
    # 「右翼」→ 整串不渲染，页面上直接显示成星号。
    if _PUNCT_TAIL.search(inner) or _PUNCT_HEAD.search(inner) or "<" in inner:
        return f"<{tag}>{inner}</{tag}>"
    return f"{mark}{inner}{mark}"


def _convert_inline(node, src_path: str, id_map: dict, warns: list) -> str:
    """行内级转换：strong/em/del/code/a/img 与纯文本。"""
    if isinstance(node, NavigableString):
        return _inline_text(node)
    if not isinstance(node, Tag):
        return ""

    name = (node.name or "").lower()
    if name == "br":
        return "\n"
    if name in ("strong", "b"):
        inner = _inline_children(node, src_path, id_map, warns).strip()
        return _emph_md("strong", inner, "**")
    if name in ("em", "i"):
        inner = _inline_children(node, src_path, id_map, warns).strip()
        return _emph_md("em", inner, "*")
    if name in ("del", "s"):
        inner = _inline_children(node, src_path, id_map, warns).strip()
        return f"~~{inner}~~" if inner else ""
    if name == "u":
        # Markdown 没有下划线 → 内联 HTML 原样往返（以前会被脱壳丢掉）
        inner = _inline_children(node, src_path, id_map, warns).strip()
        return f"<u>{inner}</u>" if inner else ""
    if name == "code":
        text = node.get_text()
        if "\n" in text:
            return text                                   # 交给块级处理
        return f"`{text}`" if text else ""
    if name == "a":
        inner = _inline_children(node, src_path, id_map, warns).strip()
        href = node.get("href") or ""
        if not inner:                                      # 空链接（锚点跳转之类）只留文本
            return ""
        if href.startswith("#"):
            return inner                                   # 页内锚点，Markdown 里没有对应物
        md = _md_link(href, inner, src_path, id_map)
        if md.startswith("[") and f"]({href})" in md and href.startswith("topics/"):
            warns.append(f"站内链接无法还原（id-map 里没有）：{href}")
        return md
    if name == "img":
        alt = str(node.get("alt") or "")
        src = _SRC_PREFIX_RE.sub("", str(node.get("src") or ""))   # ../assets/... → assets/...
        width = str(node.get("width") or "").strip()
        height = str(node.get("height") or "").strip()
        if not src:
            return ""
        # 反馈点名「图缩小 50%」这类尺寸要求：Markdown 图片语法表达不了宽高，
        # 带 width/height 的图改走内联 HTML，编辑器保存一次也不会把尺寸丢掉。
        if width or height:
            attrs = [f'src="{src}"', f'alt="{alt}"']
            if width:
                attrs.append(f'width="{width}"')
            if height:
                attrs.append(f'height="{height}"')
            return "<img " + " ".join(attrs) + ">"
        return f"![{alt}]({src})"
    if name == "span":
        inner = _inline_children(node, src_path, id_map, warns).strip()
        cls = [c for c in (node.get("class") or []) if is_fs_class(c) or is_hl_class(c) or is_mod_class(c)]
        if cls and inner:
            # 字号 / 高亮都是 Markdown 表达不了的东西 → 原样写成内联 HTML 往返，
            # 和 _emph_md 遇到标点收尾时改走 <strong> 是同一个思路。
            return f'<span class="{" ".join(cls)}">{inner}</span>'
        return inner
    if name in ("sup", "sub"):
        # ⚠️ 这两个以前是**脱壳**的（直接返回 inner）→ 编辑器里加的上标/下标
        #    一保存就没了。GURPS 正文里 [10]、幂次、单位很常用，必须原样往返。
        inner = _inline_children(node, src_path, id_map, warns).strip()
        return f"<{name}>{inner}</{name}>" if inner else ""
    # 其余行内出现的块级标签（不太可能）：递归兜底
    return _inline_children(node, src_path, id_map, warns)


def _inline_children(node, src_path: str, id_map: dict, warns: list) -> str:
    return "".join(_convert_inline(c, src_path, id_map, warns)
                   for c in node.children)


def _strip_md_escapes(text: str) -> str:
    """表格单元格里的 `|` 要转义，但单元格内容本身来自 HTML 文本，无需再转义。"""
    return text.replace("|", "\\|")


def _convert_table(tbl: Tag, src_path: str, id_map: dict, warns: list) -> str:
    """GFM 表格：第一行是表头（thead 里有就用它，没有就用第一行 tr）。"""
    rows: list[list[str]] = []
    for tr in tbl.find_all("tr"):
        cells = [_inline_children(c, src_path, id_map, warns).strip().replace("\n", " ")
                 for c in tr.find_all(["th", "td"], recursive=False)]
        if cells:
            rows.append(cells)
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    rows = [[_strip_md_escapes(c) for c in r] for r in rows]
    out = ["| " + " | ".join(rows[0]) + " |",
           "| " + " | ".join(["---"] * width) + " |"]
    out += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(out)


def _convert_list(lst: Tag, ordered: bool, src_path: str, id_map: dict,
                  warns: list, depth: int = 0) -> list[str]:
    """列表（支持嵌套）。返回行列表（带缩进）。"""
    lines: list[str] = []
    idx = 0
    for li in lst.find_all("li", recursive=False):
        idx += 1
        marker = f"{idx}. " if ordered else "- "
        # li 的直接子节点里，最后一个 ul/ol 是嵌套列表，其余是本项内容
        nested = [c for c in li.find_all(["ul", "ol"], recursive=False)]
        head = li
        for nl in nested:
            nl.extract()
        content = _inline_children(head, src_path, id_map, warns).strip()
        if len(content) > 60 and "\n" in content:          # 多段内容压成一行，避免列表断裂
            content = " ".join(x for x in content.split("\n") if x.strip())
        lines.append("  " * depth + marker + content)
        for nl in nested:
            lines += _convert_list(nl, (nl.name or "ul").lower() == "ol",
                                   src_path, id_map, warns, depth + 1)
    return lines


def _convert_block(node, src_path: str, id_map: dict, warns: list) -> str:
    """块级转换，返回一段 Markdown（无尾空行）。"""
    name = (node.name or "").lower()

    if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
        level = int(name[1])
        text = _inline_children(node, src_path, id_map, warns).strip()
        return f"{'#' * level} {text}" if text else ""

    if name == "p":
        if _is_empty_block(node):
            return GAP_HTML          # 空段落 = 用户按的空行，必须留住
        text = _inline_children(node, src_path, id_map, warns).strip()
        return text

    if name == "blockquote":
        inner = [_convert_block(c, src_path, id_map, warns).strip()
                 for c in node.find_all(["p"], recursive=False)] or \
                [_inline_children(node, src_path, id_map, warns).strip()]
        inner = [x for x in inner if x]
        if not inner:
            return ""
        return "\n\n".join("> " + x.replace("\n", "\n> ") for x in inner)

    if name == "pre":
        code = node.get_text()
        code = code[:-1] if code.endswith("\n") else code
        lang = ""
        first = node.find("code")
        if first and first.get("class"):
            lang = " ".join(first["class"][:1])
        return f"```{lang}\n{code}\n```" if code else ""

    if name == "table":
        return _convert_table(node, src_path, id_map, warns)

    if name in ("ul", "ol"):
        return "\n".join(_convert_list(node, name == "ol", src_path, id_map, warns))

    if name == "hr":
        return "---"

    # gbox（规则框）必须整块 HTML 往返：框内常有 table，拆成 GFM 会丢外壳
    if _is_gbox(node):
        return _serialize_gbox(node)

    # div/section 等容器：递归处理子块
    if name in ("div", "section", "article", "body", "main", "figure", "figcaption"):
        if _is_gap_div(node):
            return GAP_HTML          # 幂等：读回来原样写回去
        # ⚠️ 这里必须**同时**处理文本子节点：老版本只遍历 Tag 子节点，于是
        #    `<div>裸文字<p>段落</p></div>` 里的「裸文字」会被丢掉。编辑器在
        #    contenteditable 里粘贴时正好会产生这种结构。
        parts: list[str] = []
        for c in node.children:
            if isinstance(c, NavigableString):
                if c.strip():
                    parts.append(_inline_text(c).strip())
                continue
            parts.append(_convert_block(c, src_path, id_map, warns))
        parts = [x for x in parts if x and x.strip()]
        if not parts:
            return _inline_children(node, src_path, id_map, warns).strip()
        return "\n\n".join(parts)

    # 行内标签直接出现在块级位置（罕见）：当作一段
    return _inline_children(node, src_path, id_map, warns).strip()


_HEADING_BLOCK_CHILDREN = {
    "p", "div", "ul", "ol", "li", "blockquote", "pre", "table", "figure",
    "hr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article",
    "header", "footer",
}


def _normalize_editor_dom(soup: BeautifulSoup, warns: list[str]) -> None:
    """修 contenteditable 粘贴造出来的坏 DOM（2026-10-23 事故）。

    浏览器在光标位于 `<h4>` 内时粘贴 `<p>` 块，会生成
    `<h4><!--StartFragment--><p>正文</p></h4>`：
      · Comment 节点是 NavigableString 子类，会被 `_convert_inline` 当正文写出；
      · 标题分支会把嵌套 `<p>` 直接内联，整段并进 `#### 标题` 一行。
    这里先删注释，再把「直接子节点含块级元素」的标题 unwrap —— 标题文字
    变回普通段落，正文段落留在原位；后面的标题（用户真正的标题）不受影响。
    """
    removed = 0
    for c in list(soup.find_all(string=lambda s: isinstance(s, Comment))):
        c.extract()
        removed += 1
    unwrapped = 0
    for h in list(soup.find_all(("h1", "h2", "h3", "h4", "h5", "h6"))):
        if any(isinstance(ch, Tag) and ch.name in _HEADING_BLOCK_CHILDREN for ch in h.children):
            h.unwrap()
            unwrapped += 1
    if removed:
        warns.append(f"已清理剪贴板注释 {removed} 处（StartFragment/EndFragment）")
    if unwrapped:
        warns.append(f"已把 {unwrapped} 个「标题里包着整段正文」的结构还原成正常段落")


def html_to_markdown(html: str, src_path: str, id_map: dict | None = None) -> tuple[str, list[str]]:
    """渲染后的正文 HTML → Markdown。

    src_path 是**源 md 文件**的相对路径（用于把站内链接还原成相对路径），
    id_map 是 site/id-map.json 的内容（id → {path,...}）。
    返回 (markdown, warnings)。
    """
    id_map = id_map or {}
    warns: list[str] = []
    soup = BeautifulSoup(html or "", "html.parser")
    body = soup.body or soup
    _normalize_editor_dom(soup, warns)
    # 生成的 H1（标题由 front matter 承载）与来源脚注不进正文。
    # ⚠️ `nav.pager` 必须在这里排除：它是**构建生成的上一页/下一页**，不属于正文。
    #    2026-09-23 实测事故：editor.js 的 editableRegion() 把 article 里除
    #    h1.topic-title / footer.topic-source 之外的所有子节点都收进编辑区，
    #    nav.pager 也在其中 → 每次保存都会把「‹上一页 ›下一页」写进 md 正文
    #    （`content/武术/第一章 历史/MA0301-…md` 第 16 行就是这么来的），
    #    check.py 还会报两条「站内链接指向不存在的条目」。
    #    editor.js 那边也做了排除，这里是第二道保险。
    for sel in ("h1.topic-title", "footer.topic-source", "div.topic-children",
                "nav.pager", "div.topic-stub", "script", "style"):
        for t in body.select(sel):
            t.decompose()
    parts = []
    for child in body.children:
        if isinstance(child, NavigableString):
            if child.strip():
                parts.append(_inline_text(child).strip())
            continue
        if isinstance(child, Tag):
            parts.append(_convert_block(child, src_path, id_map, warns))
    # 末尾的空行没有意义（contenteditable 常在文末留一个空段落）→ 去掉
    while parts and parts[-1].strip() == GAP_HTML:
        parts.pop()
    # 连续的「空行」折叠成一个。
    # ⚠️ 为什么必须折：工具条的「空行」按钮插的是
    #    `<div class="hb-gap"></div><p><br></p>`（后半个空段落是给**光标落脚**用的，
    #    删掉就没法在上面打字），而空段落在这里也会变成 GAP_HTML ——
    #    于是**点一次「空行」= 保存出两个空行**。用户 2026-09-24 反馈
    #    「编辑模式看着正常，保存后公网中间有很多空行」就是这个：
    #    他点 3 次，页面上撑出 6 个空行。《火炮法术》三个文件一次保存多出 4/10/22 个 gap。
    collapsed: list[str] = []
    for p in parts:
        if p.strip() == GAP_HTML and collapsed and collapsed[-1].strip() == GAP_HTML:
            continue
        collapsed.append(p)
    parts = collapsed
    md = "\n\n".join(p for p in (x.strip() for x in parts) if p)
    md = re.sub(r"\n{3,}", "\n\n", md).strip()
    return md + ("\n" if md else ""), warns


# 自测：python tools/md_conv.py
if __name__ == "__main__":
    demo = """<h1>测试</h1><p>普通<strong>加粗</strong>与<em>斜体</em>，还有<del>删除</del>。</p>
<ul><li>甲<ol><li>嵌套一</li><li>嵌套二</li></ol></li><li>乙</li></ul>
<table><thead><tr><th>列一</th><th>列二</th></tr></thead>
<tbody><tr><td>a|b</td><td>1</td></tr></tbody></table>
<pre><code>code block\nline2</code></pre>
<blockquote><p>引用段落</p></blockquote>
<p>内部<a href="HB0401-角色设计.html">链接</a>与外链<a href="https://example.com">example</a>。</p>
<p><img src="../assets/x/y.png" alt="图"></p>"""
    out, w = html_to_markdown(demo, "content/恐怖/第一章/x.md",
                              {"HB0401-角色设计": {"path": "content/恐怖/第一章/角色设计.md"}})
    print(out)
    print("\nwarnings:", w)
