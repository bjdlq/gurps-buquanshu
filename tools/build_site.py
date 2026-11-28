#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
L3 构建器 —— content/ → site/

产出（全部是静态文件，可直接扔到任意静态托管）：
  site/
    index.htm / index.html   外壳（顶部栏 + 侧栏 iframe + 正文 iframe，?page= 路由）
                              ⚠️ index.html 只为「根路径 /」兜底，内部链接一律用 index.htm
    all.htm                  不依赖 JS 的完整目录页（noscript 兜底）
    contents.htm             侧栏：目录树
    nav-index.htm            侧栏：索引
    nav-bookmarks.htm        侧栏：书签
    nav-search.htm           侧栏：全文搜索
    search-index.json        中文 bigram 倒排索引
    assets/                  样式、脚本、图片
    topics/<id>.htm          每篇正文（单独打开也能看；**用 .htm 不用 .html**，见 TOPIC_EXT）

用法：
  $PY tools\\build_site.py
  $PY tools\\build_site.py --serve 8000      # 构建后起本地预览
  $PY tools\\build_site.py --no-clean        # 保留 site/ 里已有的多余文件
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
import autolink  # noqa: E402  构建期自动互链（详见 XXX / 基本集第 N 页）

TEMPLATES = Path(__file__).resolve().parent / "templates"

# ---------------------------------------------------------------- 页面扩展名
# ⚠️ **正文页一律用 `.htm`，不要改回 `.html`**（2026-09-21 线上事故，血泪）：
#   Cloudflare Pages 对「**存在的** .html 文件」会发 308，跳到去掉扩展名的地址，
#   而它给的 Location 头里**中文是乱码**（原始 UTF-8 字节没做百分号编码）：
#     GET /topics/SP01-遵守规则，否则就发疯.html
#       → 308  Location: /topics/SP01-éµå®è§åï¼å¦å°±åç¯
#   浏览器跟过去 → 路径不存在 → 该托管方对未知路径回 **200 + 首页 index.html**
#   → 整个站点外壳被塞进正文 iframe（用户看到「目录/全文搜索/字体调整…」一屏莫名其妙的东西），
#   地址栏还会被外壳写回一串乱码 ?page=topics/%C3%A6%C2%B3%C2%9B…
#   实测 `.htm` **不触发**这条 308（/contents.htm → 200），
#   而且 file://、python -m http.server、preview_server、平台链接全都照旧可用。
TOPIC_EXT = ".htm"

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

# 表格里"纯数值 / 骰式 / 百分比 / 倍率 / 比值"单元格：渲染时右对齐 + 等宽数字。
_NUM_RE = re.compile(
    r"^\s*[-+]?[\d.,]+"            # 前导数字
    r"(?:[dD][-+]?[\d.,]+)?"      # 可选骰式（1d-6）
    r"(?:[／/][\d.,]+)?"          # 可选比值分母（2/3）
    r"%?\s*$"                       # 可选百分号
)
WORD_RE = re.compile(r"[a-z0-9][a-z0-9_\-]+")
TAG_RE = re.compile(r"<[^>]+>")
PLACEHOLDER_RE = re.compile(r"\{\{([A-Z_]+)\}\}")

SNIPPET_CHARS = 1500       # 搜索索引里为每篇保留的正文片段长度（用于结果摘要）
BUILD_MANIFEST = ".build-manifest.json"

# 每次构建（= 每次模块加载；preview_server 重建前会 importlib.reload，所以也会刷新）
# 生成一个构建戳。站点里"跟着构建版本走"的东西统一用它：
#   · sw.js 的 VERSION（浏览器据此换缓存）
#   · search-index.json 的 stamp（nav-search 请求分片时带上 `?v=…`）
# 后者是关键：主索引与分片必须来自同一次构建，否则 doc 序号错位 →
# 正文精确搜索会给出"搜不到"的假结果（2026-09-23 实测）。
BUILD_STAMP = datetime.now().strftime("%Y%m%d%H%M%S")


def load_old_manifest(out_dir: Path) -> list[str]:
    f = out_dir / BUILD_MANIFEST
    if not f.exists():
        return []
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        return list(data.get("files") or [])
    except (json.JSONDecodeError, OSError):
        return []


# ================================================================ 工具

def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def load_tpl(name: str, mapping: dict) -> tuple[str, list[str]]:
    text = (TEMPLATES / name).read_text(encoding="utf-8")
    for k, v in mapping.items():
        text = text.replace("{{%s}}" % k, str(v))
    return text, sorted(set(PLACEHOLDER_RE.findall(text)))


def js_json(obj) -> str:
    """把 Python 对象塞进 <script> 里用的安全 JSON。"""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def tokenize(text: str, min_word: int = 2) -> list[str]:
    """中文切 bigram + 拉丁词小写。用于建倒排索引与查询。"""
    out: list[str] = []
    buf = ""
    for ch in text:
        if CJK_RE.match(ch):
            if buf:
                out.extend(_split_latin(buf, min_word))
                buf = ""
            out.append(ch)
        elif ch.isalnum() or ch in "_-":
            buf += ch
        else:
            if buf:
                out.extend(_split_latin(buf, min_word))
                buf = ""
    if buf:
        out.extend(_split_latin(buf, min_word))
    # 把连续中文拆成 bigram
    terms: list[str] = []
    run: list[str] = []
    for t in out:
        if len(t) == 1 and CJK_RE.match(t):
            run.append(t)
        else:
            if run:
                terms.extend(_bigrams(run))
                run = []
            terms.append(t)
    if run:
        terms.extend(_bigrams(run))
    return terms


def _bigrams(chars: list[str]) -> list[str]:
    if len(chars) == 1:
        return [chars[0]]
    return ["".join(chars[i:i + 2]) for i in range(len(chars) - 1)]


def _split_latin(buf: str, min_word: int) -> list[str]:
    w = buf.lower()
    return [w] if len(w) >= min_word else []


def strip_markup(text: str) -> str:
    """把 markdown / html 粗洗成纯文本，用于检索与结果摘要。"""
    t = re.sub(r"```.*?```", " ", text, flags=re.S)
    t = TAG_RE.sub(" ", t)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1 ", t)
    t = re.sub(r"[*_`>#|]+", " ", t)
    t = re.sub(r"[-=~]{2,}", " ", t)      # 表格分隔行 |---|--- | 的残留
    t = re.sub(r"\s+", " ", t)
    return t.strip()


# 未翻译的术语是标题本体，不是中文标题后面的英文注释（项目规范 §3.1.4 / §3.3）。
# 反例：`关于 GURPS` 被剥成 `关于` —— 2026-10-28 读者反馈点名「关于什么？」。
TERM_KEEP = {"gurps", "perk", "perks", "quirk", "quirks"}


def nav_label(title: str) -> str:
    """目录树里显示的**短标签** —— 项目规范.md §3.4。

    用户 2026-09-30 定的口径（原话）：
      「目录里标题是中文+英文的，只展示中文；目录里只有中文的，原原本本用中文；
        目录里没有翻译的，原原本本用原文」
    理由是**防止目录过长影响阅读**。

    2026-10-28 第五十九轮反馈补充（用户原话）：
      「目录里去除英文的前提是英文已经翻译成中文了，而不是把英文一概删掉，
        gurps、perk、quirk这类没有翻译，保留的英文就不要删掉了」
    所以「未翻译术语」是标题本体，不是注释 —— 见 `TERM_KEEP`。

    例外（用户 2026-10-12 反馈，原话「lite也是翻译的一部分，目录里要有」）：
    尾段去掉收录标记（*†‡§）后**整体是全大写且不超过 4 个字符**的字母/数字串
    （LITE、HP、TL、TL7、AP、SP、列表索引 A~Z）是标题本体的一部分，**不剥**——
    它们来自原书标题（战斗 LITE、空尖弹 HP、枪套 TL5），不是中文标题后面的
    英文注释。
      · `引言 Introduction`          → `引言`
      · `第一章 克苏鲁神话 The …`     → `第一章 克苏鲁神话`（**章号保留**）
      · `丧尸优势 ZOMBIE ADVANTAGES`  → `丧尸优势`
      · `战斗 LITE`                   → `战斗 LITE`（**保留**，用户点名）
      · `空尖弹 HP` / `手枪枪套 TL5`   → 原样（**保留**）
      · `即时备战 Fast-Draw†`         → `即时备战`（标记不救长短语）
      · `NPC 种族`                    → `NPC 种族`（拉丁在前，尾部没有英文段，不动）
      · `Ghoulie`                     → `Ghoulie`（没翻译 → 原样用原文）
      · `关于 GURPS`                  → `关于 GURPS`（GURPS 没翻译 → **不许剥成「关于」**）
    """
    t = str(title or "").strip()
    if not t:
        return t
    # 「最后一个 CJK 字符」的位置：它后面紧跟的那段空白之后就是英文标注。
    last = None
    for mm in re.finditer(r"[\u4e00-\u9fff]", t):
        last = mm
    if last is None:
        return t                      # 整条没中文（没翻译）→ 原样用原文
    rest = t[last.end():]
    # 「中文（English）」式尾缀括注同样只算注释：目录只留中文。括注里必须
    # 至少含一个拉丁字母才剥 ——「边栏：刺客（250 点）」这类中文/数字括注不动。
    # （2026-10-28 第六十一轮读者反馈：「删掉括号，放到标题上（目录不加）」。）
    if re.match(r"\s*[（(][^（）()]*[A-Za-z][^（）()]*[）)]\s*$", rest):
        return t[: last.end()].rstrip() or t
    m = re.match(r"\s+[A-Za-z]", rest)      # 后面必须真的是「空格 + 英文」
    if m:
        cut = last.end()
    else:
        # 中文标题与英文注记之间可能隔着标点/引号（2026-11-21 第八十二轮反馈：
        # 「第六章 出动！ Move Out!」只显示中文；「边栏：打眼睛！ “Go for the eyes!”」
        # 同样只留到「！」）。条件：标点/引号之后确实是拉丁字母。
        m2 = re.match(r"[\s：:，,、。！？!?—\-“”\"'「『]*[A-Za-z]", rest)
        if not m2:
            return t                  # `NPC 种族` / `Del Rey 平装书` / 中文夹杂 → 不动
        idx = next(i for i, ch in enumerate(rest) if ch.isascii() and ch.isalpha())
        j = idx
        while j > 0 and rest[j - 1] in " \u3000“”\"'「『":
            j -= 1
        cut = last.end() + j
    head = t[:cut].rstrip()
    tail = t[cut:].strip()
    # 剥掉的尾段去掉收录标记（*†‡§）后若整体是 1-4 位全大写字母数字
    # （LITE / HP / TL / TL7 / A~Z 索引），或本身是术语名（Perk/Perks——
    # 「新 Perk」里 Perk 就是条目名，不是中文标题的注释；用户 2026-10-12 点名），
    # 或未翻译术语（GURPS/Quirk —— 2026-10-28 读者点名「关于 GURPS」被剥成「关于」），
    # 是标题本体，不剥
    core = re.sub(r"[*†‡§]+$", "", tail).strip()
    if re.fullmatch(r"[A-Z0-9]{1,4}", core) or core.casefold() in TERM_KEEP:
        return t
    # 复合尾「中文 术语 译文注释」（第七十轮「突击队员 Perk Commando Perks」）：
    # 尾段以未翻译术语**开头**、后面还有别的英文时，术语是中文头的本体
    # （「突击队员 Perk」），只剥后面的译文注释（用户 2026-10-12「perk 保留」口径）。
    # ⚠️ 术语已出现在中文头里则不保留（「GURPS 扩充 GURPS Supplements」的
    #    GURPS 是整段译文的一部分，照旧剥成「GURPS 扩充」）；尾段全是术语时整条不动。
    words = tail.split()
    k = 0
    while k < len(words) and re.sub(r"[*†‡§]+$", "", words[k]).casefold() in TERM_KEEP:
        k += 1
    if k == len(words):
        return t
    if 0 < k < len(words) and all(
        w.casefold() not in t[: cut].casefold() for w in words[:k]
    ):
        return head.rstrip() + " " + " ".join(words[:k])
    return head or t



