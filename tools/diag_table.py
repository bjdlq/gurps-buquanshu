#!/usr/bin/env python3
"""表格体检（只读）：把「哪些表坏了 / 哪些表根本没成形」变成清单。

输出 `work/reports/table-diag.md`：

  A 各书概况      含表条目数 / 表块数 / 表行数 / 单列表 / 列数不一致的畸形块
  B 框内表格      正文里出现 `.gbox` 且框内有多列数据样貌、却没有 markdown 表
  C 疑似被压平    单段里出现 ≥3 个「数字型 token」（`37.5`/`1d-6`/`+300%`/`75.5`）或表头词串联
  D PDF 对照      按本书 PDF 重跑 `detect_tables`，得到「应识别表区数」，与内容实有表数比对

用法：
    python tools/diag_table.py                # 全库（含 PDF 对照，慢）
    python tools/diag_table.py --no-pdf       # 只查内容侧
    python tools/diag_table.py --book 大规模战斗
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

TABLE_ROW = re.compile(r"^\|.*\|\s*$", re.M)
Gbox = re.compile(r'<div class="gbox')
NUMTOKEN = re.compile(r"(?:\d+d(?:[+-]\d+)?|\d+\.\d+|[+-]?\d{1,3}(?:\.\d+)?%|\b\d{1,3}\b)")
MULTISPACE_NUM = re.compile(r"(?:\S+\s+){2,}\S+")


def cells(row: str) -> int:
    return len([c for c in row.strip().strip("|").split("|")])


def table_blocks(body: str) -> list[list[str]]:
    """把连续 `|` 行切成一个个表块。"""
    out, cur = [], []
    for ln in body.splitlines():
        if TABLE_ROW.match(ln):
            cur.append(ln)
        elif cur:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def scan_content(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    body = text.split("---", 2)[-1] if text.startswith("---") else text
    blocks = table_blocks(body)
    rows = sum(len(b) for b in blocks)
    single = sum(1 for b in blocks if b and cells(b[0]) <= 1)
    ragged = 0
    for b in blocks:
        widths = {cells(r) for r in b}
        if len(widths) > 1:
            ragged += 1
    # B 框内表格：gbox 段落里有多列数据样貌却没成表
    gbox_flat = 0
    for m in re.finditer(r'<div class="gbox.*?</div>', body, re.S):
        seg = m.group(0)
        if TABLE_ROW.search(seg):
            continue
        if len(NUMTOKEN.findall(seg)) >= 4:
            gbox_flat += 1
    # C 疑似压平：两种信号分开数（单看「段里有数字」噪声太大）
    #   C1 数字密集：一段里 ≥6 个数字型 token
    #   C2 表头串联：一段里有 ≥10 个字词连排且整段没有任何标点（如「元素总计TS兵科机动性特征」）
    dense = 0
    glued = 0
    for para in re.split(r"\n{2,}", body):
        if TABLE_ROW.search(para) or para.strip().startswith("<"):
            continue
        if len(para) < 40 or not re.search(r"[\u4e00-\u9fff]", para):
            continue
        n = len(NUMTOKEN.findall(para))
        if n >= 6:
            dense += 1
        for m in re.finditer(r"[\u4e00-\u9fffA-Za-z]{10,}", para):
            if not re.search(r"[。，、；：！？]", m.group(0)):
                glued += 1
                break
    return {"blocks": len(blocks), "rows": rows, "single": single,
            "ragged": ragged, "gbox_flat": gbox_flat, "dense": dense, "glued": glued}


def plan_map() -> dict[str, list[dict]]:
    """book(顶层分类) → [ {plan, pdf, pages} ]"""
    out: dict[str, list[dict]] = defaultdict(list)
    files = sorted(C.REPORT_DIR.glob("*-plan.json")) + sorted(C.REPORT_DIR.glob("*-plan-*.json"))
    for f in files:
        try:
            p = json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        root = p.get("root") or (p["items"][0]["category"].split("/")[0] if p.get("items") else "")
        if not root:
            continue
        pages = sorted({pg for it in p.get("items", []) for pg in it.get("pages", []) if pg})
        out[root].append({"plan": f.name, "pdf": p.get("pdf"), "pages": pages, "n_items": len(p.get("items", [])),
                          "content_bottom": p.get("content_bottom"), "head_size": p.get("head_size"),
                          "body_size": p.get("body_size")})
    return out


def pdf_tables(pdf: Path, pages: list[int], spec: dict) -> dict:
    """用真实抽取管线数一遍 PDF 侧的表格区与边栏框。"""
    import pymupdf
    import fill_from_pdf as F
    if spec.get("content_bottom"):
        F.CONTENT_BOTTOM = float(spec["content_bottom"])
    if spec.get("head_size"):
        F.HEAD_SIZE = float(spec["head_size"])
    if spec.get("body_size"):
        F.BODY_SIZE = float(spec["body_size"])
    F.SPLIT_TAIL_HEADINGS = False
    doc = pymupdf.open(str(pdf))
    stream = F.read_pages(doc, pages)
    kinds = Counter(it.get("kind") for it in stream)
    # 表格行数（含表头的行数总和）
    trows = sum(len(it.get("rows", [])) for it in stream if it.get("kind") == "table")
    doc.close()
    return {"table": kinds.get("table", 0), "box": kinds.get("box", 0), "trows": trows}


def main() -> None:
    ap = argparse.ArgumentParser(description="表格体检（只读）")
    ap.add_argument("--book", default="")
    ap.add_argument("--no-pdf", dest="pdf", action="store_false")
    ap.set_defaults(pdf=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--worklist", action="store_true",
                    help="额外出「逐条表格工单」：哪一条的声明页里有表、而正文一个 Markdown 表都没有"
                         "（第十六轮加；和 audit_pages.py 的「表格没做」判据一致，但这里按书汇总，便于逐本推进）")
    args = ap.parse_args()

    root = C.CONTENT_DIR
    books = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("_"))
    if args.book:
        books = [p for p in books if p.name == args.book]

    agg: dict[str, Counter] = defaultdict(Counter)
    worst: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for b in books:
        for f in sorted(b.rglob("*.md")):
            s = scan_content(f)
            a = agg[b.name]
            a["files"] += 1
            if s["blocks"]:
                a["with_tables"] += 1
            for k, v in s.items():
                a[k] += v
            if s["ragged"]:
                worst["列数不一致"].append((f"{b.name}/{f.name}", s["ragged"]))
            if s["single"]:
                worst["单列表"].append((f"{b.name}/{f.name}", s["single"]))
            if s["gbox_flat"]:
                worst["框内表格未成形"].append((f"{b.name}/{f.name}", s["gbox_flat"]))
    for k in worst:
        worst[k].sort(key=lambda x: -x[1])

    pmap = plan_map()
    pdf_rows: list[tuple] = []
    if args.pdf:
        for b in books:
            for spec in pmap.get(b.name, []):
                pdf = C.ROOT / str(spec["pdf"])
                if not pdf.exists():
                    pdf_rows.append((b.name, spec["plan"], "缺 PDF", "", "", ""))
                    continue
                print(f"  · PDF 对照：{b.name} ← {spec['plan']}（{len(spec['pages'])} 页）", flush=True)
                try:
                    st = pdf_tables(pdf, spec["pages"], spec)
                except Exception as exc:                        # noqa: BLE001
                    pdf_rows.append((b.name, spec["plan"], f"出错 {exc}"[:40], "", "", ""))
                    continue
                pdf_rows.append((b.name, spec["plan"], st["table"], st["trows"], agg[b.name].get("blocks", 0),
                                 agg[b.name].get("rows", 0)))

    out = ["# 表格体检报告", ""]
    out.append("| 书 | 条目 | 含表条目 | 表块 | 表行 | 单列表 | 列数不一致 | 框内未成形 | 数字密集段 | 表头串联段 |")
    out.append("|---|---|---|---|---|---|---|---|---|---|")
    tot = Counter()
    for b in books:
        a = agg[b.name]
        out.append("| %s | %d | %d | %d | %d | %d | %d | %d | %d | %d |" % (
            b.name, a["files"], a["with_tables"], a["blocks"], a["rows"],
            a["single"], a["ragged"], a["gbox_flat"], a["dense"], a["glued"]))
        for k in ("files", "with_tables", "blocks", "rows", "single", "ragged", "gbox_flat", "flat"):
            tot[k] += a[k]
    out.append("| **合计** | %d | %d | %d | %d | %d | %d | %d | %d | %d |" % (
        tot["files"], tot["with_tables"], tot["blocks"], tot["rows"],
        tot["single"], tot["ragged"], tot["gbox_flat"], tot["dense"], tot["glued"]))
    out.append("")

    if pdf_rows:
        out.append("## PDF 对照（用真实抽取管线重跑一遍源 PDF）")
        out.append("")
        out.append("| 书 | 施工图 | PDF 侧表区 | PDF 侧表行 | 内容侧表块 | 内容侧表行 |")
        out.append("|---|---|---|---|---|---|")
        for r in pdf_rows:
            out.append("| %s | %s | %s | %s | %s | %s |" % r)
        out.append("")

    for k, items in worst.items():
        out.append(f"## {k} —— {len(items)} 条")
        out.append("")
        for name, n in items[:20]:
            out.append(f"- {name}（{n}）")
        out.append("")

    dst = Path(args.out) if args.out else (C.REPORT_DIR / "table-diag.md")

    # ---- 逐条表格工单（第十六轮加）：声明页有表区、正文却一个 Markdown 表都没有 ----
    if args.worklist:
        import audit_pages as AP
        out.append("## 逐条表格工单（PDF 有表区、正文没有 Markdown 表）")
        out.append("")
        plans = AP.load_plans()
        entries = AP.load_entries(C.CONTENT_DIR)
        wl: list[tuple[str, str, str, int]] = []
        for top, ee in sorted(entries.items()):
            try:
                # audit_book(top, entries, plans_of_this_book, samples) → {"rows": [...], "counts": …}
                rep = AP.audit_book(top, ee, plans.get(top, []), 0)
            except Exception:                                   # noqa: BLE001
                continue
            for r in rep.get("rows") or []:
                if r.get("table_pdf") and not r.get("table_md"):
                    wl.append((top, r["title"], str(r.get("pages")), r["table_pdf"]))
        per: dict[str, int] = defaultdict(int)
        for top, *_rest in wl:
            per[top] += 1
        out.append("| 书 | 待做工单 |")
        out.append("|---|---|")
        for top, n in sorted(per.items(), key=lambda kv: -kv[1]):
            out.append(f"| {top} | {n} |")
        out.append(f"| **合计** | **{len(wl)}** |")
        out.append("")
        cur = ""
        for top, title, pages, n in sorted(wl):
            if top != cur:
                out.append(f"### {top}")
                out.append("")
                cur = top
            out.append(f"- {title}（pages {pages}，PDF 侧表区 {n} 个）")
        out.append("")
        print(f"表格工单：{len(wl)} 条（{len(per)} 本书）")

    dst.write_text("\n".join(out), encoding="utf-8")
    print()
    print("内容侧合计：含表条目 %d / 表块 %d / 表行 %d / 单列表 %d / 列数不一致 %d / 框内未成形 %d / 数字密集段 %d / 表头串联段 %d"
          % (tot["with_tables"], tot["blocks"], tot["rows"], tot["single"],
             tot["ragged"], tot["gbox_flat"], tot["dense"], tot["glued"]))
    print("报告：", dst)


if __name__ == "__main__":
    main()
