#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
猎魔人书签归一化 + 锚点合成 —— 把「没有命名目标」的 PDF 变成可切分的施工图

为什么需要这个工具（与《泛统基本集》的差别）：

  · 基本集的书签是 InDesign 的**命名目标**，/Names /Dests 里能查到
    「<文件名>.indd:<锚点原文>:<编号>」，锚点原文就是被链接的实际文字，
    book_skeleton.py 直接拿它当切分依据，非常准。
  · 猎魔人五本的 /Names /Dests **全是空的**（`<</Dests 4 0 R>>` 里是个空 /Names []），
    书签只有 (页, x, y)，没有原文。所以那套「锚文本匹配」完全失效。

本工具做的事：

  1. **书签层级归一化**。五本的层级起点不一致：
       · 书 1/2：L1 = 书名 / 介绍(简介) / 各章      → 去掉书名节点，章保持 L1
       · 书 4/5：L1 = 书名，章在 L2                  → 去掉 L1，整体上提一级
       · 书 3：完全没有书签                          → 按字号重建
     归一化后统一成 **L1 = 章、L2 = 节、L3 = 小节**，与基本集一致。

  2. **合成锚点**。对每条书签，把标题去掉空白后在**它标注的那一页**上找，
     找到就取该标题 span 的实际坐标 `{page, x, y, text}`，形态与
     book_skeleton.py 产出的 anchor 完全一致，可直接喂给 fill_from_pdf.py。
     实测命中率：书 1/2/5 = 100%、书 4 = 42/43。

  3. **书 3 按字号重建**（唯一没有书签的一本）。实测该书：
     22pt = 章标题、14.1pt = 节标题。据此扫出两级目录。

产出：每本一份 work/reports/hplan-<n>.json，格式对齐 skeleton-plan.json，
      额外带 pdf 字段指向自己的源文件（fill_from_pdf.py 的 --plan 可直接吃）。

用法：
  $PY tools\\hunternet_toc.py --list                    # 只打印五本的归一化结果
  $PY tools\\hunternet_toc.py                           # 全部处理并写施工图
  $PY tools\\hunternet_toc.py --book 3                  # 只处理第 3 本
  $PY tools\\hunternet_toc.py --book 3 --rebuild-toc    # 书 3 重建书签的候选清单
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

# ---------------------------------------------------------------- 配置

PDF_DIR = C.ROOT / "文本" / "GURPS猎魔人"

# 五本书的显式配置：顶层分类统一是「猎魔人」，下面按序号分文件夹。
# 不用 book_skeleton.book_name_from_title()——它会给标题硬加「篇」字，
# 产出「GURPS猎魔人1：  英雄篇」这种脏文件夹名。
BOOKS: list[dict] = [
    {"no": 1, "folder": "1 英雄",        "file": "GURPS猎魔人1 英雄1.1.pdf"},
    {"no": 2, "folder": "2 使命",        "file": "GURPS猎魔人2 使命.pdf"},
    {"no": 3, "folder": "3 敌人",        "file": "GURPS猎魔人3 敌人 1.1.pdf"},
    {"no": 4, "folder": "4 助手",        "file": "GURPS猎魔人4 助手.pdf"},
    {"no": 5, "folder": "5 应用异种学",  "file": "GURPS猎魔人5 应用异种学 1.2.pdf"},
]

ROOT_CATEGORY = "猎魔人"

# 书 3 靠字号识别标题（实测值）。中文 PDF 的章标题 22pt、节标题 14.1pt。
REBUILD_CHAPTER_SIZE = 22.0
REBUILD_SECTION_SIZE = 14.1
SIZE_TOL = 0.35

# 这些词是书籍本身的前置内容，归一化时当作「第一章」之前的独立章
FRONT_MATTER_WORDS = ("介绍", "简介", "引言", "前言", "写在前面")