# ================================================================ 内容收集

class Item:
    __slots__ = ("id", "title", "category", "order", "tags", "source", "status",
                 "notes", "body_md", "body_html", "url", "path", "warnings",
                 "node_page", "synthetic", "autolink_off")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))


def folder_paths(items: list[Item]) -> dict[str, int]:
    """所有 category 前缀路径 → 该子树的最小 order（建合成节点页用）。"""
    out: dict[str, int] = {}
    for it in items:
        segs = [s for s in it.category.split("/") if s.strip()]
        for i in range(1, len(segs) + 1):
            key = "/".join(segs[:i])
            o = it.order or 0
            cur = out.get(key)
            out[key] = o if cur is None else (min(cur, o) if cur else o)
    return out


def synth_node_items(items: list[Item], reports: dict) -> list[Item]:
    """给「没有自己页面的文件夹」补一个自动生成的节点页（5e 不全书的做法）。

    ⚠️ 这是需求 1 的关键：目录树里凡是有下级的标题，**点标题必须能看内容**，
    只有三角尖管展开/收起。没有页面时点标题只能展开/收起（用户明确反对），
    所以这里照 5e 的 `__generated__/topic-N.htm` 补一个「下级页面」索引页。
    实测（改动前）全库有 37 个这样的文件夹（二级 15 + 四级 22）。
    """
    have = {it.category for it in items if it.node_page}
    ids = {it.id for it in items}
    out: list[Item] = []

    def _nt(s: str) -> str:
        return re.sub(r"[\s\u3000：:·，,。、；;（）()【】\[\]「」『』!！?？—\-–]+", "", str(s or ""))

    folders = folder_paths(items)
    for path, order in sorted(folders.items()):
        if path in have:
            # ⚠️ 这里原来是 `if path in have or path.count("/") == 0:`，注释写着
            #    「顶层分类都有封面页」—— 那只是个**假设**。2026-09-22《武术》入库时
            #    假设失效：新顶层分类没建封面页，于是被**静默跳过**，
            #    目录树里点「武术」标题只会展开/收起、点不动（用户当场发现）。
            #    现在只按「有没有自己的页面」判，顶层分类同样兜底。
            continue                     # 已有自己页面的文件夹跳过

        # 2026-11-20 反馈（附录：王老五）：「明明就一个页面，非要在下级再拆出一个
        # 同名 A 页面」。若文件夹是叶子（没有子文件夹）、里面恰好只有一张与文件夹
        # 同名的页面，那张页就是文件夹页，提升为 node_page，禁止再合成同名节点页。
        name = path.split("/")[-1]
        if not any(k != path and k.startswith(path + "/") for k in folders):
            direct = [it for it in items if it.category == path]
            if len(direct) == 1 and _nt(direct[0].title) == _nt(name):
                direct[0].node_page = True
                have.add(path)
                reports.setdefault("node_pages_promoted", []).append(
                    {"id": direct[0].id, "category": path, "title": direct[0].title})
                continue
        h = hashlib.sha1(path.encode("utf-8")).hexdigest()[:8]
        cid = f"node-{h}"
        while cid in ids:
            h += "0"
            cid = f"node-{h}"
        ids.add(cid)
        out.append(Item(
            id=cid, title=name, category=path, order=order, tags=[], source={},
            status="draft", notes="自动生成的节点页（无正文，仅列下级页面）",
            body_md="", body_html=None, url=f"topics/{cid}{TOPIC_EXT}", path="",
            warnings=[], node_page=True, synthetic=True))
        reports["node_pages"].append({"id": cid, "category": path, "title": name})
    return out


def nat_key(s: str) -> list:
    """自然序键：「2 地城」排在「12 忍者」前面，而不是按字典序反过来。

    只在同层 order 相同时当 tie-break 用。中文罗马数字（第一/第二章）不含数字，
    解析结果退化成原字符串比较，与改动前完全一致。
    """
    out: list = []
    for t in re.split(r"(\d+)", str(s)):
        if not t:
            continue
        out.append((0, int(t)) if t.isdigit() else (1, t))
    return out


def collect(content_dir: Path, cats: list[str], reports: dict) -> list[Item]:
    items: list[Item] = []
    seen_ids: dict[str, str] = {}
    for p in C.iter_content_files():
        if content_dir not in p.parents and p.parent != content_dir:
            continue
        meta, body = C.parse_front_matter(C.read_text(p))
        if not meta:
            reports["warnings"].append(f"{C.rel(p)}：没有 front matter，已跳过")
            continue
        meta = C.normalize_fm(meta)
        title = str(meta.get("title") or "").strip()
        category = str(meta.get("category") or "").strip()
        cid = str(meta.get("id") or "").strip() or C.safe_filename(p.stem)
        if not title:
            reports["warnings"].append(f"{C.rel(p)}：title 为空，已跳过")
            continue
        ok, top = C.check_category(category, cats)
        if not ok:
            reports["warnings"].append(f"{C.rel(p)}：分类「{top}」不在枚举内，已跳过")
            reports["bad_category"].append({"path": C.rel(p), "category": category})
            continue
        if cid in seen_ids:
            cid = f"{cid}-2"
            reports["warnings"].append(f"{C.rel(p)}：id 与 {seen_ids[cid[:-2]]} 重复，已改为 {cid}")
        seen_ids[cid] = C.rel(p)
        items.append(Item(
            id=cid, title=title, category=category,
            order=int(meta.get("order") or 0), tags=list(meta.get("tags") or []),
            source=dict(meta.get("source") or {}), status=str(meta.get("status") or "draft"),
            notes=str(meta.get("notes") or ""), body_md=body,
            node_page=bool(meta.get("node_page")),
            # front matter 里写 `autolink: false` 就不给这一页自动加互链
            # （专有名词密集、或者自动链接反而添乱的时候用）
            autolink_off=(meta.get("autolink") is False),
            url=f"topics/{cid}{TOPIC_EXT}", path=C.rel(p), warnings=[]))
    return items


def build_tree(items: list[Item], cats: list[str],
               separators: list[dict] | None = None,
               reports: dict | None = None) -> list[dict]:
    """按 category 路径生成树；同层节点按**书内阅读顺序**（子树最小 order）交错排列。

    两个易错点：
    1. 不能"文件夹全排在叶子前"——否则「修正因子」文件夹会跳到「优势类型」
       前面，看起来就像优势下面直接是增强因子（用户报告的分级错误）。
    2. 文件夹节点可以自带页面（node_page 条目，如"第二章 优势"的章首引言），
       渲染成 5e 不全书那样"点标题跳页、点三角钮展开"的双 <a> 结构。

    separators 是顶层目录里的**纯装饰标签**（形如「——4E扩展——」），
    没有页面、没有子节点、不可点击，用来给顶层分类分组。
    """
    root: dict = {"items": [], "children": {}, "page": None}
    for it in items:
        node = root
        segs = [s for s in it.category.split("/") if s.strip()]
        for seg in segs:
            node = node["children"].setdefault(
                seg, {"items": [], "children": {}, "page": None})
        if it.node_page:
            # ⚠️ 一个文件夹只能有**一个**「自己的页面」。早先 book_skeleton.py /
            #    hunternet_toc.py 给章/节封面页写的 category 是**父路径**，导致同一篇下
            #    11 个章封面全部落到同一个节点上，互相覆盖、只剩最后一个能点到
            #    （实测 39 条章引言成为树上点不到的孤儿）。现在生成器已改正为
            #    「父路径 + 自己的标题」，这里再加一道保险：优先选**标题与文件夹同名**
            #    的那个，并把冲突记进构建报告，免得以后再无声无息地丢页面。
            keep = segs[-1] if segs else ""
            have = node.get("page")
            if have is None:
                node["page"] = it
            elif it.title == keep and have.title != keep:
                if reports is not None:
                    reports["warnings"].append(
                        f"文件夹「{it.category}」有多个封面页，取同名者 {it.id}（{it.title}），"
                        f"丢弃 {have.id}（{have.title}）")
                node["page"] = it
            elif have.title != keep:
                # 两个封面都不与文件夹同名时，按 order 小的留（order 相同才按先到）
                # —— 之前的「先到先得」会把 order=0 的章页随便丢掉（第四十六轮 DF1 复现）。
                try:
                    o_have, o_it = int(have.order), int(it.order)
                except Exception:
                    o_have, o_it = 0, 0
                if o_it < o_have:
                    if reports is not None:
                        reports["warnings"].append(
                            f"文件夹「{it.category}」有多个封面页且都不与文件夹同名，"
                            f"按 order 取 {it.id}（order {o_it}），丢弃 {have.id}（order {o_have}）")
                    node["page"] = it
                elif reports is not None:
                    reports["warnings"].append(
                        f"文件夹「{it.category}」有多个封面页且都不与文件夹同名，"
                        f"保留 {have.id}（{have.title}），丢弃 {it.id}（{it.title}）")
        else:
            node["items"].append(it)

    def min_order(node: dict) -> int:
        # ⚠️ 文件夹**自己有页面**时，**以它自己的 order 为准**，不要再去取子项的最小值。
        #    为什么（2026-10-03 用户报「第一章排到第三章后面」）：
        #    子条目的 order 是各自生成器写的（`magtoc_docx` 一律 idx+1，于是每个文件夹的
        #    第一个子条目都是 2）；而**文件夹自己的 order** 是可以被显式排好的
        #    （`magtoc._fix_top_order` / `order_hint`，以及盘上同步过的 100/200/300）。
        #    老写法取子项最小值，等于**把排好的文件夹顺序作废**，
        #    实测《阴谋论》目录变成「引言 → 第三章 → 第四章 → 第一章 → 第二章」。
        #    取自己的 order 之后，四种情形都验过：章节按章号、PERKS 殿后、
        #    地城奇幻 8 个分册顺序不变、顶层分类仍按 categories.yml。
        if node.get("page") is not None and node["page"].order:
            return node["page"].order
        orders = [it.order for it in node["items"]]
        orders += [min_order(ch) for ch in node["children"].values()]
        orders = [o for o in orders if o]
        return min(orders) if orders else 0

    def to_nodes(node: dict, depth: int, base: str = "") -> list[dict]:
        nodes: list[dict] = []
        for it in node["items"]:
            nodes.append({"u": it.url, "t": it.title, "_id": it.id,
                          "_cat": it.category, "_order": it.order, "_key": it.title,
                          # 目录树里显示的短标签（规范 §3.4：中文+英文的只显示中文）
                          "lbl": nav_label(it.title)})
        for name, child in node["children"].items():
            kids = to_nodes(child, depth + 1, (base + "/" if base else "") + name)
            pg = child.get("page")
            n = {"n": name, "d": kids, "_key": name, "_cat": (base + "/" if base else "") + name,
                 "_order": min_order(child)}
            if pg is not None:
                n["u"] = pg.url
                # ⚠️ `t` 是**条目的完整 title**（`第一章 克苏鲁神话 The Cthulhu Mythos`），
                #    它是正文页 H1、面包屑、搜索、上一页/下一页要用的；
                #    目录树里只显示**中文短标签**（`第一章 克苏鲁神话`）—— 见 项目规范.md §3.4。
                n["t"] = pg.title
                n["lbl"] = nav_label(pg.title)
                n["_id"] = pg.id
                if pg.synthetic:
                    n["_auto"] = True          # 构建时自动补的「下级页面」节点
            # 「没有下级」这件事**必须在这里定死**，不能留给前端按 `d` 数组判：
            #   `[]` 在 JS 里是 truthy，前端就会照着画一个永远展不开的三角
            #   （2026-09-30 实测全站 24 个：克苏鲁朋克的 引言/索引、武术的 简介、
            #    超英的 原型、地城奇幻 11 个职业页…）。见 项目规范.md §2.1。
            n["_nl"] = (not kids) if pg is not None else False
            nodes.append(n)
        if depth == 0:
            def top_key(n: dict):
                if n["n"] in cats:
                    return (0, cats.index(n["n"]), n["n"])
                return (1, n.get("_order", 0), n["n"])
            nodes.sort(key=top_key)
        else:
            nodes.sort(key=lambda n: (n.get("_order", 0), nat_key(n["_key"])))
        return nodes

    def clean(nodes: list[dict]) -> list[dict]:
        # ⚠️ 输出给浏览器的树**不带 id/cat**：那两个字段是给编辑器结构管理用的，
        #    占了 contents.htm 的一大半体积（3591 条 → 581KB）。手机上为了看目录
        #    白下载几百 KB 不划算 —— 结构管理改为在需要时单独读 id-map.json
        #    （里面本来就有 category），见 templates/contents.htm 的 loadIdMap()。
        #    唯一留下的是 auto（自动生成的节点页）与 p（空子级的层级页），
        #    前端要靠它们决定「画不画三角」和「右键给层级菜单还是条目菜单」。
        out = []
        for n in nodes:
            if "sep" in n:                      # 分隔条原样保留
                out.append({"sep": n["sep"]})
                continue
            auto = {"auto": 1} if n.get("_auto") else {}
            kids = clean(n["d"]) if n.get("d") else []
            # 目录树显示的短标签（规范 §3.4）：**只在它真的比完整 title 短时才带**，
            # 免得给 5000 多个节点白加一个字段（体积与首屏都吃这个）。
            lbl = n.get("lbl")
            short = {"lbl": lbl} if (lbl and lbl != (n.get("t") or n.get("n"))) else {}
            if "u" in n and not kids:
                # 「有页面 + 没有下级」= 叶子（点标题跳页，**不画三角**）。
                # ⚠️ 以前这里的判据是 `"d" not in n`，而 `d` 永远是 key（空数组也是），
                #    于是这一类被当成文件夹输出 → 前端画三角 → 用户反复报同一个问题。
                #    `p: 1` 只是给编辑器留的记号：它自己是一层（能重命名层级/新建子层级），
                #    但底下确实什么都没有。**只有真的没有子级才打**，否则连章页都会被打上。
                #    见 项目规范.md §2.1。
                out.append({"u": n["u"], "t": n.get("t") or n["n"],
                            **short, **({"p": 1} if n.get("_nl") else {}), **auto})
            elif "u" in n:
                out.append({"n": n["n"], "u": n["u"], "t": n["t"],
                            **short, "d": kids, **auto})
            else:
                out.append({"n": n["n"], "d": kids, **auto})
        return out

    # 顶层插入分隔条：紧跟在其 before 分类之前，不参与排序
    top_nodes = to_nodes(root, 0)
    for s in (separators or []):
        at = next((i for i, n in enumerate(top_nodes) if n.get("n") == s["before"]), None)
        if at is None:
            continue
        top_nodes.insert(at, {"sep": s["text"], "_order": -1, "_key": s["text"]})

    return clean(top_nodes)


