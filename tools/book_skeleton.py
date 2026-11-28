#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
书签骨架生成器 —— 把「带书签的 PDF」直接变成站点目录树

适用场景：源文件本身就是一本结构完整的书（PDF 里带 outline / 书签）。
这时目录分级是现成的，**不需要 AI 去猜怎么分条**，照搬即可。

映射规则：
    书签 L1 → 篇（分类第二级）
    书签 L2 → 章（分类第三级；无子节的章自己变成一条正文）
    书签 L3 → 节 → 一条正文条目（叶子）
    书签 L4 → 小节
        · 若 L4 大多是单个字母（A–Z，PDF 的"字母跳转"书签），且该节跨页够多
          → **按字母切成多条**，标题形如「优势列表 A」，避免一节吞掉几十页
        · 否则若小节够多且该节跨页够多 → 该节升级为文件夹，小节成为条目
        · 其余情况 → 小节只记录进施工图，填充时作为正文内小标题

页码算法（重点，很容易算错）：
    每个节点的结束页 = max(自己的子树最大页, 下一个同级节点的起始页 - 1, 自己的起始页)
    若同级里**前面已有节点起始于同一页**（同一页上的并列小节/边栏），则只占该页。
    这样「优势列表」能正确拿到 p34–100，而不是被同一页上的边栏挤成 1 页。

产出：
    content/<顶层分类>/<篇>/<章>[/<节>]/<id>.md    正文条目（status: stub，正文留空）
    work/reports/skeleton-plan.json                施工图：每条对应哪几页、含哪些小节

用法：
  $PY tools\\book_skeleton.py --pdf "文本\\某书.pdf" --root 泛统基本集 --dry-run
  $PY tools\\book_skeleton.py --pdf "文本\\某书.pdf" --root 泛统基本集
  $PY tools\\book_skeleton.py --pdf "..." --root 泛统基本集 --split-threshold 12 --force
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

DEFAULT_SKIP = "目录,索引"
BOOK_SHORT_SUFFIXES = ("篇", "卷", "册", "部")
LETTER_RE = re.compile(r"^[A-Za-z]$")


# ---------------------------------------------------------------- 书签落点

def _hexstr_to_str(h: str) -> str:
    b = bytes.fromhex(re.sub(r"\s+", "", h.strip("<>")))
    try:
        return b.decode("utf-16-be")
    except UnicodeDecodeError:
        return b.decode("latin-1")


def parse_dest_names(doc) -> dict:
    """解析 PDF 的 /Names /Dests 名字树 → {目标名: (页对象xref, x_pdf, y_pdf)}。

    这本书的书签全是**命名目标**（/D 里是一个 UTF-16BE 名字字符串，而不是页引用），
    所以 get_toc() 拿不到落点。要真正定位，必须去名字树里查。
    """
    out: dict = {}
    names_xref = None
    k, v = doc.xref_get_key(doc.pdf_catalog(), "Names")
    if k == "xref":
        nx = int(v.split()[0])
        k2, v2 = doc.xref_get_key(nx, "Dests")
        if k2 == "xref":
            names_xref = int(v2.split()[0])
    if names_xref is None:
        return out

    pat = re.compile(r"(<[0-9A-Fa-f\s]+>)\s*\[\s*(\d+)\s+0\s+R\s*/XYZ\s+"
                     r"([-\d.]+)\s+([-\d.]+)")
    seen: set[int] = set()

    def walk(xref: int) -> None:
        if xref in seen:
            return
        seen.add(xref)
        obj = doc.xref_object(xref)
        for m in pat.finditer(obj):
            name = _hexstr_to_str(m.group(1)).lstrip("\ufeff")
            out[name] = (int(m.group(2)), float(m.group(3)), float(m.group(4)))
        if "/Kids" in obj:
            seg = obj.split("/Kids", 1)[1].split("]", 1)[0]
            for kk in re.findall(r"(\d+)\s+0\s+R", seg):
                walk(int(kk))

    walk(names_xref)
    return out