CHAPTER_RE = re.compile(r"^第\s*[一二三四五六七八九十百零\d]+\s*[章節节]")


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def norm(s: str) -> str:
    """去掉所有空白并统一全角空格 —— 页面文字里标点/空格常与书签不一致。"""
    return re.sub(r"[\s\u3000]+", "", str(s or ""))


def loose(s: str) -> str:
    """比 norm 更宽松：连标点一起去掉。用于「战斗！」这类带标点的标题。"""
    return re.sub(r"[\s\u3000！!？?，,。.、：:；;·…—\-—‘’“”\"'（）()\[\]【】]+", "", str(s or ""))


# 书签标题尾部的「点数」「页码引用」剥离 —— 实现放在 common.py，三个工具共用
# （hunternet_toc / weirdtoc / fill_from_pdf）。这里保留同名别名，老调用点不动。
strip_bookmark_suffix = C.strip_bookmark_suffix


# ---------------------------------------------------------------- 标题定位（合成锚点）

def locate_title(page, title: str) -> dict | None:
    """在页面上找出标题的实际位置 → {x, y, text}。

    猎魔人 4/5 的标题是**中英混排**：中文标题与英文缩写印在同一个 span 里
    （「引言INTRODUCTION」「如何使用这本书HOW TO USE THIS BOOK」），
    而书签只给中文那半。所以不能要求整段相等，得按**前缀**匹配。

    由紧到松四级：
      1) span 文字以标题开头（最可靠，覆盖中英混排）
      2) 多个相邻 span 拼起来以标题开头（标题被拆开的情况）
      3) 去掉标点后再比前缀（标题里带「！」「，」等，页面可能不同）
    返回最靠上、最靠左的出现位置，符合阅读顺序。
    """
    key = norm(title)
    if not key:
        return None

    spans: list[dict] = []
    for b in page.get_text("dict")["blocks"]:
        if b.get("type") != 0:
            continue
        for line in b["lines"]:
            for s in line["spans"]:
                t = s.get("text") or ""
                if not t.strip():
                    continue
                spans.append({"x": s["bbox"][0], "y": s["bbox"][1],
                              "size": s["size"], "text": t, "key": norm(t),
                              "loose": loose(t)})

    lkey = loose(title)
    hits: list[dict] = []

    # 1) 单 span 前缀
    hits = [s for s in spans if s["key"].startswith(key)]
    # 2) 相邻 span 拼接前缀
    if not hits:
        for i in range(len(spans)):
            acc = ""
            for j in range(i, min(i + 8, len(spans))):
                acc += spans[j]["key"]
                if acc.startswith(key):
                    hits.append(spans[i])
                    break
                if not key.startswith(acc) and len(acc) > len(key):
                    break
    # 3) 忽略标点后再比
    if not hits and lkey:
        hits = [s for s in spans if s["loose"].startswith(lkey)]
    # 4) 剥掉尾部「N点 / 见p.Bxx」再比（怪诞的书签带点数尾巴，页面上这些另起一行印）。
    #    ⚠️ 只作为**最后一级兜底**，前面的步骤命中就返回，保证猎魔人不回归。
    if not hits:
        s2 = strip_bookmark_suffix(title)
        k2 = norm(s2)
        if k2 and k2 != key:
            hits = [s for s in spans if s["key"].startswith(k2)]
            if not hits:
                l2 = loose(s2)
                if l2:
                    hits = [s for s in spans if s["loose"].startswith(l2)]
    if not hits:
        return None

    if PREFER_SHORT_TITLE:
        hits.sort(key=lambda s: (len(s["key"]), round(s["y"]), round(s["x"])))
    else:
        hits.sort(key=lambda s: (round(s["y"]), round(s["x"])))
    best = hits[0]
    return {"x": round(best["x"], 1), "y": round(best["y"], 1), "text": best["text"].strip()}


