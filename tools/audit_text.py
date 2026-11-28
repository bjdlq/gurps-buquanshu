#!/usr/bin/env python3
"""文本还原度审计（只读，不改任何文件）。

回答三个问题，全部对着**源 PDF**核对，不靠主观判断：

  A 缺文本   PDF 上的整行字，在**整本书的条目里**都找不到 → 真丢了
  B 错位     整行字在书里找得到，但**不在它该在的页（±1 页）对应的条目里** → 跑到别人家了
  C 顺序     某条目的段落，在 PDF **独立重建的阅读序**里的先后被打乱 → 栏序/分带错位
  D 表格     同一条目里同一张表被腰斩（表头重复出现，中间夹正文）
             同一页上同一张表被拆到多条条目（表格分散）

为什么按「行」而不是按 shingle 密度判缺文本：
  行内容会被整块搬到别的条目，但**行本身**不会变。按行做子串/集合判定，
  就不会把「顺序不同」误判成「内容丢失」。行级判定用 shingle 集合做子集测试，
  与顺序无关。

为什么阅读序要自己重建（不复用 fill_from_pdf）：
  审计工具如果复用被审计的抽取器，就永远发现不了抽取器的排序 bug。
  这里用一套独立的简化模型：先按字块宽度认「跨栏大标题」切带，
  带内按 x0 聚类成栏、栏内按 y 排。

用法：
    python tools/audit_text.py                    # 全库 → work/reports/text-audit.md|json
    python tools/audit_text.py --book 泛统基本集
    python tools/audit_text.py --md-out work/reports/xxx.md --json-out work/reports/xxx.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common as C  # noqa: E402

SHINGLE = 10              # 行级判定用的 shingle 长度
MIN_LINE = 14             # 短于此长度的行不参与缺文本判定（署名/标签噪声多）
CONTENT_TOP = 25.0        # 页眉之下
CONTENT_BOTTOM = 735.0    # 页脚之上（基本集页码 y≈759）
SPAN_RATIO = 0.55         # 宽度超过版心这个比例的块 = 跨栏大标题
COL_TOL = 18.0            # 栏中心聚类容差

DROP_RE = re.compile(r"[\s\u3000\u00a0\u200b\u200c\u200d\ufeff]+")
PAGENO_RE = re.compile(r"^[\d\s\-–—/|]+$")
# 宽松归一化：只留汉字与字母数字。表格的「| 竖线 / 冒号」这类**排版差异**不该算丢字，
# 所以严格判据说「找不到」时，再用宽松判据复核一次。
LOOSE_RE = re.compile(r"[^\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaffA-Za-z0-9]")
# 「基本集第424页」是「第B424页 / p.B424 / (PB120) / (B20)」的**汉化写法**
# （B = Basic Set = 基本集，见 text_fix.py 的 R9）。审计是拿正文与 PDF 原文逐行比对的，
# 不把两种写法看成等价，R9 一跑就会把每一处 B 页引用误报成「丢了」。
# 做法：两边都归一化到**同一个规范形 = 只剩页码数字**。
# ⚠️ 每条都**必须带「页」或带「B」**当锚，不能只按「B 后面跟数字」去删 ——
#    那样会把正文里的 `LIGHT CLUB 271`、`消耗FP111` 里的 B/P 也吃掉
#    （实测：全库有 9 个文件因此产生假的 loose 差异）。
_BASIC_STRIP: list[tuple[re.Pattern, str]] = [
    (re.compile(r"基本集第(\d+)(?:-(\d+))?页"), r"\1\2"),
    (re.compile(r"第B(\d+)(?:-(\d+))?页?"), r"\1\2"),
    (re.compile(r"(?<![A-Za-z0-9])[pP]{1,2}\.?B(\d+)(?:-(\d+))?页?"), r"\1\2"),
    (re.compile(r"[pP]{1,2}B(\d+)(?!\d)"), r"\1"),          # `seepB67` 这种连写的
    # ⚠️ 这一条**不能加 lookbehind**：原文里两个页码挨着写时（`(第272、B276页)`），
    #    去标点后就是 `272B276页`，B 前面是数字。`页` 本身就是足够强的锚，
    #    所以放心不带边界 —— `LIGHT CLUB 271` 这种没有「页」的不会中招。
    (re.compile(r"B(\d+)(?:-(\d+))?页"), r"\1\2"),
    (re.compile(r"[（(]B(\d+)[）)]"), r"\1"),
    # `（B20）` 的括号在 LOOSE_RE 里已经被剥掉了，剩一个孤零零的 `B20`；
    # 特质速查表里 `| 5 | B34 |` 去分隔符后是 `5B34`，B 前面是**数字**。
    # 所以边界只能排除**字母**：排除数字的话 `5B34` 漏掉；
    # 连字母都不排除又会把 `LIGHT CLUB 271` 里的 B 吃掉（实测 27 个文件假差异）。
    (re.compile(r"(?<![A-Za-z])B(\d+)(?!\d)"), r"\1"),
]


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    s = DROP_RE.sub("", s)
    for a, b in (("·", "."), ("・", "."), ("—", "-"), ("–", "-"), ("−", "-"),
                 ("～", "~"), ("”", '"'), ("“", '"'), ("’", "'"), ("‘", "'")):
        s = s.replace(a, b)
    return s


def loose(s: str) -> str:
    s = LOOSE_RE.sub("", unicodedata.normalize("NFKC", s or ""))
    for rx, rep in _BASIC_STRIP:
        s = rx.sub(rep, s)
    return s


def shingles(text: str, n: int = SHINGLE) -> set[int]:
    if len(text) < n:
        return set()
    return {hash(text[i:i + n]) for i in range(len(text) - n + 1)}


def ratio_absent(line_sh: set[int], lib: set[int]) -> float:
    if not line_sh:
        return 0.0
    return 1 - len(line_sh & lib) / len(line_sh)


# ---------------------------------------------------------------- 独立阅读序

def _cluster(vals: list[float], tol: float) -> list[float]:
    out: list[list[float]] = []
    for v in sorted(vals):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(g) / len(g) for g in out]


def read_page(page, bottom: float, single_column: bool = False) -> list[dict]:
    """独立重建一页的阅读序，返回 [{text, x0, y0}]。

    `single_column=True`（施工图里带 single_column 的书）时**不做 x0 聚类分栏**：
    单栏书里「居中的大标题」与「悬挂缩进的条目」的 x0 与正文差得远，
    聚类会把它们当成"另外一栏"，于是参考序变成"先正文列到底、再条目列"，
    把本来正确的顺序判成满屏倒置。
    实测：《武术》221/299 条报倒置，抽查 MA060501 的 md 顺序与 PDF 的 y 序**完全一致**；
    同类单栏 Word 书《灵能科技》也是 40/55（73%）。
    """
    keep = []
    for b in page.get_text("blocks"):
        x0, y0, x1, y1, txt = b[0], b[1], b[2], b[3], b[4]
        if y1 < CONTENT_TOP or y0 > bottom:
            continue
        t = (txt or "").strip()
        if not t or PAGENO_RE.match(t):
            continue
        keep.append({"text": t, "x0": x0, "y0": y0, "w": x1 - x0, "h": y1 - y0})
    if not keep:
        return []
    left = min(b["x0"] for b in keep)
    right = max(b["x0"] + b["w"] for b in keep)
    page_w = right - left
    # 跨栏大标题 = 够宽 **且 够矮**。只看宽度会把「横跨两栏的正文段」也当成标题，
    # 于是页面被误切带、把正常的栏序判成倒置（实测 p81 的「抵抗力对于DR…」）。
    # ⚠️ 单栏书里这个判据会把**每个整宽段落**都当成跨栏大标题（正文段落本来就整宽，
    #    只要不超过 42pt 高就命中）→ 分带被打碎、参考序退化成"先段落后标题"，
    #    于是正确的内容被判成满屏倒置。single_column 时两者都关掉，退化为纯 y 序。
    spans = [] if single_column else [b for b in keep
             if page_w > 200 and b["w"] > SPAN_RATIO * page_w and b["h"] <= 42]
    span_ys = sorted({round(b["y0"], 1) for b in spans})
    cols = [left] if single_column else (_cluster([b["x0"] for b in keep], COL_TOL) or [left])

    def grp(b) -> int:
        y = round(b["y0"], 1)
        return sum(1 for m in span_ys if y > m)

    for b in keep:
        b["_span"] = b in spans
        b["_col"] = min(range(len(cols)), key=lambda i: abs(cols[i] - b["x0"]))
        b["_g"] = grp(b)
    keep.sort(key=lambda b: (b["_g"], -1 if b["_span"] else b["_col"], b["y0"]))
    return keep


# ---------------------------------------------------------------- 源数据

def load_plans(reports_dir: Path) -> list[dict]:
    out = []
    for p in sorted(reports_dir.glob("*-plan*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        pdf = str(d.get("pdf") or "")
        if not d.get("items") or not pdf or not (C.ROOT / pdf).exists():
            continue
        # ⚠️ 跳过 docx / txt 施工图：它们的 items[].pages 是**段号**不是页号，
        #    当页码用会 IndexError（实测 df-plan-M5 恶魔 是 docx，page 55 不存在）。
        if not pdf.lower().endswith(".pdf"):
            continue
        out.append({"file": p.name, "pdf": pdf, "items": d["items"],
                    "content_bottom": d.get("content_bottom"),
                    # ⚠️ 必须透传：read_page 用它决定要不要做分栏/分带重建
                    #    （少了这一行，单栏书的参考序会退化成"先段落后标题"）
                    "single_column": d.get("single_column")})
    return out


def load_front(content_dir: Path | None = None) -> tuple[dict[str, str], dict[str, str]]:
    bodies: dict[str, str] = {}
    titles: dict[str, str] = {}
    root = content_dir or C.CONTENT_DIR
    files = sorted(root.rglob("*.md")) if content_dir else list(C.iter_content_files())
    for p in files:
        if any(part.startswith("_") for part in p.relative_to(root).parts[:-1]):
            continue
        try:
            meta, body = C.parse_front_matter(C.read_text(p))
        except Exception:
            continue
        if not meta:
            continue
        meta = C.normalize_fm(meta)
        cid = str(meta.get("id") or "").strip() or C.safe_filename(p.stem)
        # ⚠️ 必须先剥 HTML 标签：书里的表是 <table><tr><td>，标签会插进行内，
        #    让「TL 0 | 石器时代 | ＄250」这种整行判定永远匹配不上（实测 13 行误报缺失）。
        bodies[cid] = re.sub(r"<[^>]+>", " ", body or "")
        titles[cid] = str(meta.get("title") or "")
    return bodies, titles


# ---------------------------------------------------------------- 表格判据

TABLE_LINE = re.compile(r"^\s*\|.*\|\s*$")


def md_tables(body: str) -> list[tuple[str, int]]:
    """返回 [(表头签名, 行数)]。"""
    out: list[tuple[str, int]] = []
    rows: list[str] = []

    def flush():
        if len(rows) >= 3:
            out.append((norm(rows[0]), len(rows)))
        rows.clear()

    for ln in body.splitlines():
        if TABLE_LINE.match(ln):
            rows.append(ln.strip())
        else:
            flush()
    flush()
    return out


# ---------------------------------------------------------------- 主审计

def audit_book(plan: dict, bodies: dict[str, str], titles: dict[str, str],
               samples: int = 6, extra: dict[str, str] | None = None) -> dict:
    try:
        import pymupdf
    except ImportError:
        import fitz as pymupdf

    items = [it for it in plan["items"] if it.get("id") in bodies]
    if not items:
        return {}
    gone = [it["id"] for it in plan["items"] if it.get("id") not in bodies]
    top = items[0]["category"].split("/")[0]
    bottom = float(plan.get("content_bottom") or CONTENT_BOTTOM)

    # ⚠️ 「这一条的文字」必须**包含它自己的标题**：PDF 里印在那一页上的标题行（中文与英文原文）
    #    本来就属于这一条。把英文副标题并进 front matter 的 title 之后（R3b），
    #    英文那行会「全书找得到、但不在本条目里」→ 被误判成「错位」
    #    （2026-09-23 实测：武术 错位 27 → 86，纯属口径问题）。
    body_norm = {it["id"]: norm(bodies[it["id"]] + "\n" + str(it.get("title") or "")
                                + "\n" + str(titles.get(it["id"]) or "")) for it in items}
    body_loose = {it["id"]: loose(bodies[it["id"]] + "\n" + str(it.get("title") or "")
                                  + "\n" + str(titles.get(it["id"]) or "")) for it in items}
    all_sh: set[int] = set()
    all_sh_loose: set[int] = set()
    for t in body_norm.values():
        all_sh |= shingles(t)
    for t in body_loose.values():
        all_sh_loose |= shingles(t)
    # ⚠️「全书都找不到」的口径必须**覆盖同一分类下所有 content 条目**，不能只看施工图。
    #    2026-09-23 踩过：把《武术》的「出版历史 / 关于作者」按用户要求并进封面页、
    #    从施工图里删掉之后，审计仍按施工图建语料 → 那 305 行全被判成「真丢了」，
    #    武术覆盖率假跌 97.86% → 95.25%。文字其实好好地在 `content/武术/武术封面.md` 里。
    for t in (extra or {}).values():
        all_sh |= shingles(norm(t))
        all_sh_loose |= shingles(loose(t))
    for it in items:
        all_sh |= shingles(norm(it["title"]))
        all_sh |= shingles(norm(titles.get(it["id"], "")))
        all_sh_loose |= shingles(loose(it["title"]))
        all_sh_loose |= shingles(loose(titles.get(it["id"], "")))

    # ⚠️ 短行的兜底：shingle 是 10 字的滑动窗，**归一化后不足 10 字的行根本凑不出窗**，
    #    于是「宽松判据」退化成空集、永远判「找不到」。实测 2026-09-23：R9 把
    #    `*乘以自控值,见B120页。` 这类「一行就是一条页码引用」的短行归一化后只剩 9 字，
    #    全被误报成「丢了」（武术 +16 / 恐怖 +2 / 元科技 +1）。
    #    这里另外留一份**拼接语料**，短行直接做整行包含判定。
    corpus_loose = "\n".join(list(body_loose.values())
                             + [loose(str(it.get("title") or "")) for it in items]
                             + [loose(t) for t in (extra or {}).values()])

    pages = sorted({p for it in items for p in range(it["pages"][0], it["pages"][1] + 1)})
    by_page: dict[int, list[str]] = defaultdict(list)
    for it in items:
        for p in range(it["pages"][0], it["pages"][1] + 1):
            by_page[p].append(it["id"])

    # 每页的「本条目的正文」shingle 集合（±1 页容忍跨页续排）
    here_cache: dict[int, tuple[set[int], set[int], str]] = {}

    def here_sh(pno: int) -> tuple[set[int], set[int], str]:
        if pno not in here_cache:
            s: set[int] = set()
            sl: set[int] = set()
            texts: list[str] = []
            for q in (pno - 1, pno, pno + 1):
                for iid in by_page.get(q, ()):
                    s |= shingles(body_norm[iid])
                    sl |= shingles(body_loose[iid])
                    texts.append(body_loose[iid])
            here_cache[pno] = (s, sl, "\n".join(texts))
        return here_cache[pno]

    doc = pymupdf.open(str(C.ROOT / plan["pdf"]))

    total_lines = 0
    miss_lines = 0
    mis_lines = 0
    miss_samples: list[str] = []
    page_rows: list[dict] = []
    seq_parts: list[str] = []

    for pno in pages:
        if pno < 1 or pno > doc.page_count:
            continue
        blocks = read_page(doc[pno - 1], bottom, bool(plan.get("single_column")))
        if not blocks:
            continue
        seq_parts.append("".join(norm(b["text"]) for b in blocks))
        hs, hs_loose, htext = here_sh(pno)
        n_line = n_miss = n_mis = 0
        for b in blocks:
            for raw in b["text"].split("\n"):
                ln = norm(raw)
                if len(ln) < MIN_LINE:
                    continue
                n_line += 1
                sh = shingles(ln)
                if not sh:
                    continue
                ln_loose = loose(raw)
                sh_loose = shingles(ln_loose)
                if sh_loose:
                    r_all = min(ratio_absent(sh, all_sh),
                                ratio_absent(sh_loose, all_sh_loose))
                else:
                    # 归一化后短到凑不出一个窗 → 用整行包含判定（见上面 corpus_loose 的注释）
                    r_all = 0.0 if (ln_loose and ln_loose in corpus_loose) else 1.0
                if r_all > 0.34:
                    n_miss += 1
                    if len(miss_samples) < 600:
                        miss_samples.append(f"P{pno}: {ln[:56]}")
                else:
                    if sh_loose:
                        r_here = min(ratio_absent(sh, hs),
                                     ratio_absent(sh_loose, hs_loose))
                    else:
                        r_here = 0.0 if (ln_loose and ln_loose in htext) else 1.0
                    if r_here > 0.5:
                        n_mis += 1
        total_lines += n_line
        miss_lines += n_miss
        mis_lines += n_mis
        if n_miss or n_mis:
            page_rows.append({"page": pno, "lines": n_line,
                              "missing": n_miss, "misplaced": n_mis})

    # ---- 顺序（错位）：条目段落 vs 独立重建的阅读序 ----
    # ⚠️ 必须用「游标前进」匹配：技能列表/优势列表里大量行文字高度相似
    #    （「缺省值：IQ-5…」），直接 seq.find() 会每次都命中第一次出现的位置，
    #    把正常的列表判成满屏倒置（实测误报 500+ 处）。
    seq = "".join(seq_parts)
    order_bad: list[dict] = []
    for it in items:
        paras = [p.strip() for p in re.split(r"\n{2,}", bodies[it["id"]]) if p.strip()]
        pos: list[int] = []
        back = 0
        worst: list[str] = []
        cursor = 0
        for p in paras:
            if len(norm(p)) < 24 or TABLE_LINE.match(p) or p.startswith("<"):
                continue
            key = norm(p)[:SHINGLE]
            at = seq.find(key, cursor)
            if at >= 0:
                cursor = at + 1
                pos.append(at)
                continue
            at = seq.find(key)                    # 往前找 = 顺序被打乱
            if at < 0:
                continue
            back += 1
            if len(worst) < 2:
                worst.append(f"「{p[:34]}…」出现在它上一段之前")
            pos.append(at)
        if back:
            order_bad.append({"id": it["id"], "inversions": back,
                              "paras": len(pos), "why": worst})

    # ---- 跨条目断句（错位最直接的病灶，且与页码区间无关）----
    # 判据：某条正文最后一段没有句末标点（话没说完），而**紧接着的下文**
    #       （在独立阅读序里紧跟其后的 12 字）出现在**另一条**正文的开头/任意处。
    # 这比「按页码区间判错位」可靠：施工图的 pages 只是「标题在哪页」，
    # 正文本来就会溢出到别的页，用页码判会把正常的跨页连排误判成错位。
    starts: dict[int, str] = {}
    for it in items:
        body = bodies[it["id"]]
        for p in re.split(r"\n{2,}", body):
            s = p.strip()
            if not s or s.startswith("<") or TABLE_LINE.match(s):
                continue
            starts.setdefault(hash(norm(s)[:SHINGLE]), it["id"])
            break
    split_sent: list[str] = []
    for it in items:
        paras = [p.strip() for p in re.split(r"\n{2,}", bodies[it["id"]]) if p.strip()]
        last = ""
        for p in reversed(paras):
            if p.startswith("<") or TABLE_LINE.match(p) or p.startswith("#"):
                continue
            last = norm(p)
            break
        if len(last) < 20 or re.search(r"[。！？；：”」』）)\]%…!?]$", last):
            continue
        at = seq.find(last[-SHINGLE:])
        if at < 0:
            continue
        cont = seq[at + SHINGLE:at + SHINGLE + SHINGLE]
        if len(cont) < SHINGLE:
            continue
        owner = starts.get(hash(cont))
        if owner and owner != it["id"]:
            split_sent.append(f"{it['id']} → {owner}（「…{last[-14:]}」的下文在「{owner}」里）")

    # ---- 表格 ----
    table_halved: list[str] = []
    page_tables: dict[int, list[tuple[str, str]]] = defaultdict(list)
    for it in items:
        tabs = md_tables(bodies[it["id"]])
        heads = Counter(h for h, _ in tabs)
        for h, n in heads.items():
            if n >= 2:
                table_halved.append(f"{it['id']}（同一表头出现 {n} 次）")
        for h, _ in tabs:
            for p in range(it["pages"][0], it["pages"][1] + 1):
                page_tables[p].append((h, it["id"]))
    table_split: list[str] = []
    for p, lst in sorted(page_tables.items()):
        seen: dict[str, str] = {}
        for h, iid in lst:
            if h in seen and seen[h] != iid:
                table_split.append(f"P{p}：{seen[h]} 与 {iid} 共享同一张表（表头相同）")
            seen.setdefault(h, iid)

    doc.close()
    order_bad.sort(key=lambda x: -x["inversions"])
    cover = 1.0 if not total_lines else 1 - miss_lines / total_lines
    return {
        "book": top, "plan": plan["file"], "pdf": plan["pdf"],
        "items": len(items), "items_without_content": gone,
        "pages": len(pages), "lines": total_lines,
        "missing": miss_lines, "misplaced": mis_lines,
        "coverage": round(cover, 4),
        "order_bad": order_bad[:60], "order_bad_n": len(order_bad),
        "split_sent": split_sent[:60], "split_sent_n": len(split_sent),
        "table_halved": table_halved[:60], "table_halved_n": len(table_halved),
        "table_split": table_split[:60], "table_split_n": len(table_split),
        "miss_samples": miss_samples[: samples * 14],
        "worst_pages": sorted(page_rows, key=lambda r: -(r["missing"] + r["misplaced"]))[:12],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="文本还原度审计（只读）")
    ap.add_argument("--book", default="", help="只审计某个顶层分类")
    ap.add_argument("--samples", type=int, default=6)
    ap.add_argument("--content", default="", help="换一个 content 目录审计（暂存区对比用）")
    ap.add_argument("--json-out", default="")
    ap.add_argument("--md-out", default="")
    args = ap.parse_args()

    plans = load_plans(C.REPORT_DIR)
    if args.book:
        plans = [p for p in plans
                 if any(str(it.get("category", "")).startswith(args.book) for it in p["items"])]
    if not plans:
        C.die("没找到可审计的施工图（work/reports/*-plan.json）")

    cdir = Path(args.content) if args.content else None
    bodies, titles = load_front(cdir)
    # 「全书语料」补集：按顶层分类收集 content/ 下**所有**条目的正文，
    # 供 audit_book 判断「这一行是不是真的全书都找不到」。
    # （施工图只看得到它自己的条目；并进封面页、或已被合并删除的条目不在其中。）
    croot = cdir or C.CONTENT_DIR
    extra_by_top: dict[str, dict[str, str]] = defaultdict(dict)
    for p in sorted(Path(croot).rglob("*.md")):
        if p.parent.name == "_meta":
            continue
        meta, body = C.parse_front_matter(C.read_text(p))
        cat = str(meta.get("category") or "")
        if cat:
            extra_by_top[cat.split("/")[0]][str(meta.get("id") or p.stem)] = body

    results = []
    for plan in plans:
        print(f"审计 {plan['file']} …", flush=True)
        top = next((str(it.get("category", "")).split("/")[0] for it in plan["items"]), "")
        r = audit_book(plan, bodies, titles, args.samples,
                       extra=extra_by_top.get(top, {}))
        if r:
            results.append(r)
            print(f"   {r['book']:<12} 行覆盖 {r['coverage']*100:6.2f}%  "
                  f"缺 {r['missing']:<5} 错位 {r['misplaced']:<5} "
                  f"顺序 {r['order_bad_n']:<3} 表格 {r['table_halved_n']}/{r['table_split_n']}",
                  flush=True)

    out = [f"# 文本还原度审计（{len(results)} 本书）", ""]
    out.append("判据：整行文字（≥14 字）在条目里能否找到；顺序用**独立重建**的阅读序核对。")
    out.append("")
    out.append("| 书 | 施工图 | 条目 | 页 | 行覆盖率 | 缺文本行 | 错位行 | 顺序异常条目 | 跨条断句 | 表格腰斩 | 表格分散 |")
    out.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in results:
        out.append(f"| {r['book']} | {r['plan']} | {r['items']} | {r['pages']} | "
                   f"{r['coverage']*100:.2f}% | {r['missing']} | {r['misplaced']} | "
                   f"{r['order_bad_n']} | {r['split_sent_n']} | {r['table_halved_n']} | {r['table_split_n']} |")
    out.append("")
    for r in results:
        out.append(f"## {r['book']}（{r['plan']}）")
        out.append("")
        out.append(f"- 行覆盖 {r['coverage']*100:.2f}%（{r['missing']} / {r['lines']} 行全书都找不到）")
        out.append(f"- 错位 {r['misplaced']} 行（书里有、但不落在该页 ±1 页的条目里）")
        if r["items_without_content"]:
            out.append(f"- ⚠ 施工图有条目、content/ 里找不到：{', '.join(r['items_without_content'][:8])}")
        if r["worst_pages"]:
            out.append("- 最差的页：")
            for w in r["worst_pages"][:6]:
                out.append(f"  - P{w['page']}：缺 {w['missing']} / 错位 {w['misplaced']}（共 {w['lines']} 行）")
        if r["miss_samples"]:
            out.append("- 缺失整行样例（全书都找不到 = 真丢了）：")
            for s in r["miss_samples"][:14]:
                out.append(f"  - `{s}`")
        if r["order_bad"]:
            out.append("- 顺序异常（最差 10 条）：")
            for o in r["order_bad"][:10]:
                out.append(f"  - {o['id']}：{o['inversions']} 处倒置（{o['paras']} 段）"
                           + ("；" + "；".join(o["why"]) if o["why"] else ""))
        if r["split_sent"]:
            out.append("- 跨条目断句（一句话被劈到两条条目）：")
            for s in r["split_sent"][:12]:
                out.append(f"  - {s}")
        if r["table_halved"]:
            out.append("- 表格腰斩：")
            for s in r["table_halved"][:10]:
                out.append(f"  - {s}")
        if r["table_split"]:
            out.append("- 表格分散：")
            for s in r["table_split"][:10]:
                out.append(f"  - {s}")
        out.append("")

    md_out = Path(args.md_out) if args.md_out else (C.REPORT_DIR / "text-audit.md")
    json_out = Path(args.json_out) if args.json_out else (C.REPORT_DIR / "text-audit.json")
    md_out.write_text("\n".join(out), encoding="utf-8")
    json_out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")

    print()
    print(f"报告：{C.rel(md_out)}")
    print(f"      {C.rel(json_out)}")
    print(f"合计缺失行：{sum(r['missing'] for r in results)}　"
          f"顺序异常条目：{sum(r['order_bad_n'] for r in results)}　"
          f"跨条断句：{sum(r['split_sent_n'] for r in results)}　"
          f"表格问题：{sum(r['table_halved_n'] + r['table_split_n'] for r in results)}")


if __name__ == "__main__":
    main()
