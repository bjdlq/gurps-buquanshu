#!/usr/bin/env python3
"""文本体检：把「哪些条目有病」变成清单（只读，不改任何文件）。

用法：
    python tools/diag_text.py                 # 全库，写到 work/reports/text-diag.md
    python tools/diag_text.py --book 泛统基本集  # 只看一本书
    python tools/diag_text.py --samples 5      # 每类样例条数

检查项（都是「能自动发现、且有明确修法」的信号，不做主观润色判断）：
  A 软连字符断词       Direct-ion / Sen-se （PDF 换行产生的连字符）
  B 无谓换行           上一段没句末标点、下一段接着写（一句话被拆成两段）
  C 标题中英分两行      #### 绝对方向感 / *Absolute Direction*
  D 标题残留类型数字    360 度视野3 1  → 1异种 2心理 3生理 4社会 5超自然
  E 残句开头           正文第一段以续行字开头（面，/ 间中 / 的…）= 上一页内容串位
  F 空/极短条目        正文 < 30 字但 front matter 有页码范围（疑似丢内容）

输出：work/reports/text-diag.md（计数表 + 每类样例），控制台打摘要。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common as C  # noqa: E402

# ---------------------------------------------------------------- 判据

SOFT_HYPHEN = re.compile(r"[A-Za-z]{2,}-[a-z]{1,}")
# 真正的「句末」才算了结；顿号/逗号收尾说明这句被硬拆了，属于要合并的对象
END_PUNCT = re.compile(r"[。！？；：”」』）)\]\]}%…]\s*$")
TERMINAL = END_PUNCT
CJK = re.compile(r"[\u4e00-\u9fff]")
PURE_EN = re.compile(r"^\**\s*[A-Za-z0-9][A-Za-z0-9 ,.'’\-–—:;()/&+]*\**\s*$")
CSV_LIKE = re.compile(r"[A-Za-z],[A-Za-z]")
# 类型数字：行尾最多两个 1-5（可带 / 分隔），且前面不能是页码/序号之类的数字上下文
TYPE_TAIL = re.compile(r"(?<![0-9pP.．:：/\-])([1-5](?:\s*/\s*[1-5])?)\s*$")
TYPE_MAP = {"1": "异种", "2": "心理", "3": "生理", "4": "社会", "5": "超自然"}
TYPE_LINE = re.compile(r"^[\u4e00-\u9fff（）()·、A-Za-z0-9 .\-/]{1,40}$")
# 典型的「续行字」：句子被切断后，下一段头一个字常见是这些（挑不会起新句的）
CONT_CHARS = "面间了的又也就都能会要对与及或但"
# 明显是「小标题 / 标签行」的，不参与 B 判定
LABEL_ONLY = re.compile(r"^[^：:]{1,14}[：:]")
HEADING = re.compile(r"^\s{0,3}#{1,6}\s+\S")


def split_front(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    meta: dict[str, str] = {}
    for ln in parts[1].splitlines():
        if ":" in ln and not ln.startswith(" "):
            k, v = ln.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta, parts[2]


def paragraphs(body: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n{2,}", body) if p.strip()]


def scan(path: Path, book: str) -> dict[str, list[str]]:
    """返回 {检查项: [说明, ...]}"""
    meta, body = split_front(path.read_text(encoding="utf-8"))
    rel = f"{book}/{path.name}"
    hits: dict[str, list[str]] = defaultdict(list)
    paras = paragraphs(body)
    lines = body.splitlines()

    # A 软连字符（先把 HTML 片段摘掉，避免把 gbox-plain 这种类名当成断词）
    plain = re.sub(r"<[^>]*>", " ", body)
    for m in SOFT_HYPHEN.finditer(plain):
        s = max(0, m.start() - 22)
        hits["A"].append(f"{rel} · …{plain[s:m.end() + 18]}…".replace("\n", " "))

    # B 无谓换行：相邻两段之间，上一段没收尾且下一段不像新段落
    for i in range(len(paras) - 1):
        a, b = paras[i], paras[i + 1]
        if HEADING.match(a) or HEADING.match(b):
            continue
        if len(a) < 14 or LABEL_ONLY.match(a):
            continue                                  # 太短的、形如「类别：」的标签行不算
        if END_PUNCT.search(a):
            continue
        if CJK.search(b[:1]) and not LABEL_ONLY.match(b):
            hits["B"].append(f"{rel} · 「…{a[-20:]}」+「{b[:20]}…」")

    # C 标题中英分两行（中间允许空行）；本书英文原名一律渲染成 *English* 斜体，
    #   只认「标题 + 空行 + 整行斜体英文」，既能抓全，又自动排掉表头（Weapon / TL / 3）
    for m in re.finditer(r"(?m)^(#{1,6}[^\n]*[\u4e00-\u9fff][^\n]*)\n[ \t]*\n\*([^*\n]+)\*[ \t]*$", body):
        hits["C"].append(f"{rel} · {m.group(1).strip()[:34]} ⏎ *{m.group(2)[:28]}*")

    # D 行尾残留类型数字（1-5，可带 / 分隔）；只在「像标题的行」上认，
    #   排除「增加消耗1」「击杀打击2 和忍者工具2」这类数据行
    for ln in lines:
        s = ln.strip().lstrip("#").strip()
        if not s or not CJK.search(s) or "[" in s or ";" in s or ":" in s:
            continue
        if not TYPE_LINE.match(s):
            continue
        m = TYPE_TAIL.search(s)
        if not m:
            continue
        prev_ch = s[: m.start()].rstrip()[-1:] or ""
        if not re.match(r"[\u4e00-\u9fff）)]", prev_ch):
            continue
        if sum(ch.isdigit() for ch in s) != len(re.findall(r"[0-9]", m.group(1))):
            continue                                  # 行里还有别的数字 → 是数据行
        digits = sorted(set(re.findall(r"[1-5]", m.group(1))))
        hits["D"].append(f"{rel} · {s[:40]}  →  " + "・".join(TYPE_MAP[d] for d in digits))

    # G 图标丢失位置（原书类型图标被抽丢，正文里只剩「标记为。」这样的空位）
    for m in re.finditer(r"标记为([。，、\s])", body):
        hits["G"].append(f"{rel} · …{body[max(0, m.start() - 26):m.end() + 4]}…".replace("\n", " "))

    # E 残句开头：正文第一段没有句末标点就断了（上一页的内容串到这里，或本页开头被切走）
    if paras and not HEADING.match(paras[0]) and not paras[0].startswith("<"):
        p = paras[0]
        if len(p) >= 15 and not TERMINAL.search(p) and not LABEL_ONLY.match(p):
            hits["E"].append(f"{rel} · {p[:64]}")

    # F 空/极短但有页码
    pages = meta.get("pages", "")
    if pages.startswith("["):
        try:
            rng = json.loads(pages)
        except json.JSONDecodeError:
            rng = [0, 0]
        span = (rng[1] - rng[0] + 1) if len(rng) == 2 else 0
        if len(body.strip()) < 30 or (span >= 2 and len(body.strip()) < 60):
            hits["F"].append(f"{rel} · 正文 {len(body.strip())} 字 / 页 {rng}")

    return hits


def main() -> None:
    ap = argparse.ArgumentParser(description="文本体检（只读）")
    ap.add_argument("--book", default="", help="只体检某个顶层分类")
    ap.add_argument("--samples", type=int, default=8)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    root = C.CONTENT_DIR
    targets = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("_"))
    if args.book:
        targets = [p for p in targets if p.name == args.book]
    counts: Counter = Counter()
    per_book: dict[str, Counter] = defaultdict(Counter)
    # 每类每本书最多留 2 条样例，避免整份报告全是第一本书的例子
    buckets: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    n_items = 0

    for book_dir in targets:
        b = book_dir.name
        for f in sorted(book_dir.rglob("*.md")):
            n_items += 1
            hits = scan(f, b)
            for k, v in hits.items():
                counts[k] += 1
                per_book[b][k] += 1
                if len(buckets[k][b]) < 2:
                    buckets[k][b].extend(v[:2])

    titles = {
        "A": "软连字符断词（Direct-ion / Sen-se）",
        "B": "无谓换行（一句话被拆成两段）",
        "C": "标题中英分两行",
        "D": "行尾残留类型数字（1异种/2心理/3生理/4社会/5超自然）",
        "E": "残句开头（上一页内容串位）",
        "F": "空/极短条目但有页码（疑似丢内容）",
        "G": "图标丢失位（正文「标记为。」，无法还原只能补标题）",
    }
    books = [b.name for b in targets]

    out = [f"# 文本体检报告（{n_items} 条）", ""]
    out.append("| 检查项 | " + " | ".join(books) + " | 合计 |")
    out.append("|---|" + "---|" * len(books) + "---|")
    for k in "ABCDEFG":
        row = [str(per_book[b].get(k, 0)) if per_book[b].get(k, 0) else "·" for b in books]
        out.append(f"| {titles[k]} | " + " | ".join(row) + f" | **{counts.get(k, 0)}** |")
    out.append("")
    for k in "ABCDEFG":
        out.append(f"## {k} {titles[k]} —— {counts.get(k, 0)} 条")
        out.append("")
        for b in books:
            for s in buckets[k].get(b, [])[:2]:
                out.append(f"- {s}")
        out.append("")

    dst = Path(args.out) if args.out else (C.REPORT_DIR / "text-diag.md")
    dst.write_text("\n".join(out), encoding="utf-8")

    print(f"体检 {n_items} 条，报告：{dst}")
    for k in "ABCDEFG":
        print(f"  {k} {titles[k]:<40} {counts.get(k, 0):>6} 条")
    print()
    print("各书分布：")
    for b in books:
        c = per_book[b]
        tot = sum(c.get(k, 0) for k in "ABCDEFG")
        print("  %-16s %6d 条信号  " % (b, tot) +
              " ".join(f"{k}:{c.get(k, 0)}" for k in "ABCDEFG" if c.get(k, 0)))


if __name__ == "__main__":
    main()
