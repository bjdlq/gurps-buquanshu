#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
L1 切片器 —— work/extract/*.md → work/queue/NNN.md + NNN.prompt.md

把提取产物切成"任务包"，每个包就是你要送进 AI 的一次输入。
同时维护 work/queue/_index.json，记录每个包对应哪个源文件、覆盖哪些页，
这个索引是后续 ingest 判定来源的**权威依据**（不依赖 AI 是否写对）。

切片模式：
  file  一个提取产物 = 一个包
  page  按页分组，每 --pages-per-pack 页一个包（适合大 PDF）
  auto  默认：体积小就整份一个包；太大就按页/段落切到 --max-chars 以下

用法：
  $PY tools\\make_queue.py
  $PY tools\\make_queue.py --mode page --pages-per-pack 2
  $PY tools\\make_queue.py --force          # 已切过的也重切
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

QUEUE_META_RE = re.compile(r"^<!--queue:\s*(\{.*?\})\s*-->[ \t]*$")


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def load_index(path: Path) -> dict:
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            print(f"[警告] {path.name} 解析失败，将重建。")
    return {}


def save_index(path: Path, index: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True),
                    encoding="utf-8")


def group_pages(pages: list[tuple[int, str]], max_chars: int,
                per_pack: int) -> list[list[tuple[int, str]]]:
    """按体积与页数上限把 (页码, 文本) 分组成若干包。"""
    groups: list[list[tuple[int, str]]] = []
    cur: list[tuple[int, str]] = []
    size = 0
    for pno, text in pages:
        too_big = cur and (size + len(text) > max_chars)
        too_many = per_pack and len(cur) >= per_pack
        if too_big or too_many:
            groups.append(cur)
            cur, size = [], 0
        cur.append((pno, text))
        size += len(text)
    if cur:
        groups.append(cur)
    return groups


def group_by_size(text: str, max_chars: int) -> list[str]:
    """无分页标记时，按空行边界切分到 max_chars 以下。"""
    if len(text) <= max_chars:
        return [text]
    chunks, cur = [], ""
    for para in text.split("\n\n"):
        if cur and len(cur) + len(para) + 2 > max_chars:
            chunks.append(cur.rstrip())
            cur = ""
        cur += para + "\n\n"
    if cur.strip():
        chunks.append(cur.rstrip())
    return chunks or [text]


def build_pack_text(pack_id: str, info: dict, body: str) -> str:
    meta = json.dumps({"pack": pack_id, **info}, ensure_ascii=False, sort_keys=True)
    pages = info.get("pages")
    page_line = (f"- 覆盖页码：{pages[0]} - {pages[1]}（正文中以 `=== PAGE n ===` 标记分页）"
                 if pages else "- 覆盖页码：无（源文件没有分页信息）")
    return (f"<!--queue: {meta} -->\n\n"
            f"# 任务包 {pack_id}\n\n"
            f"- 源文件：{info.get('source')}\n"
            f"{page_line}\n"
            f"- 提取产物：{info.get('extract')}\n\n"
            f"---\n\n{body.strip()}\n")


def build_prompt(template: str, cats: list[str], pack_id: str, info: dict) -> str:
    bullet = "\n".join(f"- {c}" for c in cats)
    text = template.replace("{{CATEGORIES}}", bullet)
    pages = info.get("pages")
    head = (f"<!-- 任务包 {pack_id} ｜ 源文件 {info.get('source')} ｜ "
            f"页码 {pages[0]}-{pages[1] if pages else ''} -->\n\n"
            if pages else
            f"<!-- 任务包 {pack_id} ｜ 源文件 {info.get('source')} -->\n\n")
    return head + text


def main() -> None:
    ap = argparse.ArgumentParser(description="work/extract/ → work/queue/ 切片器")
    ap.add_argument("--extract", default=str(C.EXTRACT_DIR))
    ap.add_argument("--queue", default=str(C.QUEUE_DIR))
    ap.add_argument("--mode", default="auto", choices=["auto", "file", "page"])
    ap.add_argument("--pages-per-pack", type=int, default=3)
    ap.add_argument("--max-chars", type=int, default=18000)
    ap.add_argument("--force", action="store_true", help="已切过的也重切")
    ap.add_argument("--only", default="", help="只处理路径包含该字符串的产物")
    args = ap.parse_args()

    C.ensure_dirs()
    extract_dir = Path(args.extract).resolve()
    queue_dir = Path(args.queue).resolve()
    queue_dir.mkdir(parents=True, exist_ok=True)
    index_file = queue_dir / "_index.json"
    # 说明模板属于配置，放在 content/_meta/ 下才不会随 work/ 一起被清空
    template_candidates = [C.META_DIR / "prompt-template.md",
                           queue_dir / "_prompt_template.md"]
    template_file = next((p for p in template_candidates if p.exists()), None)

    if not extract_dir.exists():
        C.die(f"找不到提取目录：{extract_dir}")
    if template_file is None:
        C.die("找不到说明模板，请确认存在：content\\_meta\\prompt-template.md")

    template = template_file.read_text(encoding="utf-8")
    if "{{CATEGORIES}}" not in template:
        C.die(f"{C.rel(template_file)} 里缺少 {{{{CATEGORIES}}}} 占位符。")
    cats = C.load_categories()

    index = load_index(index_file)
    manifest = C.manifest_index()
    by_extract = {str(e.get("extract", "")): e for e in manifest.values() if e.get("extract")}

    products = sorted(p for p in extract_dir.rglob("*.md") if not p.name.startswith("_"))
    if args.only:
        products = [p for p in products if args.only in str(p)]

    next_id = max([int(k) for k in index if k.isdigit()] or [0]) + 1
    made: list[dict] = []
    skipped = 0

    for prod in products:
        rel_prod = C.rel(prod)
        rec = by_extract.get(rel_prod) or {}
        key = rec.get("key", rel_prod)
        source_name = Path(key).name

        # 已完成（全部页入库）的跳过
        total = int(rec.get("pages_total") or rec.get("pages") or 0)
        done_pages = set(rec.get("pages_done") or [])
        if (not args.force and rec.get("stage") == "ingested"
                and total and len(done_pages) >= total):
            skipped += 1
            continue
        if not args.force and rec.get("stage") in ("queued", "ingested") and rec.get("packs"):
            skipped += 1
            continue

        text = C.read_text(prod)
        meta, body = C.parse_extract_meta(text)
        paged = bool(meta.get("paged"))
        pages_total = int(meta.get("pages") or 1)

        # ---- 切片 ----
        slices: list[tuple[tuple[int, int] | None, str]] = []
        if args.mode == "file":
            slices.append(((1, pages_total) if paged else None, body))
        elif not paged:
            for ch in group_by_size(body, args.max_chars):
                slices.append((None, ch))
        else:
            per = args.pages_per_pack if args.mode == "page" else 0
            for grp in group_pages(C.split_pages(body), args.max_chars, per):
                rng = (grp[0][0], grp[-1][0])
                chunk = "\n\n".join(
                    f"=== PAGE {n} ===\n\n{t.strip()}" for n, t in grp if t.strip())
                slices.append((rng, chunk))

        if not any(s[1].strip() for s in slices):
            print(f"  · {rel_prod}  →  内容为空，跳过")
            continue

        packs_here = []
        for rng, chunk in slices:
            if not chunk.strip():
                continue
            pack_id = f"{next_id:03d}"
            next_id += 1
            info = {"source": source_name, "source_key": key, "extract": C.rel(prod),
                    "paged": paged}
            if rng:
                info["pages"] = [rng[0], rng[1]]
            (queue_dir / f"{pack_id}.md").write_text(
                build_pack_text(pack_id, info, chunk), encoding="utf-8", newline="\n")
            (queue_dir / f"{pack_id}.prompt.md").write_text(
                build_prompt(template, cats, pack_id, info), encoding="utf-8", newline="\n")
            index[pack_id] = {**info, "at": now(), "status": "pending"}
            packs_here.append(pack_id)
            made.append({"pack": pack_id, "source": source_name,
                         "pages": info.get("pages"), "chars": len(chunk)})

        print(f"  · {rel_prod}  →  {len(packs_here)} 个包：{', '.join(packs_here)}")

        # 更新 manifest
        entry = dict(rec)
        entry.update({"key": key, "stage": "queued", "extract": C.rel(prod),
                      "pages_total": pages_total,
                      "packs": sorted(set(list(entry.get("packs") or []) + packs_here)),
                      "updated": now()})
        entry.setdefault("pages_done", [])
        entry.setdefault("items", [])
        entry.setdefault("extract_sha1", C.sha1_file(prod))
        C.upsert_manifest(entry)
        manifest[key] = entry

    save_index(index_file, index)

    C.print_report("切片完成", [
        ("生成任务包", len(made)),
        ("跳过（已切/已入库）", skipped),
        ("队列目录", C.rel(queue_dir)),
        ("待处理总数", sum(1 for v in index.values() if v.get("status") == "pending")),
    ])
    pending = [k for k, v in sorted(index.items()) if v.get("status") == "pending"]
    if pending:
        nxt = pending[0]
        info = index[nxt]
        pg = info.get("pages")
        print(f"下一个该处理：work\\queue\\{nxt}.md"
              f"   （{info.get('source')}{'  P' + str(pg[0]) + '-' + str(pg[1]) if pg else ''}）")
        print(f"说明文件：    work\\queue\\{nxt}.prompt.md\n")


if __name__ == "__main__":
    main()
