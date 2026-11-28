#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
项目状态面板 —— 随时运行，看看现在到哪一步了、下一步该干什么。

用法：
  $PY tools\\status.py
  $PY tools\\status.py --long      # 额外列出所有待处理任务包
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

PACK_FILE_RE = re.compile(r"^\d+\.md$")
PLACEHOLDER_CATS = ["速查与指南", "核心书籍", "扩展与资源", "合作内容", "旧版资源", "其余杂项"]


def load_queue_index() -> dict:
    f = C.QUEUE_DIR / "_index.json"
    if not f.exists():
        return {}
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--long", action="store_true", help="列出所有待处理任务包")
    args = ap.parse_args()
    C.ensure_dirs()

    cfg = C.load_site_config()
    print("=" * 64)
    print(f"  项目：{cfg.get('title', '')}   根目录：{C.ROOT}")
    print("=" * 64)

    problems: list[str] = []
    try:
        cats = C.load_categories()
        print(f"\n[配置] 顶层分类 {len(cats)} 项：{' / '.join(cats)}")
        if cats == PLACEHOLDER_CATS:
            problems.append("categories.yml 仍是占位草案，请替换成你自己的顶层分类清单")
    except SystemExit:
        problems.append("categories.yml 读取失败，请检查格式")
        cats = []

    # ---------------- 各阶段计数 ----------------
    manifest = C.manifest_index()
    raw_files = list(C.iter_raw_files())
    extract_files = [p for p in C.EXTRACT_DIR.rglob("*.md")] if C.EXTRACT_DIR.exists() else []
    packs = ([p for p in C.QUEUE_DIR.glob("*.md") if PACK_FILE_RE.match(p.name)]
             if C.QUEUE_DIR.exists() else [])
    incoming = ([p for p in C.INCOMING_DIR.rglob("*.md")
                 if "_done" not in p.parts and not p.name.startswith("_")]
                if C.INCOMING_DIR.exists() else [])
    content_files = list(C.iter_content_files())
    index = load_queue_index()

    print("\n[进度]")
    print(f"  L0 原始文件   raw/                {len(raw_files):>5} 个")
    print(f"  L1 已提取     work/extract/       {len(extract_files):>5} 个")
    print(f"  L2 任务包     work/queue/         {len(packs):>5} 个")
    print(f"  L2 待收纳     work/incoming/      {len(incoming):>5} 个")
    print(f"  L3 入库定稿   content/            {len(content_files):>5} 个")
    print(f"     站点产物   site/               {'有' if (C.SITE_DIR / 'index.htm').exists() else '无':>5}")

    # ---------------- 源文件处理进度 ----------------
    partial = []
    for key, rec in sorted(manifest.items()):
        total = int(rec.get("pages_total") or 0)
        done = len(set(rec.get("pages_done") or []))
        stage = rec.get("stage", "")
        if stage == "extract_failed":
            partial.append((key, "提取失败：" + str(rec.get("error", ""))[:40]))
        elif total and done < total:
            partial.append((key, f"已入库 {done}/{total} 页"))
    if partial:
        print(f"\n[未完成的源文件] {len(partial)} 个")
        for k, why in partial[:8]:
            print(f"    · {k}   {why}")
        if len(partial) > 8:
            print(f"    …… 另有 {len(partial) - 8} 个")

    # ---------------- 待提取 ----------------
    pending_extract = [C.rel(p) for p in raw_files
                       if (manifest.get(C.rel(p)) or {}).get("source_sha1") != C.sha1_file(p)]
    if pending_extract:
        print(f"\n[待提取] {len(pending_extract)} 个（raw 里有、但还没提取或源文件已改动）")
        for k in pending_extract[:10]:
            print(f"    · {k}")
        if len(pending_extract) > 10:
            print(f"    …… 另有 {len(pending_extract) - 10} 个")

    # ---------------- 待处理任务包 ----------------
    pending_packs = [k for k, v in sorted(index.items()) if v.get("status") != "ingested"]
    if pending_packs:
        print(f"\n[待处理任务包] {len(pending_packs)} 个")
        show = pending_packs if args.long else pending_packs[:10]
        for k in show:
            info = index[k]
            pg = info.get("pages")
            tag = f"  P{pg[0]}-{pg[1]}" if pg else ""
            print(f"    · work\\queue\\{k}.md   {info.get('source', '')}{tag}")
        if len(pending_packs) > len(show):
            print(f"    …… 另有 {len(pending_packs) - len(show)} 个（--long 全部列出）")

    # ---------------- content 体检 ----------------
    if content_files:
        bad_cat, no_source, no_pages = [], [], []
        by_status: dict[str, int] = {}
        ids: dict[str, int] = {}
        by_cat: dict[str, int] = {}
        for p in content_files:
            meta = C.normalize_fm(C.parse_front_matter(C.read_text(p))[0])
            cat = str(meta.get("category") or "")
            by_cat[cat] = by_cat.get(cat, 0) + 1
            st = str(meta.get("status") or "draft")
            by_status[st] = by_status.get(st, 0) + 1
            if cats and not C.check_category(cat, cats)[0]:
                bad_cat.append(f"{C.rel(p)}  →  {cat}")
            src = meta.get("source") or {}
            if not src.get("file"):
                no_source.append(C.rel(p))
            elif not src.get("pages"):
                no_pages.append(C.rel(p))
            i = str(meta.get("id") or "")
            if i:
                ids[i] = ids.get(i, 0) + 1
        dup = [i for i, n in ids.items() if n > 1]

        print("\n[内容分布]")
        shown = [(c, n) for c, n in sorted(by_cat.items()) if n]
        for cat, n in shown[:16]:
            print(f"    {cat:<34}{n:>4} 条")
        if len(shown) > 16:
            print(f"    …… 另有 {len(shown) - 16} 个分类")

        stub = by_status.get("stub", 0)
        stub_count = stub
        draft = by_status.get("draft", 0)
        reviewed = by_status.get("reviewed", 0)
        print("\n[内容体检]")
        bar_total = max(1, len(content_files))
        print(f"  待填充(stub)：{stub:>4}　待核对(draft)：{draft:>4}　"
              f"已核对(reviewed)：{reviewed:>4}　共 {len(content_files)}")
        filled = len(content_files) - stub
        print(f"  填充进度：{filled}/{bar_total}（{filled * 100 // bar_total}%）")
        if bad_cat:
            print(f"  ! 分类越界 {len(bad_cat)} 条：")
            for x in bad_cat[:5]:
                print(f"      {x}")
        if no_source:
            print(f"  ! 缺少 source.file 标注 {len(no_source)} 条")
        if no_pages:
            print(f"  ·  无页码标注 {len(no_pages)} 条（非分页文档属正常）")
        if dup:
            print(f"  ! id 重复：{', '.join(dup[:5])}")

    # ---------------- 下一步 ----------------
    print("\n[下一步]")
    steps = []
    if pending_extract:
        steps.append("运行 extract.py 提取新文件")
    if incoming:
        steps.append("运行 ingest.py 收纳 work\\incoming\\ 里的返回结果")
    if pending_packs and not incoming:
        steps.append(f"处理任务包 work\\queue\\{pending_packs[0]}.md（连同 .prompt.md 里的说明交给 AI）")
        steps.append("然后把 AI 输出存成 work\\incoming\\%s.md" % pending_packs[0])
    if stub_count:
        steps.append(f"还有 {stub_count} 条骨架待填充 —— 按 work\\reports\\skeleton-plan.json "
                     f"里记的源文件与页码区间逐条填正文，填完把 status 改成 draft")
    elif draft:
        steps.append(f"{draft} 条待核对（页脚显示「待核对」）—— 抽检无误后把 status 改成 reviewed，"
                     f"标记即消失")
    if content_files and not (C.SITE_DIR / "index.htm").exists():
        steps.append("运行 build_site.py 生成站点")
    if not raw_files and not content_files:
        steps.append("把要收录的 docx / txt / pdf 丢进 raw\\")
    if not steps:
        steps.append("全部已处理完毕，可运行 build_site.py 重建站点")
    for i, s in enumerate(steps, 1):
        print(f"  {i}) {s}")

    if problems:
        print("\n[待处理事项]")
        for i, p in enumerate(problems, 1):
            print(f"  {i}) {p}")
    print()


if __name__ == "__main__":
    main()