def bookmark_anchors(doc) -> tuple[list[tuple], dict]:
    """返回 (flat, anchors)。

    flat 仍是 (level, title, page) 三元组；anchors[i] 是第 i 条书签的精确落点
    {"page": 页号, "x": 左起, "y": 上起}（已转成 PyMuPDF 的左上原点坐标）。
    落点缺失时为 None —— 调用方要能容忍。
    """
    def fix(s: str) -> str:
        """get_toc 给的 nameddest 是「UTF-8 字节被当 latin-1 解」的乱码。"""
        if not s:
            return s
        try:
            return s.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return s

    dests = parse_dest_names(doc)
    ref2page = {doc.page_xref(i): i + 1 for i in range(doc.page_count)}
    toc = doc.get_toc(simple=False)

    def dest_text(nd: str) -> str:
        """目标名形如「<文件名>.indd:<锚点原文>:<编号>」，取出锚点原文。

        这段文字是 InDesign 里被链接的**实际文本**，比坐标可靠得多：
        「优势列表 K」的书签锚文本是「快感缺失」，正是该字母段的第一条。
        """
        parts = nd.rsplit(":", 2)
        if len(parts) >= 3:
            t = parts[-2].strip()
            return re.sub(r"\d+$", "", t).strip()
        return ""

    flat: list[tuple] = []
    anchors: dict[int, dict] = {}
    miss = 0
    for i, (lv, title, page, info) in enumerate(toc):
        title = str(title or "").strip()
        flat.append((int(lv), title, int(page)))
        nd = fix((info or {}).get("nameddest") or "").lstrip("\ufeff")
        pt = dests.get(nd)
        if pt:
            ref, ax, ay = pt
            pno = ref2page.get(ref)
            if pno:
                anchors[i] = {"page": pno, "x": round(ax, 1),
                              "y": round(doc[pno - 1].rect.height - ay, 1),
                              "text": dest_text(nd)}
                continue
        miss += 1
    print(f"[落点] {len(toc)} 条书签，{len(anchors)} 条解出精确坐标，{miss} 条缺失")
    return flat, anchors


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def book_short(name: str) -> str:
    n = str(name or "").strip()
    for s in BOOK_SHORT_SUFFIXES:
        if n.endswith(s):
            return n[:-1]
    return n


def book_name_from_title(title: str, fallback: str) -> str:
    t = str(title or "").strip()
    m = re.search(r"[（(]\s*([^）)]+?)\s*[）)]", t)
    inner = m.group(1).strip() if m else re.sub(r"[（(][^）)]*[）)]", "", t).strip()
    if inner and not inner.endswith(BOOK_SHORT_SUFFIXES):
        inner += "篇"
    return inner or fallback


# ---------------------------------------------------------------- 树与页码

class Node:
    __slots__ = ("lv", "title", "page", "idx", "children", "subtree_max", "end")

    def __init__(self, lv: int, title: str, page: int, idx: int):
        self.lv, self.title, self.page, self.idx = lv, title, page, idx
        self.children: list[Node] = []
        self.subtree_max = page
        self.end = page


def build_tree(flat: list[tuple[int, str, int]]) -> list[Node]:
    """按层级把扁平书签整理成树。"""
    roots: list[Node] = []
    stack: list[Node] = []
    for i, (lv, title, page) in enumerate(flat):
        node = Node(lv, title, page, i)
        while stack and stack[-1].lv >= lv:
            stack.pop()
        if stack:
            stack[-1].children.append(node)
        else:
            roots.append(node)
        stack.append(node)
    return roots


def calc_subtree_max(node: Node) -> int:
    m = node.page
    for c in node.children:
        m = max(m, calc_subtree_max(c))
    node.subtree_max = m
    return m


def assign_ends(node: Node, parent_end: int) -> None:
    """给每个子节点定结束页。

    关键：同一页上并列的多个小节（边栏、并列标题）**不构成页边界**。
    一组同页节点里，只有第一个（通常是该页的主标题）向后延伸，
    用它后面第一个"起始页严格更大"的兄弟节点来划界；其余各占该页一页。
    若误把同页兄弟当边界，它们之间的内容就会变成没人认领的空洞。
    """
    kids = node.children
    starts = [k.page for k in kids]
    for i, k in enumerate(kids):
        s = k.page
        if i > 0 and starts[i - 1] == s:
            end = s                                  # 同页并列 → 只占该页
        else:
            nxt = None
            for j in range(i + 1, len(kids)):
                if starts[j] > s:
                    nxt = starts[j]
                    break
            cand = [k.subtree_max, s, (nxt - 1) if nxt is not None else parent_end]
            end = max(cand)
        k.end = min(end, parent_end)
        assign_ends(k, k.end)