# 书签标题是短词时（「武器」），同一页可能既有真标题 span（「武器」），
# 又有**恰好以它开头的正文段**（《武术》p338 边栏箱内正文首句
# 「武器不是在真空中进化的。它们被优化…」）——按「最靠上」挑会挑中正文段，
# 于是该条目的切分点被吸进正文中间、整段边栏正文归了它。
# 置 True 时改为**优先取最短的命中**（标题 span 通常就等于标题本身），位置只做次判据。
# 默认 False = 历史行为（猎魔人/怪诞/地城奇幻零回归）。
PREFER_SHORT_TITLE = False


def synth_anchors(doc, flat: list[tuple[int, str, int]]) -> tuple[list[dict], int]:
    """给每条书签补出 {page, x, y, text}。返回 (anchors, 未命中数)。

    ⚠️ flat 必须是**归一化之后**的列表 —— 归一化会删掉书名节点、整体上提层级，
    若先合成锚点再归一化，下标就会错位（书 4/5 曾因此命中率掉到 1/42）。

    书签页码偶尔会差一页（书 4 的「硬汉」书签标 p20、实际标题在 p19），
    所以在本页找不到时**往前后各探一页**，探到就用真实页码。
    """
    anchors: list[dict] = []
    miss = 0
    for _lv, title, page in flat:
        got = None
        used_page = page
        for cand in (page, page - 1, page + 1):
            if not (1 <= cand <= doc.page_count):
                continue
            got = locate_title(doc[cand - 1], title)
            if got:
                used_page = cand
                break
        if got:
            anchors.append({"page": used_page, "x": got["x"], "y": got["y"],
                            "text": got["text"]})
        else:
            # 定位不到就退回「该页顶部」，至少保证页码正确（fill_from_pdf 会吸附最近块）
            anchors.append({"page": page, "x": 0.0, "y": 0.0, "text": title})
            miss += 1
    return anchors, miss


# ---------------------------------------------------------------- 书签归一化

# 原书里这几处英文是排版时打错的，展示时修掉（第三本第五章「恶徒人类」的英文副标题）。
# ⚠️ 只能用于**展示**，不能用于锚点查找——PDF 原文就是错拼，改了反而搜不到。
TITLE_FIXES = {
    "ROUGE": "ROGUE",
}


def strip_english(t: str) -> str:
    """把中英混排标题里的英文副标题剥掉，只留中文（用于最终展示）。

    原书（尤其第三本《敌人》）的标题是「中文 + 英文」双语的，而且英文因为丢空格
    黏成一串（「第一章不死生物THE UNDEAD」「幽灵能力Ghostly Abilities」）。
    本站是中文站，正文按中文呈现，标题里挂一串英文很难看，所以：
      - 标题里**有中文**时：截到英文开始处，只留中文；
      - 标题里**没有中文**（纯英文的章节）时：原样保留。

    ⚠️ 判据要收紧，否则会误伤「标题本来就带英文词」的情况：
       「使用 GURPS 动作片」不能变成「使用」，「魔法 vs 技术魔法」不能变成「魔法」，
       「更高 TL」不能变成「更高」。
    规则：只有**英文部分的体量不小于中文部分**时，才认定它是副标题。
    ⚠️ 必须在**锚点合成之后**调用：锚点靠标题原文去 PDF 里搜。
    """
    s = re.sub(r"\s+", " ", str(t or "")).strip()
    has_cjk = bool(re.search(r"[\u4e00-\u9fff]", s))
    if not has_cjk:
        return s
    # 找「中→英」边界：最后一个中文字符的位置之后，再吞掉紧跟的**收尾标点**。
    # ⚠️ 不能直接切在最后一个中文字符后面：`法学(恶魔) Law (Demonic)` 的切点会
    # 落在 `恶魔` 之后、`)` 之前，输出「法学(恶魔」这种缺半边的残句。
    # 也不能一路吞所有标点：那样 `中文 · English` 会把间隔号也吞掉，问题不大，
    # 但 `中文-English` 连字符是英文侧的一部分，吞掉无妨。真正要保的是**成对收尾括号**。
    cjk = [i for i, ch in enumerate(s) if "\u4e00" <= ch <= "\u9fff"]
    if not cjk:
        return s
    cut = cjk[-1] + 1
    # 往后吞掉紧贴的收尾括号（可能连续多个，如 `）)`），再吞空格
    while cut < len(s) and s[cut] in ")]）】}」』”'’":
        cut += 1
    tail = s[cut:]
    if not re.search(r"[A-Za-z]", tail):
        return s
    # 尾巴里还有中文 → 英文夹在中文中间（「使用 GURPS 动作片」），不是副标题
    if re.search(r"[\u4e00-\u9fff]", tail):
        return s
    # 英文部分太短也不像副标题（「更高 TL」的 TL 只有 2 个字母）
    if len(re.findall(r"[A-Za-z]", tail)) < 4:
        return s
    head = s[:cut].strip(" 　")
    return head or s


