#!/usr/bin/env python3
"""暂存重灌的**逐条验收**：只有「不变差」的条目才换正文。

背景（为什么不能直接 `fill_from_pdf --all --write`）：
  基本集这类三栏 + 线段描边的书，历代抽取规则改动累积下来，盲灌会让一部分条目
  变好、一部分变差（实测会写出 12 条空正文）。所以流程是：

    1) 把 content/ 整体复制到 work/_stage/content；
    2) `fill_from_pdf.py --all --write --content work/_stage/content` 写进暂存区；
    3) 本工具对**每一条**算 4 个信号，逐条判定换不换：
         · 顺序倒置数（段落 vs 独立重建的阅读序）
         · 残句开头（正文第一段是半句话 = 上一节串位）
         · 表格腰斩（同一条目里同一个表头出现 ≥2 次）
         · 字数（不许明显变短；新正文为空而旧正文非空 → 直接拒绝）
    4) `--apply` 才把通过验收的正文写回 content/（front matter 原样保留）。

用法：
    python tools/refill_compare.py --plan work/reports/skeleton-plan.json
    python tools/refill_compare.py --plan work/reports/skeleton-plan.json --apply
    python tools/refill_compare.py --all-plans --apply       # 全部施工图挨个跑
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import audit_text as A  # noqa: E402
import common as C  # noqa: E402

TABLE_LINE = re.compile(r"^\s*\|.*\|\s*$")
END_PUNCT = re.compile(r"[。！？；：”」』）)\]％%…!?]\s*$")
LABEL_ONLY = re.compile(r"^[^：:]{1,14}[：:]")


def md_len(body: str) -> int:
    """正文有效字数（剥 HTML 与 Markdown 标记）。"""
    t = re.sub(r"<[^>]+>", " ", body or "")
    t = re.sub(r"[#*`|>\-\[\]()!]", "", t)
    return len(re.sub(r"\s+", "", t))


CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def first_para_continues(body: str) -> int:
    """残句开头：正文**第一段中文**是半句话（上一节内容串到这一条里）。

    ⚠️ 必须跳过这些小段，否则全是误报（实测误报 31 条）：
      · `#### 标题`（标题本身不算正文）
      · `*Damage Resistance*`（标题下面那行英文原名）
      · `**-15 点**` / `±5 点/Will`（点数行）
      判据：含中文 < 6 个字的段落一律跳过。
    """
    paras = [p.strip() for p in re.split(r"\n{2,}", body or "") if p.strip()]
    for p in paras:
        if p.startswith("<") or p.startswith("#") or TABLE_LINE.match(p):
            continue
        s = re.sub(r"<[^>]+>", "", p)
        s = re.sub(r"[*_`]+", "", s).strip()
        if len(CJK_RE.findall(s)) < 6:
            continue
        if len(s) < 15 or LABEL_ONLY.match(s):
            return 0
        return 0 if END_PUNCT.search(s) else 1
    return 0


def dup_headers(body: str) -> int:
    tabs = A.md_tables(body or "")
    heads = Counter(h for h, _ in tabs)
    return sum(n - 1 for n in heads.values() if n >= 2)


def inversions(body: str, seq: str) -> int:
    paras = [p.strip() for p in re.split(r"\n{2,}", body or "") if p.strip()]
    cursor = 0
    back = 0
    for p in paras:
        if len(A.norm(p)) < 24 or TABLE_LINE.match(p) or p.startswith("<"):
            continue
        key = A.norm(p)[:A.SHINGLE]
        at = seq.find(key, cursor)
        if at >= 0:
            cursor = at + 1
            continue
        if seq.find(key) >= 0:
            back += 1
    return back


def signals(body: str, seq: str) -> dict:
    return {"len": md_len(body), "inv": inversions(body, seq),
            "cont": first_para_continues(body), "dup": dup_headers(body)}


def judge(base: dict, new: dict, base_len: int) -> tuple[bool, str]:
    """「不新增缺陷」判据：任何一项**硬缺陷**变坏就不换，其余按整本审计结果判断。

    为什么门槛设得这么松：
      · 「顺序倒置数」「残句开头」都是**条目内**的相对指标，重灌常常是把内容
        **还给正确的条目**（2520 字的「伤害表」里混着别人的正文，还回去之后只剩
        442 字；「技术等级」的正文回到本条后，段落边界也跟着重排）。
        用它们当硬门槛会把正确的搬家全部挡掉（实测挡掉 136 条，其中大半是好改动）。
      · 真正的把关在 tools/audit_text.py 的**整本**对比：
        行覆盖率 / 顺序异常条目 / 跨条断句 / 表格腰斩，四项都不许变差。
    这里只挡三种「一看就知道坏了」的情况：变空、暴缩、表格腰斩变多。
    """
    if base_len >= 120 and new["len"] == 0:
        return False, "新正文为空（旧正文非空）"
    if new["dup"] > base["dup"]:
        return False, f"表格腰斩变多（{base['dup']} → {new['dup']}）"
    if base_len >= 400 and new["len"] < 250 and new["len"] < base_len * 0.25:
        return False, f"疑似截断（{base_len} → {new['len']} 字）"
    if new["cont"] < base["cont"] or new["dup"] < base["dup"]:
        return True, (f"改善：残句 {base['cont']}→{new['cont']}，"
                      f"腰斩 {base['dup']}→{new['dup']}，字数 {base_len}→{new['len']}")
    return True, f"字数 {base_len}→{new['len']}（残句 {base['cont']}→{new['cont']}）"


def run_plan(plan_file: Path, base_dir: Path, stage_dir: Path, apply: bool,
             out_lines: list[str], limit: int = 0) -> dict:
    import pymupdf

    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    base_bodies, base_titles = A.load_front(base_dir)
    stage_bodies, _ = A.load_front(stage_dir)
    items = [it for it in plan["items"] if it.get("id") in stage_bodies]
    book = items[0]["category"].split("/")[0] if items else plan_file.stem

    # 独立重建的阅读序（顺序判据用）
    bottom = float(plan.get("content_bottom") or A.CONTENT_BOTTOM)
    pages = sorted({p for it in plan["items"] for p in range(it["pages"][0], it["pages"][1] + 1)})
    doc = pymupdf.open(str(C.ROOT / plan["pdf"]))
    seq = "".join("".join(A.norm(b["text"]) for b in A.read_page(doc[p - 1], bottom))
                  for p in pages)
    doc.close()

    stats: Counter = Counter({"same": 0, "accept": 0, "reject": 0})
    rows: list[str] = []
    for it in items:
        cid = it["id"]
        old = base_bodies.get(cid, "")
        new = stage_bodies.get(cid, "")
        if old == new:
            stats["same"] += 1
            continue
        s_old = signals(old, seq)
        s_new = signals(new, seq)
        ok, why = judge(s_old, s_new, md_len(old))
        stats["accept" if ok else "reject"] += 1
        rows.append(f"| {cid} | {it['title'][:18]} | {'✅' if ok else '⛔'} | {why} |")
        if ok and apply:
            # ⚠️ 不能 rglob(f"{cid}.md")：id 里的 [ ] * ? 是 glob 字符类（太空船系统
            #    条目实测永不匹配）。按施工图 category 直拼路径 + 文件名比对兜底。
            d = base_dir.joinpath(
                *[C.safe_filename(s) for s in it["category"].split("/")])
            target = d / f"{cid}.md"
            if not target.exists():
                target = None
                for p in base_dir.rglob("*.md"):
                    if p.name == f"{cid}.md":
                        target = p
                        break
            if target is None:
                stats["missing_target"] += 1
                continue
            meta, _ = C.parse_front_matter(C.read_text(target))
            meta = C.normalize_fm(meta)
            meta["status"] = "draft"
            C.write_text(target, C.dump_front_matter(meta, new.rstrip() + "\n"))
    out_lines.append(f"### {book}（{plan_file.name}）")
    out_lines.append("")
    out_lines.append(f"- 条目 {len(items)}：无变化 {stats['same']}、接受 {stats['accept']}、"
                     f"拒绝 {stats['reject']}" + ("（已写回 content/）" if apply else "（仅预演）"))
    out_lines.append("")
    if rows:
        out_lines.append("| 条目 | 标题 | 判定 | 说明 |")
        out_lines.append("|---|---|---|---|")
        out_lines.extend(rows[:limit] if limit else rows)
        out_lines.append("")
    return {"book": book, "plan": plan_file.name, **stats}


def main() -> None:
    ap = argparse.ArgumentParser(description="暂存重灌逐条验收")
    ap.add_argument("--plan", default="work/reports/skeleton-plan.json")
    ap.add_argument("--all-plans", action="store_true", help="work/reports 下所有 *-plan*.json 挨个跑")
    ap.add_argument("--base", default="content")
    ap.add_argument("--stage", default="work/_stage/content")
    ap.add_argument("--apply", action="store_true", help="把通过验收的正文写回 base")
    ap.add_argument("--report", default="work/reports/refill-diff.md")
    args = ap.parse_args()

    base_dir = Path(args.base)
    stage_dir = Path(args.stage)
    if not stage_dir.exists():
        C.die(f"暂存区不存在：{stage_dir}（先把 content/ 复制过去再跑 fill_from_pdf --content）")

    if args.all_plans:
        plans = sorted(C.REPORT_DIR.glob("*-plan*.json"))
    else:
        plans = [Path(args.plan)]
        if not plans[0].is_absolute():
            plans[0] = C.ROOT / plans[0]

    out: list[str] = ["# 重灌逐条验收报告", "",
                      f"- 基准：`{base_dir}`　暂存：`{stage_dir}`　"
                      f"{'**已写回**' if args.apply else '仅预演'}",
                      ""]
    totals = Counter()
    for p in plans:
        if not p.exists():
            continue
        try:
            r = run_plan(p, base_dir, stage_dir, args.apply, out)
        except Exception as e:                      # 单本失败不拖垮整轮
            out.append(f"### {p.name}\n\n- ⚠ 跳过：{e}\n")
            continue
        totals.update(r)
        print(f"{r['book']:<12} 无变化 {r['same']:<4} 接受 {r['accept']:<4} 拒绝 {r['reject']:<4}")
        (Path(args.report)).write_text("\n".join(out), encoding="utf-8")

    print()
    print(f"合计：无变化 {totals['same']}　接受 {totals['accept']}　拒绝 {totals['reject']}")
    print(f"报告：{args.report}")


if __name__ == "__main__":
    main()