def first_leaf(tree: list[dict]) -> str:
    """目录里第一个**真实内容**条目（跳过自动生成的节点页，别让首页落在索引壳上）。"""
    for n in tree:
        if "sep" in n:
            continue
        if "u" in n and not n.get("auto"):
            return n["u"]
        got = first_leaf(n.get("d") or [])
        if got:
            return got
    # 整棵树都是自动节点页（不该发生）→ 退回第一个能点的
    for n in tree:
        if "sep" in n:
            continue
        if "u" in n:
            return n["u"]
        got = first_leaf(n.get("d") or [])
        if got:
            return got
    return ""


def count_leaves(tree: list[dict]) -> int:
    """目录里可导航的**内容**条目数（与前端计数标签口径一致：跳过自动节点页）。

    ⚠️ 必须递归：以前「有 u 就不再往下数」，顶层分类有封面页时整棵树只数出 12，
    报告里的「目录条目」永远是 12（实测）。
    """
    n = 0
    for x in tree:
        if "sep" in x:
            continue
        if "u" in x and not x.get("auto"):
            n += 1
        n += count_leaves(x.get("d") or [])
    return n


def flatten_nav(nodes: list[dict]) -> list[dict]:
    """把目录树拍平成「可导航节点」的阅读顺序列表（仅含带 u 的节点）。

    用于上/下一页：按目录结构走（章节先后、层级），而不是按文件收集顺序乱跳。
    """
    out: list[dict] = []
    for n in nodes:
        if "sep" in n:
            continue
        if n.get("u"):
            out.append({"u": n["u"], "t": n.get("t", "")})
        if n.get("d"):
            out.extend(flatten_nav(n["d"]))
    return out


# ================================================================ Markdown 渲染

def make_markdown():
    from markdown_it import MarkdownIt
    md = MarkdownIt("commonmark", {"html": True, "linkify": False, "typographer": False})
    for rule in ("table", "strikethrough"):
        try:
            md.enable(rule)
        except Exception:
            pass
    return md


def _add_num(td) -> None:
    cls = td.get("class") or []
    if "num" not in cls:
        cls.append("num")
        td["class"] = cls


def _heading_slug(text: str) -> str:
    """标题 → 稳定锚点。保留中文，英文转小写，标点折成连字符。"""
    s = re.sub(r"<[^>]+>", "", text or "").strip().lower()
    s = re.sub(r"[^\w\u3400-\u9fff-]+", "-", s, flags=re.UNICODE)
    s = re.sub(r"-+", "-", s).strip("-")
    return s or "section"


def load_pager(out_dir: Path) -> dict:
    """读上一次构建留下的 site/pager.json。

    增量构建靠它判断「哪些页的上一页/下一页变了」。没有这份文件（第一次跑带这个
    功能的构建）→ 返回空 dict，增量就退化成老行为（只重渲染调用方传来的条目），
    只是那一次不会自动补渲染，不会出错。
    """
    p = out_dir / "pager.json"
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}



def postprocess(html_text: str, reports: dict, known_ids: set[str],
                item: Item, site_cfg: dict, site_dir: Path) -> str:
    from bs4 import BeautifulSoup
    from urllib.parse import unquote

    soup = BeautifulSoup(html_text, "lxml")

    # 1.1) 标题锚点：让「跳到对应位置」有稳定的 #id 可用。
    #      content/ 里也能手工写 <a id="..."></a>；这里只给还没有 id 的标题补。
    used_ids = {tag["id"] for tag in soup.find_all(id=True) if tag.get("id")}
    for h in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
        if h.get("id"):
            continue
        base = _heading_slug(h.get_text(" ", strip=True))
        slug = base
        n = 2
        while slug in used_ids:
            slug = f"{base}-{n}"
            n += 1
        used_ids.add(slug)
        h["id"] = slug

    # 1) 宽表格：只给最外层 table 包一层横向滚动容器
    for table in soup.find_all("table"):
        if table.find_parent("table"):
            continue
        wrap = soup.new_tag("div", **{"class": "table-scroll"})
        table.wrap(wrap)

    # 1.5) 数值单元格右对齐 + 等宽数字（纯数字 / 骰式 / 百分比 / 倍率 / 比值）
    for td in soup.find_all("td"):
        txt = td.get_text().strip()
        if not txt or CJK_RE.search(txt):
            continue
        if "×" in txt or "x" in txt:
            # 倍率类（2×HP）：含数字且较短才认
            if re.search(r"\d", txt) and len(txt) <= 14:
                _add_num(td)
            continue
        if _NUM_RE.match(txt):
            _add_num(td)

    # 1.6) 「一段里只有加粗」= 小标题 → 打 class="bhead"
    #      用户 2026-09-23：「一个页面内相对独立的加粗了的小标题，前后要隔行
    #      （除非是第一行不需要），以作分隔」「对于加粗的小标题，字号可以比正文大一号」。
    #      只加 class、不动文字，所以编辑器的 HTML→Markdown 往返不受影响。
    #      `**罗根**：不如…` 这种「加粗开头但后面还有字」的**不算**。
    for p in soup.find_all("p"):
        if p.get("class"):
            continue
        strong = p.find("strong")
        if strong is None or len(p.find_all("strong")) != 1:
            continue
        if p.get_text().strip() and strong.get_text().strip():   # 整段就是一个加粗
            if re.sub(r"<[^>]+>", "", str(strong)).strip() == p.get_text().strip():
                p["class"] = "bhead"

    # 2) 图片路径：topics/ 下要回退一层
    #    注意 markdown-it 会把非 ASCII 目标做百分号编码，检查文件时要先解码
    for img in soup.find_all("img"):
        src = img.get("src") or ""
        if src and not re.match(r"^(https?:|data:|/)", src):
            clean = src.lstrip("./")
            img["src"] = "../" + clean
            if not (site_dir / unquote(clean)).exists():
                reports["missing_files"].append(
                    {"item": item.id, "ref": unquote(clean)})

    # 3) 站内链接：指向 *.md 的链接改写成 topics/<id>.htm
    for a in soup.find_all("a"):
        href = a.get("href") or ""
        if not href or re.match(r"^(https?:|mailto:|#)", href):
            continue
        raw = unquote(href)
        head, _, frag = raw.partition("#")
        if not head.endswith(".md"):
            continue
        stem = Path(head).stem
        if stem in known_ids:
            a["href"] = f"/topics/{stem}{TOPIC_EXT}" + (f"#{frag}" if frag else "")
            a["data-hbref"] = "1"
        else:
            reports["broken_links"].append({"item": item.id, "href": raw})

    # 4) 自动互链：见「详见 XXX」「基本集第 N 页」「(第 30 页)」→ 变成能点的站内链接。
    #    刻意**只在渲染出来的 HTML 上做**，不写回 content/ ——
    #    所以「引用的内容现在还没有，以后有了再补」是自动成立的（下次构建就补上了）。
    #    `src_key`（= source.file）只给**书内页码**（裸 `第N页`）用：它决定去哪个源文件里
    #    查页号。2026-10-03 加的，见 tools/autolink.py 的 page_target_in()。
    if not getattr(item, "autolink_off", False):
        try:
            src = getattr(item, "source", None) or {}
            src_key = str(src.get("file") or "") if isinstance(src, dict) else ""
            made = autolink.linkify_soup(soup, item.url, reports, src_key)
            if made:
                reports["autolink_pages"] = reports.get("autolink_pages", 0) + 1
        except Exception as e:                  # noqa: BLE001  互链失败绝不能挡住构建
            reports["warnings"].append(f"{item.url}：自动互链出错（已跳过）：{e}")
        # 互链 href 的根相对化在下方统一处理。

    # 所有站内主题链接统一根相对，并标记 data-hbref 交给外壳导航拦截。
    # `topics/x.htm` 从 /topics/ 下解析会变 /topics/topics/x.htm，单独打开或爬虫跟进即死链。
    for a in soup.find_all("a", href=True):
        h = a["href"]
        if h.startswith("topics/"):
            a["href"] = "/" + h
            h = a["href"]
        if re.match(r"^/topics/[^#?]+\.htm(?:[#?].*)?$", h) and "data-hbref" not in a.attrs:
            a["data-hbref"] = "1"

    body = "".join(str(c) for c in soup.body.children) if soup.body else str(soup)
    return body


