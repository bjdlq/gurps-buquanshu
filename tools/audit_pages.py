#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""结构体检（只读）：**按条目**把源 PDF 的每一块文字回头对一遍 content/。

为什么还要一个工具（`audit_text.py` 已经在数覆盖率了）：
  `audit_text.py` 给的是**每本书**的覆盖率 + 最差页；它回答不了用户报的那类问题 ——
  「**这一页**内容错放在前面了」「这一页的东西呢」「职业都改一下」「表格没做」。
  那些都是**条目级**的错位/缺失，需要逐条给工单。本工具就是出工单的。

对每个顶层分类输出五类问题（只列有问题的条目）：
  · 串位  —— 声明页里的文字块，在本册**别的条目**里能找到、在本条目里**没有**
             （= 「内容错放在前面了」的精确形态；DF1 的 10 个职业页就是这样）
  · 缺行  —— 声明页里的文字块，本册**所有条目**都找不到（真丢字）
  · 空页  —— 声明页里有 ≥15 块文字，条目正文却 < 40 字（= 「这一页的东西呢」）
  · 表格  —— PDF 侧识别出表区，而条目正文里**一个 Markdown 表都没有**（= 「表格没做」）
  · 碎段  —— ①连续短段 ≥8（表格被打散成单值段落）②>30% 段落只有 1~2 字（整段被逐字劈开）
另外附「施工图 ↔ 盘上」漂移（id / pages / category 对不上），供结构护栏用。

用法：
    & $PY tools\\audit_pages.py                  # 全库，出报告
    & $PY tools\\audit_pages.py --book 地城奇幻
    & $PY tools\\audit_pages.py --book 太空船 --samples 8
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
import audit_text as AT  # noqa: E402

TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$", re.M)
TITLE_PREFIX = re.compile(r"^#{1,4}\s*")
EMPTY_BODY = 40          # 正文短于这个长度就算「空页」候选
EMPTY_MIN_BLOCKS = 15    # 但声明页里至少得有这么多块文字才算真该有内容
COVER_R = 0.80           # 一个文字块被某条目覆盖到这个比例，就算「在这一条里」


# ------------------------------------------------------------------ 数据准备

# ---------------------------------------------------------------------------
# 【表格归属】2026-09-29（第十七轮）改过一次口径，别改回去：
#   老口径：某页上有 PDF 表区 → 记给**该页声明的所有条目**。
#   后果：一页常放 3~7 条，同页邻居的表被记到每条头上 —— 全库「表格没做」虚高到
#   212 条，其中绝大多数是同页邻居（地城奇幻 35 条里 18 条、太空船 60 条里 23 条…）。
#   新口径：按**施工图 anchor** 归属 —— 表区 (页, y) 判给「它上面最近的那个 anchor」那条。
#   效果：全库「表格没做」212 → 14，「空页」另由「文件夹页不算空页」修到 1。
#   剩下的 14 条大多是「表在下一页」或不可检出的单行统计块，逐条人工看即可。
# ---------------------------------------------------------------------------


TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{2,}|[A-Za-z][A-Za-z0-9./^+-]{1,}|\d+(?:\.\d+)?")


def load_entries(content_dir: Path | None = None) -> dict[str, list[dict]]:
    """顶层分类 → [{id,title,category,pages,body,rel}]（按 category 分组）。"""
    root = content_dir or C.CONTENT_DIR
    files = sorted(root.rglob("*.md")) if content_dir else list(C.iter_content_files())
    out: dict[str, list[dict]] = defaultdict(list)
    for p in files:
        if p.parent.name == "_meta" or p.name.startswith("_"):
            continue
        meta, body = C.parse_front_matter(C.read_text(p))
        if not meta:
            continue
        meta = C.normalize_fm(meta)
        cat = str(meta.get("category") or "")
        top = cat.split("/")[0]
        if not top:
            continue
        nums = AT_number(meta.get("source"))
        out[top].append({
            "id": str(meta.get("id") or p.stem),
            "node_page": bool(meta.get("node_page")),
            "title": str(meta.get("title") or ""),
            "category": cat,
            "pages": (nums[0], nums[-1]) if nums else None,
            "body": body or "",
            "rel": C.rel(p),
        })
    return out