def prepare(flat: list[tuple[int, str, int]], doc_pages: int) -> list[Node]:
    roots = build_tree(flat)
    for r in roots:
        calc_subtree_max(r)
    for i, r in enumerate(roots):
        nxt = roots[i + 1].page - 1 if i + 1 < len(roots) else doc_pages
        r.end = min(max(r.subtree_max, nxt), doc_pages)
        assign_ends(r, r.end)
    return roots


# ---------------------------------------------------------------- 叶子规划

def plan_book(book: Node, root: str, skip: set[str], threshold: int,
              counter: list[int], anchors: dict | None = None
              ) -> tuple[list[dict], list[dict], list[str]]:
    """返回 (条目列表, 拆分说明, 被跳过的章名)。

    order 用**全局递增计数器**（沿 TOC 阅读顺序），而不是"章内序号"：
    目录树的文件夹顺序是由其下最小 order 推出来的，若用章内序号，
    两本书的章都从 10 开始就会打平，排序退化成按名称比较，
    "战役篇"会排到"角色篇"前面。全局序号天然等于阅读顺序。
    """
    items: list[dict] = []
    splits: list[dict] = []
    bname = book_name_from_title(book.title, "正文篇")
    short = book_short(bname)
    kept = [ch for ch in book.children if not any(s in ch.title for s in skip)]
    skipped = [ch.title for ch in book.children if ch not in kept]

    def take_order() -> int:
        counter[0] += 1
        return counter[0]

    def anch(node: Node) -> dict | None:
        return (anchors or {}).get(node.idx)

    for ci, ch in enumerate(kept, 1):
        sections = ch.children
        if not sections:
            items.append({
                "id": f"{short}{ci:02d}-{C.safe_filename(ch.title, 'untitled')[:40]}",
                "title": ch.title, "category": f"{root}/{bname}",
                "order": take_order(), "pages": [ch.page, ch.end],
                "chapter": "", "subs": [s.title for s in ch.children],
                "anchor": anch(ch),
            })
            continue

        # ⓪ 有分节的章也给自己一条"封面页"：章标题下、第一节之前的那段引言
        #    （例如第二章开头""优势"是你在心理、身体或社会方面…"）得有地方安身。
        #    ⚠️ category 必须写**章自己的路径**（root/bname/章名），不能写父路径。
        #    写成父路径会让同一篇下的 11 个章封面全落到「角色篇」这一个节点上，
        #    build_site 逐个覆盖只剩最后一个，其余章引言在树上点不到
        #    （实测 39 条孤儿，2026-09-19 修正）。
        items.append({
            "id": f"{short}{ci:02d}00-{C.safe_filename(ch.title, 'x')[:40]}",
            "title": ch.title, "category": f"{root}/{bname}/{ch.title}",
            "order": take_order(), "pages": [ch.page, ch.end],
            "chapter": "", "subs": [s.title for s in sections],
            "anchor": anch(ch), "node_page": True,
        })

        for si, sec in enumerate(sections, 1):
            cat = f"{root}/{bname}/{ch.title}"
            subs = sec.children
            letters = [s for s in subs if LETTER_RE.match(s.title.strip())]
            # 每章第一节的起始页回退到章首页，否则章首页（无书签的引言）会没人认领
            sec_start = ch.page if (si == 1 and sec.page > ch.page) else sec.page
            span = sec.end - sec.page + 1

            # ① 字母跳转书签 → 按字母切
            if len(letters) >= 5 and span >= threshold:
                splits.append({"section": sec.title, "mode": "字母",
                               "pieces": len(letters), "pages": [sec.page, sec.end]})
                for li, (node, nxt) in enumerate(zip(letters, letters[1:] + [None])):
                    start = sec_start if li == 0 else node.page
                    end = (nxt.page - 1) if nxt else sec.end
                    end = max(start, min(end, sec.end))
                    items.append({
                        "id": f"{short}{ci:02d}{si:02d}-{C.safe_filename(sec.title, 'x')[:24]} {node.title.strip()}",
                        "title": f"{sec.title} {node.title.strip()}",
                        "category": cat, "order": take_order(),
                        "pages": [start, end], "chapter": ch.title,
                        "anchor": anch(node),
                        "subs": [s.title for s in subs
                                 if node.page <= s.page <= end and not LETTER_RE.match(s.title.strip())],
                    })
                continue

            # ② 小节够多且跨页够多 → 节升级为文件夹，小节成条目
            if len(subs) >= 3 and span >= threshold:
                splits.append({"section": sec.title, "mode": "小节下沉",
                               "pieces": len(subs), "pages": [sec.page, sec.end]})
                # 节自己也留一条封面页（节标题下的引言、以及不属于任何小节的段落）
                # ⚠️ category 同样必须是**节自己的路径**（cat/节名），与它下面的小节一致。
                #    写成 cat（父路径）会让节封面去抢章文件夹的页面位。
                items.append({
                    "id": f"{short}{ci:02d}{si:02d}00-{C.safe_filename(sec.title, 'x')[:40]}",
                    "title": sec.title, "category": f"{cat}/{sec.title}",
                    "order": take_order(), "pages": [sec.page, sec.end],
                    "chapter": ch.title, "subs": [s.title for s in subs],
                    "anchor": anch(sec), "node_page": True,
                })
                for bi, (node, nxt) in enumerate(zip(subs, subs[1:] + [None])):
                    start = sec_start if bi == 0 else node.page
                    end = (nxt.page - 1) if nxt else sec.end
                    end = max(start, min(end, sec.end))
                    items.append({
                        "id": f"{short}{ci:02d}{si:02d}{bi + 1:02d}-{C.safe_filename(node.title, 'x')[:40]}",
                        "title": node.title,
                        "category": f"{cat}/{sec.title}", "order": take_order(),
                        "pages": [start, end], "chapter": ch.title, "subs": [],
                        "anchor": anch(node),
                    })
                continue

            # ③ 普通节 → 一条
            items.append({
                "id": f"{short}{ci:02d}{si:02d}-{C.safe_filename(sec.title, 'untitled')[:40]}",
                "title": sec.title, "category": cat, "order": take_order(),
                "pages": [sec_start, sec.end], "chapter": ch.title,
                "subs": [s.title for s in subs],
                "anchor": anch(sec),
            })
    return items, splits, skipped


