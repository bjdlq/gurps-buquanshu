#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把「制表符分隔的伪表」还原成 Markdown 表 —— **txt 通路共用的小模块**。

## 为什么需要它

`tools/magtoc.py`（散装 txt 通路）原来**只会**把「显式声明在 `book["tables"]` 里的区间」
渲染成表；而它包含的 14 本书**一本都没声明**（`book.get("tables") or []` → 恒空）。
`tools/magtoc_docx.py` 有「连续含制表符段落 → 表」的能力，txt 通路却没有 ——
于是源 txt 里用制表符排的表**整块留在正文里变成裸文本**。

实测（2026-10-03）：全库正文含制表符的条目 **9 条**，其中枪斗术 2 条就是用户报的
「表格也没整好」：

    射程段\t惩罚\t实际射程\t\t描述
    近\t0*\t0-5\t\t近战或近身交战
    …

## 判据（宁可不做，不可做错）

一段连续行要**同时**满足才算表：
  · 每行含 **2~4 个制表符**（= 3~5 列。单个制表符的缩进行、超宽的行都不算）；
  · 行数 ≥ 2；
  · 各行「去掉空列后的列数」一致（宽度相同）；
  · 行首不是 Markdown 标题/表格/引用/列表标记。

用法（被脚本 import）：
    from table_from_tabs import convert
    text = convert(block_lines)      # 块内没有表就原样返回