def render_topic(item: Item, md, site_cfg: dict, reports: dict,
                 known_ids: set[str], site_dir: Path,
                 child_map: dict | None = None,
                 pager: dict | None = None) -> str:
    src = item.source or {}
    pages = src.get("pages")
    # 计量单位：PDF 是「页」，docx 没有页码 —— 施工图里给 source.unit = "段"。
    unit = str(src.get("unit") or "页")
    page_txt = ""
    if isinstance(pages, (list, tuple)) and len(pages) == 2:
        try:
            a, b = int(pages[0]), int(pages[1])
            page_txt = f"第 {a} {unit}" if a == b else f"第 {a}–{b} {unit}"
        except (TypeError, ValueError):
            page_txt = ""

    title_html = f'<h1 class="topic-title">{html.escape(item.title)}</h1>'

    def norm_title(s: str) -> str:
        return re.sub(r"[\s\u3000：:·，,。、；;（）()【】\[\]「」『』!！?？—\-–]+", "", str(s or ""))

    body_md = (item.body_md or "").strip()
    if item.node_page and not body_md and child_map and child_map.get(item.url):
        # 节点页没有引言时，列出它的直接子节作为目录页，避免出现空页。
        # （章封面页会走到这里；构建时自动补的「下级页面」节点也走这里。）
        # href 用**根相对**：正文 iframe 的第二层目录下，`topics/x.htm` 这种相对地址
        # 会被解析成 /topics/topics/x.htm —— 浏览器里靠 JS 兜着，
        # 但单独打开/爬虫跟进就是死链（2026-10-06 修）。
        rows = []
        for ch in child_map[item.url]:
            rows.append(f'  <li><a href="/{html.escape(ch["u"])}">{html.escape(ch["t"])}</a></li>')
        label = "下级页面" if item.synthetic else "本节包含"
        # 规范 §1.10：没有正文的页面不许白板 —— 节点页列出下级的同时，
        # 也要带上「本页没有正文」提示（第六十一轮读者反馈点名职业模板节点页）。
        stub = ['<div class="topic-stub">', '  <p class="stub-title">本页没有正文</p>']
        if item.notes:
            stub.append(f'  <p class="stub-meta">{html.escape(item.notes)}</p>')
        stub.append("</div>")
        body_html = (title_html + "\n" + "\n".join(stub) + '\n<div class="topic-children">\n'
                     f'  <p class="children-label">{label}：</p>\n  <ul>\n'
                     + "\n".join(rows) + "\n  </ul>\n</div>")
    elif item.status == "stub" and not body_md:
        # 骨架条目：正文还没填，直接渲染提示块，省得空页看着像坏了
        lines = ["<div class=\"topic-stub\">", "  <p class=\"stub-title\">本节尚未填充</p>"]
        if src.get("file"):
            meta_bits = [html.escape(str(src.get("file")))]
            if page_txt:
                meta_bits.append(page_txt)
            lines.append(f'  <p class="stub-meta">源文件：{" ｜ ".join(meta_bits)}</p>')
        if item.notes:
            lines.append(f'  <p class="stub-meta">{html.escape(item.notes)}</p>')
        lines.append("</div>")
        body_html = title_html + "\n" + "\n".join(lines)
    elif not body_md:
        # 第三十一轮（规范 §1.10）：非 stub 的空正文条目不许渲染成白板页 ——
        # 一律给「本页没有正文」提示（notes 有说明则带出）。
        # 源书本身无正文的条目按惯例正文里已写「（源书此节无正文…）」，不会走到这。
        lines = ["<div class=\"topic-stub\">", "  <p class=\"stub-title\">本页没有正文</p>"]
        if item.notes:
            lines.append(f'  <p class="stub-meta">{html.escape(item.notes)}</p>')
        lines.append("</div>")
        body_html = title_html + chr(10) + chr(10).join(lines)
    else:
        # CommonMark 的链接目标不能含空格；content/ 里历史链接有 `...列表 S.htm`
        # 这种写法，直接交给 markdown-it 会截断成裸文本。构建时只对站内目标补 %20。
        body_md = re.sub(
            r"\]\((/topics/[^)\n]*)\)",
            lambda m: "](" + m.group(1).replace(" ", "%20") + ")",
            body_md,
        )
        body_html = md.render(body_md)
        body_html = postprocess(body_html, reports, known_ids, item, site_cfg, site_dir)
        # 正文首个标题若与条目标题重复就去掉，再统一由外壳注入 H1，保证只有一个标题
        m = re.match(r"\s*<h[1-3][^>]*>(.*?)</h[1-3]>\s*", body_html, re.S | re.I)
        if m and norm_title(re.sub(r"<[^>]+>", "", m.group(1))) == norm_title(item.title):
            body_html = body_html[m.end():]
        if not re.match(r"\s*<h1\b", body_html, re.I):
            body_html = title_html + "\n" + body_html

    footer = ""
    content_cfg = site_cfg.get("content") or {}
    if content_cfg.get("source_footer", True):
        bits = []
        if src.get("file"):
            bits.append(f'<span><span class="source-label">来源：</span>'
                        f'{html.escape(str(src.get("file")))}</span>')
        if page_txt:
            bits.append(f"<span>{page_txt}</span>")
        if item.status == "stub":
            bits.append('<span class="draft-flag stub">待填充</span>')
        elif item.status != "reviewed":
            bits.append('<span class="draft-flag">待核对</span>')
        if item.notes:
            bits.append(f'<span class="source-notes">{html.escape(item.notes)}</span>')
        if bits:
            footer = '\n    <footer class="topic-source">' + "".join(bits) + "</footer>"

    # 上/下一页：按目录阅读顺序（pager 由 run_build 生成，key=url）
    pager_html = ""
    if pager and item.url in pager:
        pg = pager[item.url]

        def pcell(url: str, title: str, kind: str, arrow: str) -> str:
            if not url:
                lbl = "已经是第一篇" if kind == "prev" else "已经是最后一篇"
                return (f'<span class="pager-cell pager-{kind} pager-disabled">'
                        f'<span class="pager-arrow">{arrow}</span>'
                        f'<span class="pager-label">{lbl}</span></span>')
            # ⚠️ href 用**根相对**（爬虫/单独打开时不会解析到 /topics/topics/）；
            #    `data-nav` **必须保持 `topics/x.htm`**——外壳 navigate() 与
            #    topic-bridge 的 pagerGo 都按这个形态判断（改了两边一起改）。
            return (f'<a class="pager-cell pager-{kind}" href="/{html.escape(url)}" '
                    f'data-nav="{html.escape(url)}">'
                    f'<span class="pager-arrow">{arrow}</span>'
                    f'<span class="pager-label">{html.escape(title)}</span></a>')

        pager_html = (
            '\n    <nav class="pager" aria-label="上一页 / 下一页">'
            + pcell(pg.get("prev", ""), pg.get("prev_title", ""), "prev", "&lsaquo;")
            + pcell(pg.get("next", ""), pg.get("next_title", ""), "next", "&rsaquo;")
            + "</nav>"
        )

    title_full = f"{item.title} · {site_cfg.get('title', '')}".strip(" ·")
    # 编辑器（tools/preview_server.py + templates/editor.js）：features.edit 开启时
    # 给正文页注入编辑脚本，并在 <article> 上带源 md 相对路径，保存时据此写回。
    edit_on = bool((site_cfg.get("features") or {}).get("edit"))
    edit_css = '<link rel="stylesheet" href="../assets/editor.css">' if edit_on else ""
    edit_js = '<script src="../assets/editor.js"></script>' if edit_on else ""
    # 反馈入口（选中文字浮出「⚑ 反馈问题」）：**公网也要有**，所以不受 edit 开关管辖
    fb_on = (site_cfg.get("features") or {}).get("feedback", True) is not False
    fb_js = '<script src="../assets/feedback.js"></script>' if fb_on else ""
    # 顺序：正文 → 上一页/下一页 → 来源/待核对/含小节。
    # 用户 2026-09-23：「最下面的上一页下一页不要放在最后，而是改为放在来源、待核对、
    # 含小节的上面，也就是正文之后」。footer.topic-source 里装的就是来源 / 页码 /
    # 待核对（待填充）/ 含小节（notes），所以把 pager 插到它前面即可。
    # ⚠️ 改了这里要同步看 tools/templates/editor.js 的 editableRegion()：
    #    它靠 footer.topic-source 当锚点插 .hb-region，nav.pager 也必须被排除在编辑区外
    #    （否则保存会把「‹上一页 ›下一页」写进正文，2026-09-23 事故）。
    # SEO（2026-10-06 第二十四轮）：canonical / og / description。
    # canonical 与 og:url 一律用**绝对地址**（base_url + 条目 url）——
    # 爬虫据此消歧 `/`、`/index.html`、`/index.htm` 三个等价入口，
    # 分享卡片也才有图有描述。描述取正文纯文字前 150 字（含标题，便于命中）。
    base = str(site_cfg.get("base_url") or "").rstrip("/")
    # ⚠️ canonical 与 sitemap 必须**同一编码形态**（都用 quote），否则同一页会被
    #    当成两个 URL（一个带中文原文、一个百分号编码），等于自己跟自己抢排名。
    from urllib.parse import quote as _q
    canon = (f"{base}/{_q(item.url, safe='/')}" if base else item.url)

    def _desc_text(md_text: str) -> str:
        t = re.sub(r"<[^>]+>", "", md_text or "")
        t = re.sub(r"^#+\s.*$", "", t, flags=re.M)      # 去 markdown 标题行
        t = re.sub(r"[|#*`>\[\](){}<>\-_=~]+", " ", t)  # 去 markdown 记号
        t = re.sub(r"\s+", " ", t).strip()
        return t

    desc = f"{item.title}。" + _desc_text(body_md)
    desc = desc[:150].strip() + ("…" if len(desc) > 150 else "")
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{html.escape(title_full)}</title>
<meta name="description" content="{html.escape(desc, quote=True)}">
<link rel="canonical" href="{html.escape(canon, quote=True)}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="{html.escape(str(site_cfg.get('title', '')), quote=True)}">
<meta property="og:title" content="{html.escape(item.title, quote=True)}">
<meta property="og:description" content="{html.escape(desc, quote=True)}">
<meta property="og:url" content="{html.escape(canon, quote=True)}">
<meta property="og:locale" content="zh_CN">
<meta name="twitter:card" content="summary">
<link rel="icon" href="../assets/favicon.svg">
<script src="../assets/topic-prepaint.js"></script>
<link rel="stylesheet" href="../assets/topic.css">
{edit_css}
</head>
<body>
<article class="topic" data-id="{html.escape(item.id)}" data-path="{html.escape(item.path)}" data-status="{html.escape(item.status)}">
{body_html}{pager_html}{footer}
</article>
<script src="../assets/topic-bridge.js"></script>
{fb_js}
{edit_js}
</body>
</html>
"""


def split_post_by_top(post: dict, docs: list[dict]) -> list[tuple[str, dict, list[int]]]:
    """把正文倒排表 `{term: [doc下标...]}` 按**顶层分类**拆成若干分片。

    返回 [(顶层分类名, {term: [doc下标...]}, [该分类的 doc 下标]), ...]，
    顺序按分类在 docs 里首次出现的次序。单个 doc 只属于一个顶层分类，
    所以拆开后各分片的 doc 下标互不重叠（摘要片段也按这个集合搬进分片）。
    """
    top_of: dict[int, str] = {}
    order: list[str] = []
    ids_of: dict[str, list[int]] = {}
    for i, d in enumerate(docs):
        top = (d.get("c") or "").split("/")[0] or "其它"
        top_of[i] = top
        if top not in order:
            order.append(top)
            ids_of[top] = []
        ids_of[top].append(i)
    buckets: dict[str, dict] = {t: {} for t in order}
    for term, ids in post.items():
        for i in ids:
            b = buckets.setdefault(top_of.get(i, "其它"), {})
            b.setdefault(term, []).append(i)
    return [(t, buckets[t], ids_of.get(t, [])) for t in order if buckets.get(t)]


def emit_id_map(items: list[Item], nav_pos: dict[str, int] | None = None) -> str:
    """id → 源文件与元数据 的映射，供 preview_server / 查找替换 / 手机校对用。

    `seq` 是**全书朗读顺序**（目录树展开序），手机上「上一条 / 下一条」
    按它走才能一路翻下去 —— order 字段只保证同分类内有序，跨分类没有意义。
    （2026-11-21 修：此前 seq 直接用 items 的文件收集序，目录里
    「魔法物品」排在其「魔法物品 2」之后时，编辑器上一条/下一条也跟着反。
    现按 nav_pos（目录朗读序）重排；不在目录里的条目按原顺序垫底。）

    ⚠️ 站内交叉链接靠 id，编辑器的结构操作（移动/改名层级）**绝不能改 id**，
    只动 category 与文件位置。
    """
    nav_pos = nav_pos or {}
    ordered = sorted(enumerate(items), key=lambda t: (nav_pos.get(t[1].url, 10 ** 7 + t[0]),))
    data = {it.id: {"path": it.path, "title": it.title, "category": it.category,
                    "status": it.status, "order": it.order, "url": it.url,
                    "seq": n, "node_page": bool(it.node_page)}
            for n, (_, it) in enumerate(ordered)}
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


# ================================================================ 索引

def build_search_index(items: list[Item], nav_pos: dict[str, int] | None = None) -> dict:
    docs, post, tpost, texts = [], {}, {}, []
    nav_pos = nav_pos or {}
    for i, it in enumerate(items):
        docs.append({"i": i, "t": it.title, "u": it.url, "c": it.category,
                     "o": nav_pos.get(it.url, 10 ** 7 + i)})
        plain = strip_markup(it.body_md or "")
        texts.append(plain[:SNIPPET_CHARS])
        for term in set(tokenize(plain)):
            post.setdefault(term, []).append(i)
        for term in set(tokenize(it.title)):
            tpost.setdefault(term, []).append(i)
    return {"docs": docs, "post": post, "tpost": tpost, "text": texts}


def build_nav_index(items: list[Item]) -> list[dict]:
    groups: dict[str, list[dict]] = {}

    def title_key(it: Item) -> tuple[str, str]:
        # 组内按标题排；剥掉「（未人工校对）」再比
        bare = it.title.replace("（未人工校对）", "")
        return (bare or it.title, it.title)

    def cat_key(cat: str) -> list:
        # 分组按分类路径排：逐段自然序 + 剥「（未人工校对）」与空格，
        # 否则「魔法物品 2」因半角空格 < 全角括号会反排在「魔法物品」前
        # （2026-11-21）
        return [nat_key(seg.replace("（未人工校对）", "").replace(" ", ""))
                for seg in cat.split("/")]

    for it in sorted(items, key=lambda x: (cat_key(x.category), title_key(x))):
        groups.setdefault(it.category, []).append({
            "t": it.title, "u": it.url, "k": " ".join(it.tags),
        })
    return [{"name": k, "items": v}
            for k, v in sorted(groups.items(), key=lambda kv: cat_key(kv[0]))]


def build_all_html(tree: list[dict]) -> str:
    """all.htm 用的静态 HTML 目录（不依赖 JS；也是给爬虫的完整链接图）。

    ⚠️ 输出必须是**合法 HTML**：`<li>` 必须包在 `<ul>`/`<ol>` 里。
    老写法对带 `u` 的节点直接吐 `<li>`、没有外层列表，浏览器虽然容错，
    但爬虫与校验器会当成结构错误（2026-10-06 修）。
    ⚠️ 有自己页面（`u`）的节点**照样把子级列出来**：老写法 `continue` 掉了，
    等于「一级标题带页面 → 它下面的所有条目在兜底目录里消失」。
    """
    out: list[str] = []

    def li(n: dict, depth: int) -> None:
        esc = html.escape
        kids = n.get("d") or []
        if "u" in n:
            label = f'<a href="{esc(n["u"])}">{esc(n["t"])}</a>'
        else:
            label = f"<strong>{esc(n['n'])}</strong>" if depth else esc(n["n"])
        if kids:
            out.append(f'      <li>{label}')
            out.append("        <ul>")
            for k in kids:
                li(k, depth + 1)
            out.append("        </ul>")
            out.append("      </li>")
        else:
            out.append(f"      <li>{label}</li>")

    for n in tree:
        if "sep" in n:                       # 分隔条：只渲染一个标签
            out.append(f'    <h2 class="sep">{html.escape(n["sep"])}</h2>')
            continue
        if n.get("u") and not n.get("d"):
            out.append(f'    <h2><a href="{html.escape(n["u"])}">{html.escape(n["t"])}</a></h2>')
            continue
        if "u" in n:                         # 有页面又有子级：标题当链接，另起列表
            out.append(f'    <h2><a href="{html.escape(n["u"])}">{html.escape(n["t"])}</a></h2>')
            out.append("    <ul>")
            for k in (n.get("d") or []):
                li(k, 1)
            out.append("    </ul>")
            continue
        out.append(f'    <h2>{html.escape(n["n"])}</h2>')
        out.append("    <ul>")
        for k in (n.get("d") or []):
            li(k, 1)
        out.append("    </ul>")

    return "\n".join(out)


# ================================================================ PWA

SW_JS = r"""/* 泛统不全书 · service worker（构建版本 %VERSION%）
 *
 * 策略（就三条，别加戏）：
 *   · 导航请求（打开某个页面）—— network-first：**在线时永远拿最新的**，
 *     断网才回缓存。手机上改完内容立刻能看到，不会被缓存坑住。
 *   · 静态资源（assets/、htm、json）—— **也是 network-first**（断网回缓存）。
 *     ⚠️ 以前这里是 stale-while-revalidate（先用缓存渲染、后台更新），
 *        结果是**每次重新构建之后，第一次打开拿到的还是上一版的 shell.js / editor.js** ——
 *        人看到的是旧行为，会以为"代码没生效/点了没反应"，查半天查不出来
 *        （2026-09-23 用户报「点击编辑没反应」时，这条是重大嫌疑之一）。
 *        站点资源都很小，network-first 的代价可以忽略，换来"所见即最新"。
 *   · 只处理同源 GET；/__edit/*（编辑写回 API）绝不缓存。
 *
 * 每次构建都会改写这个文件（%VERSION% 变），浏览器因此重装 SW，
 * 并在 activate 里把旧缓存清掉 —— 所以不需要用户手动清缓存。
 */
