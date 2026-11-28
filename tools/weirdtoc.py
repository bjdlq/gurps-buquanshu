#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
《怪诞》(The Weird) 书签归一化 + 锚点合成 —— 生成可切分的施工图

与《猎魔人》(hunternet_toc.py) 的差别：

  · 猎魔人五本的 dest 里**没有坐标**，只能靠标题反查拿到 y；
    《怪诞》是 Word 导出的 PDF，书签是**直接目标**（kind=1），
    带精确的 `to = Point(x, y)`，x/y 都能直接当锚点用。
  · 猎魔人层级只有 3 级（章/节/小节），《怪诞》有 **5 级**
    （章 → 节 → 小节 → 条目 → 子条目），本工具按**任意深度**建树。
  · 书签标题常带尾部页码引用/点数（「发明奇才 Gadgeteer 见pp. B56-57」
    「自动机 Automata 7点」），页面上这些是**另起一行**印的，
    所以要先 `strip_bookmark_suffix` 再反查，命中率从 82% 抬到 98%。

产出：work/reports/weird-plan.json（格式对齐 skeleton-plan.json，可直接喂给
      fill_from_pdf.py 的 --plan）+ content/怪诞/ 下的 stub 骨架。

用法：
  $PY tools\\weirdtoc.py                 # 预演：打印层数与锚点命中率
  $PY tools\\weirdtoc.py --write         # 写施工图 + 生成 content/怪诞/ 骨架
  $PY tools\\weirdtoc.py --write --force # 覆盖已存在的 stub
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C          # noqa: E402
import hunternet_toc as H   # noqa: E402  复用 norm/loose/locate_title/锚点与层级逻辑

# ---------------------------------------------------------------- 配置

PDF_PATH = C.ROOT / "文本" / "GURPS_怪诞.pdf"
ROOT_CATEGORY = "怪诞"
ID_PREFIX = "怪"

# 书名节点（L1 上除了章节之外的前两行），归一化时删掉。
BOOK_TITLE_NODES = ("怪诞", "The Weird")

PLAN_FILE = C.REPORT_DIR / "weird-plan.json"


# ---------------------------------------------------------------- 书签读取

def read_bookmarks(doc) -> tuple[list[tuple[int, str, int]], list[dict]]:
    """读书签。返回 ([(level, title, page)], [dest 坐标])。

    《怪诞》的书签是**直接目标**，`dest` 里带 page(0基) 与 to=Point(x, y)，
    这是猎魔人没有的便利——反查失败时可以直接拿 y 吸附。
    """
    toc = doc.get_toc(simple=False)
    flat: list[tuple[int, str, int]] = []
    dests: list[dict] = []
    for t in toc:
        lv, title, page = t[0], str(t[1] or "").strip(), int(t[2])
        d = t[3] if len(t) > 3 and isinstance(t[3], dict) else {}
        to = d.get("to")
        dests.append({
            "page": int(d.get("page", page - 1)) + 1,     # 统一成 1 基页
            "x": float(getattr(to, "x", 0.0) or 0.0),
            "y": float(getattr(to, "y", 0.0) or 0.0),
        })
        flat.append((lv, title, page))
    return flat, dests


def normalize(flat: list[tuple[int, str, int]]) -> list[tuple[int, str, int]]:
    """删书名节点，并把最顶层压到 L1。层级**深度保持原样**（本书有 5 级）。"""
    drop = {H.norm(t) for t in BOOK_TITLE_NODES}
    out = [(lv, t, p) for lv, t, p in flat if H.norm(t) not in drop]
    if not out:
        return []
    base = min(lv for lv, _, _ in out)
    if base > 1:
        out = [(lv - base + 1, t, p) for lv, t, p in out]
    return out


def synth_anchors(doc, flat: list[tuple[int, str, int]],
                  dests: list[dict]) -> tuple[list[dict], int, list[str]]:
    """补出 {page, x, y, text}。

    三级策略：
      1) `locate_title` 在本页/前后一页找到标题 span → 用它（有原文，最可靠，
         fill_from_pdf 的 anchor_cut 会优先按锚点原文切）。
      2) 找不到 → 退回书签自带的 dest 坐标（本书有精确 y），text 留空，
         anchor_cut 会用「吸附最近块」兜底。
    返回 (anchors, 未命中数, 未命中标题表)。
    """
    anchors: list[dict] = []
    miss: list[str] = []
    for i, (_lv, title, page) in enumerate(flat):
        got = None
        used_page = page
        # 先用完整标题，再试剥掉尾部页码/点数——页面上那截是另起一行印的。
        for probe_title in (title, H.strip_bookmark_suffix(title)):
            if not probe_title:
                continue
            for cand in (page, page - 1, page + 1):
                if not (1 <= cand <= doc.page_count):
                    continue
                got = H.locate_title(doc[cand - 1], probe_title)
                if got:
                    used_page = cand
                    break
            if got:
                break
        if got:
            anchors.append({"page": used_page, "x": got["x"], "y": got["y"],
                            "text": got["text"]})
        else:
            d = dests[i] if i < len(dests) else {"page": page, "x": 0.0, "y": 0.0}
            anchors.append({"page": d["page"], "x": d["x"], "y": d["y"], "text": ""})
            miss.append(title)
    return anchors, len(miss), miss