def tidy_title(t: str) -> str:
    """把「中英混排」标题收拾成人看的样子（**用于锚点查找，不修错字**）。

    重建出来的标题是「第一章不死生物THEUNDEAD」——中文与英文因为丢空格黏在一起。
    这里在「中→英」的边界插一个空格：第一章不死生物 THE UNDEAD
    已在书签里、本来就分好的标题不动。
    """
    s = re.sub(r"\s+", " ", str(t or "")).strip()
    # 中文（含全角标点）后面紧跟 ASCII 字母 → 补空格
    s = re.sub(r"([\u4e00-\u9fff）)】])([A-Za-z])", r"\1 \2", s)
    # ASCII 字母后面紧跟中文 → 补空格
    s = re.sub(r"([A-Za-z])([\u4e00-\u9fff（(【])", r"\1 \2", s)
    # 英文单词之间因丢空格黏连的（全大写词），交给下面这步：太长的连续大写串不拆
    return re.sub(r"\s+", " ", s).strip()


def apply_title_fixes(t: str) -> str:
    """原书排版错字的展示级修正（锚点合成之后才能用）。"""
    s = t
    for bad, good in TITLE_FIXES.items():
        s = re.sub(rf"\b{bad}\b", good, s)
    return s


def rebuild_toc_by_size(doc, verbose: bool = False) -> list[tuple[int, str, int]]:
    """给没有书签的 PDF 按字号重建两级目录（L1 = 章、L2 = 节）。

    两个坑：
      1. 标题是中英混排且**被拆成多个 span**（「第一章不死生物THE」+「UNDEAD」），
         逐 span 收集会把一个标题拆成好几条。所以按 **y 坐标把同一行的 span 合并**。
      2. 正文里的强调字也可能命中字号，所以要求合并后的行**足够短**（标题不会很长）。
    """
    out: list[tuple[int, str, int]] = []
    for pno in range(doc.page_count):
        page = doc[pno]
        # 先按 (block, line) 收集成行，记录每行的字号
        rows: list[dict] = []
        for b in page.get_text("dict")["blocks"]:
            if b.get("type") != 0:
                continue
            for line in b["lines"]:
                text = ""
                sz = 0.0
                for s in line["spans"]:
                    t = s.get("text") or ""
                    if t.strip():
                        text += t
                        sz = max(sz, s["size"])
                text = re.sub(r"\s+", " ", text).strip()
                if not text:
                    continue
                rows.append({"text": text, "size": sz,
                             "x": line["bbox"][0], "y": line["bbox"][1]})

        for r in rows:
            # 标题都很短（最长约 30 字），超过就不像标题
            if len(norm(r["text"])) > 34:
                continue
            if abs(r["size"] - REBUILD_CHAPTER_SIZE) <= SIZE_TOL:
                out.append((1, tidy_title(r["text"]), pno + 1))
            elif abs(r["size"] - REBUILD_SECTION_SIZE) <= SIZE_TOL:
                out.append((2, tidy_title(r["text"]), pno + 1))

    # 去掉重复（页眉页脚可能重复出现）
    seen: set[tuple[str, int]] = set()
    dedup: list[tuple[int, str, int]] = []
    for lv, t, p in out:
        k = (norm(t), p)
        if k in seen:
            continue
        seen.add(k)
        dedup.append((lv, t, p))
    if verbose:
        print(f"    [重建] 按字号扫出 {len(dedup)} 条候选")
    return dedup


