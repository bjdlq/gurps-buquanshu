#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
L1 收纳器 —— work/incoming/*.md → content/

职责：
  · 解析 AI 返回的 `=== FILE: xxx.md ===` 分块
  · 校验 front matter（必填字段 + 分类必须命中枚举）
  · 生成稳定 id、把图片从提取目录搬进 assets/
  · 来源信息以 work/queue/_index.json 为准（不盲信 AI 写的）
  · 更新 manifest.jsonl（记录已入库页码与条目），实现增量
  · 不合格的丢进 work/reports/reject/ 并说明原因

用法：
  $PY tools\\ingest.py                # 正常入库
  $PY tools\\ingest.py --dry-run      # 只报告不写盘
  $PY tools\\ingest.py --strict       # 有任何警告也拒绝
  $PY tools\\ingest.py --keep         # 处理完不把 incoming 文件移进 _done/
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

FILE_MARK_RE = re.compile(r"^[ \t]*={3,}[ \t]*FILE:[ \t]*(.*?)[ \t\r]*={3,}[ \t\r]*$", re.M)
PACK_RE = re.compile(r"^(\d{3})")
IMG_RE = re.compile(r"(!\[[^\]]*\]\()([^)\s]+)(\))|(<img\b[^>]*?\bsrc=[\"'])([^\"']+)([\"'])",
                    re.I)


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def split_blocks(text: str) -> list[tuple[str, str]]:
    """按 `=== FILE: path ===` 切分，返回 [(建议路径, 内容)]。
    没有标记时整份作为一块，建议路径为空。"""
    marks = list(FILE_MARK_RE.finditer(text))
    if not marks:
        return [("", text)]
    blocks = []
    for i, m in enumerate(marks):
        start = m.end()
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        blocks.append((m.group(1).strip(), text[start:end].strip()))
    return blocks


def load_index(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def existing_ids(content_dir: Path) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for p in content_dir.rglob("*.md"):
        if "_meta" in p.parts or p.name.startswith("_"):
            continue
        meta, _ = C.parse_front_matter(C.read_text(p))
        i = str((meta or {}).get("id") or "").strip()
        if i:
            out[i] = p
    return out


def unique_id(base: str, taken: dict[str, Path], self_path: Path | None) -> str:
    if base not in taken or taken.get(base) == self_path:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def resolve_images(body: str, extract_rel: str, source_stem: str,
                   content_dir: Path, dry: bool,
                   warnings: list[str], missing: list[str]) -> str:
    """把正文里的图片引用落到 assets/<源文件名>/ 下，返回改写后的正文。"""
    if not extract_rel:
        return body
    stem_path = Path(extract_rel)
    stem = stem_path.name[:-3] if stem_path.name.endswith(".md") else stem_path.name
    src_assets = stem_path.parent / (stem + ".assets")

    def repl(m: re.Match) -> str:
        raw = m.group(2) or m.group(5) or ""
        base = Path(raw.replace("\\", "/")).name
        if not base:
            return m.group(0)
        target = C.ASSETS_DIR / source_stem / base
        found = None
        if src_assets.exists():
            cand = src_assets / base
            if cand.exists():
                found = cand
            else:  # 允许 AI 改了大小写或放了子目录
                hits = [p for p in src_assets.rglob("*") if p.name.lower() == base.lower()]
                found = hits[0] if hits else None
        if found:
            if not dry:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(found, target)
            new = f"assets/{source_stem}/{base}"
        elif target.exists():
            new = f"assets/{source_stem}/{base}"
        else:
            missing.append(base)
            new = raw
        if m.group(1):        # markdown ![]()
            return m.group(1) + new + m.group(3)
        return m.group(4) + new + m.group(6)   # <img src="">

    return IMG_RE.sub(repl, body)


def main() -> None:
    ap = argparse.ArgumentParser(description="work/incoming/ → content/ 收纳器")
    ap.add_argument("--incoming", default=str(C.INCOMING_DIR))
    ap.add_argument("--content", default=str(C.CONTENT_DIR))
    ap.add_argument("--index", default=str(C.QUEUE_DIR / "_index.json"))
    ap.add_argument("--dry-run", action="store_true", help="只报告，不写任何文件")
    ap.add_argument("--strict", action="store_true", help="出现任何警告也拒绝该条目")
    ap.add_argument("--keep", action="store_true", help="不把 incoming 文件移进 _done/")
    args = ap.parse_args()

    C.ensure_dirs()
    incoming = Path(args.incoming).resolve()
    content_dir = Path(args.content).resolve()
    index_file = Path(args.index).resolve()

    if not incoming.exists():
        C.print_report("收纳完成", [("incoming 目录不存在", C.rel(incoming))])
        return

    cats = C.load_categories()
    index = load_index(index_file)
    taken = existing_ids(content_dir)
    manifest = C.manifest_index()

    files = [p for p in sorted(incoming.rglob("*.md"))
             if "_done" not in p.parts and not p.name.startswith("_")
             and not p.name.endswith(".prompt.md")]
    if not files:
        C.print_report("收纳完成", [("incoming 里没有待处理文件", 0),
                                    ("提示", "把 AI 的输出存成 work\\incoming\\NNN.md")])
        return

    report = {"at": now(), "dry_run": args.dry_run, "packs": []}
    touched: dict[str, dict] = {}      # source_key → {pages:set, items:list}
    rejected: list[dict] = []
    written: list[str] = []
    done: list[Path] = []

    for f in files:
        m = PACK_RE.match(f.stem)
        pack_id = m.group(1) if m else ""
        pinfo = index.get(pack_id, {}) if pack_id else {}
        source_key = pinfo.get("source_key") or ""
        source_name = pinfo.get("source") or ""
        source_stem = Path(source_name).stem if source_name else "未归类"
        text = C.read_text(f)
        blocks = split_blocks(text)
        pack_items, pack_reject = [], []

        for bi, (suggested, block) in enumerate(blocks, 1):
            if not block.strip():
                continue
            meta, body = C.parse_front_matter(block)
            if not meta:
                pack_reject.append({"block": bi, "reason": "缺少 front matter（--- 包裹的头部）",
                                    "excerpt": block[:200]})
                continue
            meta = C.normalize_fm(meta)
            warns: list[str] = []

            title = str(meta.get("title") or "").strip()
            if not title:
                pack_reject.append({"block": bi, "reason": "title 为空", "excerpt": block[:200]})
                continue
            meta["title"] = title

            category = str(meta.get("category") or "").strip()
            ok, top = C.check_category(category, cats)
            if not ok:
                pack_reject.append({"block": bi, "reason": f"分类「{top}」不在枚举内",
                                    "title": title})
                continue

            # ---- 来源以 pack 索引为准；页码保留 AI 的细粒度结果 ----
            src = dict(meta.get("source") or {})
            if pinfo:
                if src.get("file") and src.get("file") != source_name:
                    warns.append(f"AI 写的来源「{src.get('file')}」与任务包「{source_name}」不一致，已按任务包为准")
                src["file"] = source_name
                src["key"] = source_key
                ppages = pinfo.get("pages")
                pg = src.get("pages")
                if ppages:
                    good = (isinstance(pg, (list, tuple)) and len(pg) == 2
                            and str(pg[0]).isdigit() and str(pg[1]).isdigit()
                            and int(ppages[0]) <= int(pg[0]) <= int(pg[1]) <= int(ppages[1]))
                    if good:
                        src["pages"] = [int(pg[0]), int(pg[1])]
                    else:
                        if pg:
                            warns.append(f"AI 写的页码 {pg} 超出任务包范围 {ppages}，已按整包范围标注")
                        src["pages"] = list(ppages)
                else:
                    src.pop("pages", None)
            meta["source"] = {k: v for k, v in src.items()
                              if v not in (None, "", [], {})}

            # ---- id ----
            explicit = str(meta.get("id") or "").strip()
            if explicit:
                cid = C.safe_filename(explicit)
                meta["id"] = cid
            else:
                base = (f"{C.safe_filename(Path(source_name).stem)}-{pack_id}-{bi:02d}"
                        if pack_id else f"{C.safe_filename(Path(source_name).stem)}-{bi:02d}")
                cid = unique_id(base, taken, None)
                meta["id"] = cid
            target = content_dir.joinpath(*[C.safe_filename(s) for s in category.split("/")]) / f"{cid}.md"
            old = taken.get(cid)
            if old and old.resolve() != target.resolve():
                warns.append(f"id「{cid}」已存在于 {C.rel(old)}，本次改写到新分类路径")

            if args.strict and warns:
                pack_reject.append({"block": bi, "reason": "strict 模式：有警告即拒绝",
                                    "warnings": warns, "title": title})
                continue

            # ---- 图片 ----
            missing: list[str] = []
            body = resolve_images(body, pinfo.get("extract", ""), source_stem,
                                  content_dir, args.dry_run, warns, missing)
            if missing:
                warns.append(f"以下图片在提取目录里找不到，引用保持原样：{', '.join(missing[:5])}")

            meta["source"] = {k: v for k, v in meta["source"].items() if v not in (None, "", [], {})}
            out_text = C.dump_front_matter(meta, body.strip() + "\n")

            if not args.dry_run:
                if old and old.resolve() != target.resolve():
                    old.unlink()
                C.write_text(target, out_text)
                taken[cid] = target
                written.append(C.rel(target))

            act = "更新" if old and old.resolve() == target.resolve() else "新增"
            pack_items.append({"id": cid, "title": title, "category": category,
                               "path": C.rel(target), "action": act,
                               "source": meta["source"].get("file", ""),
                               "pages": meta["source"].get("pages"),
                               "warnings": warns})
            # 覆盖页按"任务包"记账：一个包处理完即代表其页码区间已覆盖
            if source_key:
                t = touched.setdefault(source_key, {"pages": set(), "items": []})
                ppages = pinfo.get("pages")
                if ppages:
                    try:
                        t["pages"].update(range(int(ppages[0]), int(ppages[1]) + 1))
                    except (TypeError, ValueError):
                        pass
                elif pinfo.get("paged") is False:
                    t["pages"].add(1)      # 非分页源文件：整份即第 1 页
                t["items"].append(C.rel(target))

        report["packs"].append({"file": C.rel(f), "pack": pack_id,
                                "source": source_name, "items": pack_items,
                                "rejected": pack_reject})
        rejected.extend([{**r, "from": C.rel(f), "pack": pack_id} for r in pack_reject])

        if not args.dry_run:
            if pack_id in index and pack_items:
                index[pack_id]["status"] = "ingested"
                index[pack_id]["ingested_at"] = now()
            # 拒收的内容单独存一份，方便你手改后重投
            if pack_reject:
                rej_dir = report_dir() / "reject"
                rej_dir.mkdir(parents=True, exist_ok=True)
                lines = [f"<!-- 拒收原因：{json.dumps(r['reason'], ensure_ascii=False)} -->" for r in pack_reject]
                (rej_dir / f"{f.stem}.reject.md").write_text(
                    "\n".join(lines) + "\n\n" + text, encoding="utf-8")
            if not pack_reject:
                done.append(f)

    # ---- 写回 manifest / 索引 ----
    if not args.dry_run:
        for key, info in touched.items():
            rec = dict(manifest.get(key) or {"key": key})
            pages = set(rec.get("pages_done") or []) | info["pages"]
            items = list(rec.get("items") or [])
            for it in info["items"]:
                if it not in items:
                    items.append(it)
            packs = list(rec.get("packs") or [])
            remain = [p for p in packs
                      if index.get(p, {}).get("status") != "ingested"]
            rec.update({"pages_done": sorted(pages), "items": items,
                        "stage": "ingested" if not remain else "partial",
                        "updated": now()})
            C.upsert_manifest(rec)
        (index_file).write_text(json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True),
                                encoding="utf-8")
        for f in done:
            d = incoming / "_done"
            d.mkdir(parents=True, exist_ok=True)
            try:
                shutil.move(str(f), str(d / f.name))
            except OSError:
                pass

    rep = report_dir() / "ingest-report.json"
    rep.parent.mkdir(parents=True, exist_ok=True)
    rep.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    new_n = sum(1 for p in report["packs"] for i in p["items"] if i["action"] == "新增")
    upd_n = sum(1 for p in report["packs"] for i in p["items"] if i["action"] == "更新")
    C.print_report("收纳完成" + ("（预演，未写盘）" if args.dry_run else ""), [
        ("处理 incoming 文件", len(files)),
        ("新增条目", new_n),
        ("更新条目", upd_n),
        ("拒收条目", len(rejected)),
        ("报告", C.rel(rep)),
    ])
    for p in report["packs"]:
        tag = f"[{p['pack']}] " if p["pack"] else ""
        print(f"  {tag}{p['file']}")
        for i in p["items"]:
            pg = i["pages"]
            print(f"      ✔ {i['action']}  {i['path']}"
                  + (f"   P{pg[0]}-{pg[1]}" if pg else ""))
            for w in i["warnings"]:
                print(f"        ⚠ {w}")
        for r in p["rejected"]:
            print(f"      ✘ 第 {r['block']} 块被拒：{r['reason']}")
    if rejected:
        print(f"\n  被拒内容已存到 {C.rel(report_dir() / 'reject')}，改好可重投。")
    print()


def report_dir() -> Path:
    return C.REPORT_DIR


if __name__ == "__main__":
    main()