var VERSION = '%VERSION%';
var CACHE = 'bqs-' + VERSION;
var CORE = ['./', 'index.htm', 'contents.htm', 'manifest.webmanifest',
            'assets/shell.css', 'assets/shell.js', 'assets/nav.css',
            'assets/topic.css', 'assets/favicon.svg',
            // 编辑器那几个以前**不在** CORE 里 → 每次重建后都要等下一次访问才更新，
            // 正好卡在"我改了怎么没反应"的那个窗口上，一起收进来。
            'assets/editor.js', 'assets/editor.css', 'assets/feedback.js',
            'assets/topic-bridge.js', 'assets/topic-prepaint.js',
            // 搜索页也要收：否则刚发布的那一次加载还是旧 SW 缓存里的旧版本
            // （2026-09-23 实测：发布后第一次搜正文精确搜是 0，刷新一次才对）
            'nav-search.htm'];

self.addEventListener('install', function (e) {
  e.waitUntil(caches.open(CACHE).then(function (c) {
    return Promise.all(CORE.map(function (u) {
      return c.add(u).catch(function () { /* 个别资源拿不到不该卡住安装 */ });
    }));
  }).then(function () { return self.skipWaiting(); }));
});

self.addEventListener('activate', function (e) {
  e.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.map(function (k) {
      return (k !== CACHE && k.indexOf('bqs-') === 0) ? caches.delete(k) : null;
    }));
  }).then(function () { return self.clients.claim(); }));
});