def AT_number(src) -> list[int]:
    if not isinstance(src, dict):
        return []
    return AT_numbers(src.get("pages"))


def AT_numbers(value) -> list[int]:
    """source.pages 可能是 [a,b]，写成字符串也不奇怪 —— 都兜住。"""
    import re as _re
    if isinstance(value, (list, tuple)):
        out = []
        for v in value:
            try:
                out.append(int(v))
            except (TypeError, ValueError):
                pass
        return out
    if isinstance(value, str):
        return [int(x) for x in _re.findall(r"\d+", value)]
    return []


def load_plans() -> dict[str, list[dict]]:
    """顶层分类 → [plan]（含 pdf 路径、items、抽取参数）。"""
    out: dict[str, list[dict]] = defaultdict(list)
    for f in sorted(C.REPORT_DIR.glob("*-plan*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        pdf = str(d.get("pdf") or "")
        if not pdf or not (C.ROOT / pdf).exists():
            continue
        root = str(d.get("root") or "")
        if not root and d.get("items"):
            root = str(d["items"][0].get("category") or "").split("/")[0]
        if not root:
            continue
        # ⚠️ docx/txt 施工图的 items[].pages 是**段号**不是页号（df-plan-M5 就踩过），
        #    只收 .pdf 的施工图做 PDF 对照。
        if not pdf.lower().endswith(".pdf"):
            continue
        out[root].append({"file": f.name, "pdf": pdf, "items": d.get("items") or [],
                          "content_bottom": d.get("content_bottom"),
                          "head_size": d.get("head_size"), "body_size": d.get("body_size"),
                          "split_tail_headings": d.get("split_tail_headings"),
                          "single_column": d.get("single_column")})
    return out


def pdf_stream(plan: dict):
    """用真实抽取管线把施工图覆盖的页读成一块块（para/head/table/big，带页码）。"""
    try:
        import pymupdf
    except ImportError:
        import fitz as pymupdf
    import fill_from_pdf as F
    if plan.get("content_bottom"):
        F.CONTENT_BOTTOM = float(plan["content_bottom"])
    if plan.get("head_size"):
        F.HEAD_SIZE = float(plan["head_size"])
    if plan.get("body_size"):
        F.BODY_SIZE = float(plan["body_size"])
    F.SPLIT_TAIL_HEADINGS = bool(plan.get("split_tail_headings"))
    pages = sorted({p for it in plan["items"] for p in AT_numbers(it.get("pages"))})
    if not pages:
        return []
    doc = pymupdf.open(str(C.ROOT / plan["pdf"]))
    try:
        return F.read_pages(doc, pages)
    finally:
        doc.close()


def block_text(it: dict) -> str:
    if it.get("kind") == "table":
        rows = it.get("rows") or []
        return " ".join(" ".join(str(c) for c in r) for r in rows)
    return str(it.get("text") or "")


# ------------------------------------------------------------------ 单本审计

def audit_book(top: str, entries: list[dict], plans: list[dict], samples: int) -> dict:
    # 每条的语料（含标题：PDF 上的标题行本来就算这一条的）
    corpus: dict[str, str] = {}
    corpus_loose: dict[str, str] = {}
    # ⚠️ 2026-10-08《神秘猫》《魔法怪盗》实测的**假阳性根因**：语料里的 `<[^>]+>`
    #    被当成 HTML 标签整段剥掉，但日式书的技能标记是**全角山括号**〈…〉/＜…＞，
    #    NFKC 归一后就变成 `<猫武术>` 的形状 —— 一剥，技能名从语料里消失，
    #    PDF 原文行「<猫武术>（DX+2、困难、12CP）」全册找不到 → 假「缺行/串位」。
    #    修正：只剥**真正的 HTML 标签**（`<` 后跟字母或 `/`），全角书里的技能名保留。
    HTML_TAG_RE = re.compile(r"</?[A-Za-z][^>]*>")
    for e in entries:
        t = e["body"] + "\n" + e["title"]
        corpus[e["id"]] = AT.norm(HTML_TAG_RE.sub(" ", t))
        corpus_loose[e["id"]] = AT.loose(HTML_TAG_RE.sub(" ", t))
    sh = {k: AT.shingles(v) for k, v in corpus.items()}
    book_loose = "\n".join(corpus_loose.values())

    by_page: dict[int, list[str]] = defaultdict(list)
    for e in entries:
        if e["pages"]:
            for p in range(e["pages"][0], e["pages"][1] + 1):
                by_page[p].append(e["id"])

    # 每个条目的**后代** id 集合（category 前缀）：
    # ⚠️ 章/节这类「落地页」的 pages 覆盖整章，正文却只有一段导语 ——
    #    章内文字当然在**子条目**里，那不是错位。不排掉它，全库每一条都会被误报「串位」
    #    （第一版实测：地城奇幻 767 条假阳性，全是章封面页）。
    by_cat: dict[str, list[str]] = defaultdict(list)
    for e in entries:
        by_cat[e["category"]].append(e["id"])
    desc: dict[str, set[str]] = {}
    for e in entries:
        pre = e["category"] + "/"
        # ⚠️ 2026-10-08 修误报：`c.startswith(pre)` 要求子路径后带 "/"，
        #    **直接子级**（category 恰好等于 pre 去掉尾斜杠）反而漏掉 → 文件夹页与
        #    其直接子条目被判成「异支」，全部误报串位（神秘猫实测 8 条假阳性：
        #    3-2-1 vs 3-2、逃出来的虎 vs B.肉食的对手 …都是父子）。
        desc[e["id"]] = {x["id"] for c, ids in by_cat.items()
                         if c == pre[:-1] or c.startswith(pre)
                         for x in entries if x["id"] in ids}
    id2entry = {e["id"]: e for e in entries}

    def holders(text: str) -> list[str]:
        """哪些条目的正文里有这一块。短块退化成整串包含判定。"""
        n = AT.norm(text)
        if len(n) < AT.MIN_LINE:
            return [i for i, c in corpus.items() if n and n in c]
        bs = AT.shingles(n)
        if not bs:
            return []
        return [i for i, s in sh.items() if s and AT.ratio_absent(bs, s) <= 1 - COVER_R]

    # ---- 内容侧信号（与 PDF 无关，docx/txt 书也能跑）
    per: dict[str, dict] = defaultdict(lambda: {
        "blocks": 0, "own": 0, "miss": 0, "lost": 0, "table_pdf": 0, "table_md": 0,
        "table_pages": set(),
        "run_tiny": 0, "tiny_ratio": 0.0, "samples": []})
    for e in entries:
        body = e["body"]
        paras = [x.strip() for x in body.split("\n\n") if x.strip()]
        run = best = 0
        for x in paras:
            if len(x) <= 8 and not x.startswith(("#", "|", "*", "<")):
                run += 1
            else:
                run = 0
            best = max(best, run)
        tiny = sum(1 for x in paras if len(x) <= 2)
        d = per[e["id"]]
        d["run_tiny"] = best
        d["tiny_ratio"] = round(tiny / len(paras), 3) if paras else 0.0
        d["table_md"] = len(re.findall(r"^\s*\|.*\|\s*$", body, re.M))
        d["len"] = len(body.strip())

    # ---- PDF 侧对照
    # ⚠️ 一个顶层分类下可能挂着**好几本**（多册共用顶层：地城奇幻 8 册、太空船 6 册）。
    #    必须**按施工图逐本**归属：只有这本施工图自己的 items 才参与该 PDF 的页归属，
    #    否则甲册第 2 页的文字会被算到乙册的条目头上（第一版实测：786 条假「串位」）。
    #
    # 「串位」的口径（第二版，专治用户报的「内容错放在前面了」）：
    #    拿每条**自己的开头文字**（施工图 anchor 之后的第一块）去问「现在谁拿着它」；
    #    如果拿它的是**别的分支**的条目（不是自己的祖先/后代）→ 那条就是串位。
    #    第一版按「声明页里所有块」判定，会把每一张章封面页都误报（章内文字本来就在子条目里），
    #    地城奇幻实测 767 条假阳性 —— 换成这个口径才和用户看到的症状一一对应。
    pages_seen: set[int] = set()
    unowned_tables: list[tuple] = []          # 没归属到任何条目的表区（用来发现真缺口）

    # 【缺行的表格豁免】2026-09-29（第十七轮收尾）：
    #   把「拍平副本」收进 Markdown 表之后，那些 PDF 块就没人「持有」了 —— 但它们的值
    #   **本来就在表里**，不算丢字。老口径会把这类全算进「缺行」（实测全库虚高几十条）。
    #   判据：块的 token 有 ≥80% 出现在**本册所有表格单元格**里 → 视为「已被表格覆盖」。
    book_tokens: set[str] = set()
    for e in entries:
        for line in e["body"].split("\n"):
            if line.lstrip().startswith("|"):
                book_tokens |= set(TOKEN_RE.findall(line))
    book_tokens |= {re.sub(r"\s+", "", t) for t in book_tokens}

    def covered_by_table(txt: str) -> bool:
        toks = [t for t in TOKEN_RE.findall(txt) if len(t) >= 2 or t.isdigit()]
        if not toks:
            return False
        hit = sum(1 for t in toks if t in book_tokens or re.sub(r"\s+", "", t) in book_tokens)
        return hit / len(toks) >= 0.8

    for plan in plans:
        ids_here = {str(it.get("id")) for it in plan["items"]}
        by_page_here: dict[int, list[str]] = {}
        for p, ids in by_page.items():
            here = [i for i in ids if i in ids_here]
            if here:
                by_page_here[p] = here
        stream = pdf_stream(plan)

        # ① 表格**归属**：按施工图的 anchor（每条的起点）把每个表区判给它**上面最近的那一条**。
        #    ⚠️ 老口径是「声明页上有表区 → 记给该页**所有**条目」—— 一页常放 3~7 条，
        #    于是同页邻居的表被记到每条头上，审计里那 100+ 条「表格没做」绝大多数是这么来的
        #    （实测地城奇幻 35 条里 18 条属这一类）。按 anchor 归属才是「这张表是谁的」。
        anchors_all: list[tuple[int, float, str]] = []
        for it in plan["items"]:
            iid = str(it.get("id"))
            a = it.get("anchor") or {}
            ap = int(a.get("page") or (AT_numbers(it.get("pages")) or [0])[0] or 0)
            ay = float(a.get("y") or 0)
            anchors_all.append((ap, ay, iid))
        anchors_all.sort()

        def owner_of(pno: int, y: float) -> str | None:
            """表区 (页, y) 归给**上面最近**的 anchor 那条；没有更上面的就归第一条。"""
            best = None
            for ap, ay, iid in anchors_all:
                if (ap, ay) <= (pno, y):
                    best = iid
                else:
                    break
            return best if best is not None else (anchors_all[0][2] if anchors_all else None)

        # ② 缺行：声明页里、**本册谁都拿不到**的文字块
        for it in stream:
            pno = it.get("page")
            if pno is None:
                continue
            pages_seen.add(pno)
            declared = by_page_here.get(pno)
            if not declared:
                continue
            if it.get("kind") == "table":
                own = owner_of(pno, float(it.get("y0") or it.get("y") or 0))
                if own in per:
                    per[own]["table_pdf"] += 1
                    per[own]["table_pages"].add(pno)
                else:
                    unowned_tables.append((pno, round(float(it.get("y0") or 0)), own or "?"))
            txt = block_text(it)
            if len(AT.norm(txt)) < AT.MIN_LINE:
                continue
            for iid in declared:
                per[iid]["blocks"] += 1          # 声明页上一共有多少块（空页判据要用）
            hs = holders(txt)
            if hs or (AT.loose(txt) and AT.loose(txt) in book_loose):
                continue                       # 有人拿着 → 不算丢
            if it.get("kind") != "table" and covered_by_table(txt):
                continue                       # 值已经在 Markdown 表里 → 不算丢
            for iid in declared:
                per[iid]["lost"] += 1
                if len(per[iid]["samples"]) < samples:
                    per[iid]["samples"].append({"page": pno, "kind": it.get("kind"),
                                                "text": txt[:120], "in": [], "lost": True})

        # ③ 串位：每条自己的**开头文字**被别人拿着
        anchors = []
        for it in plan["items"]:
            iid = str(it.get("id"))
            if iid not in id2entry:
                continue
            a = it.get("anchor") or {}
            ap = int(a.get("page") or (AT_numbers(it.get("pages")) or [0])[0] or 0)
            ay = float(a.get("y") or 0)
            anchors.append((ap, ay, iid))
        anchors.sort()
        first_pos: dict[str, int] = {}
        for idx, (ap, ay, iid) in enumerate(anchors):
            for k, blk in enumerate(stream):
                if blk.get("page") is None:
                    continue
                if (blk["page"], float(blk.get("y0") or blk.get("y") or 0)) >= (ap, ay):
                    first_pos[iid] = k
                    break
        for iid, k in first_pos.items():
            # 往后找到第一个「够长、非表格」的块当开头文字
            head_txt = ""
            for blk in stream[k:k + 4]:
                t = block_text(blk)
                if blk.get("kind") != "table" and len(AT.norm(t)) >= AT.MIN_LINE:
                    head_txt = t
                    break
            if not head_txt:
                continue
            hs = [h for h in holders(head_txt) if h != iid]
            if not hs or len(hs) > 2:
                continue
            e = id2entry[iid]
            for h in hs:
                if h in desc.get(iid, set()) or iid in desc.get(h, set()):
                    continue                   # 祖先/后代之间不算错位
                per[h]["miss"] += 1
                per[h]["blocks"] += 1
                if len(per[h]["samples"]) < samples:
                    per[h]["samples"].append({
                        "page": (stream[k].get("page") if k < len(stream) else 0),
                        "kind": "串位", "text": head_txt[:120],
                        "in": [iid], "lost": False})

    # ---- 施工图 ↔ 盘上 漂移
    plan_index: dict[str, dict] = {}
    for plan in plans:
        for it in plan["items"]:
            plan_index[str(it.get("id"))] = {"plan": plan["file"], "pages": AT_numbers(it.get("pages")),
                                             "category": str(it.get("category") or "")}
    drift = []
    for e in entries:
        pi = plan_index.get(e["id"])
        if not pi:
            continue
        pc = AT_numbers(pi["pages"])
        ec = list(e["pages"]) if e["pages"] else []
        if ec and pc and (pc[0], pc[-1]) != (ec[0], ec[-1]):
            drift.append({"id": e["id"], "plan": pi["plan"], "plan_pages": pc, "disk_pages": ec})
        elif pi["category"] and pi["category"] != e["category"]:
            drift.append({"id": e["id"], "plan": pi["plan"], "plan_cat": pi["category"],
                          "disk_cat": e["category"]})

    # ---- 汇总成工单
    rows = []
    node_skipped = 0
    for e in entries:
        d = per[e["id"]]
        if not d["blocks"] and not d["len"]:
            continue
        issues = []
        # ⚠️ **文件夹页（node_page）不参与结构工单**：它在目录里承担的是「分组」，
        #    正文为空、内容全在子条目里是**设计如此**。实测《太空船》「缺行 101」里
        #    28 条是文件夹页（`第二章 航天器系统` 35、「系统描述」33…全是章页），
        #    「表格没做」里也有 17 条（地城奇幻）—— 全是同一类假阳性。
        #    之前只对「空页」做了这条豁免，这里推广到全部结构指标。
        if e.get("node_page"):
            if d["lost"] or d["miss"] or d["table_pdf"] or d["run_tiny"] >= 8 or d["tiny_ratio"] > 0.3:
                node_skipped += 1
            continue
        if d["miss"]:
            issues.append("串位")
        if d["lost"]:
            issues.append("缺行")
        if d["len"] < EMPTY_BODY and d["blocks"] >= EMPTY_MIN_BLOCKS:
            issues.append("空页")
        if d["table_pdf"] and d["table_md"] == 0:
            issues.append("表格没做")
        if d["run_tiny"] >= 8:
            issues.append("碎段-表格")
        if d["tiny_ratio"] > 0.3:
            issues.append("碎段-劈字")
        if issues:
            rows.append({"id": e["id"], "title": e["title"], "cat": e["category"],
                         "pages": e["pages"], "len": d["len"], "blocks": d["blocks"],
                         "miss": d["miss"], "lost": d["lost"],
                         "table_pdf": d["table_pdf"], "table_md": d["table_md"],
                         "table_pages": sorted(d["table_pages"]),
                         "run_tiny": d["run_tiny"], "tiny_ratio": d["tiny_ratio"],
                         "issues": issues, "samples": d["samples"]})
    rows.sort(key=lambda r: (-(r["miss"] + r["lost"]), -len(r["issues"]), r["id"]))
    return {"top": top, "entries": len(entries), "pdf_pages": len(pages_seen),
            "rows": rows, "drift": drift, "unowned_tables": unowned_tables[:40],
            "node_skipped": node_skipped,
            "counts": Counter(i for r in rows for i in r["issues"])}


def main() -> None:
    ap = argparse.ArgumentParser(description="结构体检（只读）")
    ap.add_argument("--book", default="", help="只体检某个顶层分类")
    ap.add_argument("--content", default="", help="换一个 content 目录（暂存区对比用）")
    ap.add_argument("--samples", type=int, default=3)
    ap.add_argument("--json-out", default="")
    ap.add_argument("--md-out", default="")
    args = ap.parse_args()

    cdir = Path(args.content) if args.content else None
    entries = load_entries(cdir)
    plans = load_plans()
    tops = sorted(entries)
    if args.book:
        tops = [t for t in tops if t == args.book]
    if not tops:
        C.die("没有可体检的顶层分类")

    results = []
    for top in tops:
        print(f"体检 {top} …", flush=True)
        results.append(audit_book(top, entries[top], plans.get(top, []), args.samples))

    total = Counter()
    for r in results:
        total.update(r["counts"])

    md = ["# 结构体检报告", "",
          f"_生成 {C.now_stamp() if hasattr(C, 'now_stamp') else ''}_", "",
          "| 顶层分类 | 条目 | PDF 页 | 串位 | 缺行 | 空页 | 表格没做 | 碎段-表格 | 碎段-劈字 |",
          "|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        c = r["counts"]
        md.append("| {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            r["top"], r["entries"], r["pdf_pages"], c["串位"], c["缺行"], c["空页"],
            c["表格没做"], c["碎段-表格"], c["碎段-劈字"]))
    md.append("| **合计** | {} | | {} | {} | {} | {} | {} | {} |".format(
        sum(r["entries"] for r in results), total["串位"], total["缺行"], total["空页"],
        total["表格没做"], total["碎段-表格"], total["碎段-劈字"]))

    for r in results:
        if not r["rows"] and not r["drift"]:
            continue
        md += ["", f"## {r['top']}", ""]
        for row in r["rows"][:200]:
            md.append("- **{}**（{}，{}）`{}` pages={} 正文 {} 字｜块 {}｜串位 {}｜缺行 {}｜PDF表 {} / MD表 {}".format(
                row["title"], "、".join(row["issues"]), row["id"], row["cat"],
                row["pages"], row["len"], row["blocks"], row["miss"], row["lost"],
                row["table_pdf"], row["table_md"]))
            for s in row["samples"][:2]:
                md.append("    - p{} {}：`{}`".format(s["page"], "（全册找不到）" if s["lost"] else
                                                      "（在 " + "、".join(s["in"]) + " 里）", s["text"][:90]))
        if r["drift"]:
            md += ["", "### {}：施工图 ↔ 盘上 漂移（{} 条）".format(r["top"], len(r["drift"])), ""]
            for d in r["drift"][:40]:
                md.append("- `{}`（{}）：{}".format(d["id"], d["plan"], json.dumps(d, ensure_ascii=False)))

    json_out = Path(args.json_out) if args.json_out else (C.REPORT_DIR / "audit-pages.json")
    md_out = Path(args.md_out) if args.md_out else (C.REPORT_DIR / "audit-pages.md")
    json_out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    md_out.write_text("\n".join(md) + "\n", encoding="utf-8")

    print()
    for r in results:
        c = r["counts"]
        if any(c.values()):
            print("  {:<24} 串位 {:<4} 缺行 {:<4} 空页 {:<4} 表格没做 {:<4} 碎段 {:<4}/{}".format(
                r["top"], c["串位"], c["缺行"], c["空页"], c["表格没做"], c["碎段-表格"], c["碎段-劈字"]))
    print("\n合计：", dict(total))
    print(f"报告：{md_out}\n      {json_out}")


if __name__ == "__main__":
    main()
