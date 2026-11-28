#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""构建期自动互链：把正文里那些「指路的话」变成能点的站内链接。

用户 2026-09-23 的需求：
    「详见 / 参考 / 《xxx》pxxx 这种，最好是能自动超链接，点过去直接到那一页，
     并且有个返回按键……如果引用的内容暂时没有就不做。之后有了再补。」

三个关键决定：
  1. **只在构建期改渲染出来的 HTML，绝不写回 content/**。
     所以「以后有了再补」是自动成立的：下次构建时索引一变，链接自己就出现了。
     反过来如果写进 Markdown，就得跑一次全库改写，还容易和用户手写的链接打架。
  2. 只认**唯一**标题。全站重名的标题（比如一堆「概述」）一律不链 —— 链错比不链更糟。
  3. 匹配失败就原样不动。规则全部做成「宁可漏，不可错」。

索引里三类目标：
  · 基本集页码      `基本集第 123 页` / `基本集 p123` → 页码落在它 source.pages 区间里的那一条
  · 《书名》页码    `《基本集》p123` → 同上；《其它书》只在站内真有同名分级时才链
  · 标题            `详见 XXX` → 全站唯一的标题，且后面必须是标点/空格/结尾

用法（给 build_site 用）：
    import autolink
    autolink.prepare(items)                    # 每个构建周期一次
    autolink.linkify_soup(soup, item.url, reports)   # 每页一次
"""

from __future__ import annotations

import re

from bs4 import NavigableString, Tag

# ---------------------------------------------------------------- 正则

# 「基本集第 123 页」「基本集 p123」「基本集 P123」
_PAGE_RE = re.compile(r"基本集\s*(?:第\s*(\d{1,4})(?:\s*[-—~～]\s*\d{1,4})?\s*页|[pP]\s*(\d{1,4}))")

# 「《书名》第 123 页」「《书名》p123」
_BOOK_RE = re.compile(
    r"《([^》\n]{1,24})》\s*(?:第\s*(\d{1,4})(?:\s*[-—~～]\s*\d{1,4})?\s*页"
    r"|[pP]\s*(\d{1,4})(?:\s*[-—~～]\s*\d{1,4})?)"
)

# 书内页码（裸引用）：`(第30页)`、`（第144-146页）` 里的**第一个**页号。
#
# ⚠️⚠️ 2026-10-03：**默认关闭**（`BARE_PAGE_LEVELS = 0`），原因见下面的注释块。
#     保留代码是为了「以后数据够了能一键打开」，不是为了现在就用。
#
# 用户报的是 MA090101/MA090104「缺少超链接」，指的是这一类。实测结论：
#
#   · 这些页码确实是**本书自己的页码**（不是基本集的）—— 这一点成立，所以
#     `page_target_in()` 按 `source.pages` 在**同一个 source.file** 内查，方向是对的。
#   · `source.pages` 本身也基本可信（`work/probe_pages_trust.py`：36 本里 34 本
#     的「标题出现在声明页 ±1」命中率是 100%，只有基本集 79.6%）。
#   · **但页号只定位到「页」，而一页上常有好几个条目** —— 挑错邻居的错**在页面上看不出来**
#     （链接是通的，只是去错了页）。实测抽样：
#         引用「剑道(第175页)」      → 链到「边栏：什么是破防攻击？」（同页，但不是它）
#         引用「停止打击(第108页)」  → 链到「边栏：可选规则：部位攻击」
#         引用「意大利学派(第156页)」→ 链到「佯攻」
#   · 四种自动闸门都试过，**没有一个能把对的和错的分开**：
#         ① 标题相似度打分（lcs/重合字）→ 通过 12%，且把「仪式精通→边栏：能量储备」判成对
#         ② PDF 页文本含标题（精确页）  → 通过 55%
#         ③ PDF 页文本含标题（±1 页）   → 通过 73%，**仍有肉眼可见的错**（上面前两条）
#         ④ 链接词出现在目标页（±1）    → 只覆盖 9%，判据本身也取词不稳
#     → 全部落在「宁可漏、不可错」的**错**那一边，所以不启用。
#
# 数据与复现脚本（都在 work/，只读）：
#     probe_bare_pages.py    全库裸引用计数与可定位率
#     probe_pages_trust.py   每本书 source.pages 的可信度（--report 出报告）
#     probe_bare_pdfgate.py  闸门②③
#     probe_bare_verify.py   闸门①
#     probe_bare_term.py     闸门④
#     probe_bare_links.py    成链清单与抽样
# 报告：work/reports/书内页码互链.md 与 work/reports/pages可信度.md
#
# 若要重新评估：把下面改成 1 或 2，先跑 `work/probe_bare_pdfgate.py` 看通过率与样例，
# **抽样人工核对 ≥95% 才准上线**。
_BARE_PAGE_RE = re.compile(r"(?<![》\dPp])第\s*(\d{1,4})\s*页")

# 0 = 关闭（只统计、不链）；1 = 只认「本页自指 / 最窄唯一」；2 = 再放开区间包含与上下文打分。
BARE_PAGE_LEVELS = 0

_BARE_GUARD_BACK = 14
_BARE_QUAL = re.compile(r"(基本集|》|[pP]\s*\d{1,4})\s*$")


def _is_basic_set(src_key: str) -> bool:
    """是不是《泛统第四版基本集》那一套 PDF（只有它用「基本集第N页」这种全局页号）。"""
    k = (src_key or "").lower()
    return "4th_ver" in k or "基本集" in (src_key or "")


def _bare_page_ok(text: str, at: int) -> bool:
    """裸页码的两道护栏：① 前面有「基本集/》/pN」限定词 → 不是裸引用；② 落在 `《` 里 → 跳过。"""
    pre = text[max(0, at - _BARE_GUARD_BACK):at]
    if _BARE_QUAL.search(pre):
        return False
    if "《" in pre and "》" not in pre:
        return False
    return True

# 「详见 XXX」「参见 XXX」「参考 XXX」「见 XXX」
_SEE_RE = re.compile(r"(详见|参见|参考|见)")

# 标题后面必须跟这些字符（或到头了）才算匹配成功 —— 防「见优势」把「优势劣势」链走
_BOUNDARY = re.compile(
    r"[\s\u3000，。、；：！？…—·（）()《》〈〉「」『』【】\[\]{}<>\"'“”‘’,.!?;:／/\\|+*#\-–~]")
# 标题本身最长多少字（再长基本是句子，不是条目名）
_TITLE_MAX = 14

# 这些容器里的文字一律不碰（已经在链接里 / 是代码 / 是构建生成的脚注与翻页）
_SKIP_CLASSES = {"hb-ref", "topic-source", "topic-children", "topic-stub", "pager"}
_SKIP_TAGS = {"a", "code", "pre", "script", "style", "h1", "textarea"}


# ---------------------------------------------------------------- 索引

class RefIndex:
    """一次构建只建一次的查找表。"""

    def __init__(self, items) -> None:
        # page_spans 元素 = (起页, 止页, url, 标题, 源文件名)。
        # ⚠️ 第 5 项 `src_key` 是 2026-10-03 加的（书内页码互链要用它限定「同一本书」）。
        self.page_spans: list[tuple[int, int, str, str, str]] = []
        self.titles: dict[str, str] = {}
        self.book_cats: dict[str, str] = {}
        self._build(items)

    def _build(self, items) -> None:
        dup: set[str] = set()
        # 标题 → url（全站唯一才收）
        for it in items:
            t = str(getattr(it, "title", "") or "").strip()
            if not t or len(t) < 2 or len(t) > _TITLE_MAX:
                continue
            if t in self.titles:
                dup.add(t)
            else:
                self.titles[t] = it.url
        for t in dup:
            self.titles.pop(t, None)

        # 书名 → 同名顶级分级（站里真有这本书才链）
        for it in items:
            cat = str(getattr(it, "category", "") or "")
            if "/" in cat or not cat:
                continue
            if getattr(it, "node_page", False) and cat not in self.book_cats:
                self.book_cats[cat] = it.url

        # 书内子册别名：DF1 既有 155 处《功业》引用，指向新增的《功业（未人工校对）》
        for it in items:
            if (str(getattr(it, "category", "") or "") == "地城奇幻/功业（未人工校对）"
                    and getattr(it, "node_page", False)):
                self.book_cats.setdefault("功业", it.url)
                break

        # 页码区间 → 条目（source.pages 是 [起, 止]）
        for it in items:
            src = getattr(it, "source", None) or {}
            if not isinstance(src, dict):
                continue
            pages = src.get("pages")
            nums = _numbers(pages)
            if not nums:
                continue
            start, end = nums[0], (nums[1] if len(nums) > 1 else nums[0])
            if end < start:
                start, end = end, start
            # ⚠️ 2026-10-03：原来这里有一句
            #       if not category.startswith("泛统第四版基本集"): continue
            #    把页码索引**只限在基本集**。那是给「基本集第N页」用的（全书共用一套页号）。
            #    现在多了一类需求：`(第30页)` 这种**裸页码**，指的是**本书自己的页码**
            #    （全库 2556 处，实测武术 100% / 猎魔人 99% / 地城奇幻 96% 可定位）。
            #    所以索引收全部书，靠 `src_key`（source.file）区分是哪一本；
            #    基本集那条链的解析规则一个字没动（见 page_target）。
            src_key = str(src.get("file") or "")
            self.page_spans.append((start, end, it.url, str(getattr(it, "title", "")), src_key))
        # 区间窄的优先（= 最内层的条目），同宽时按 url 稳定排序
        self.page_spans.sort(key=lambda x: (x[1] - x[0], x[0], x[2]))

    def _best(self, top: list, context: str):
        """候选里挑一个：先并列度打分，分不出就返回 None（**宁可漏，不可错**）。"""
        ctx = _norm_ctx(context or "")
        if ctx:
            scored = []
            for start, end, url, title, _k in top:
                scored.append(((_lcs_len(ctx, title), _overlap_len(ctx, title)), url, title))
            best = max(s for s, _u, _t in scored)
            winners = [(u, t) for s, u, t in scored if s == best]
            if best[0] >= 2 and len(winners) == 1:
                return winners[0]
            if best[0] == 1 and best[1] >= 2 and len(winners) == 1:
                return winners[0]
        return None

    def page_target(self, n: int, context: str = ""):
        """页号 → (url, title)。区间最窄的优先；**并列时用邻近文本消歧**。

        ⚠️ 老版本直接按排序结果取第一条，排序键是 `(区间宽度, 起页, url)` ——
           并列时**按 url 字母序**定胜负，等于随机。实测：《基本集》第 120 页有
           **4 个宽度为 0 的条目**（劣势限制 / 隐藏劣势 / 劣势类型 / 心理类劣势的自控），
           于是「自控检定(基本集第120页)」被链到了 `角色0502-劣势限制`（用户 2026-09-24 报的）。
        现在的打分是两级：
           ① **最长公共子串**（「自控检定」×「心理类劣势的自控」=「自控」= 2）；
           ② 还是并列（比如「*乘以自我控制数」跟两个标题都只共一个「控」/「制」），
              就数**标题里有几个字在上下文里出现过**（去重、去掉「的」这类虚字）——
              「心理类劣势的自控」命中「自」「控」= 2，「劣势限制」命中「制」= 1，于是选前者。
        两级都还并列，才退回原来的顺序，保证行为可复现。
        全库 556 个页里只有 p120 / p569 存在这种并列，影响面很小。

        ⚠️ 2026-10-03：只认**基本集**（`泛统第四版基本集` 那两个分类）的条目。
           本函数是给「基本集第N页」用的，**行为不许变**；书内页码走 `page_target_in`。
        """
        hits = [x for x in self.page_spans
                if x[0] <= n <= x[1] and _is_basic_set(x[4])]
        if not hits:
            return None
        narrow = min(x[1] - x[0] for x in hits)
        top = [x for x in hits if x[1] - x[0] == narrow]
        if len(top) == 1:
            return top[0][2], top[0][3]
        got = self._best(top, context)
        return got if got else (top[0][2], top[0][3])

    def page_target_in(self, n: int, src_key: str, url: str, context: str = "",
                       levels: int = BARE_PAGE_LEVELS):
        """**书内页码**：页号 → (url, title)，限定在 `src_key`（source.file）这一本内。

        为什么必须限定在同一个源文件：页号在**书内**都常与邻居重叠
        （实测相邻条目页区间重叠：魔法 921 处、恐怖 269、基本集 155、武术 88），
        跨书更是毫无意义。所以候选先按 `src_key` 过滤。

        逐级降级，**任一级唯一就赢**（levels 控制最多用到第几级）：

          ① 候选里**本页自身**（url 相同）唯一 → 用它。实测 6 处，
             是「德鲁伊（第6页）」这种自指（源书里那一页就是它自己）。
          ② 最窄区间唯一 → 用它。实测 1652 处，是主力。
          ③ 最窄且多个 → 取**包含其余全部候选**的那一个（区间包含者）。实测 0 处，留作兜底。
          ④ 仍并列 → 交给 `_best` 的上下文打分。实测 487 处。
          ⑤ 分不出 → **不链**（返回 None），由调用方记进报告。

        `levels` 是收紧开关：抽样准确率不达标时把它设成 2，就只保留「唯一判定」的 ①②。
        """
        hits = [x for x in self.page_spans
                if x[0] <= n <= x[1] and x[4] == src_key]
        if not hits or levels < 1:
            return None

        # ① 本页自指
        own = [x for x in hits if x[2] == url]
        if len(own) == 1:
            return own[0][2], own[0][3]

        narrow = min(x[1] - x[0] for x in hits)
        top = [x for x in hits if x[1] - x[0] == narrow]
        # ② 最窄唯一
        if len(top) == 1:
            return top[0][2], top[0][3]
        if levels < 2:
            return None

        # ③ 区间包含者（唯一时）
        cont = [x for x in top
                if all(y[0] >= x[0] and y[1] <= x[1] for y in top)]
        if len(cont) == 1:
            return cont[0][2], cont[0][3]

        # ④ 上下文打分
        got = self._best(top, context)
        return got if got else None

    def title_target(self, text: str, start: int):
        """在 text[start:] 上找**最长**的、后面跟着边界字符的唯一标题。"""
        limit = min(_TITLE_MAX, len(text) - start)
        for ln in range(limit, 1, -1):
            cand = text[start:start + ln]
            url = self.titles.get(cand)
            if not url:
                continue
            after = text[start + ln:start + ln + 1]
            if after == "" or _BOUNDARY.match(after):
                return cand, url
        return None


def _lcs_len(a: str, b: str) -> int:
    """两个字符串的**最长公共子串**长度（不是子序列）。

    只用来给页号并列的候选条目打分，输入都很短（上下文 ≤20 字、标题 ≤20 字），
    直接 O(n·m) 动态规划就够，不必上后缀自动机。
    """
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    best = 0
    for ca in a:
        cur = [0] * (len(b) + 1)
        for j, cb in enumerate(b, 1):
            if ca == cb:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def _overlap_len(a: str, b: str) -> int:
    """标题 b 里有几个**不同的字**在上下文 a 里出现过（去掉「的」这类虚字）。

    用来打破「最长公共子串」的并列：`*乘以自我控制数` 跟
    `心理类劣势的自控`（自、控）和 `劣势限制`（制）的公共子串都只有 1 个字，
    但前者命中两个字，语义上也确实是自控规则那一页。
    """
    return len({c for c in b if c in a and c not in _STOP_CHARS})


_STOP_CHARS = frozenset("的之与和了是在有或为、，。；：（）()[]【】")

# 同义词归一：书里「自控检定」也写成「自制力数」「自我控制数」，
# 归一后才能和标题《心理类劣势的自控》对上（否则只共一个「控」字）。
_CTX_SYNONYMS = (("自我控制", "自控"), ("自制力", "自控"), ("自制", "自控"))


def _norm_ctx(s: str) -> str:
    for a, b in _CTX_SYNONYMS:
        s = s.replace(a, b)
    return s


def _numbers(value) -> list[int]:
    """source.pages 实际存的是 [起, 止] 这样的列表（也可能写成 'P12-18' 这种字符串）。"""
    if isinstance(value, (list, tuple)):
        out = []
        for v in value:
            try:
                out.append(int(v))
            except (TypeError, ValueError):
                pass
        return out
    if isinstance(value, str):
        return [int(x) for x in re.findall(r"\d+", value)]
    return []


_INDEX: RefIndex | None = None


def prepare(items) -> RefIndex:
    """构建开始时调一次，建好全站索引。"""
    global _INDEX
    _INDEX = RefIndex(items)
    return _INDEX


# ---------------------------------------------------------------- 替换

def _skip(node) -> bool:
    n = node
    while n is not None and getattr(n, "name", None) != "[document]":
        if isinstance(n, Tag):
            name = (n.name or "").lower()
            if name in _SKIP_TAGS:
                return True
            cls = n.get("class") or []
            if any(c in _SKIP_CLASSES for c in cls):
                return True
        n = n.parent
    return False


def split_text(text: str, current_url: str, stats: dict, src_key: str = "") -> list:
    """把一段纯文本切成 [('t', 原文, '', '') | ('a', 文字, href, title)]。

    `src_key` = 本页的 `source.file`，**只给书内页码（裸 `第N页`）用** ——
    它决定「第 30 页」该去哪本书里找。为空时裸页码一律不链。
    """
    parts: list = []
    buf: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        m = _PAGE_RE.search(text, i)
        m2 = _BOOK_RE.search(text, i)
        m3 = _SEE_RE.search(text, i)
        m4 = _BARE_PAGE_RE.search(text, i)
        cands = [x for x in (m, m2, m3, m4) if x]
        if not cands:
            # ⚠️ 一定要把剩下的尾巴收进 buf 再跳出：否则最后一个链接**之后**的文字
            #    会被整段吃掉（第一次自测就踩到了 —— 那等于静默删正文）。
            buf.append(text[i:])
            break
        # ⚠️ 并列时**带限定的优先**：`基本集第120页` 会同时命中 `_PAGE_RE`（at=0）与
        #    `_BARE_PAGE_RE`（at=3，因为它从「第」开始），若按 start 取最小就会落到
        #    `_PAGE_RE`（恰好对）；但 `《武术》第30页` 的 `_BOOK_RE` 在 0、裸引用在 4，
        #    也是带限定的靠前。真正的风险在**反过来**的情形，所以这里显式定优先级，
        #    不靠 start 大小碰运气。
        first = min(x.start() for x in cands)
        same = [x for x in cands if x.start() == first]
        hit = m4 if m4 in same and len(same) > 1 else same[0]
        at = hit.start()
        if at > i:
            buf.append(text[i:at])

        done = None
        if hit is m:
            num = int(m.group(1) or m.group(2))
            tgt = _INDEX.page_target(num, text[max(0, at - 20):at])
            if tgt and tgt[0] != current_url:
                done = (m.group(0), tgt[0], f"基本集第 {num} 页 → {tgt[1]}")
                stats["基本集页码"] = stats.get("基本集页码", 0) + 1
        elif hit is m2:
            book = m2.group(1).strip()
            num = int(m2.group(2) or m2.group(3))
            if book in ("基本集", "泛统第四版基本集", "泛统基本集"):
                tgt = _INDEX.page_target(num, text[max(0, at - 20):at])
                if tgt and tgt[0] != current_url:
                    done = (m2.group(0), tgt[0], f"《{book}》第 {num} 页 → {tgt[1]}")
                    stats["书名页码"] = stats.get("书名页码", 0) + 1
            else:
                url = _INDEX.book_cats.get(book)
                if url and url != current_url:
                    done = (m2.group(0), url, f"《{book}》")
                    stats["书名页码"] = stats.get("书名页码", 0) + 1
        elif hit is m4:
            # 书内页码（裸 `第N页`）：只在**同一本源书**里找，且要过两道护栏。
            # 解析不出就 `done` 保持 None → 走下面「原样保留」分支，一个字都不动。
            num = int(m4.group(1))
            if src_key and _bare_page_ok(text, at):
                tgt = _INDEX.page_target_in(num, src_key, current_url,
                                            text[max(0, at - 20):at])
                if tgt and tgt[0] != current_url:
                    done = (m4.group(0), tgt[0], f"第 {num} 页 → {tgt[1]}")
                    stats["书内页码"] = stats.get("书内页码", 0) + 1
            elif src_key:
                stats["书内页码-带限定跳过"] = stats.get("书内页码-带限定跳过", 0) + 1

        if done:
            parts.append(("t", "".join(buf), "", ""))
            buf = []
            parts.append(("a", done[0], done[1], done[2]))
            i = hit.end()
            continue

        if hit is m3:
            tgt = _INDEX.title_target(text, m3.end())
            if tgt and tgt[1] != current_url:
                verb = hit.group(1)
                # 把「见」和标题之间的空白也吃进去，链接文字只包标题本身
                gap = text[hit.end():hit.end() + 1]
                gap = gap if gap and gap.isspace() else ""
                parts.append(("t", "".join(buf + [verb + gap]), "", ""))
                buf = []
                parts.append(("a", tgt[0], tgt[1], f"{verb}{tgt[0]}"))
                stats["详见标题"] = stats.get("详见标题", 0) + 1
                i = hit.end() + len(gap) + len(tgt[0])
                continue

        # 匹配到触发器但解析不出目标 → 原样保留触发器，继续往后找
        buf.append(text[at:hit.end()])
        i = hit.end()

    if buf:
        parts.append(("t", "".join(buf), "", ""))
    return [p for p in parts if p[1]] if any(p[0] == "a" for p in parts) else []


def linkify_soup(soup, current_url: str, reports: dict | None = None,
                 src_key: str = "") -> int:
    """把 soup 里的「详见 / 页码」改成 <a class="hb-ref">。返回改了几处。

    `src_key` = 本页的 `source.file`。只有**书内页码（裸 `第N页`）**需要它
    （决定去哪个源文件里查页号）；不传就不链裸页码，其余行为不变。
    """
    if _INDEX is None:
        return 0
    stats = (reports or {}).setdefault("autolink", {}) if reports is not None else {}
    made = 0
    for node in list(soup.find_all(string=True)):
        if not isinstance(node, NavigableString) or not node.parent:
            continue
        text = str(node)
        if len(text) < 2:
            continue
        if _skip(node.parent):
            continue
        parts = split_text(text, current_url, stats, src_key)
        if not parts:
            continue
        ref = node
        for kind, chunk, href, title in parts:
            if kind == "t":
                ref.insert_before(NavigableString(chunk))
                continue
            a = soup.new_tag("a", href=href)
            a["class"] = "hb-ref"
            a["data-hbref"] = "1"
            if title:
                a["title"] = title
            a.string = chunk
            ref.insert_before(a)
            made += 1
        ref.extract()
    if reports is not None:
        reports["autolink"] = stats
    return made


# 自测：$PY -X utf8 tools\autolink.py
if __name__ == "__main__":
    from bs4 import BeautifulSoup

    class It:
        def __init__(self, **kw):
            self.__dict__.update(kw)

    items = [
        It(title="优势", url="topics/A.htm", category="泛统第四版基本集（角色）",
           node_page=False, source={"pages": [10, 12]}),
        It(title="劣势", url="topics/B.htm", category="泛统第四版基本集（角色）",
           node_page=False, source={"pages": [13, 15]}),
        It(title="武术", url="topics/C.htm", category="武术", node_page=True,
           source={"pages": [1, 2]}),
        It(title="概述", url="topics/D.htm", category="恐怖", node_page=False,
           source={"pages": [3, 3]}),
        It(title="概述", url="topics/E.htm", category="魔法", node_page=False,
           source={"pages": [4, 4]}),
    ]
    prepare(items)
    html = ("<p>详见优势。基本集第 11 页里也提过，见劣势（以及《武术》里的说法）。</p>"
            "<p>见概述 —— 重名的不该链。基本集第 999 页不存在，不动。</p>"
            "<p>已经在链接里的<a href=\"x.htm\">详见优势</a>不能再套一层。</p>")
    soup = BeautifulSoup(html, "html.parser")
    rep: dict = {}
    n = linkify_soup(soup, "topics/Z.htm", rep)
    print("替换处数:", n, rep)
    print(soup)