def normalize_toc(flat: list[tuple[int, str, int]]) -> list[tuple[int, str, int]]:
    """把层级起点不一的书签统一成 L1=章 / L2=节 / L3=小节。

    两种情况：
      · 书名在 L1，章也在 L1（书 1/2）→ 删掉书名节点，其余不动。
      · 书名在 L1，章在 L2（书 4/5）→ 删掉书名节点，其余整体上提一级。
    判据：看除第一个 L1 之外，还有没有别的 L1。没有 → 说明章在 L2。
    """
    if not flat:
        return []

    first_lv = flat[0][0]
    rest_l1 = [t for lv, t, _ in flat[1:] if lv == first_lv]

    if rest_l1:
        # 书名与章同级 → 只删书名节点
        body = [x for x in flat if x[1] and norm(x[1]) != norm(flat[0][1])]
        out = body
    else:
        # 书名独占 L1，其余全部上提一级
        out = [(max(1, lv - 1), t, p) for lv, t, p in flat[1:]]

    # 顶层必须是 L1：若第一项还是 L2+，说明书名节点也在 L1 之外，整体上提
    if out:
        base = min(lv for lv, _, _ in out)
        if base > 1:
            out = [(lv - base + 1, t, p) for lv, t, p in out]
    return out


def promote_front_matter(flat: list[tuple[int, str, int]]) -> list[tuple[int, str, int]]:
    """标题收尾：去掉多余空格、整理中英混排。

    「介绍 / 简介 / 引言」这类前置内容归一化后本来就是 L1，会自然成为一个独立章。
    """
    out = []
    for lv, t, p in flat:
        out.append((lv, tidy_title(t), p))
    return out


# ---------------------------------------------------------------- 章 / 节结束页

def assign_end_pages(flat: list[tuple[int, str, int]], doc_pages: int) -> list[dict]:
    """给每个节点算「结束页」，规则完全对齐 book_skeleton.assign_ends。

    三个要点（踩过坑）：
      1. 同级的**下一个**节点起始页 - 1 是天然边界。
      2. 但同页并列的兄弟不构成边界 —— 比如「角色」和「战役类型」都从 p13 开始，
         若把 p13 判给「战役类型」，那「角色」下辖的「巫师」(也在 p13) 就没爹了，
         会错误地挂到「战役类型」底下（书 5 实测）。
      3. 结束页**绝不能小于自己子树的最大页**，否则子孙会被挤出父节点。
    """
    entries: list[dict] = []
    for i, (lv, t, p) in enumerate(flat):
        entries.append({"idx": i, "level": lv, "title": t, "page": p, "end": p,
                        "subtree_max": p})
    n = len(entries)

    # 1) 子树最大页（往上冒泡）
    for i in range(n - 1, -1, -1):
        m = entries[i]["page"]
        for j in range(i + 1, n):
            if entries[j]["level"] <= entries[i]["level"]:
                break
            m = max(m, entries[j]["subtree_max"])
        entries[i]["subtree_max"] = m

    # 2) 逐个定结束页
    for i, e in enumerate(entries):
        # 往后找第一个「层级不比自己深」的节点当边界
        nxt = None
        for j in range(i + 1, n):
            if entries[j]["level"] <= e["level"]:
                nxt = entries[j]
                break

        if nxt is not None and nxt["page"] == e["page"] and nxt["level"] == e["level"]:
            # 同页并列的兄弟：只占该页，但至少覆盖到自己的子树
            end = max(e["page"], e["subtree_max"])
        else:
            # 正常情况：一直到边界页的前一页
            end = (nxt["page"] - 1) if nxt is not None else doc_pages
            end = max(end, e["subtree_max"], e["page"])

        e["end"] = min(end, doc_pages)
    return entries