self.addEventListener('fetch', function (e) {
  var req = e.request;
  if (req.method !== 'GET') return;
  var url;
  try { url = new URL(req.url); } catch (err) { return; }
  if (url.origin !== self.location.origin) return;          // 外链不管
  if (url.pathname.indexOf('/__edit/') === 0) return;       // 编辑 API 绝不缓存

  if (req.mode === 'navigate') {
    e.respondWith(fetch(req).then(function (r) {
      var cp = r.clone();
      caches.open(CACHE).then(function (c) { c.put(req, cp); });
      return r;
    }).catch(function () {
      return caches.match(req).then(function (m) {
        return m || caches.match('index.htm') || caches.match('./');
      });
    }));
    return;
  }

  /* 静态资源：**网络优先**，断网才回缓存。
     ⚠️ 别改回 stale-while-revalidate：那样每次重新构建后的第一次打开
        都会拿到上一版资源（见文件头的说明，2026-09-23 踩过）。 */
  e.respondWith(fetch(req).then(function (r) {
    if (r && r.ok) {
      var cp = r.clone();
      caches.open(CACHE).then(function (c) { c.put(req, cp); });
    }
    return r;
  }).catch(function () {
    return caches.match(req).then(function (m) {
      // 断网 + 这个资源没缓存过：至少把首页吐出来，别给浏览器错误页
      return m || caches.match('index.htm') || caches.match('./');
    });
  }));
});
"""


def emit_pwa(out_dir: Path, site_cfg: dict, generated: set, reports: dict) -> None:
    """生成 manifest.webmanifest 与 sw.js（每次都写：版本号要跟着构建变）。"""
    title = str(site_cfg.get("title") or "不全书")
    manifest = {
        "name": title,
        "short_name": title[:6],
        "start_url": "index.htm",
        "scope": "./",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": "#ffffff",
        "theme_color": "#8e3b2f",
        "lang": "zh-CN",
        "icons": [
            {"src": "assets/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "assets/icon-512.png", "sizes": "512x512", "type": "image/png"},
            {"src": "assets/icon-512.png", "sizes": "512x512", "type": "image/png",
             "purpose": "maskable"},
        ],
    }
    (out_dir / "manifest.webmanifest").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    generated.add("manifest.webmanifest")
    # 用同一个构建戳（和 search-index.json 的 stamp 一致），
    # 免得 sw.js 说一个版本、索引说另一个（那样分片 URL 的 ?v= 就对不上了）
    (out_dir / "sw.js").write_text(SW_JS.replace("%VERSION%", BUILD_STAMP), encoding="utf-8")
    generated.add("sw.js")


# ================================================================ favicon

def make_ico_bytes(size: int = 32) -> bytes:
    """画一个 32×32 的图标并打包成 .ico（内嵌 PNG）。
    浏览器会无条件请求 /favicon.ico，缺了就会在控制台留下一条 404。"""
    import struct
    import zlib

    accent = (37, 99, 235)
    white = (255, 255, 255)
    r = 7

    def inside(x: int, y: int) -> bool:
        if r <= x < size - r or r <= y < size - r:
            return True
        cx = r if x < r else size - 1 - r
        cy = r if y < r else size - 1 - r
        return (x - cx) ** 2 + (y - cy) ** 2 <= r * r

    bars = ((9, 11), (9, 15), (9, 19))     # (x0, y) 每行 3px 粗，横向长度不同
    raw = bytearray()
    for y in range(size):
        raw.append(0)                       # 每行的 filter 字节
        for x in range(size):
            if not inside(x, y):
                raw += bytes((0, 0, 0))
                continue
            painted = accent
            for x0, y0 in bars:
                w = 14 if y0 == 11 else (11 if y0 == 15 else 13)
                if x0 <= x < x0 + w and y0 <= y < y0 + 3:
                    painted = white
                    break
            raw += bytes(painted)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(png), 22)
    return header + entry + png


def build_lastmod_map() -> dict[str, str]:
    """扫 content/ 的 .md 生成 sitemap 的 lastmod 表（键是 `topics/x.htm` 与 `x.htm` 两种形态）。

    给 pack_deploy.py 这类**没有 Item 列表**的调用方用（它只重刷 robots/sitemap，
    不能因为拿不到 items 就把 lastmod 全丢掉 —— 2026-10-06 实测踩过）。
    """
    out: dict[str, str] = {}
    for f in C.CONTENT_DIR.rglob("*.md"):
        rel = f.relative_to(C.CONTENT_DIR)
        if rel.parts and rel.parts[0] == "_meta":
            continue
        url = f"topics/{C.safe_filename(f.stem)}{TOPIC_EXT}"
        try:
            mt = f.stat().st_mtime
        except OSError:
            continue
        lm = time.strftime("%Y-%m-%d", time.localtime(mt))
        out["/" + url] = lm
        out[url] = lm
    return out


def emit_seo(out_dir: Path, site_cfg: dict, generated: set[str],
             lastmod_map: dict[str, str] | None = None) -> tuple[str, int]:
    """写 robots.txt / sitemap.xml / 404.html / IndexNow 密钥（域名取 base_url）。

    ⚠️ 必须跟着**构建**走，不能只在 pack_deploy.py 里生成：页面扩展名一改
    （比如 .html → .htm），sitemap 就全是失效链接，而它平时没人会去看
    （实测就漏过一次）。
    ⚠️ 2026-10-06 第二十四轮：`<loc>` 必须**百分号编码**（空格/`%`/中文/全角标点）。
    实测全库 779 条含空格、23 条含裸 `%` —— 那些 URL 在 sitemap 里是**非法 URI**，
    百度/Bing 会直接丢弃；编码后才是「一个萝卜一个坑」。
    同时补 `<lastmod>`（取条目 md 的 mtime，YYYY-MM-DD），帮爬虫排优先级。
    """
    from urllib.parse import quote
    from xml.sax.saxutils import escape as xesc

    base = str(site_cfg.get("base_url") or "https://gurps-buquanshu.pages.dev").rstrip("/")
    robots = ["User-agent: *", "Allow: /",
              "Disallow: /id-map.json", "Disallow: /search-index.json",
              "Disallow: /search-post-", "Disallow: /.build-manifest.json",
              "", f"Sitemap: {base}/sitemap.xml", ""]
    C.write_text(out_dir / "robots.txt", "\n".join(robots))
    generated.add("robots.txt")

    lastmod_map = lastmod_map or {}
    urls: list[str] = []
    idmap = out_dir / "id-map.json"
    if idmap.exists():
        try:
            for rec in json.loads(idmap.read_text(encoding="utf-8")).values():
                u = rec.get("url") or ""
                if u:
                    urls.append(u)
        except (OSError, json.JSONDecodeError):
            pass
    urls.sort()
    body = ['<?xml version="1.0" encoding="UTF-8"?>',
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        loc = xesc(f"{base}/{quote(u, safe='/')}")
        lm = lastmod_map.get(u) or lastmod_map.get("/" + u) or ""
        if lm:
            body.append(f"  <url><loc>{loc}</loc><lastmod>{lm}</lastmod></url>")
        else:
            body.append(f"  <url><loc>{loc}</loc></url>")
    body.append("</urlset>")
    C.write_text(out_dir / "sitemap.xml", "\n".join(body) + "\n")
    generated.add("sitemap.xml")

    # 404 页：Cloudflare Pages 见到根目录 404.html 后，未知路径回**真 404**，
    # 不再「200 + 首页」（软 404 会拖累收录质量）。
    notfound = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>页面没找到 · {xesc(str(site_cfg.get('title', '')))}</title>
<meta name="robots" content="noindex">
<link rel="icon" href="/assets/favicon.svg">
<style>
  body {{ margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
         font: 16px/1.7 -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei",
               "PingFang SC", "Hiragino Sans GB", sans-serif;
         background:#fff; color:#1f2328; }}
  .box {{ max-width: 520px; padding: 40px 24px; text-align: center; }}
  h1 {{ font-size: 1.4em; margin: 0 0 10px; }}
  p {{ color:#6a737d; margin: 0 0 22px; }}
  a.btn {{ display:inline-block; padding: 10px 22px; border-radius: 8px;
           background:#8f2f2e; color:#fff; text-decoration:none; }}
  a.btn:hover {{ background:#a33c39; }}
  @media (prefers-color-scheme: dark) {{
    body {{ background:#16181d; color:#e3e6ea; }}
    p {{ color:#98a1ab; }}
  }}
</style>
</head>
<body>
  <div class="box">
    <h1>这一页没找到</h1>
    <p>地址可能拼错了，或者这个条目还没入库。回首页用目录树或全文搜索找找看。</p>
    <p><a class="btn" href="/">回到首页</a></p>
  </div>
</body>
</html>
"""
    C.write_text(out_dir / "404.html", notfound)
    generated.add("404.html")

    # IndexNow 密钥文件（必应/Yandex 系的免账号推送）：
    # 站点根目录要有一个 `<key>.txt`，内容就是 key 本身。
    # key 优先取 site.yml 的 seo.indexnow_key；没写就**生成一次并存到
    # work/.secrets/indexnow-key.txt**（同一 key 长期用，别每次构建换）。
    key = str((site_cfg.get("seo") or {}).get("indexnow_key") or "").strip()
    if not key:
        key_file = C.ROOT / "work/.secrets/indexnow-key.txt"
        try:
            if key_file.exists():
                key = key_file.read_text(encoding="utf-8").strip()
            else:
                import secrets as _secrets
                key = _secrets.token_hex(16)
                key_file.parent.mkdir(parents=True, exist_ok=True)
                key_file.write_text(key + "\n", encoding="utf-8")
        except OSError:
            key = ""
    if key:
        C.write_text(out_dir / f"{key}.txt", key + "\n")
        generated.add(f"{key}.txt")

    return base, len(urls)


# ================================================================ 主流程