# ---------------------------------------------------------------- 正文区下边界

def detect_content_bottom(doc) -> float:
    """估正文区的下边界 y。

    `fill_from_pdf.CONTENT_BOTTOM` 默认 730，那是《泛统基本集》的页脚位置
    （页码印在 y≈759、眉在 y≈775）。《怪诞》是 Word 导出、**没有页脚**，
    版心一直排到 y≈768——按 730 切会把每页页底那两行吃掉
    （实测「目标」perk 的描述、以及多处段落尾句整段丢失）。

    判据：取全书所有文字 span 的下沿最大值，再加 10pt 余量，上限留在
    页高 − 30（绝不越过页面底边）。
    """
    H = doc[0].rect.height
    maxy = 0.0
    for pno in range(doc.page_count):
        for b in doc[pno].get_text("dict")["blocks"]:
            if b.get("type") != 0:
                continue
            for l in b["lines"]:
                for s in l["spans"]:
                    if s["text"].strip():
                        maxy = max(maxy, float(s["bbox"][3]))
    return round(min(H - 30.0, maxy + 10.0), 1)


# ---------------------------------------------------------------- 字号阈值

def detect_sizes(doc) -> tuple[float, float]:
    """按**全文字符数分布**估出 (正文基准字号, 子标题最小字号)。

    为什么不能沿用 fill_from_pdf 的默认值：`HEAD_SIZE = 11.4` 是照《泛统基本集》
    定的（那儿正文 10.56、子标题 ≥11.4）。《怪诞》的正文分两档——主栏 10.6 和
    **缩进块 12.0（11359 字，占 17%）**，真正的标题是 14/16/22/36。
    沿用 11.4 会把 12pt 的缩进正文整句当成小标题（实测「你可以像其他人一样受伤，
    但如果你做了Will 检定…」这类句子被渲染成 `###`）。

    判据：占全文字符数 ≥10% 的尺寸算"正文档"，取其中最大的；子标题阈值取
    「正文档最大」与「比它大的最小尺寸」的中点。
    """
    from collections import Counter
    hist: Counter[float] = Counter()
    for pno in range(doc.page_count):
        for b in doc[pno].get_text("dict")["blocks"]:
            if b.get("type") != 0:
                continue
            for l in b["lines"]:
                for s in l["spans"]:
                    t = (s.get("text") or "").strip()
                    if t:
                        hist[round(float(s["size"]), 1)] += len(t)
    if not hist:
        return 10.6, 11.4
    total = sum(hist.values())
    sizes = sorted(hist)
    body_max = max(sz for sz in sizes if hist[sz] >= total * 0.10)
    above = [sz for sz in sizes if sz > body_max + 0.05]
    head = round((body_max + above[0]) / 2, 2) if above else round(body_max + 1.2, 2)
    return body_max, head


# ---------------------------------------------------------------- 标题清洗

def clean_display(t: str) -> str:
    """展示用标题：先剥尾部「N点 / 见p.Bxx」，再剥英文副标题。

    ⚠️ 必须在**锚点合成之后**调用——锚点靠标题原文去页面上搜。
    """
    return H.strip_english(H.apply_title_fixes(H.strip_bookmark_suffix(t))).strip()


# ---------------------------------------------------------------- 建条目

def build_items(roots: list[dict], anchors: list[dict],
                pdf_rel: str, doc_pages: int) -> tuple[list[dict], int]:
    """把任意深度的树摊平成站点条目。

    分类规则（**与 book_skeleton / hunternet_toc 修正后一致**）：

      · 有子节点的节点 = 文件夹。它自己的**封面页** category = 它自己的完整路径
        （父路径 + 自己的标题），这样 build_site 正好把它挂到该文件夹节点上。
      · 叶子节点的 category = **父节点的完整路径**，于是它是父文件夹里的一个条目。

    ⚠️ 别把封面页的 category 写成父路径——那会让同一父节点下的多个封面互相覆盖，
      只剩最后一个能点到（基本集/猎魔人曾因此丢了 39 条章引言）。
    """
    items: list[dict] = []
    counter = [0]

    def take() -> int:
        counter[0] += 1
        return counter[0]

    def walk(node: dict, parent_path: str, idx_path: list[int], folder: str):
        title = clean_display(node["title"])
        if not title:
            title = str(node["title"]).strip()
        kids = node.get("children") or []
        my_path = f"{parent_path}/{title}" if parent_path else title
        short = ID_PREFIX + "".join(f"{i:02d}" for i in idx_path)
        anchor = anchors[node["idx"]]

        if kids:
            items.append({
                "id": f"{short}-{C.safe_filename(title, 'x')[:40]}",
                "title": title, "category": my_path,
                "order": take(), "pages": [node["page"], node["end"]],
                "chapter": parent_path.rsplit("/", 1)[-1] if parent_path else "",
                "subs": [clean_display(k["title"]) or str(k["title"]) for k in kids],
                "anchor": anchor, "node_page": True,
            })
            for i, k in enumerate(kids, 1):
                walk(k, my_path, idx_path + [i], folder)
        else:
            items.append({
                "id": f"{short}-{C.safe_filename(title, 'x')[:40]}",
                "title": title, "category": parent_path,
                "order": take(), "pages": [node["page"], node["end"]],
                "chapter": parent_path.rsplit("/", 1)[-1] if parent_path else "",
                "subs": [], "anchor": anchor,
            })

    for i, r in enumerate(roots, 1):
        walk(r, ROOT_CATEGORY, [i], ROOT_CATEGORY)
    return items, counter[0]