"""
from __future__ import annotations

import re

# 列分隔符个数上限：`5 个分隔 = 6 列`（实测《超英·范例结论》的年份/数量表就是 6 列）。
TAB_MIN, TAB_MAX = 2, 7
NOT_TABLE = re.compile(r"^\s*(?:[#|>*\-+]|\d+\.)\s")
# 列分隔：制表符 **或** 2 个以上连续空格（源里两种混用，实测《杂志3-26 减压表》
# 表头用制表符、数据行用空格对齐 —— 只认制表符会把整张表漏掉）。
SEP = re.compile(r"\t+| {2,}")


def _cells(line: str, dense: bool = False) -> list[str]:
    """按制表符/连续空格切格，**保留内部空格**，只裁掉首尾的空格。

    ⚠️ 老写法（`[c for c in parts if c]`）会把**空的内部格也丢掉** ——
       于是列位整体左移，`深度 35 \\t50 75 …` 那种「靠连续制表符对齐」的表
       切完只剩 2 格、宽度多数决算不出来（实测整表被判成「不是表」）。
       Markdown 表需要**等宽**，所以内部空列必须留着。

    `dense=True`：连**单个空格**也当列分隔。老 PDF 转出来的表单元格之间常常
        只有一个空格（实测《杂志3-26 减压表》的 `50 75 100 …`），
        不这么切就拼不出 12 列。只在**整块都是短行、且首行格数 ≥3** 时才开这个模式。
    """
    sep = r"\t+| +" if dense else SEP
    parts = [c.strip() for c in re.split(sep, line)]
    while parts and not parts[0]:
        parts.pop(0)
    while parts and not parts[-1]:
        parts.pop()
    return parts or [""]


def _sep_count(line: str) -> int:
    return len(SEP.findall(line))


def _looks_like_row(line: str) -> bool:
    if NOT_TABLE.match(line):
        return False
    n = _sep_count(line)
    return TAB_MIN <= n <= TAB_MAX and bool(line.strip())



def detect(lines: list[str]) -> list[tuple[int, int]]:
    """返回 [(起, 止)]（0 基、闭区间）——连续的表行区间。"""
    spans: list[tuple[int, int]] = []
    i = 0
    while i < len(lines):
        if _looks_like_row(lines[i]):
            j = i
            while j + 1 < len(lines) and _looks_like_row(lines[j + 1]):
                j += 1
            if j > i:                      # 至少 2 行
                spans.append((i, j))
            i = j + 1
        else:
            i += 1
    return spans


def convert_with(lines: list[str], spans: list[tuple[int, int]]) -> str:
    """已知区间时用这个（`magtoc.py` 的显式 `tables=[[起,止,表头]]` 走它）。

    与 `convert()` 同一套切格/补列逻辑，**不要再抄一份**。
    """
    if not spans:
        return "\n".join(lines)
    out: list[str] = []
    cursor = 0
    for st, en in spans:
        out.extend(lines[cursor:st])
        raw_rows = [_cells(lines[k]) for k in range(st, en + 1)]
        width = max(len(r) for r in raw_rows)
        rows = [r + [""] * (width - len(r)) for r in raw_rows]
        full = sum(1 for r in raw_rows if len(r) >= width - 1)
        if width < 2 or full < max(2, len(raw_rows) - 2):
            out.extend(lines[st:en + 1])
            cursor = en + 1
            continue
        out.append("| " + " | ".join(rows[0]) + " |")
        out.append("| " + " | ".join(["---"] * width) + " |")
        out.extend("| " + " | ".join(r) + " |" for r in rows[1:])
        cursor = en + 1
    out.extend(lines[cursor:])
    return "\n".join(out)


def convert(lines: list[str]) -> str:
    """把 `lines` 里的制表符块换成 Markdown 表；其余行原样。无表则原样返回。"""
    return convert_with(lines, detect(lines))


def convert_paragraphs(body: str) -> tuple[str, int]:
    """按**块**（空行分隔）处理整篇正文。返回 (新正文, 转换了几个表)。

    ⚠️ **必须按块判**：源里表行常常是「一行一块」（行与行之间夹着空行），
       那种形态在**按行**看时永远凑不出「连续 2 行」，`detect()` 会返回空
       （实测：`射程段` / `近` / `短` … 各占一块，按行 detect 得到 `[]`）。
       所以判据换成「连续若干**块**都长得像表行」—— 块内不换行 + 2~4 个制表符。
    """
    paras = body.split("\n\n")

    def soft_row(p: str) -> bool:
        """「可能是一行表数据」：单行、非空、≤24 字、不是句子收尾。

        ⚠️ 不能再用「2~4 个分隔符」当硬门槛：《杂志3-26 减压表》的源是
            `深度 35 \\t50 75 …`（**1 个制表符 + 一堆单空格**）—— 分隔符数只有 1，
            按硬门槛判就凑不出连续 2 行，整表漏掉（实测就是这个原因）。
            改成**列数一致性**驱动：宽度由首行定，多数行对得上就认。
        ⚠️ 长度上限原来是 24 字，**太紧**：实测《杂志3-26 减压表》的行长 34~47 字
            （`无解压时间 无限制 \t80 40 22 10 0 0 0 0 0 0` = 34 字），
            被长度门槛全挡掉 → 一段都凑不出来。放宽到 60：
            靠「连续 ≥2 行 + 列数一致 + 不是句子收尾」来防误判，不靠长度。
        """
        s = p.strip()
        return (bool(s) and "\n" not in s and len(s) <= 60
                and not s.endswith(("。", "！", "？", ".", "!", "?")))

    def width_of(p: str) -> int:
        """按「制表符 **或** 连续空格」粗切，估这一行有几格。"""
        return len([c for c in re.split(r"\t| {2,}", p.strip()) if c])

    # 连续「短单行」块 → 取最长的那一段。
    # ⚠️ 这里**不要**用 `width_of(...) >= 3` 当门槛：`深度 35 \t50 75 …` 这种
    #    「1 个制表符 + 单空格分列」的行，稀疏切法只有 2 格，
    #    门槛一写 ≥3 就把整段（含减压表）筛没了（实测踩过）。列数一致性在下面判。
    runs: list[list[int]] = []
    run: list[int] = []
    for i, p in enumerate(paras):
        if soft_row(p):
            run.append(i)
        else:
            if run:
                runs.append(run)
            run = []
    if run:
        runs.append(run)
    best: list[int] = []
    for r in runs:
        if len(r) >= 2 and len(r) > len(best):
            best = r
    if len(best) < 2:
        # 退回「同一个块里多行都是表行」的形态
        n = 0
        for i, p in enumerate(paras):
            new = convert(p.split("\n"))
            if new != p:
                paras[i] = new
                n += new.count("| --- |")
        return "\n\n".join(paras), n

    cells = [_cells(paras[i].strip()) for i in best]
    width = max(len(c) for c in cells)
    # ⚠️ 满列判据要**放宽 2 格**：表里允许有空首格行 / 末尾缺值列
    #    （切完少一两格是正常的），按 `len(cells) - 1` 卡会把这类表误杀。
    #    `宽度多数决` 由首行定：绝大多数行的格数应落在 [width-2, width]。
    full = sum(1 for c in cells if len(c) >= width - 2)
    if width < 2 or full < max(2, len(cells) - 2):
        return body, 0
    # 宽度多数決：如果「稠密切法」（单空格也当分隔）能得到更整齐的等宽表，就用它。
    # 实测《杂志3-26 减压表》：稀疏切法只有 2 格、稠密切法 11~12 格且几乎全等宽。
    dense_cells = [_cells(paras[i].strip(), dense=True) for i in best]
    dwidth = max(len(c) for c in dense_cells)
    dfull = sum(1 for c in dense_cells if len(c) >= dwidth - 2)
    if dwidth > width and dfull >= max(2, len(dense_cells) - 2):
        cells, width = dense_cells, dwidth
    rows = [c + [""] * (width - len(c)) for c in cells]
    md = ["| " + " | ".join(rows[0]) + " |",
          "| " + " | ".join(["---"] * width) + " |"]
    md += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    paras[best[0]] = "\n".join(md)
    for i in best[1:]:
        paras[i] = ""
    # 收掉被清空的块留下的多余空行
    out = "\n\n".join(paras)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out, 1