def run_build(content_dir: Path, out_dir: Path, *, only_ids=None,
              metadata: bool = True, no_clean: bool = False,
              index: bool = True,
              reports: dict | None = None, quiet: bool = False) -> list[Item]:
    """构建 site/。

    only_ids=None        → 全量构建（命令行用）。
    only_ids={"id",...}  → **增量**：只重渲染这些条目（站内编辑器保存后调用）。
        · 静态模板按 mtime 按需同步（改过就覆盖）；
        · search-index 与 id-map 默认重出（正文/标题变了索引必须跟着变）；
        · **index=False** 跳过索引重出 —— 只改 status/notes 这类元数据时用，
          否则每点一次「已核对」都要重新序列化 16MB 索引（实测要等近十秒）；
        · metadata=True 才重建 contents/nav-index/bookmarks/index/all（标题或结构变了）；
        · **不做**陈旧清理，也不重写 .build-manifest.json（那份清单只对应全量构建）。
    """
    full = only_ids is None
    t0 = time.time()
    C.ensure_dirs()
    site_cfg = C.load_site_config()
    cats = C.load_categories()
    separators = C.load_separators()

    reports = reports if reports is not None else {
        "at": now(), "warnings": [], "bad_category": [],
        "broken_links": [], "missing_files": [], "templates": [],
        "node_pages": []}

    old_generated = [] if (no_clean or not full) else load_old_manifest(out_dir)
    generated: set[str] = set()

    def emit(rel_path: str, text: str) -> None:
        C.write_text(out_dir / rel_path, text)
        generated.add(rel_path)

    def emit_copy(src: Path, rel_path: str) -> None:
        dst = out_dir / rel_path
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(src, dst)
        except shutil.SameFileError:
            pass
        generated.add(rel_path)

    (out_dir / "assets").mkdir(parents=True, exist_ok=True)
    (out_dir / "topics").mkdir(parents=True, exist_ok=True)

    # ---------- 内容 ----------
    items = collect(content_dir, cats, reports)
    # 给没有自己页面的文件夹补「下级页面」索引页（5e 不全书式），
    # 这样目录里**每个标题都能点开看内容**，只有三角尖管展开/收起。
    synth = synth_node_items(items, reports)
    if synth:
        items = items + synth
    real_items = [it for it in items if not it.synthetic]
    known_ids = {it.id for it in real_items}
    tree = build_tree(items, cats, separators, reports)

    # 节点页的子节清单：按目录树的**直接子节点**取，不能只按 category 直接子级匹配
    # （文件夹套文件夹时，如「第二章 职业/职业模板/剑客」，直接子级是「职业模板」，
    #  但节点页「职业模板」的直接子节点是 10 个职业文件夹）。
    child_map: dict[str, list[dict]] = {}

    def walk_child_map(nodes):
        for n in nodes:
            if "sep" in n:
                continue
            if n.get("u"):
                kids = []
                for c in n.get("d") or []:
                    if "sep" in c or not c.get("u"):
                        continue
                    kids.append({"u": c["u"], "t": c.get("t", "")})
                child_map[n["u"]] = kids
            walk_child_map(n.get("d") or [])
    walk_child_map(tree)

    n_leaves = count_leaves(tree)

    # 自动互链的索引：只建一次（全站标题唯一性 + 页码区间 + 同名分级）
    autolink.prepare(items)

    # 上/下一页数据：按目录阅读顺序（flatten_nav）串成 prev/next
    nav_order = flatten_nav(tree)
    nav_pos = {n["u"]: i for i, n in enumerate(nav_order)}
    old_pager = {} if full else load_pager(out_dir)
    pager: dict[str, dict] = {}
    for i, node in enumerate(nav_order):
        prev_node = nav_order[i - 1] if i > 0 else None
        next_node = nav_order[i + 1] if i + 1 < len(nav_order) else None
        pager[node["u"]] = {
            "prev": prev_node["u"] if prev_node else "",
            "prev_title": prev_node["t"] if prev_node else "",
            "next": next_node["u"] if next_node else "",
            "next_title": next_node["t"] if next_node else "",
        }

    # ⚠️ 分页必须能**自己**发现变化。删掉一页时，「上一页/下一页」这条链会从被删的
    #    那一页往后整条改变，但那些页并不在调用方传来的 only_ids 里 —— 老版本因此在
    #    增量构建里让相邻页的分页永远停在旧值上（用户 2026-09-23 报的例子：1 引言 /
    #    2 正文 / 3 索引 / 4 尾声，删掉索引后正文的下一页还是索引）。
    #    做法：把新旧 pager.json 比一遍，有变化的页补进重渲染集合；已经消失的页
    #    直接从 site/ 删掉（增量构建不做陈旧清理，不删就永远留在站点里）。
    if not full:
        changed = {u for u in set(old_pager) | set(pager)
                   if old_pager.get(u) != pager.get(u)}
        for u in old_pager:
            if u not in pager:
                try:
                    (out_dir / u).unlink()
                except OSError:
                    pass
        url_to_id = {it.url: it.id for it in items}
        extra = {url_to_id[u] for u in changed if u in url_to_id}
        extra -= set(only_ids or ())
        if extra:
            only_ids = set(only_ids or ()) | extra
            if not quiet:
                head = "、".join(sorted(extra)[:4])
                print(f"  分页有变化 → 额外补渲染 {len(extra)} 条（{head}"
                      f"{'…' if len(extra) > 4 else ''}）")
    emit("pager.json", json.dumps(pager, ensure_ascii=False, separators=(",", ":")))
    default_url = ""
    if site_cfg.get("default_page"):
        cand = f"topics/{C.safe_filename(str(site_cfg['default_page']))}{TOPIC_EXT}"
        if any(it.url == cand for it in items):
            default_url = cand
        else:
            reports["warnings"].append(
                f"site.yml 的 default_page「{site_cfg['default_page']}」找不到对应内容，已改用目录第一项")
    if not default_url:
        default_url = first_leaf(tree)

    # ---------- 静态资源（增量构建跳过：这些文件不会因为改正文而变） ----------
    static = {
        "shell.css": "shell.css", "shell.js": "shell.js", "nav.css": "nav.css",
        "topic.css": "topic.css", "topic-prepaint.js": "topic-prepaint.js",
        "topic-bridge.js": "topic-bridge.js", "editor.css": "editor.css",
        "editor.js": "editor.js", "feedback.js": "feedback.js", "favicon.svg": "favicon.svg",
        # PWA 图标（手机「添加到主屏幕」用）
        "icon-180.png": "icon-180.png", "icon-192.png": "icon-192.png",
        "icon-512.png": "icon-512.png",
    }
    # 静态模板：**增量时也要按需同步**（比较 mtime）。
    # ⚠️ 以前这块整个挂在 `if full:` 下面，于是「改了 editor.js / shell.css 却只跑了
    #    增量构建」→ 站点里还是旧文件，怎么刷新都不生效（实测踩过：shell.js 的
    #    导航修复在站点里查不到）。按 mtime 判断代价极小，别再用 full 开关挡着。
    for src_name, dst_name in static.items():
        src = TEMPLATES / src_name
        dst = out_dir / "assets" / dst_name
        if not src.exists():
            reports["warnings"].append(f"模板缺失：{src_name}")
            continue
        try:
            stale = (not dst.exists()
                     or src.stat().st_mtime > dst.stat().st_mtime + 0.5)
        except OSError:
            stale = True
        if full or stale:
            emit_copy(src, "assets/" + dst_name)

    if full:
        # 图片：只同步 content/ 里引用到的资源（assets/ 里可能留着不再用的旧图）
        # ⚠️ content 里写的是**面向站点的路径**（`assets/GURPS_.../p34-page.png`），
        #    而 C.ASSETS_DIR 本身**就是**那个 `assets/` 目录，它的 relative_to 结果
        #    不带 `assets/` 前缀。两边直接比较永远没有交集（实测 12 个引用 0 命中，
        #    站点里 assets/GURPS_.../ 是空目录）。这里统一按"相对 assets/ 的路径"比较。
        # ⚠️ 老正则 `!\[[^\]]*\]\(([^)\s]+)` 里那个 `[^)\s]+` **永远匹配不到带空格的路径**：
        #    ① 裸写法 `![](assets/GURPS 航天器设计表/p2-page.png)` —— 候选串碰到第一个空格就断，
        #       只取到 `assets/GURPS`，后面全丢；
        #    ② 尖括号写法 `![](<assets/GURPS 航天器设计表/p2-page.png>)`（路径含空格时必须这么写，
        #       否则 CommonMark 整条语法失效）——候选串是 `<assets/GURPS`，连 `assets/` 前缀都对不上。
        #    两种写法都进不了 `referenced` → 全量构建**不复制**图 → 页面 `<img src>` 指向
        #    site/assets 下不存在的文件（2026-09-29 实测：3 处整页影印图，构建报「缺图 3」）。
        #    现在两个分支：`<…>`（CommonMark 允许路径带空格）与老写法；比对前 unquote，
        #    这样 markdown-it 写出的 %20 / %E6%9D%82 之类编码形态也能命中磁盘上的真名。
        from urllib.parse import unquote
        referenced: set[str] = set()
        for it in items:
            for m in re.finditer(r"!\[[^\]]*\]\(\s*(?:<([^>]+)>|([^)\s]+))", it.body_md or ""):
                rel = unquote(m.group(1) or m.group(2) or "").lstrip("./")
                if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", rel):   # 排除 http:/data:
                    continue
                if rel.startswith("assets/"):
                    rel = rel[len("assets/"):]
                referenced.add(rel)
            # ⚠️ 2026-11-19 第八十轮：gbox 等原始 HTML 块里的 `<img src>`（markdown-it 不解析
            #    HTML 块内的 Markdown，框内配图只能写 HTML——实测 CEP 八卦图因此进不了复制
            #    清单，首次构建报「缺图 1」）。把 HTML img 也收进引用清单；src 可能是 raw 中文
            #    （raw HTML 不做百分号编码）或编码形态，统一 unquote 后比对。
            for m in re.finditer(r"<img[^>]+src=[\"']([^\"']+)[\"']", it.body_md or ""):
                rel = unquote(m.group(1)).lstrip("./")
                if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", rel):
                    continue
                if rel.startswith("assets/"):
                    rel = rel[len("assets/"):]
                referenced.add(rel)
        if C.ASSETS_DIR.exists():
            for p in sorted(C.ASSETS_DIR.rglob("*")):
                if p.is_file() and p.relative_to(C.ASSETS_DIR).as_posix() in referenced:
                    emit_copy(p, "assets/" + p.relative_to(C.ASSETS_DIR).as_posix())

        # favicon.ico（浏览器会无条件请求根目录那个）
        (out_dir / "favicon.ico").write_bytes(make_ico_bytes(32))
        generated.add("favicon.ico")

    # PWA：manifest + service worker（手机上「添加到主屏幕」+ 离线看已读页面）
    if full or metadata:
        emit_pwa(out_dir, site_cfg, generated, reports)


    # ---------- 正文（增量时只重渲染指定条目） ----------
    md = make_markdown()
    for it in items:
        if only_ids is not None and it.id not in only_ids:
            continue
        emit(f"topics/{it.id}{TOPIC_EXT}",
             render_topic(it, md, site_cfg, reports, known_ids, out_dir, child_map, pager))

    # ---------- id → 源文件 映射（编辑器写回 / 查找替换 / 手机校对用） ----------
    # ⚠️ 自动生成的节点页不进 id-map：它们没有 content 文件，编辑器改不了
    emit("id-map.json", emit_id_map(real_items, nav_pos))

    # ---------- 搜索索引 ----------
    # ⚠️ 索引也不收自动节点页（它们只有一串子页面链接，进索引只会污染搜索结果）
    idx = build_search_index(real_items, nav_pos) if index else None
    if idx is not None:
        # ⚠️ 摘要片段（text）也搬进分片：它本身就有 4MB（中文 UTF-8 一个字三字节），
        #    留在主索引里等于「为了看目录先下 5MB」。放分片里还能和正文倒排一起到，
        #    搜索结果点开就有摘要，不额外多下一份。
        texts = idx.pop("text", [])
        shards: list[dict] = []
        for n, (top, post, ids) in enumerate(split_post_by_top(idx["post"], idx["docs"])):
            emit(f"search-post-{n}.json",
                 json.dumps({"post": post,
                             "text": {str(i): texts[i] for i in ids if i < len(texts)}},
                            ensure_ascii=False, separators=(",", ":")))
            # ⚠️ 这一行**必须在循环里**。以前它被顶格写在循环外面，于是
            #    `shards` 永远只剩最后一个分片 —— 站点里 16 个 search-post-*.json
            #    全都生成了，但主索引只报了一个，nav-search 就只加载那一个：
            #    **全文搜索实际只搜得到最后一个分类（魔法）**。
            #    （2026-09-23 加第八轮的分页验收时撞出来的：内容一少、分片数为 0，
            #      这里还会直接 UnboundLocalError 把构建搞崩。）
            shards.append({"i": n, "name": top})
        # 主索引里只留 docs + tpost（+ shards），post 和 text 都在分片里
        main_idx = {k: v for k, v in idx.items() if k != "post"}
        main_idx["shards"] = shards
        # ⚠️ 打一个**构建戳**：nav-search 请求分片时会带上它（`search-post-N.json?v=…`）。
        #    没有它，浏览器/CDN 里上一版的分片会和这一版的主索引混用，
        #    doc 序号一错位，正文精确搜索就会给出"搜不到"的假结果（2026-09-23 实测）。
        main_idx["stamp"] = BUILD_STAMP
        emit("search-index.json",
             json.dumps(main_idx, ensure_ascii=False, separators=(",", ":")))

    # ---------- 侧栏各页（只有标题/结构变了才需要） ----------
    if full or metadata:
        prefix = str(site_cfg.get("storage_prefix") or "webhelp.")
        theme_default = (site_cfg.get("theme") or {}).get("default", "light")
        base_map = {"STORAGE_PREFIX": prefix, "DEFAULT_THEME": theme_default}

        pages = {
            "contents.htm": {**base_map, "TREE_JSON": js_json(tree)},
            "nav-index.htm": {**base_map, "INDEX_JSON": js_json(build_nav_index(real_items))},
            "nav-bookmarks.htm": {**base_map,
                                  "TITLES_JSON": js_json({it.url: it.title for it in real_items})},
            "nav-search.htm": dict(base_map),
        }
        for name, mapping in pages.items():
            text, left = load_tpl(name, mapping)
            if left:
                reports["templates"].append({"file": name, "unfilled": left})
            emit(name, text)

        # ---------- 外壳 ----------
        font = site_cfg.get("font") or {}
        features = site_cfg.get("features") or {}
        version = str(site_cfg.get("version") or "")
        # ---- SEO 头部（2026-10-06 第二十四轮）：验证 meta / 结构化数据 ----
        seo_cfg = site_cfg.get("seo") or {}
        _v = []
        if seo_cfg.get("baidu_verify"):
            _v.append(f'<meta name="baidu-site-verification" '
                      f'content="{html.escape(str(seo_cfg["baidu_verify"]), quote=True)}">')
        if seo_cfg.get("bing_verify"):
            _v.append(f'<meta name="msvalidate.01" '
                      f'content="{html.escape(str(seo_cfg["bing_verify"]), quote=True)}">')
        if seo_cfg.get("sogou_verify"):
            _v.append(f'<meta name="sogou_site_verification" '
                      f'content="{html.escape(str(seo_cfg["sogou_verify"]), quote=True)}">')
        verify_meta_html = "\n".join(_v)
        structured_json = json.dumps({
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": str(site_cfg.get("title", "")),
            "url": str(site_cfg.get("base_url") or "").rstrip("/") + "/",
            "inLanguage": "zh-CN",
            "description": str(site_cfg.get("description") or ""),
            "potentialAction": {
                "@type": "SearchAction",
                "target": str(site_cfg.get("base_url") or "").rstrip("/")
                          + "/?q={search_term_string}",
                "query-input": "required name=search_term_string",
            },
        }, ensure_ascii=False, indent=2)
        # `{date}` → 构建当天的 YYYYMMDD。site.yml 里写 "v{date}" 就永远显示今天，
        # 不用每次发布手改版本号（用户 2026-09-23：不要用 1.1.2，那是基本集的版本号）。
        if "{date}" in version:
            version = version.replace("{date}", datetime.now().strftime("%Y%m%d"))
        shell_cfg = {
            "title": site_cfg.get("title", "我的文本集合"),
            "version": version,
            "defaultPage": default_url.replace("topics/", ""),
            "navWidth": int(site_cfg.get("nav_width") or 285),
            "font": {
                "contentDefault": int(font.get("content_default", 20)),
                "contentMin": int(font.get("content_min", 14)),
                "contentMax": int(font.get("content_max", 48)),
                "uiDefault": int(font.get("ui_default", 16)),
                "uiMin": int(font.get("ui_min", 12)),
                "uiMax": int(font.get("ui_max", 24)),
            },
            "theme": {"default": theme_default},
            "features": {
                "search": features.get("search", True) is not False,
                "print": features.get("print", True) is not False,
                "indexTab": features.get("index_tab", True) is not False,
                "bookmarkTab": features.get("bookmark_tab", True) is not False,
                "edit": features.get("edit", False) is True,
            },
            "storagePrefix": prefix,
            "pageTitles": {it.url: it.title for it in items},
        }
        shell_map = {
            "TITLE": html.escape(str(site_cfg.get("title", "我的文本集合"))),
            "VERSION": html.escape(version),
            "VERSION_HIDDEN": "" if version else " hidden",
            "DESCRIPTION": html.escape(str(site_cfg.get("description") or
                                          site_cfg.get("title", ""))),
            "DEFAULT_THEME": theme_default,
            "STORAGE_PREFIX": prefix,
            "NAV_WIDTH": shell_cfg["navWidth"],
            "CONTENT_FONT": shell_cfg["font"]["contentDefault"],
            "CONTENT_MIN": shell_cfg["font"]["contentMin"],
            "CONTENT_MAX": shell_cfg["font"]["contentMax"],
            "UI_FONT": shell_cfg["font"]["uiDefault"],
            "UI_MIN": shell_cfg["font"]["uiMin"],
            "UI_MAX": shell_cfg["font"]["uiMax"],
            "CONFIG_JSON": js_json(shell_cfg),
            # --- SEO（2026-10-06 第二十四轮加）---
            "BASE_URL": html.escape(str(site_cfg.get("base_url") or "").rstrip("/"),
                                    quote=True),
            "KEYWORDS": html.escape(str(seo_cfg.get("keywords") or ""), quote=True),
            "VERIFY_META": verify_meta_html,
            "STRUCTURED_DATA": structured_json,
        }
        shell_text, left = load_tpl("shell.htm", shell_map)
        if left:
            reports["templates"].append({"file": "shell.htm", "unfilled": left})
        emit("index.htm", shell_text)
        emit("index.html", shell_text)

        # ---------- 无 JS 兜底页 ----------
        all_map = {"TITLE": html.escape(str(site_cfg.get("title", ""))),
                   "COUNT": n_leaves, "TREE_HTML": build_all_html(tree),
                   "BASE_URL": html.escape(str(site_cfg.get("base_url") or "").rstrip("/"))}
        all_text, left = load_tpl("all.htm", all_map)
        if left:
            reports["templates"].append({"file": "all.htm", "unfilled": left})
        emit("all.htm", all_text)

    # ---------- 清理陈旧文件（只在全量构建时做） ----------
    removed = 0
    if full:
        stale = [r for r in old_generated if r not in generated]
        for rel in stale:
            p = out_dir / rel
            try:
                if p.is_file():
                    p.unlink()
                    removed += 1
            except OSError:
                reports["warnings"].append(f"陈旧文件删不掉（一般无妨，可手动删）：{rel}")
        # ⚠️ 正文页一律是 .htm（见 TOPIC_EXT）。topics/ 下任何残留的 .html 都是
        #    历史遗留或编辑器测试的孤儿文件：留着不会有人点，但一旦被点到，
        #    Cloudflare Pages 就会用那条「308 + 乱码 Location」把人送进外壳。
        #    所以全量构建时**直接清掉**（site/index.html 不受影响，它不在 topics/ 下）。
        for p in sorted((out_dir / "topics").glob("*.html")):
            try:
                p.unlink()
                removed += 1
            except OSError:
                reports["warnings"].append(f"陈旧文件删不掉（一般无妨，可手动删）：topics/{p.name}")
        C.write_text(out_dir / BUILD_MANIFEST,
                     json.dumps({"at": now(), "files": sorted(generated)},
                                ensure_ascii=False, indent=1))
        # robots / sitemap / 404 跟构建走（扩展名一改就不会留下失效链接）
        # lastmod：条目源 md 的 mtime（内容真改过的那天），帮爬虫排优先级。
        # ⚠️ `it.path` 是**相对仓库根**的（C.rel(p)，形如 `content/xxx.md`），
        #    不是相对 content_dir —— 拼在 content_dir 后面会变成 content/content/…
        #    全部 stat 失败、lastmod 静默为空（2026-10-06 实测踩过）。
        lastmod_map = {}
        for it in items:
            if not it.path:
                continue
            try:
                mt = (C.ROOT / it.path).stat().st_mtime
            except OSError:
                continue
            lastmod_map["/" + it.url] = time.strftime("%Y-%m-%d", time.localtime(mt))
            lastmod_map[it.url] = lastmod_map["/" + it.url]
        seo_base, seo_n = emit_seo(out_dir, site_cfg, generated, lastmod_map)
        reports["seo"] = {"base_url": seo_base, "urls": seo_n}
        ikf = C.ROOT / "work/.secrets/indexnow-key.txt"
        reports["indexnow_key_file"] = (ikf.read_text(encoding="utf-8").strip() + ".txt"
                                        if ikf.exists() else "")

    # ---------- 报告 ----------
    elapsed = round(time.time() - t0, 2)
    reports.update({
        "content_dir": C.rel(content_dir), "site_dir": C.rel(out_dir),
        "items": len(items), "leaves_in_tree": n_leaves,
        "categories_used": sorted({it.category for it in items}),
        "default_page": default_url, "elapsed_sec": elapsed,
        "files": len(generated), "stale_removed": removed,
        "search_index_bytes": (out_dir / "search-index.json").stat().st_size,
    })
    if not quiet:
        (C.REPORT_DIR).mkdir(parents=True, exist_ok=True)
        (C.REPORT_DIR / "build-report.json").write_text(
            json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
        (C.REPORT_DIR / "broken-links.json").write_text(
            json.dumps(reports["broken_links"], ensure_ascii=False, indent=2), encoding="utf-8")
        (C.REPORT_DIR / "missing-files.json").write_text(
            json.dumps(reports["missing_files"], ensure_ascii=False, indent=2), encoding="utf-8")

        C.print_report("构建完成", [
            ("条目", len(items)),
            ("目录条目", n_leaves),
            ("默认首页", default_url or "（无内容）"),
            ("搜索索引", f"{reports['search_index_bytes'] / 1024:.1f} KB"),
            ("断链", len(reports["broken_links"])),
            ("缺图", len(reports["missing_files"])),
            ("耗时", f"{elapsed}s"),
            ("产物文件", f"{len(generated)} 个" + (f"（清理陈旧 {removed}）" if removed else "")),
            ("产物目录", C.rel(out_dir)),
        ])
        if reports["warnings"]:
            print("[警告]")
            for w in reports["warnings"][:12]:
                print(f"  ! {w}")
            if len(reports["warnings"]) > 12:
                print(f"  …… 另有 {len(reports['warnings']) - 12} 条，见 build-report.json")
        if reports["templates"]:
            print("[模板占位符未替换]")
            for t in reports["templates"]:
                print(f"  ! {t['file']}: {', '.join(t['unfilled'])}")
        if not items:
            print("\n提示：content/ 里还没有内容，站点是个空壳。")
            print("      先跑 extract.py → make_queue.py → （AI 处理）→ ingest.py，再来构建。\n")
        else:
            print(f"\n本地预览：{C.rel(out_dir)}\\index.htm")
            print(f"或运行：  $PY tools\\build_site.py --serve 8000\n")

    return items


def main() -> None:
    ap = argparse.ArgumentParser(description="content/ → site/ 构建器")
    ap.add_argument("--content", default=str(C.CONTENT_DIR))
    ap.add_argument("--out", default=str(C.SITE_DIR))
    ap.add_argument("--serve", type=int, default=0, help="构建后在本机端口起预览服务")
    ap.add_argument("--no-clean", action="store_true", help="不删除 site/ 里的旧文件")
    ap.add_argument("--only", default="",
                    help="只重渲染这些条目（逗号分隔 id）；供编辑器增量重建用")
    args = ap.parse_args()

    only_ids = {s.strip() for s in args.only.split(",") if s.strip()} or None
    items = run_build(Path(args.content).resolve(), Path(args.out).resolve(),
                      only_ids=only_ids, no_clean=args.no_clean)

    if args.serve:
        serve(Path(args.out).resolve(), args.serve)


def serve(directory: Path, port: int) -> None:
    import functools
    import http.server
    import socketserver

    handler = functools.partial(http.server.SimpleHTTPRequestHandler,
                                directory=str(directory))
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", port), handler) as httpd:
        print(f"预览服务已启动： http://127.0.0.1:{port}/index.htm")
        print("按 Ctrl+C 停止。\n")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n已停止预览服务。")


if __name__ == "__main__":
    main()