# ---------------------------------------------------------------- 生成施工图条目

def group_children(entries: list[dict]) -> list[dict]:
    """把扁平的层级列表整成树：每个节点带 children。

    ⚠️ 归属必须按**层级嵌套**判定，不能靠页码区间重叠去反查：
    书 5 的「角色」和「战役类型」都起始于 p13，按页码反查会把 p13 上的
    「巫师」错挂到「战役类型」下面。按下标走一遍层级栈才是唯一正确的做法。
    """
    roots: list[dict] = []
    stack: list[dict] = []
    for e in entries:
        node = {**e, "children": []}
        while stack and stack[-1]["level"] >= node["level"]:
            stack.pop()
        if stack:
            stack[-1]["children"].append(node)
        else:
            roots.append(node)
        stack.append(node)
    return roots


def make_items(entries: list[dict], anchors: list[dict], book: dict) -> list[dict]:
    """把「章/节/小节」三级结构摊平成站点条目。

    与 book_skeleton.plan_book 对齐的规则：
      · 每个章给一条封面页（node_page）：章标题下、第一节之前的那段引言有地方安身。
      · 节下挂的小节够多 → 节升级为文件夹，节自己也留一条封面页。
      · 否则节就是一条普通正文。
    """
    folder = book["folder"]
    short = f"猎{book['no']}"          # id 前缀，如 猎1
    items: list[dict] = []
    counter = [0]

    # 标题统一清洗（**锚点已合成完毕**，此处只影响展示）：
    # 先修原书错字，再剥掉英文副标题。必须在建 id / category / 父子路径之前做，
    # 否则短 id 与目录名对不上。
    def _clean(t: str) -> str:
        return strip_english(apply_title_fixes(t))

    for e in entries:
        e["title"] = _clean(e["title"])
        for c in e.get("children") or []:
            c["title"] = _clean(c["title"])
            for g in c.get("children") or []:
                g["title"] = _clean(g["title"])

    def take_order() -> int:
        counter[0] += 1
        return counter[0]

    def sec_start_of(ch: dict, si: int, sec: dict) -> int:
        """每章第一节的起始页回退到章首页，否则章首那段引言没人认领。"""
        return ch["page"] if (si == 1 and sec["page"] > ch["page"]) else sec["page"]

    for ci, ch in enumerate(group_children(entries), 1):
        ch_title = ch["title"]
        cat = f"{ROOT_CATEGORY}/{folder}/{ch_title}"
        sections = ch["children"]

        if not sections:
            items.append({
                "id": f"{short}{ci:02d}-{C.safe_filename(ch_title, 'x')[:40]}",
                "title": ch_title, "category": f"{ROOT_CATEGORY}/{folder}",
                "order": take_order(), "pages": [ch["page"], ch["end"]],
                "chapter": "", "subs": [], "anchor": anchors[ch["idx"]],
            })
            continue

        # 章封面页
        # ⚠️ category 必须是**章自己的路径**（cat），不能是 f"{ROOT_CATEGORY}/{folder}"。
        #    写父路径会让同一册下的所有章封面落到「1 英雄」这一个节点上互相覆盖，
        #    只剩最后一个能点到，其余章引言成为树上点不到的孤儿（2026-09-19 修正）。
        items.append({
            "id": f"{short}{ci:02d}00-{C.safe_filename(ch_title, 'x')[:40]}",
            "title": ch_title, "category": cat,
            "order": take_order(), "pages": [ch["page"], ch["end"]],
            "chapter": "", "subs": [s["title"] for s in sections],
            "anchor": anchors[ch["idx"]], "node_page": True,
        })

        for si, sec in enumerate(sections, 1):
            sec_title = sec["title"]
            subs = sec["children"]

            # 小节够多 → 节升级为文件夹
            if len(subs) >= 3:
                # 节标题与它第一个小节同页 → 节标题就印在小节上方、中间没有引言。
                # 另一种同样没有引言的情况：节标题的锚点落在页面底部（y 很大），
                # 下面直接翻页到第一个小节（实测「模板」的锚点在 P12 y=594，
                # 而 P12 整页都是上一节的边栏框）。这两种都不生成封面页，
                # 节直接作为文件夹，省掉一条永远填不上的空条目。
                a = anchors[sec["idx"]] or {}
                bottom_title = a.get("page") == sec["page"] and (a.get("y") or 0) > 470
                same_page = subs[0]["page"] == sec["page"]
                if not (same_page or bottom_title):
                    items.append({
                        "id": f"{short}{ci:02d}{si:02d}00-{C.safe_filename(sec_title, 'x')[:40]}",
                        "title": sec_title, "category": f"{cat}/{sec_title}",
                        "order": take_order(), "pages": [sec["page"], sec["end"]],
                        "chapter": ch_title, "subs": [s["title"] for s in subs],
                        "anchor": anchors[sec["idx"]], "node_page": True,
                    })
                for bi, sub in enumerate(subs, 1):
                    items.append({
                        "id": f"{short}{ci:02d}{si:02d}{bi:02d}-{C.safe_filename(sub['title'], 'x')[:40]}",
                        "title": sub["title"], "category": f"{cat}/{sec_title}",
                        "order": take_order(), "pages": [sub["page"], sub["end"]],
                        "chapter": ch_title, "subs": [],
                        "anchor": anchors[sub["idx"]],
                    })
                continue

            items.append({
                "id": f"{short}{ci:02d}{si:02d}-{C.safe_filename(sec_title, 'x')[:40]}",
                "title": sec_title, "category": cat,
                "order": take_order(), "pages": [sec_start_of(ch, si, sec), sec["end"]],
                "chapter": ch_title, "subs": [s["title"] for s in subs],
                "anchor": anchors[sec["idx"]],
            })
    return items