# ---------------------------------------------------------------- 主流程

def main() -> None:
    ap = argparse.ArgumentParser(description="从 PDF 书签生成目录骨架")
    ap.add_argument("--pdf", required=True, help="源 PDF 路径")
    ap.add_argument("--root", required=True, help="顶层分类名，如 泛统基本集")
    ap.add_argument("--skip", default=DEFAULT_SKIP, help="要跳过的章名（逗号分隔，按包含匹配）")
    ap.add_argument("--split-threshold", type=int, default=10,
                    help="跨页达到该页数的节才考虑按字母/小节再拆（默认 10）")
    ap.add_argument("--content", default=str(C.CONTENT_DIR))
    ap.add_argument("--dry-run", action="store_true", help="只打印计划，不写文件")
    ap.add_argument("--force", action="store_true", help="已存在的条目也重建（会覆盖正文）")
    args = ap.parse_args()

    import pymupdf

    pdf = Path(args.pdf).resolve()
    if not pdf.exists():
        C.die(f"找不到 PDF：{pdf}")
    skip = {s.strip() for s in args.skip.split(",") if s.strip()}

    doc = pymupdf.open(str(pdf))
    doc_pages = doc.page_count
    if not doc.get_toc():
        C.die("这个 PDF 没有内置书签，请改用 extract.py + make_queue.py 的常规流程。")
    flat, anchors = bookmark_anchors(doc)
    doc.close()

    roots = prepare(flat, doc_pages)
    content_dir = Path(args.content).resolve()
    cats = C.load_categories()
    if args.root not in cats:
        print(f"[注意] 顶层分类「{args.root}」不在 categories.yml 里，构建时会被整棵跳过。")

    all_items: list[dict] = []
    all_splits: list[dict] = []
    counter = [0]
    for bk in roots:
        items, splits, skipped = plan_book(bk, args.root, skip, args.split_threshold,
                                           counter, anchors)
        bname = book_name_from_title(bk.title, "正文篇")
        print(f"\n【{bname}】p{bk.page}–{bk.end}　"
              f"{len([c for c in bk.children])} 章 → {len(items)} 条"
              + (f"　跳过：{', '.join(skipped)}" if skipped else ""))
        for s in splits:
            print(f"    · 拆分「{s['section']}」P{s['pages'][0]}-{s['pages'][1]}　"
                  f"→ {s['mode']} × {s['pieces']}")
        all_items += items
        all_splits += [{"book": bname, **s} for s in splits]

    # 覆盖检查
    existing = {}
    for p in content_dir.rglob("*.md"):
        if "_meta" in p.parts or p.name.startswith("_"):
            continue
        meta, _ = C.parse_front_matter(C.read_text(p))
        i = str((meta or {}).get("id") or "").strip()
        if i:
            existing[i] = p
    overwrite = [it for it in all_items if it["id"] in existing]

    covered: set[int] = set()
    for it in all_items:
        covered.update(range(it["pages"][0], it["pages"][1] + 1))
    total_span = sum(it["pages"][1] - it["pages"][0] + 1 for it in all_items)

    print(f"\n共 {len(all_items)} 条条目（拆分后）")
    print(f"页码覆盖 {len(covered)}/{doc_pages} 页，未覆盖 {doc_pages - len(covered)} 页"
          f"（封面、目录、索引、空白页等）")
    print(f"条目页数合计 {total_span} 页（含同页并列造成的少量重叠）")
    if overwrite:
        print(f"其中 {len(overwrite)} 条已存在"
              + ("，--force 会覆盖其正文" if args.force else "，将跳过"))

    if args.dry_run:
        print("\n[预演] 前 20 条：")
        for it in all_items[:20]:
            print(f"  {it['id']:<32} P{it['pages'][0]}-{it['pages'][1]:<5}{it['title'][:26]}")
        print("\n[预演] 被拆分的节：")
        for s in all_splits:
            print(f"  {s['book']}/{s['section']}  → {s['mode']} × {s['pieces']}")
        print("\n未写盘。去掉 --dry-run 即执行。")
        return

    created = skipped_n = 0
    for it in all_items:
        target_dir = content_dir.joinpath(*[C.safe_filename(s) for s in it["category"].split("/")])
        target = target_dir / f"{it['id']}.md"
        if target.exists() and not args.force:
            skipped_n += 1
            continue
        meta = {
            "id": it["id"], "title": it["title"], "title_source": "heading",
            "category": it["category"], "order": it["order"], "tags": [],
            "source": {"file": pdf.name, "key": C.rel(pdf), "pages": it["pages"]},
            "status": "stub",
            "notes": ("含小节：" + "、".join(it["subs"])) if it["subs"] else "",
        }
        if it.get("node_page"):
            meta["node_page"] = True
        C.write_text(target, C.dump_front_matter(meta, ""))
        created += 1

    plan = {
        "at": now(), "pdf": C.rel(pdf), "pdf_pages": doc_pages, "root": args.root,
        "skipped_chapters": sorted(skip), "splits": all_splits,
        "items": [{"id": it["id"], "title": it["title"], "category": it["category"],
                   "chapter": it["chapter"], "pages": it["pages"], "subs": it["subs"],
                   "order": it["order"], "anchor": it.get("anchor"),
                   "node_page": bool(it.get("node_page"))}
                  for it in all_items],
    }
    C.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (C.REPORT_DIR / "skeleton-plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    C.print_report("骨架生成完成", [
        ("新建条目", created),
        ("已存在跳过", skipped_n),
        ("按字母/小节拆分", len(all_splits)),
        ("施工图", C.rel(C.REPORT_DIR / "skeleton-plan.json")),
    ])


if __name__ == "__main__":
    main()