# ---------------------------------------------------------------- 写盘

def write_stubs(plan: dict, force: bool = False) -> tuple[int, int]:
    created = skipped = 0
    for it in plan["items"]:
        target_dir = C.CONTENT_DIR.joinpath(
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

def main() -> None:
    ap = argparse.ArgumentParser(description="《怪诞》书签归一化 + 锚点合成")
    ap.add_argument("--write", action="store_true", help="写施工图 + 生成 content/ 骨架")
    ap.add_argument("--force", action="store_true", help="覆盖已存在的 stub")
    args = ap.parse_args()

    import pymupdf

    if not PDF_PATH.exists():
        C.die(f"找不到源 PDF：{PDF_PATH}")
    doc = pymupdf.open(str(PDF_PATH))
    raw, dests = read_bookmarks(doc)
    flat = normalize(raw)
    print(f"《GURPS 怪诞》{doc.page_count} 页　原始书签 {len(raw)} 条")
    print(f"    归一化后 {len(flat)} 条（删掉书名节点 {'、'.join(BOOK_TITLE_NODES)}）")
    lv_count = {}
    for lv, _, _ in flat:
        lv_count[lv] = lv_count.get(lv, 0) + 1
    print("    层级分布：" + "、".join(f"L{k}={v}" for k, v in sorted(lv_count.items())))

    anchors, miss, miss_titles = synth_anchors(doc, flat, dests)
    hit = len(flat) - miss
    print(f"    锚点合成：命中 {hit}/{len(flat)}"
          + (f"，{miss} 条退回书签自带坐标（有精确 y，可吸附）" if miss else ""))
    if miss_titles:
        for t in miss_titles:
            print(f"        · {t}")

    entries = H.assign_end_pages(flat, doc.page_count)
    roots = H.group_children(entries)
    pdf_rel = C.rel(PDF_PATH)
    items, n = build_items(roots, anchors, pdf_rel, doc.page_count)
    n_leaf = sum(1 for it in items if not it.get("node_page"))
    n_node = len(items) - n_leaf
    print(f"    → {len(items)} 条条目（文件夹封面页 {n_node} + 正文叶子 {n_leaf}）")
    _sz = detect_sizes(doc)
    _cb = detect_content_bottom(doc)
    print(f"    正文区下边界 content_bottom = {_cb}"
          f"（默认 730 是基本集的页脚位置，本书版心更高）")
    print(f"    字号阈值 body_size = {_sz[0]}、head_size = {_sz[1]}"
          f"（默认 10.6/11.4 是基本集的，本书有 12pt 的缩进正文）")

    max_depth = max((it["category"].count("/") for it in items), default=0)
    print(f"    最深分类层级：{max_depth + 1} 级")
    pages_cov = len({p for it in items for p in range(it["pages"][0], it["pages"][1] + 1)})
    print(f"    页码覆盖 {pages_cov}/{doc.page_count}")

    plan = {
        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "pdf": pdf_rel, "pdf_pages": doc.page_count, "root": ROOT_CATEGORY,
        "content_bottom": _cb,
        "body_size": _sz[0], "head_size": _sz[1],
        "book": {"root": ROOT_CATEGORY},
        "items": items,
    }
    if not args.write:
        print("\n（未写盘。加 --write 执行）")
        print("    预览前 5 条：")
        for it in items[:5]:
            print(f"      {it['id']:<16} {it['title'][:24]:<26} {it['category']}"
                  f"{'  [封面页]' if it.get('node_page') else ''}")
        return

    C.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (PLAN_FILE).write_text(json.dumps(plan, ensure_ascii=False, indent=2),
                           encoding="utf-8")
    print(f"\n施工图已写：{C.rel(PLAN_FILE)}")
    created, skipped = write_stubs(plan, force=args.force)
    C.print_report("怪诞骨架完成", [
        ("新建 stub", created),
        ("已存在跳过", skipped),
        ("条目合计", len(items)),
        ("下一步", "fill_from_pdf.py --plan work/reports/weird-plan.json --chapter \"第X章…\" --write"),
    ])


if __name__ == "__main__":
    main()