def write_stubs(plan: dict, force: bool = False) -> tuple[int, int]:
    """把施工图里的条目落成 content/ 下的 stub 骨架。

    与 book_skeleton.py 写盘的那段保持一致（同一套 front matter 字段），
    差别只是本工具的分类名是显式给定的（「猎魔人/1 英雄」），不从书名猜。
    """
    created = skipped = 0
    content_dir = C.CONTENT_DIR
    for it in plan["items"]:
        target_dir = content_dir.joinpath(
            *[C.safe_filename(s) for s in it["category"].split("/")])
        target = target_dir / f"{it['id']}.md"
        if target.exists() and not force:
            skipped += 1
            continue
        meta = {
            "id": it["id"], "title": it["title"], "title_source": "heading",
            "category": it["category"], "order": it["order"], "tags": [],
            "source": {"file": Path(plan["pdf"]).name, "key": plan["pdf"],
                       "pages": it["pages"]},
            "status": "stub",
            "notes": ("含小节：" + "、".join(it["subs"])) if it.get("subs") else "",
        }
        if it.get("node_page"):
            meta["node_page"] = True
        C.write_text(target, C.dump_front_matter(meta, ""))
        created += 1
    return created, skipped


# ---------------------------------------------------------------- 主流程

def process(book: dict, dry: bool = True) -> dict | None:
    import pymupdf

    pdf = PDF_DIR / book["file"]
    if not pdf.exists():
        C.die(f"找不到 PDF：{pdf}")

    doc = pymupdf.open(str(pdf))
    pages = doc.page_count
    raw_toc = doc.get_toc()

    print(f"\n【{book['folder']}】{book['file']}　{pages} 页　原始书签 {len(raw_toc)} 条")

    flat = [(int(lv), str(t).strip(), int(p)) for lv, t, p in raw_toc]
    if not flat:
        flat = rebuild_toc_by_size(doc)
        if not flat:
            doc.close()
            print("    [跳过] 既没书签，按字号也没扫出标题。")
            return None

    normed = promote_front_matter(normalize_toc(flat))
    print(f"    归一化后 {len(normed)} 条："
          f"章 {sum(1 for lv, _, _ in normed if lv == 1)}、"
          f"节 {sum(1 for lv, _, _ in normed if lv == 2)}、"
          f"小节 {sum(1 for lv, _, _ in normed if lv == 3)}")

    anchors, miss = synth_anchors(doc, normed)
    print(f"    锚点合成：命中 {len(normed) - miss}/{len(normed)}"
          + (f"　未命中：{', '.join(t for (_, t, _), a in zip(normed, anchors) if a['text'] == t and a['y'] == 0.0)[:80]}" if miss else ""))
    doc.close()

    entries = assign_end_pages(normed, pages)
    items = make_items(entries, anchors, book)

    covered = set()
    for it in items:
        covered.update(range(it["pages"][0], it["pages"][1] + 1))
    print(f"    → {len(items)} 条条目，页码覆盖 {len(covered)}/{pages}")

    plan = {
        "at": now(), "book": book["folder"], "root": ROOT_CATEGORY,
        "pdf": C.rel(pdf), "pdf_pages": pages,
        "items": items,
    }
    if not dry:
        C.REPORT_DIR.mkdir(parents=True, exist_ok=True)
        out = C.REPORT_DIR / f"hplan-{book['no']}.json"
        out.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"    施工图 → {C.rel(out)}")
    return plan


