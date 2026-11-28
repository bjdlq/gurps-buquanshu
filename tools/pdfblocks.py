# -*- coding: utf-8 -*-
"""双栏 / 带表格版式的 PDF **块级**读取工具。

## 为什么要单独一个模块
`audit_text.read_page()` 是按「行」聚类的通用读法，遇到下面三种版式就会出问题（都实测过）：
  1. **表格**：一行 = 一个块，块里三条 line 是「名称/点数/页码」三格 —— 按行读会得到
     「一行 = 一个单元格」，永远切不出表行；
  2. **首行缩进**：正文段首行缩进 21pt（x111 vs 正文 x90），x 聚类会把它当成**第三栏**，
     于是模板首行被排到整页最后（地城奇幻 11 个职业页就是这么串位的）；
  3. **块内混排**：一个块里既有折行的正文又有表格格，按 x 或按 y 单一排序都会拼错。

这个模块把第十六轮在地城奇幻上验证过的读法固化下来，供《太空船》《魔法》等复用。
**判据都是踩出来的，别「简化」**（每条都有实测反例写在注释里）。

## 口径
- `read_blocks(page, bottom)`：按 版心分栏 → 块内按 y → 得出**阅读序**的块；带 `size/font`。
- `read_rows(page, bottom)`：块级读取 + 识别**表格行**（块内 x 跨度大、且最后一格像页码 `B123`）。
- `merge_column_breaks(blocks)`：跨栏续排的两块接起来（一个段落从左栏末尾续到右栏开头）。

用法：
    from pdfblocks import read_blocks, read_rows, merge_column_breaks
    blocks = read_blocks(doc[pno - 1], bottom, split_x=200)
"""

from __future__ import annotations

import re

CONTENT_TOP = 25.0
PAGENO_RE = re.compile(r"^\s*[-–—]?\s*\d{1,3}\s*[-–—]?\s*$")
BIG_HEAD = 20.0          # 正文标题（SimHei 22pt 之类）
BOX_HEAD = 15.5          # 框标题（15.9pt）
CHAPTER_HEAD = 25.0      # 章标题（26.1pt）
SPLIT_X = 200.0          # 双栏书的分栏界（左栏 x≈90、右栏 x≈308）


def read_blocks(page, bottom: float, *, content_top: float = CONTENT_TOP,
                split_x: float = SPLIT_X, keep_pageno: bool = False) -> list[dict]:
    """把一页读成**阅读序**的块列表：[{text,x0,y0,size,font,page?}]。

    ⚠️ 分栏用**版心**（`x0 < split_x`）而不是 x 聚类：本书模板正文首行缩进 21pt，
       聚类会把缩进行当成第三栏（实测：`250 点 你是唯一真正学识渊博的探索者。牧师`
       被排到整页最后，11 个职业页全串位）。
    """
    out: list[dict] = []
    for blk in page.get_text("dict")["blocks"]:
        if blk.get("type") != 0:
            continue
        x0, y0, _x1, y1 = blk["bbox"]
        if y1 < content_top or y0 > bottom:
            continue
        txt = "".join(s["text"] for l in blk["lines"] for s in l["spans"]).strip()
        if not txt or (not keep_pageno and PAGENO_RE.match(txt)):
            continue
        sizes = [s["size"] for l in blk["lines"] for s in l["spans"] if s["text"].strip()]
        fonts = {s["font"] for l in blk["lines"] for s in l["spans"] if s["text"].strip()}
        out.append({"text": txt, "x0": round(x0), "y0": round(y0),
                    "size": round(max(sizes), 1) if sizes else 0.0,
                    "font": ",".join(sorted(fonts))})
    out.sort(key=lambda b: (0 if b["x0"] < split_x else 1, b["y0"]))
    return out