def main() -> None:
    ap = argparse.ArgumentParser(description="猎魔人书签归一化 + 锚点合成")
    ap.add_argument("--book", type=int, default=0, help="只处理某本（1-5），默认全部")
    ap.add_argument("--list", action="store_true", help="只打印，不写施工图/骨架")
    ap.add_argument("--write", action="store_true", help="写施工图 + 生成 content/ 骨架")
    ap.add_argument("--force", action="store_true", help="已存在的条目也重写（会覆盖正文）")
    ap.add_argument("--rebuild-toc", action="store_true",
                    help="打印按字号重建的书签候选清单（配合 --book 3 用）")
    args = ap.parse_args()

    books = [b for b in BOOKS if not args.book or b["no"] == args.book]
    if not books:
        C.die(f"没有第 {args.book} 本（可选 1-5）。")

    if args.rebuild_toc:
        import pymupdf
        for b in books:
            doc = pymupdf.open(str(PDF_DIR / b["file"]))
            print(f"\n=== 第 {b['no']} 本 按字号重建候选 ===")
            for lv, t, p in rebuild_toc_by_size(doc):
                print(f"  {'  ' if lv == 2 else ''}{'章' if lv == 1 else '节'}  p{p:<4} {t}")
            doc.close()
        return

    plans = [p for p in (process(b, dry=not args.write) for b in books) if p]
    total = sum(len(p["items"]) for p in plans)

    if args.write:
        made = skipped = 0
        for p in plans:
            c, s = write_stubs(p, force=args.force)
            made += c
            skipped += s
        C.print_report("猎魔人骨架生成完成", [
            ("处理册数", len(plans)),
            ("条目合计", total),
            ("新建条目", made),
            ("已存在跳过", skipped),
            ("施工图", "work/reports/hplan-1..5.json"),
        ])
    else:
        C.print_report("猎魔人勘察完成", [
            ("处理册数", len(plans)),
            ("条目合计", total),
            ("施工图", "（未写盘，加 --write 才落盘）"),
        ])


if __name__ == "__main__":
    main()