def merge_column_breaks(blocks: list[dict], *, terminal=r"[。！？：；”」』)）\]】…]\s*$") -> list[dict]:
    """把**跨栏续排**的两块接起来。

    双栏书里一个段落常常从某页左栏末尾续到同页右栏开头（实测：`…当邪` ＋ `恶需要打击的时候…`）。
    `tools/text_fix.py` 的 R1 刻意保守（要求上段以「的/了/，」这类虚词或标点收尾），
    接不了断在**实词中间**的情况 —— 而这里我们**知道**那是栏缝，可以放心接。
    """
    if not blocks:
        return blocks
    last_of_left: set[int] = set()
    for i, b in enumerate(blocks):
        nxt = blocks[i + 1] if i + 1 < len(blocks) else None
        if nxt and b.get("page") == nxt.get("page") and b["x0"] < SPLIT_X <= nxt["x0"]:
            last_of_left.add(i)
    out = [dict(blocks[0])]
    for i, b in enumerate(blocks[1:], start=1):
        prev = out[-1]
        if (i - 1) in last_of_left and not re.search(terminal, prev["text"].rstrip()):
            prev["text"] = prev["text"].rstrip() + b["text"].lstrip()
            continue
        out.append(dict(b))
    return out


def read_rows(page, bottom: float, *, content_top: float = CONTENT_TOP,
              split_x: float = SPLIT_X, page_re: re.Pattern | None = None) -> list[dict]:
    """块级读取 + **表格行**识别。

    返回的每项带 `cells`（块内按 y 排、必要时按 x 排的若干格）与 `is_row`。
    判据：块内有 ≥2 格、块内 **x 跨度 > 40**（表行的格在 x 上分得开；
    折行正文段各行的 x 差不多），且（给了 `page_re` 时）最后一格匹配它（如 `B123`）。

    ⚠️ 排序方式必须看块内 x 跨度：
       · 表行（x 90/185/253，y 差 1~2pt）→ **按 x 排**才是「名称→点数→页码」；
       · 折行段（首行缩进 111、续行 90，x 差 20）→ **按 y 排**才是阅读序。
       反过来排会让表行认不出来 / 折行段拼成乱码（两种都实测踩到）。
    """
    page_re = page_re or re.compile(r"^[A-Za-z]{0,3}\d{1,4}$")
    out: list[dict] = []
    for blk in page.get_text("dict")["blocks"]:
        if blk.get("type") != 0:
            continue
        y0 = blk["bbox"][1]
        if y0 < content_top or y0 > bottom:
            continue
        cells: list[tuple[float, float, str]] = []
        sizes: list[float] = []
        for l in blk["lines"]:
            txt = "".join(s["text"] for s in l["spans"]).strip()
            if not txt:
                continue
            cells.append((round(l["bbox"][1], 1), round(l["bbox"][0], 1), txt))
            sizes += [s["size"] for s in l["spans"] if s["text"].strip()]
        if not cells:
            continue
        spread = max(c[1] for c in cells) - min(c[1] for c in cells)
        is_row = len(cells) >= 2 and spread > 40
        if is_row:
            cells.sort(key=lambda c: (c[1], c[0]))
        else:
            cells.sort(key=lambda c: (c[0], c[1]))
        texts = [t for _y, _x, t in cells]
        out.append({"y0": round(blk["bbox"][1], 1), "x0": min(c[1] for c in cells),
                    "size": round(max(sizes), 1) if sizes else 0.0,
                    "cells": texts, "is_row": is_row,
                    "row_ok": bool(is_row and page_re.match(texts[-1].strip())),
                    "text": "".join(texts)})
    out.sort(key=lambda d: (0 if d["x0"] < split_x else 1, d["y0"]))
    return out


def md_table(header: list[str], rows: list[list[str]]) -> str:
    """拼 Markdown 表（列数取 header 的长度，缺格补空）。"""
    out = ["| " + " | ".join(header) + " |",
           "| " + " | ".join("---" for _ in header) + " |"]
    seen = set()
    for cs in rows:
        key = tuple(cs)
        if key in seen:
            continue
        seen.add(key)
        cs = list(cs) + [""] * (len(header) - len(cs))
        out.append("| " + " | ".join(cs[:len(header)]) + " |")
    return "\n".join(out)
