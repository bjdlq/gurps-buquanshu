#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""站内编辑器的本地服务 —— 静态站点 + /__edit/* 写回 API。

为什么需要它：`python -m http.server` 是只读的，浏览器里的改动存不回 content/。
本服务静态部分原样委托 SimpleHTTPRequestHandler(directory=site)，另开一组
`/__edit/*` 端点负责「读源 md → 保存 → 增量重建」。

安全约定：
  · 默认只监听 127.0.0.1（本机）。加 `--lan` 才监听 0.0.0.0 让手机连；
  · `--lan` 时会生成一个 4 位口令：**写操作必须带口令**，没口令就是只读
    （手机能看能搜，不能改；想改就在页面上输一次口令，存 localStorage）；
  · 一切涉及文件路径的请求先 `resolve()`，必须落在 content/ 内，否则 403；
  · 每次写盘前把原文件快照到 work/backups/，可随时恢复；
  · 写盘串行（threading.Lock），保存时比对 mtime 防止两个标签页互相覆盖。

用法（打开站点.cmd 里那一行）：
    %PY% "%HERE%tools\\preview_server.py" --port 8899
手机/局域网（会打印网址与口令）：
    %PY% "%HERE%tools\\preview_server.py" --lan
"""

from __future__ import annotations

import argparse
import functools
import json
import random
import re
import secrets
import shutil
import socket
import threading
import time
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

sys_path = str(Path(__file__).resolve().parent)
if sys_path not in __import__("sys").path:
    __import__("sys").path.insert(0, sys_path)

import common as C                      # noqa: E402
import build_site as B                  # noqa: E402  复用 collect/render/rebuild
import md_conv                          # noqa: E402

ROOT = C.ROOT
CONTENT_DIR = C.CONTENT_DIR
BACKUP_DIR = C.WORK_DIR / "backups"
# 编辑器「保存失败也要留痕」的草稿 + 机器可读报告（2026-10-23 事故后加）。
# 目录结构：edit-drafts/<时间戳>/drafts.json|report.json|report.md|pages/，
# 固定指针 edit-drafts/LATEST.json；自动草稿单独放 edit-drafts/autosave.json。
DRAFT_DIR = C.WORK_DIR / "edit-drafts"
# 「反馈」的本地收件箱（公网那条路走 Cloudflare KV，见 functions/api/feedback.js）
FEEDBACK_INBOX = C.WORK_DIR / "feedback" / "inbox"
TRASH_DIR = C.WORK_DIR / "trash"
SITE_DIR = C.SITE_DIR

_LOCK = threading.Lock()                # 串行化一切写盘 + 重建

# --readonly：写接口一律 403。**自动化测试必须用它起服务** ——
# 测试要 /__edit/ping 来开启编辑模式（所以不能拿纯静态服务跑），
# 但只要漏挡一个请求就会真的写进 content/：2026-09-23 第十轮就这么把
# 5 个正文文件写坏了（构建期互链被烙进正文、`###` 标题标记丢失）。
_READONLY = False
_state = {"id_map": {}, "loaded_at": 0.0}

TOKEN_HEADER = "X-Edit-Token"
# 空串 = 不要求口令（默认只监听本机，本来就只有自己能连）
_TOKEN = ""


def lan_ip() -> str:
    """探测本机在局域网里的 IP（UDP connect 不会真发包，只是让内核选个出口地址）。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("223.5.5.5", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


# ---------------------------------------------------------------- id-map

def load_id_map(force: bool = False) -> dict:
    """id → {path,title,category,...}。构建产物里有现成的 id-map.json，直接用。

    ⚠️ id-map.json 是 `{id: rec}` 且 **rec 内部不带 id**。下游（find/replace/
    structure）全都要 `rec["id"]`，与其到处补，不如在这里一次性注入。
    """
    if force or not _state["id_map"] or time.time() - _state["loaded_at"] > 5:
        f = SITE_DIR / "id-map.json"
        if f.exists():
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                for k, rec in data.items():
                    rec.setdefault("id", k)
                _state["id_map"] = data
                _state["loaded_at"] = time.time()
            except json.JSONDecodeError:
                _state["id_map"] = {}
    return _state["id_map"]


# ---------------------------------------------------------------- 工具

def _safe_content_path(rel: str) -> Path:
    """把相对路径解析成 content/ 下的绝对路径；越界一律拒绝。

    ⚠️ 三种基准都要吃：
      1. id-map / topic 页的 `data-path` 是 **相对项目根**（`content/地城奇幻/…`，
         见 build_site.collect 的 `path=C.rel(p)`）；
      2. 编辑器自己拼出来的可能已经是相对 content/ 的（`地城奇幻/…`）；
      3. `--content` 沙盒模式下，id-map 里的相对根路径会长成
         `work/_stage/xxx/content/地城奇幻/…` —— 只按 (2) 拼会得到
         `<副本>/work/_stage/xxx/content/…` 这种不存在的路径，
         结果「删除」静默地一个文件都没动（实测踩过）。
    所以先按 (1) 解析并校验落在 CONTENT_DIR 里，不行再退回 (2)。
    """
    rel = str(rel or "").replace("\\", "/").lstrip("/")
    root = CONTENT_DIR.resolve()

    cand = (C.ROOT / rel).resolve()
    if cand == root or root in cand.parents:
        return cand

    low = rel.lower()
    for pref in ("content/", "content\\"):
        if low.startswith(pref):
            rel = rel[len(pref):]
            break
    p = (CONTENT_DIR / rel).resolve()
    if root not in p.parents and p != root:
        raise PermissionError(f"路径越界：{rel}")
    return p


def _snapshot(path: Path) -> Path | None:
    """写盘前快照，返回快照文件路径。"""
    if not path.exists():
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dst = BACKUP_DIR / f"{path.stem}.{stamp}.md"
    shutil.copy2(path, dst)
    return dst


def _prune_empty_dirs() -> int:
    """移动/删除后 content/ 会留下空目录（各生成器也会），自下而上清掉。

    只删**空目录**，绝不碰任何文件；content 根保留。
    """
    n = 0
    for d in sorted((p for p in CONTENT_DIR.rglob("*") if p.is_dir()),
                    key=lambda p: -len(p.parts)):
        try:
            if d != CONTENT_DIR and not any(d.iterdir()):
                d.rmdir()
                n += 1
        except OSError:
            pass
    return n


_DEFER = {"on": False, "ids": set(), "metadata": False}


def _is_node_page(cid: str) -> bool:
    """这条记录是不是「层级页」（node_page）。

    `id-map.json` 只在为真时才带 `node_page` 字段，所以不能用 `in` 判断。
    ⚠️ 用途：`delete` 的 `with_subtree` **只对层级页生效** —— 见那段注释里的
       2026-09-24 事故（前端无条件带这个参数，把「删除本页」放大成「删除整个分类」）。
    """
    rec = _state["id_map"].get(cid) or {}
    return bool(rec.get("node_page"))


def _rebuild(ids: list[str], metadata: bool, index: bool = True) -> dict:
    """增量重建（复用 build_site.run_build，静默模式）。

    index=False 用于「只改 status/notes」：搜索索引内容没变，没必要重出
    那 16MB（主索引 + 11 个分片），不然手机上点一下「已核对」要等近十秒。
    """
    import importlib
    # 批量保存（/__edit/save_batch）期间结构操作会一个接一个地调到这里，
    # 每真建一次都要把 4178 个 md 全解析一遍（7-20 秒）—— 攒起来，最后只建一次。
    if _DEFER["on"]:
        _DEFER["ids"].update(str(i) for i in ids if i)
        _DEFER["metadata"] = _DEFER["metadata"] or bool(metadata)
        return {"deferred": True, "sec": 0}
    # ⚠️ 服务进程是长驻的，import build_site 只在启动时发生一次。
    #    若构建代码改过而服务没重启，这里会用**旧代码**重建，把新产物写回旧格式
    #    （实测：目录树刚加上 id/cat，一次结构操作就把 contents.htm 写回了旧版）。
    #    每次重建前热重载，保证永远跑的是磁盘上的最新构建代码。
    importlib.reload(B)
    t0 = time.time()
    items = B.run_build(CONTENT_DIR, SITE_DIR, only_ids=set(ids),
                        metadata=metadata, index=index, quiet=True)
    load_id_map(force=True)
    return {"items": len(items), "sec": round(time.time() - t0, 2)}


def _find_entries(scope: str, path: str, id_map: dict) -> list[dict]:
    """按范围挑出要扫描的条目，返回 `[{**rec, "id": 条目id}]`。

    ⚠️ id-map 是 `{id: rec}` 且 **rec 内部不带 id**，必须在这儿把 key 补进去，
    否则下游 `rec["id"]` 直接 KeyError。
    """
    with_id = [{**rec, "id": k} for k, rec in id_map.items()]

    def pick(rel: str):
        return next((r for r in with_id if r["path"] == rel), None)

    if scope == "page" and path:
        rec = pick(path)
        return [rec] if rec else []
    if scope in ("folder", "subtree") and path:
        rec = pick(path)
        if rec:
            cat = rec["category"]
            if scope == "folder":                       # 同一层（同级条目）
                return [r for r in with_id if r["category"] == cat]
            # 本层 + 所有子层：category 是 `/` 分隔的路径，前缀匹配即子树
            return [r for r in with_id
                    if r["category"] == cat or r["category"].startswith(cat + "/")]
    return with_id


def _compile_pattern(query: str, *, regex: bool, case: bool, whole: bool):
    if regex:
        flags = 0 if case else re.IGNORECASE
        return re.compile(query, flags)
    q = re.escape(query)
    if whole:
        # 中文没有 \b 边界，用「非中文字符或行首行尾」近似全字匹配
        q = r"(?<![0-9A-Za-z\u4e00-\u9fff])" + q + r"(?![0-9A-Za-z\u4e00-\u9fff])"
    return re.compile(q, 0 if case else re.IGNORECASE)


def _do_find(args: dict) -> dict:
    id_map = load_id_map()
    pat = _compile_pattern(str(args.get("query") or ""),
                           regex=bool(args.get("regex")),
                           case=bool(args.get("case")),
                           whole=bool(args.get("whole")))
    matches, truncated = [], False
    for rec in _find_entries(str(args.get("scope") or "all"),
                             str(args.get("path") or ""), id_map):
        # ⚠️ rec["path"] 是**相对项目根**（content/…），不能拿 CONTENT_DIR 直接拼，
        #    走 _safe_content_path 统一剥前缀。
        try:
            p = _safe_content_path(rec["path"])
        except PermissionError:
            continue
        if not p.exists():
            continue
        try:
            lines = C.read_text(p).split("\n")
        except OSError:
            continue
        for ln_no, line in enumerate(lines, 1):
            if len(matches) >= 400:
                truncated = True
                break
            for m in pat.finditer(line):
                s, e = max(0, m.start() - 30), min(len(line), m.end() + 30)
                matches.append({"path": rec["path"], "id": rec["id"],
                                "title": rec["title"], "category": rec["category"],
                                "url": rec["url"], "line": ln_no,
                                "snippet": line[s:e].strip(),
                                "match": line[m.start():m.end()]})
                if len(matches) >= 400:
                    truncated = True
                    break
        if truncated:
            break
    return {"ok": True, "matches": matches, "count": len(matches),
            "truncated": truncated}


def _do_replace(args: dict) -> dict:
    id_map = load_id_map()
    pat = _compile_pattern(str(args.get("query") or ""),
                           regex=bool(args.get("regex")),
                           case=bool(args.get("case")),
                           whole=bool(args.get("whole")))
    repl = str(args.get("replacement") or "")
    only_ids = set(args.get("ids") or [])
    changed, total, warns = [], 0, []
    with _LOCK:
        for rec in _find_entries(str(args.get("scope") or "all"),
                                 str(args.get("path") or ""), id_map):
            if only_ids and rec["id"] not in only_ids:
                continue
            try:
                p = _safe_content_path(rec["path"])
            except PermissionError as e:
                warns.append(str(e))
                continue
            if not p.exists():
                continue
            raw = C.read_text(p)
            meta, body = C.parse_front_matter(raw)
            # ⚠️ 只替换**正文**。front matter 里是 id / category / source.page 这些
            #    结构字段，被替换掉会直接改掉条目标识与分类（站内链接全断）。
            meta = C.normalize_fm(meta)
            new_body, k = pat.subn(repl, body)
            if not k:
                continue
            _snapshot(p)
            C.write_text(p, C.dump_front_matter(meta, new_body))
            total += k
            changed.append({"id": rec["id"], "path": rec["path"], "count": k})
        if changed:
            meta = bool(args.get("metadata"))
            _rebuild([c["id"] for c in changed], metadata)
    return {"ok": True, "changed": changed, "total": total, "warnings": warns}


def _do_mark(args: dict) -> dict:
    """只改 front matter 的 status / notes，**绝不碰正文**。

    手机上「✓ 已核对 / ⚠ 有问题」用这个：那种场景下根本没打开编辑态，
    走 /__edit/save 会因为 body_md 为空而把正文清掉。
    """
    rel = str(args.get("path") or "")
    p = _safe_content_path(rel)
    if not p.exists():
        return {"ok": False, "error": f"源文件不存在：{rel}"}
    with _LOCK:
        meta, body = C.parse_front_matter(C.read_text(p))
        meta = C.normalize_fm(meta)
        changed: list[str] = []
        st = str(args.get("status") or "").strip()
        if st in ("draft", "reviewed") and meta.get("status") != st:
            meta["status"] = st
            changed.append("status")
        note = str(args.get("note") or "").strip()
        if note:
            old = str(meta.get("notes") or "")
            # 旧的「待改：…」先摘掉再写新的，免得反复标记把 notes 越堆越长
            old = re.sub(r"(^|；)\s*待改：[^；]*", "", old).strip("； ")
            meta["notes"] = (old + "；" if old else "") + "待改：" + note
            changed.append("notes")
        if not changed:
            return {"ok": True, "changed": [], "status": meta.get("status"),
                    "notes": meta.get("notes"), "rebuild": None}
        _snapshot(p)
        C.write_text(p, C.dump_front_matter(meta, body))
        # ⚠️ 重建丢到**后台线程**：一次 collect 要把 3591 条 md 全解析一遍（约 7 秒），
        #    而手机上「已核对」是要一条条点下去的 —— 等 7 秒才给反馈根本没法用。
        #    这里立刻回 ok，前端先把按钮点亮；页面 html 稍后自己变新。
        threading.Thread(target=_rebuild, args=([meta.get("id")], False, False),
                         daemon=True).start()
    return {"ok": True, "changed": changed, "status": meta.get("status"),
            "notes": meta.get("notes"), "rebuild": "async"}


def _sanitize_body(body: str, warns: list) -> str:
    """保存前的正文保洁 —— 只做「怎么看都是构建产物泄漏」的清理，绝不改用户写的字。

    ① **上一页/下一页残留**：2026-09-23 事故 —— editor.js 的 editableRegion()
       曾把 `nav.pager` 收进编辑区，于是每次保存都把「‹上一页 ›下一页」的链接
       文本追加到正文末尾（`content/武术/第一章 历史/MA0301-…md`）。
       现在已经两头排除，但**老文件里可能还留着**，这里兜底剥掉。
    ② 末尾多出来的空行/空格。
    """
    out = body
    hits = re.findall(r"^\[[‹›][^\]]*\]\([^)]*\)\s*(?:\[[‹›][^\]]*\]\([^)]*\))?\s*$",
                      out, re.M)
    if hits:
        out = re.sub(r"^\[[‹›][^\]]*\]\([^)]*\)\s*(?:\[[‹›][^\]]*\]\([^)]*\))?\s*$",
                     "", out, flags=re.M)
        out = re.sub(r"\n{3,}", "\n\n", out)
        warns.append(f"已自动剥掉 {len(hits)} 行「上一页/下一页」残留（这些是构建生成的，不属于正文）")
    return out.strip()


def _heading_bloat(body: str, old_body: str = "") -> list[str]:
    """找出「标题里塞了一整段正文」的块（段首退格或标题里粘贴块级内容）。

    返回超长标题的预览文本，空列表 = 干净。判据与 check.py 共用
    common.heading_bloat_items，避免两边阈值漂移。
    """
    return [it["preview"] for it in C.heading_bloat_items(body, old_body)]


# ---------------------------------------------------------------- 失败留痕
#
# 2026-10-23 事故：批量保存一页校验不过，_do_save_batch 直接 return，服务端
# 一个字节没写、也没留下任何可读的东西；用户浏览器里 27 页改动只存在内存，
# 差点全丢。这里的原则是：**只要请求进来了，失败也落盘** ——
#   · drafts.json：原请求（html/body_md/ops 原样），可直接重放；
#   · report.json：机器可读错误（path/error_kind/line/preview/headings），
#     给 agent 逐页修；
#   · report.md：人看的摘要；
#   · pages/：每页的 html 与转出来的 md，便于对照；
#   · LATEST.json：固定指针，agent 不需要猜时间戳目录。
_DRAFT_KEEP = 20
_AUTOSAVE_MAX = 18 * 1024 * 1024     # /__edit 请求体上限 20MB，留 2MB 余量
_AUTOSAVE_NAME = "autosave.json"


def _draft_root() -> Path:
    DRAFT_DIR.mkdir(parents=True, exist_ok=True)
    return DRAFT_DIR


def _atomic_write_json(p: Path, data: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    C.write_text(tmp, json.dumps(data, ensure_ascii=False, indent=2))
    tmp.replace(p)


def _safe_page_stem(rel: str) -> str:
    stem = Path(str(rel or "page")).stem or "page"
    stem = re.sub(r"[^\w\u4e00-\u9fff.-]+", "_", stem).strip("._") or "page"
    return stem[:80]


def _draft_items(args: dict, source: str) -> list[dict]:
    if source == "save":
        return [args]
    items = args.get("items")
    return items if isinstance(items, list) else []


def _normalize_draft_errors(errors: list[dict]) -> list[dict]:
    out = []
    for e in errors or []:
        e = e or {}
        headings = e.get("headings") or []
        first = headings[0] if headings else {}
        out.append({
            "path": str(e.get("path") or ""),
            "title": str(e.get("title") or ""),
            "id": str(e.get("id") or ""),
            "error_kind": str(e.get("error_kind") or ("heading_bloat" if headings else "error")),
            "error": str(e.get("error") or ""),
            "conflict": bool(e.get("conflict")),
            "headings": headings,
            "line": first.get("line"),
            "preview": first.get("preview"),
            "old_heading": first.get("old_heading"),
            "extra_chars": first.get("extra_chars"),
        })
    return out


def _prune_drafts() -> None:
    try:
        dirs = sorted(
            [p for p in _draft_root().iterdir()
             if p.is_dir() and re.match(r"^\d{8}-\d{6}(?:-\d+)?$", p.name)],
            key=lambda p: p.name, reverse=True)
        for old in dirs[_DRAFT_KEEP:]:
            shutil.rmtree(old, ignore_errors=True)
    except OSError:
        pass


def _write_draft_bundle(args: dict, errors: list[dict], source: str,
                        exc: BaseException | None = None) -> dict:
    """失败也落盘；返回 {draft_dir, report}。本身绝不抛异常。"""
    try:
        root = _draft_root()
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        d = root / stamp
        n = 2
        while d.exists():
            d = root / f"{stamp}-{n}"
            n += 1
        pages_dir = d / "pages"
        pages_dir.mkdir(parents=True, exist_ok=True)

        items = _draft_items(args, source)
        ops = args.get("ops") if isinstance(args.get("ops"), list) else []
        written = []
        for idx, it in enumerate(items, 1):
            if not isinstance(it, dict):
                continue
            rel = str(it.get("path") or "")
            stem = f"{idx:02d}-{_safe_page_stem(rel)}"
            html_in = it.get("html")
            body_md = it.get("body_md")
            rec = {"path": rel, "html": "", "md": ""}
            if html_in is not None:
                hp = pages_dir / f"{stem}.html"
                C.write_text(hp, str(html_in))
                rec["html"] = C.rel(hp)
            if body_md is not None:
                mp = pages_dir / f"{stem}.md"
                C.write_text(mp, str(body_md))
                rec["md"] = C.rel(mp)
            written.append(rec)

        errs = _normalize_draft_errors(errors)
        err_text = f"{type(exc).__name__}: {exc}" if exc is not None else str(args.get("error") or "")
        report = {
            "v": 1,
            "ts": datetime.now().isoformat(timespec="seconds"),
            "ok": False,
            "source": source,
            "error": err_text,
            "draft_dir": str(d),
            "items_total": len(items),
            "items_failed": len(errs),
            "errors": errs,
            "paths": written,
            "how_to_fix": (
                "读 report.json 的 errors[]：path 是要修的页，line/preview/old_heading "
                "直接定位“标题里塞正文”的行；pages/ 下有原始 html 与转换后的 md。"
                "修好后可把 pages 里的 md 用 POST /__edit/save_batch 逐页重存，"
                "或在编辑页点“自动修复并重存”。"
            ),
        }
        _atomic_write_json(d / "report.json", report)
        _atomic_write_json(d / "drafts.json", {
            "v": 1, "ts": report["ts"], "source": source,
            "items": items, "ops": ops,
        })
        lines = [
            "# 保存失败报告",
            "",
            f"- 时间：{report['ts']}",
            f"- 来源：{source}",
            f"- 草稿目录：`{d}`",
            f"- 总数 / 失败：{len(items)} / {len(errs)}",
            f"- 异常：{err_text or '（无）'}",
            "",
            "| 页 | 错误类型 | 行 | 错误 | 预览 |",
            "|----|----------|----|------|------|",
        ]
        for e in errs:
            lines.append(
                f"| `{e['path']}` | {e['error_kind']} | {e['line'] or ''} | "
                f"{str(e['error']).replace('|', '\\|')} | {str(e['preview'] or '').replace('|', '\\|')} |")
        lines += ["", "## 怎么修", "", report["how_to_fix"]]
        C.write_text(d / "report.md", "\n".join(lines) + "\n")
        _atomic_write_json(root / "LATEST.json", {
            "v": 1, "ts": report["ts"], "source": source,
            "draft_dir": str(d), "report": str(d / "report.json"),
            "items_failed": len(errs),
        })
        _prune_drafts()
        return {"draft_dir": str(d), "report": str(d / "report.json")}
    except Exception as e:  # noqa: BLE001  留痕本身失败也不能再抛
        try:
            C.write_text(C.WORK_DIR / "edit-drafts" / "write-error.txt",
                         f"{type(e).__name__}: {e}\n")
        except Exception:  # noqa: BLE001
            pass
        return {"draft_dir": "", "report": "", "error": f"草稿落盘失败：{e}"}


def _autosave_path() -> Path:
    return _draft_root() / _AUTOSAVE_NAME


def _clear_autosave() -> None:
    try:
        _autosave_path().unlink(missing_ok=True)
        _autosave_path().with_name(_AUTOSAVE_NAME + ".tmp").unlink(missing_ok=True)
    except OSError:
        pass


def _do_draft(args: dict) -> dict:
    """GET 之外的自动草稿接口：POST {items, ops} 原子写；{clear:true} 清空。"""
    if args.get("clear"):
        _clear_autosave()
        return {"ok": True, "cleared": True}
    items = args.get("items")
    ops = args.get("ops") or []
    if not isinstance(items, list) or not isinstance(ops, list):
        return {"ok": False, "error": "items / ops 必须是数组"}
    data = {"v": 1, "ts": int(time.time() * 1000),
            "items": items, "ops": ops}
    text = json.dumps(data, ensure_ascii=False)
    if len(text.encode("utf-8")) > _AUTOSAVE_MAX:
        return {"ok": False, "error": "草稿超过 18MB，未保存（先在页面点“导出改动”下载 JSON）"}
    _atomic_write_json(_autosave_path(), data)
    return {"ok": True, "path": C.rel(_autosave_path()), "items": len(items), "ops": len(ops)}


def _read_autosave() -> dict | None:
    p = _autosave_path()
    if not p.exists():
        return None
    try:
        data = json.loads(C.read_text(p))
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return None
    return data



def _prepare_save(rel: str, args: dict) -> dict:
    """保存一页前的**纯计算**：读源文件 → HTML/MD 转正文 → 全套校验。不写任何东西。

    拆出来是为了 /__edit/save_batch：批量保存必须「全部页都通过校验才写」，
    否则用户点一次「保存全部」只写进去一半、另一半报错，比不保存还难收拾。
    返回值 ok=True 时带 p / meta / body，调用方负责写盘与快照。
    """
    p = _safe_content_path(rel)
    if not p.exists():
        return {"ok": False, "path": rel, "error": f"源文件不存在：{rel}"}
    raw = C.read_text(p)
    meta, _old_body = C.parse_front_matter(raw)
    meta = C.normalize_fm(meta)

    # 正文来源二选一：html（所见即所得）交给 md_conv 转回 Markdown；
    # body_md（源码模式）直接落盘。
    id_map = load_id_map()
    html_in = args.get("html")
    if html_in is not None:
        new_body, conv_warns = md_conv.html_to_markdown(str(html_in), rel, id_map)
        new_body = new_body.strip()
    else:
        new_body = str(args.get("body_md") or "").strip()
        conv_warns = []
    new_body = _sanitize_body(new_body, conv_warns)

    # 「标题里塞了正文」的拦截：
    #   · repair=true：先尝试把「旧标题前缀 + 多出的正文」拆回普通段落；
    #   · 拆完还超标、或用户明确 force=true：放行并记 forced；
    #   · 否则拒绝，但把机器可读的 headings[] 一起回给前端/报告。
    old_body = _old_body
    bloat_items = C.heading_bloat_items(new_body, old_body)
    repair_fixes: list[dict] = []
    forced = False
    if bloat_items and args.get("repair"):
        repaired, repair_fixes = C.repair_headings(new_body, old_body)
        if repair_fixes:
            new_body = _sanitize_body(repaired, conv_warns)
            bloat_items = C.heading_bloat_items(new_body, old_body)
    if bloat_items:
        if args.get("force"):
            forced = True
        else:
            hint = ("已尝试自动修复，仍有 " if args.get("repair") else "")
            return {"ok": False, "path": rel, "error_kind": "heading_bloat",
                    "headings": bloat_items,
                    "heading_bloat": [it["preview"] for it in bloat_items],
                    "error": f"检测到 {len(bloat_items)} 个标题其实是整段正文"
                             f"（多半是段首退格或把整块内容粘进了标题）。{hint}"
                             f"请点「自动修复并重存」，或确认后强存。"}

    new_title = str(args.get("title") or "").strip()
    title_changed = False
    if new_title and new_title != meta.get("title"):
        meta["title"] = new_title
        title_changed = True
    new_status = str(args.get("status") or "").strip()
    if new_status in ("draft", "reviewed") and new_status != meta.get("status"):
        meta["status"] = new_status

    cats = C.load_categories()
    warns = C.validate_fm(meta, new_body, cats) + conv_warns
    fatal = [w for w in warns if "无法解析" in w or "枚举" in w or "为空" in w]
    if fatal:
        return {"ok": False, "path": rel, "error": "；".join(fatal), "warnings": warns}

    mtime = args.get("base_mtime")
    if mtime and p.exists() and abs(p.stat().st_mtime - float(mtime)) > 1.5:
        return {"ok": False, "path": rel, "conflict": True,
                "error": "文件已被另一个窗口修改过，请刷新后重试（409）"}

    return {"ok": True, "path": rel, "p": p, "meta": meta, "body": new_body,
            "warns": warns, "title_changed": title_changed,
            "repair_fixes": repair_fixes, "forced": forced}


def _do_save(args: dict) -> dict:
    """单页保存入口：异常/校验失败都要落草稿，成功才清自动草稿。"""
    try:
        return _do_save_impl(args)
    except Exception as exc:  # noqa: BLE001
        bundle = _write_draft_bundle(args, [], "exception", exc)
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", **bundle}


def _do_save_impl(args: dict) -> dict:
    rel = str(args.get("path") or "")
    prep = _prepare_save(rel, args)
    if not prep.get("ok"):
        bundle = _write_draft_bundle(args, [prep], "save")
        return {k: v for k, v in prep.items()
                if k not in ("p", "meta", "body", "warns", "title_changed")} | bundle
    p, meta = prep["p"], prep["meta"]
    with _LOCK:
        snap = _snapshot(p)
        C.write_text(p, C.dump_front_matter(meta, prep["body"]))
        # 标题变了 → 页面文件名与目录树都要跟着变：整站重建（元数据层）
        rebuild_info = _rebuild([meta.get("id")], metadata=prep["title_changed"])
    _clear_autosave()
    return {"ok": True, "warnings": prep["warns"], "snapshot": C.rel(snap) if snap else None,
            "title_changed": prep["title_changed"], "rebuild": rebuild_info,
            "repair_fixes": prep.get("repair_fixes") or [],
            "forced": bool(prep.get("forced")), "draft_dir": None}


def _do_save_batch(args: dict) -> dict:
    """批量保存入口：异常也要落草稿；成功才清自动草稿。"""
    try:
        return _do_save_batch_impl(args)
    except Exception as exc:  # noqa: BLE001
        bundle = _write_draft_bundle(args, [], "exception", exc)
        return {"ok": False, "errors": [], "saved": 0, "ops": 0,
                "error": f"{type(exc).__name__}: {exc}", **bundle}


def _do_save_batch_impl(args: dict) -> dict:
    """一次写完「编辑模式」里攒下的全部改动：N 页正文 + M 项目录结构改动。

    为什么要有这个端点：用户 2026-09-23 的要求是「等我把改动都做完后，
    再点击保存，就一并保存」。老实现一页一存、每存一次还要整站增量重建
    （7-20 秒），攒十页就是十次重建，根本没法用。

    流程刻意分成三段，保证「要么都写、要么都不写」：
      1. 全部页先跑 _prepare_save（纯校验，一个字不写）；
      2. 有任意一页不过 → 直接返回，磁盘保持原样；
      3. 全过 → 逐页写（每页先快照）→ 按顺序执行目录 op（_DEFER 把每个 op
         自己的重建攒起来）→ 最后**只重建一次**。
    """
    items = args.get("items") or []
    ops = args.get("ops") or []
    if not isinstance(items, list) or not isinstance(ops, list):
        return {"ok": False, "error": "items / ops 必须是数组"}

    preps: list[dict] = []
    errors: list[dict] = []
    for it in items:
        prep = _prepare_save(str((it or {}).get("path") or ""), it or {})
        if prep.get("ok"):
            preps.append(prep)
        else:
            errors.append({"path": prep.get("path"), "error": prep.get("error"),
                           "error_kind": prep.get("error_kind") or "error",
                           "headings": prep.get("headings") or [],
                           "heading_bloat": prep.get("heading_bloat"),
                           "conflict": prep.get("conflict")})
    if errors:
        bundle = _write_draft_bundle(args, errors, "save_batch")
        return {"ok": False, "errors": errors, "saved": 0, "ops": 0,
                "error": f"{len(errors)} 页没通过校验，本次正文一个字都没写"
                         f"（改动已存草稿与报告）",
                **bundle}

    ids: list[str] = []
    title_changed = False
    with _LOCK:
        for prep in preps:
            _snapshot(prep["p"])
            C.write_text(prep["p"], C.dump_front_matter(prep["meta"], prep["body"]))
            if prep["meta"].get("id"):
                ids.append(str(prep["meta"]["id"]))
            title_changed = title_changed or prep["title_changed"]

    # 目录结构改动：**按顺序**逐个执行，复用 _do_structure —— 它已经处理了
    # 前缀改写、不能移进自己子树、work/trash 回收这些细节，重写一遍只会引入新 bug。
    done_ops, op_error = 0, None
    if ops:
        _DEFER["on"], _DEFER["ids"], _DEFER["metadata"] = True, set(), False
        try:
            for e in ops:
                e = e or {}
                sub = dict(e.get("args") or {})
                sub["op"] = str(e.get("op") or "")
                r = _do_structure(sub)
                if not r.get("ok"):
                    op_error = {"index": done_ops, "op": sub["op"],
                                "error": r.get("error")}
                    break
                done_ops += 1
                if r.get("id"):
                    ids.append(str(r["id"]))
                ids.extend(str(x) for x in (r.get("moved") or []))
                for x in (r.get("ids") or []):
                    ids.append(str(x))
        finally:
            ids.extend(_DEFER["ids"])
            title_changed = title_changed or _DEFER["metadata"]
            _DEFER["on"], _DEFER["ids"], _DEFER["metadata"] = False, set(), False

    with _LOCK:
        rebuild_info = _rebuild(sorted(set(ids)), metadata=title_changed or bool(ops))
    out = {"ok": True, "saved": len(preps), "ops": done_ops,
           "rebuild": rebuild_info, "errors": errors, "draft_dir": None,
           "repair_fixes": [f for p in preps for f in (p.get("repair_fixes") or [])],
           "forced": any(bool(p.get("forced")) for p in preps)}
    if op_error:
        out["op_error"] = op_error
        out["warnings"] = [f"第 {op_error['index'] + 1} 项目录改动失败：{op_error['error']}"
                           f"（它之前的 {done_ops} 项已经生效）"]
    warns = [w for p in preps for w in (p.get("warns") or [])]
    if warns:
        out["warnings"] = (out.get("warnings") or []) + warns[:5]
    _clear_autosave()
    return out


def _do_feedback(args: dict) -> dict:
    """把一条错误反馈落到 work/feedback/inbox/。

    公网那条件路走的是 Cloudflare Pages Function（functions/api/feedback.js + KV），
    本地跑 preview_server 时走这里 —— 记录格式刻意保持一致（fetch_feedback.py
    归档云端记录时写的是同一套 front matter），我读的时候只需要认一种。
    """
    reason = str(args.get("reason") or "").strip()
    if not reason:
        return {"ok": False, "error": "请填写错误原因", "msg": "请填写错误原因"}
    page = str(args.get("page") or "")[:300]
    title = str(args.get("page_title") or "")[:300]
    quote = str(args.get("quote") or "")[:2000]
    suggest = str(args.get("suggest") or "")[:2000]

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    rid = f"{stamp}-{secrets.token_hex(2)}"
    FEEDBACK_INBOX.mkdir(parents=True, exist_ok=True)
    slug = C.safe_filename(Path(page).stem or "page", "page")[:40]
    p = FEEDBACK_INBOX / f"{stamp}-{slug}.md"
    n = 2
    while p.exists():
        p = FEEDBACK_INBOX / f"{stamp}-{slug}-{n}.md"
        n += 1
    meta = {"id": rid, "ts": datetime.now().isoformat(timespec="seconds"),
            "page": page, "page_title": title, "handled": False}
    body = ("## 原文\n\n" + (quote or "（无）") +
            "\n\n## 错误原因\n\n" + reason +
            "\n\n## 修改建议\n\n" + (suggest or "（无）") + "\n")
    # ⚠️ 用 dump_yaml(flow=False)：dump_front_matter 在全是短标量时会折成一行
    #    `{id: …, handled: false}`，人眼难读，fetch_feedback.py 也没法按行改 handled。
    C.write_text(p, "---\n" + C.dump_yaml(meta, flow=False) + "---\n\n" + body)
    return {"ok": True, "id": rid, "file": C.rel(p)}


def _do_trash_list() -> dict:
    """列出 `work/trash/` 里**可以找回**的东西。

    ⚠️ 和 `/__edit/backups` 的分工要分清：
       · `backups/` = **同一个文件**的历次快照（改坏了能退回上一版）；
       · `trash/`   = **被删掉的文件本体**（删了才进这里）。
    2026-09-24 的事故暴露了这个缺口：删完之后界面上**没有任何入口**能把它们放回去，
    提示只写着"可手工找回"。这个端点就是那个入口。
    """
    if not TRASH_DIR.is_dir():
        return {"ok": True, "items": []}
    out = []
    for f in sorted(TRASH_DIR.glob("*.md")):
        try:
            meta, body = C.parse_front_matter(C.read_text(f))
        except OSError:
            continue
        fname = f.name.split(".", 1)[1] if "." in f.name else f.name
        cat = str(meta.get("category") or "")
        out.append({
            "name": f.name,
            "ts": f.stem.split(".", 1)[0],
            "bytes": f.stat().st_size,
            "id": str(meta.get("id") or ""),
            "title": str(meta.get("title") or ""),
            "category": cat,
            "target": f"{cat}/{fname}",
            "chars": len(body.strip()),
        })
    out.sort(key=lambda x: (x["ts"], x["name"]), reverse=True)
    return {"ok": True, "items": out}


def _do_untrash(name: str) -> dict:
    """把回收站里的某个文件放回它 front matter 里写的 category 对应的目录。

    ⚠️ 落点**从 front matter 读**，不按文件名猜 —— 文件名里没有路径信息。
    """
    name = Path(str(name or "")).name          # 去掉任何目录成分，防穿越
    if not name:
        return {"ok": False, "error": "缺少 name"}
    src = TRASH_DIR / name
    if not src.is_file():
        return {"ok": False, "error": f"回收站里没有 {name}"}
    meta, _body = C.parse_front_matter(C.read_text(src))
    cat = str(meta.get("category") or "")
    if not cat:
        return {"ok": False, "error": "这条的 front matter 里没有 category，判断不了该放回哪"}
    fname = name.split(".", 1)[1] if "." in name else name
    dst = CONTENT_DIR.joinpath(*[C.safe_filename(s) for s in cat.split("/")], fname)
    if dst.exists():
        return {"ok": False, "error": f"目标已存在：{C.rel(dst)}（先处理掉那一份再找回）"}
    with _LOCK:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        src.unlink()
        info = _rebuild([dst.stem], metadata=True)
    load_id_map(force=True)
    return {"ok": True, "path": C.rel(dst), "rebuild": info}


def _do_structure(args: dict) -> dict:
    op = str(args.get("op") or "")
    id_map = load_id_map()
    moved: list[str] = []

    def rec_by_id(i: str):
        return id_map.get(i)

    def _new_path(rec: dict, new_cat: str) -> Path:
        stem = Path(rec["path"]).stem
        return CONTENT_DIR.joinpath(*[C.safe_filename(s) for s in new_cat.split("/")],
                                    f"{stem}.md")

    if op == "newFolder":
        parent, title = str(args.get("parent_cat") or ""), str(args.get("title") or "").strip()
        if not title:
            return {"ok": False, "error": "层级名称为空"}
        new_cat = f"{parent}/{title}" if parent else title
        new_cat = "/".join(C.safe_filename(s) for s in new_cat.split("/"))
        # 找父层级下任意一个条目的 front matter 作模板（借它的 source 字段）
        sib = next((r for r in id_map.values()
                    if r["category"] == parent), None) or next(iter(id_map.values()))
        src = _safe_content_path(sib["path"])
        meta, _ = C.parse_front_matter(C.read_text(src))
        meta = C.normalize_fm(meta)
        cover_id = f"{C.safe_filename(title, 'x')[:20]}-{datetime.now().strftime('%H%M%S')}"
        meta.update({"id": cover_id, "title": title, "category": new_cat,
                     "order": int(args.get("order") or 0), "status": "draft",
                     "node_page": True})
        target = CONTENT_DIR.joinpath(*[C.safe_filename(s) for s in new_cat.split("/")],
                                      f"{cover_id}.md")
        with _LOCK:
            C.write_text(target, C.dump_front_matter(meta, ""))
            _rebuild([cover_id], metadata=True)
        load_id_map(force=True)
        return {"ok": True, "id": cover_id, "category": new_cat,
                "path": C.rel(target)}

    if op == "move":
        ids = list(args.get("ids") or [])
        target_cat = str(args.get("target_cat") or "").strip()
        if not ids or not target_cat:
            return {"ok": False, "error": "缺少 ids 或 target_cat"}
        with _LOCK:
            for i in ids:
                rec = rec_by_id(i)
                if not rec:
                    continue
                src = _safe_content_path(rec["path"])
                new_cat = "/".join(C.safe_filename(s) for s in target_cat.split("/"))
                new_path = _new_path(rec, new_cat)
                if new_path.exists():
                    return {"ok": False, "error": f"目标已存在：{C.rel(new_path)}"}
                meta, body = C.parse_front_matter(C.read_text(src))
                meta = C.normalize_fm(meta)
                meta["category"] = new_cat
                _snapshot(src)
                new_path.parent.mkdir(parents=True, exist_ok=True)
                C.write_text(new_path, C.dump_front_matter(meta, body))
                src.unlink()
                moved.append(i)
            _prune_empty_dirs()
            _rebuild(moved, metadata=True)
        load_id_map(force=True)
        return {"ok": True, "moved": moved}

    if op == "reorder":
        # 同级重排：接收「该分类下按新顺序排列的完整 id 列表」
        order_ids = list(args.get("order_ids") or [])
        with _LOCK:
            n = 0
            for k, i in enumerate(order_ids, 1):
                rec = rec_by_id(i)
                if not rec:
                    continue
                p = _safe_content_path(rec["path"])
                if not p.exists():
                    continue
                meta, body = C.parse_front_matter(C.read_text(p))
                meta = C.normalize_fm(meta)
                if int(meta.get("order") or 0) != k:
                    meta["order"] = k
                    _snapshot(p)
                    C.write_text(p, C.dump_front_matter(meta, body))
                    n += 1
            if n:
                _rebuild(order_ids, metadata=True)
        return {"ok": True, "reordered": n}

    if op == "renameFolder":
        cat, new_title = str(args.get("cat") or ""), str(args.get("new_title") or "").strip()
        if not cat or not new_title:
            return {"ok": False, "error": "缺少 cat 或 new_title"}
        segs = cat.split("/")
        if not segs:
            return {"ok": False, "error": "cat 非法"}
        new_cat = "/".join(segs[:-1] + [C.safe_filename(new_title)])
        affected = [r for r in id_map.values()
                    if r["category"] == cat or r["category"].startswith(cat + "/")]
        with _LOCK:
            for rec in affected:
                src = _safe_content_path(rec["path"])
                if not src.exists():
                    continue
                meta, body = C.parse_front_matter(C.read_text(src))
                meta = C.normalize_fm(meta)
                meta["category"] = new_cat + rec["category"][len(cat):]
                new_path = CONTENT_DIR.joinpath(
                    *[C.safe_filename(s) for s in meta["category"].split("/")],
                    f"{Path(rec['path']).stem}.md")
                _snapshot(src)
                new_path.parent.mkdir(parents=True, exist_ok=True)
                C.write_text(new_path, C.dump_front_matter(meta, body))
                if new_path != src:
                    src.unlink()
                moved.append(rec["id"])
            # 封面页标题同步
            if args.get("cover_id"):
                crec = rec_by_id(args["cover_id"]) or {}
                cp = _safe_content_path(crec["path"]) if crec.get("path") else None
                if cp and cp.exists():
                    m2, b2 = C.parse_front_matter(C.read_text(cp))
                    m2 = C.normalize_fm(m2)
                    m2["title"] = new_title
                    C.write_text(cp, C.dump_front_matter(m2, b2))
            _rebuild(moved, metadata=True)
        load_id_map(force=True)
        return {"ok": True, "moved": moved, "new_cat": new_cat}

    if op == "newPage":
        # 新建一张空白页。
        #   mode="sibling"：与 id 指向的条目同级（category 相同）
        #   mode="child"  ：挂在 id 指向的条目**之下** —— 这要求那一页变成「文件夹节点」，
        #                   所以先把它自己的 category 下沉一级（node_page=True），再建子页。
        # 之前只有 newFolder（只能建层级封面页），没法直接写一张新文章页。
        mode = str(args.get("mode") or "sibling")
        title = str(args.get("title") or "").strip()
        if not title:
            return {"ok": False, "error": "标题为空"}
        base_id = str(args.get("id") or "")
        base = rec_by_id(base_id) if base_id else None
        if base is None:
            return {"ok": False, "error": "找不到当前条目"}
        base_cat = str(base["category"])
        base_src = _safe_content_path(base["path"])
        bmeta, bbody = C.parse_front_matter(C.read_text(base_src))
        bmeta = C.normalize_fm(bmeta)
        if mode == "child":
            folder_title = str(bmeta.get("title") or base_cat.split("/")[-1])
            new_cat = "/".join(C.safe_filename(s)
                               for s in (base_cat + "/" + folder_title).split("/"))
        else:
            new_cat = "/".join(C.safe_filename(s) for s in base_cat.split("/"))
        # 同层最大 order + 1
        same = [r for r in id_map.values() if r.get("category") == new_cat]
        try:
            next_order = max(int(r.get("order") or 0) for r in same) + 1 if same else 1
        except ValueError:
            next_order = 1
        nid = f"{C.safe_filename(title, 'x')[:24]}-{datetime.now().strftime('%H%M%S')}"
        while nid in id_map:
            nid += "x"
        meta = dict(bmeta)                      # 借当前条目的 source / 分类信息
        meta.update({"id": nid, "title": title, "category": new_cat,
                     "order": next_order, "status": "draft"})
        meta.pop("node_page", None)
        with _LOCK:
            if mode == "child":
                # ① 当前页下沉一级，成为新文件夹的页面
                bmeta["category"] = new_cat
                bmeta["node_page"] = True
                bp = CONTENT_DIR.joinpath(*[C.safe_filename(s) for s in new_cat.split("/")],
                                          f"{Path(base['path']).stem}.md")
                _snapshot(base_src)
                bp.parent.mkdir(parents=True, exist_ok=True)
                C.write_text(bp, C.dump_front_matter(bmeta, bbody))
                if bp != base_src:
                    base_src.unlink()
            target = CONTENT_DIR.joinpath(*[C.safe_filename(s) for s in new_cat.split("/")],
                                          f"{nid}.md")
            C.write_text(target, C.dump_front_matter(meta, ""))
            _prune_empty_dirs()
            _rebuild([nid, base_id], metadata=True)
        load_id_map(force=True)
        return {"ok": True, "id": nid, "category": new_cat, "path": C.rel(target),
                "url": f"topics/{nid}{B.TOPIC_EXT}"}

    if op == "moveNode":
        # **整棵子树移动**（拖动目录 / 工具栏的「移动到…」都走这里）。
        # ⚠️ 旧的 `move` 是把「所有后代 id」一起发过来、服务端把每一个的 category
        #    都设成同一个 target_cat —— 那会把嵌套层级**压平**
        #    （文件夹的子文件夹、孙条目全变成同一层的散条目）。
        #    这里改成 renameFolder 同款做法：算出根的新路径，再把整棵子树的
        #    category **前缀**一起改写，层级结构原样保留。
        root_id = str(args.get("id") or "")
        target_cat = str(args.get("target_cat") or "").strip()
        rec = rec_by_id(root_id)
        if rec is None or not target_cat:
            return {"ok": False, "error": "缺少 id 或 target_cat"}
        src_cat = str(rec["category"])
        src_path = _safe_content_path(rec["path"])
        rmeta, rbody = C.parse_front_matter(C.read_text(src_path))
        rmeta = C.normalize_fm(rmeta)
        is_node = bool(rmeta.get("node_page"))
        new_target = "/".join(C.safe_filename(s) for s in target_cat.split("/"))
        if is_node:
            seg = src_cat.split("/")[-1]
            new_cat = f"{new_target}/{seg}"
            if new_target == src_cat or new_target.startswith(src_cat + "/"):
                return {"ok": False, "error": "不能移动到它自己的子树里"}
            affected = [i for i, r in id_map.items()
                        if str(r["category"]) == src_cat
                        or str(r["category"]).startswith(src_cat + "/")]
        else:
            new_cat = new_target
            affected = [root_id]
            if new_cat == src_cat:
                return {"ok": False, "error": "已经在那个层级里了"}

        def new_path_of(r: dict, cat: str) -> Path:
            return CONTENT_DIR.joinpath(*[C.safe_filename(s) for s in cat.split("/")],
                                        f"{Path(r['path']).stem}.md")

        # 先整体算一遍目标路径，确认不会撞车（撞了就在写盘前退出，不留半成品）
        plan: list[tuple[str, Path, Path, str]] = []
        for i in affected:
            r = rec_by_id(i)
            if r is None:
                continue
            cat = new_cat + str(r["category"])[len(src_cat):] if is_node else new_cat
            old_p = _safe_content_path(r["path"])
            new_p = new_path_of(r, cat)
            if new_p.exists() and new_p != old_p:
                return {"ok": False, "error": f"目标已存在，未改动任何文件：{C.rel(new_p)}"}
            plan.append((i, old_p, new_p, cat))

        with _LOCK:
            for i, old_p, new_p, cat in plan:
                if not old_p.exists():
                    continue
                m, b = C.parse_front_matter(C.read_text(old_p))
                m = C.normalize_fm(m)
                m["category"] = cat
                _snapshot(old_p)
                new_p.parent.mkdir(parents=True, exist_ok=True)
                C.write_text(new_p, C.dump_front_matter(m, b))
                if new_p != old_p:
                    old_p.unlink()
                moved.append(i)
            # 让搬过去的子树排在目标层级**最后**：整体平移 order，
            # 既保住子树内部的先后，又不跟目标层级原有的 order 打架。
            try:
                sib_orders = [int(r.get("order") or 0) for r in id_map.values()
                              if str(r["category"]) == new_cat and r["id"] not in set(moved)]
                sub_orders = []
                for i in moved:
                    r = rec_by_id(i)
                    if r:
                        sub_orders.append(int(r.get("order") or 0))
                if sib_orders and sub_orders:
                    delta = max(sib_orders) + 1 - min(sub_orders)
                    if delta:
                        for i in moved:
                            r = rec_by_id(i)
                            if not r:
                                continue
                            p = new_path_of(r, (new_cat + str(r["category"])[len(new_cat):])
                                            if is_node else new_cat)
                            if not p.exists():
                                continue
                            m, b = C.parse_front_matter(C.read_text(p))
                            m = C.normalize_fm(m)
                            m["order"] = int(m.get("order") or 0) + delta
                            C.write_text(p, C.dump_front_matter(m, b))
            except (TypeError, ValueError):
                pass
            _prune_empty_dirs()
            _rebuild(moved, metadata=True)
        load_id_map(force=True)
        return {"ok": True, "moved": moved, "new_cat": new_cat}

    if op == "delete":
        ids = list(args.get("ids") or [])
        warned: list[str] = []
        if args.get("with_subtree"):
            # 删「文件夹页」时把整棵子树一起收走，否则子条目会变成点不到的孤儿。
            #
            # ⚠️ **只对真正的层级页生效**（2026-09-24 事故的防线）。
            #    `editor.js` 曾经无条件带这个参数，而这里按 category 一扩展，
            #    「删除本页」就变成了「删除整个分类子树」—— 删一张 category 为
            #    顶层分类的普通页面，整本书当场消失（实测干掉 SP 目录 8 个文件）。
            #    前端已经改对了；这一层是**兜底**：叶子记录一律不接受 with_subtree。
            extra: list[str] = []
            for i in ids:
                r = rec_by_id(i)
                if not r:
                    continue
                cat = str(r["category"])
                if not _is_node_page(i):
                    warned.append(i)
                    continue
                if cat:
                    extra += [j for j, rr in id_map.items()
                              if str(rr["category"]) == cat
                              or str(rr["category"]).startswith(cat + "/")]
            ids = list(dict.fromkeys(ids + extra))
        TRASH_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        with _LOCK:
            trashed = []
            for i in ids:
                rec = rec_by_id(i)
                if not rec:
                    continue
                src = _safe_content_path(rec["path"])
                if not src.exists():
                    continue
                dst = TRASH_DIR / f"{stamp}.{src.name}"
                shutil.move(str(src), str(dst))
                trashed.append({"id": i, "trash": C.rel(dst)})
            _prune_empty_dirs()
            _rebuild([t["id"] for t in trashed], metadata=True)
        load_id_map(force=True)
        out = {"ok": True, "trashed": trashed}
        if warned:
            out["warning"] = ("以下条目不是层级页，已忽略 with_subtree（只删它们自己）："
                              + "、".join(warned))
        return out

    if op == "clearPage":
        # 「只清空这一页的正文」—— 层级页专用。
        # 文件夹页不能单纯"删掉自己"（子条目会成孤儿），但用户有时只是想
        # 把这一页的正文清掉、保留层级。这个 op 只把 body 置空，文件与
        # node_page 都留着。
        cid = str(args.get("id") or "")
        rec = rec_by_id(cid)
        if not rec:
            return {"ok": False, "error": f"找不到条目 {cid}"}
        p = _safe_content_path(rec["path"])
        if not p.exists():
            return {"ok": False, "error": "文件不存在"}
        with _LOCK:
            _snapshot(p)
            meta, _body = C.parse_front_matter(C.read_text(p))
            C.write_text(p, C.dump_front_matter(C.normalize_fm(meta), "\n"))
            _rebuild([cid], metadata=True)
        load_id_map(force=True)
        return {"ok": True, "id": cid}

    return {"ok": False, "error": f"未知操作：{op}"}


# ---------------------------------------------------------------- HTTP

class EditHandler(SimpleHTTPRequestHandler):
    """静态部分按 site/ 目录服务；/__edit/* 是写回 API。"""

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(SITE_DIR), **kw)

    def log_message(self, fmt, *args):        # 静态请求刷屏，压掉
        pass

    def end_headers(self) -> None:
        """给**所有**响应（含静态文件）加 no-store。

        ⚠️ SimpleHTTPRequestHandler 只发 Last-Modified，不发 Cache-Control，
        于是浏览器按启发式规则（Last-Modified 到现在时长的 10%）缓存静态文件 ——
        本地预览里表现为「我明明改了/重建了，浏览器还是旧的」，很容易误判成代码没生效。
        本地服务唯一的用途就是"改了立刻看见"，所以一律不缓存。
        （公网站点走 Cloudflare，那边是另一套；service worker 的坑见 build_site.SW_JS。）"""
        self.send_header("Cache-Control", "no-store, must-revalidate")
        super().end_headers()

    # ---- 工具 ----
    def _json(self, obj: dict, code: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > 20 * 1024 * 1024:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    # ---- 口令 ----
    def _token_ok(self) -> bool:
        """写操作是否需要口令。没设 _TOKEN 时（默认只监听本机）一律放行。"""
        if not _TOKEN:
            return True
        got = self.headers.get(TOKEN_HEADER) or ""
        qs = parse_qs(urlparse(self.path).query)
        got = got or (qs.get("t") or [""])[0]
        return got == _TOKEN

    # ---- 路由 ----
    def do_GET(self):                          # noqa: N802
        u = urlparse(self.path)
        if u.path == "/__edit/ping":
            load_id_map()
            # ⚠️ ping 是**探测用**，不校验口令：手机上没口令也要能拿到
            #    edit_ok=false，好让页面知道「能看、不能改」。
            return self._json({"ok": True, "entries": len(_state["id_map"]),
                               "site": C.rel(SITE_DIR), "content": C.rel(CONTENT_DIR),
                               "edit_ok": self._token_ok(),
                               "caps": {"draft": True, "repair": True,
                                        "force": True, "report": True}})
        if u.path == "/__edit/draft":
            if not self._token_ok():
                return self._json({"ok": False, "error": "需要编辑口令",
                                   "need_token": True}, 401)
            return self._json({"ok": True, "draft": _read_autosave()})
        if u.path == "/__edit/meta":
            if not self._token_ok():
                return self._json({"ok": False, "error": "需要编辑口令", "need_token": True}, 401)
            qs = parse_qs(u.query)
            rel = (qs.get("path") or [""])[0]
            try:
                p = _safe_content_path(rel)
            except PermissionError as e:
                return self._json({"ok": False, "error": str(e)}, 403)
            if not p.exists():
                return self._json({"ok": False, "error": "源文件不存在"}, 404)
            raw = C.read_text(p)
            meta, body = C.parse_front_matter(raw)
            meta = C.normalize_fm(meta)
            return self._json({"ok": True, "meta": {k: meta.get(k) for k in
                                                    ("id", "title", "category", "status",
                                                     "order", "node_page", "notes", "source")},
                               "body_md": body, "mtime": p.stat().st_mtime,
                               "path": rel})
        if u.path == "/__edit/backups":
            qs = parse_qs(u.query)
            rel = (qs.get("path") or [""])[0]
            stem = Path(rel).stem
            items = sorted(({"ts": f.stem.split(".", 1)[1] if "." in f.stem else f.stem,
                             "file": f.name, "bytes": f.stat().st_size}
                            for f in BACKUP_DIR.glob(f"{stem}.*.md")),
                           key=lambda x: x["ts"], reverse=True)
            return self._json({"ok": True, "backups": items})
        if u.path == "/__edit/trash":
            return self._json(_do_trash_list())
        if u.path.startswith("/__edit/"):
            return self._json({"ok": False, "error": "未知端点"}, 404)
        super().do_GET()

    def do_POST(self):                         # noqa: N802
        u = urlparse(self.path)
        if not u.path.startswith("/__edit/"):
            return self._json({"ok": False, "error": "只读"}, 405)
        if not self._token_ok():
            return self._json({"ok": False, "error": "需要编辑口令", "need_token": True}, 401)
        # ⚠️ 只读闸（--readonly）：**所有**写接口一律 403，只有 /__edit/find 放行（它是读）。
        #    存在的理由：Playwright 套件必须挂在活的 preview_server 上跑（要 /__edit/ping
        #    来开启编辑模式），但套件只要漏挡一个请求，就会真的写进 content/ ——
        #    2026-09-23 第十轮就这么把 5 个正文文件写坏了（互链被烙进正文、标题标记丢失）。
        #    测试一律用 `--readonly` 起服务：界面行为完全一样，但一个字节都写不出去。
        if _READONLY and u.path != "/__edit/find":
            return self._json({"ok": False,
                               "error": "只读服务（--readonly）：这台服务器不写盘"}, 403)
        args = self._read_body()
        try:
            if u.path == "/__edit/mark":
                return self._json(_do_mark(args))
            if u.path == "/__edit/save":
                return self._json(_do_save(args))
            if u.path == "/__edit/save_batch":
                return self._json(_do_save_batch(args))
            if u.path == "/__edit/draft":
                return self._json(_do_draft(args))
            if u.path == "/__edit/feedback":
                return self._json(_do_feedback(args))
            if u.path == "/__edit/find":
                return self._json(_do_find(args))
            if u.path == "/__edit/replace":
                return self._json(_do_replace(args))
            if u.path == "/__edit/structure":
                return self._json(_do_structure(args))
            if u.path == "/__edit/untrash":
                return self._json(_do_untrash(str(args.get("name") or "")))
            if u.path == "/__edit/restore":
                rel = str(args.get("path") or "")
                p = _safe_content_path(rel)
                src = BACKUP_DIR / f"{Path(rel).stem}.{args.get('ts')}.md"
                if not src.exists():
                    return self._json({"ok": False, "error": "快照不存在"}, 404)
                with _LOCK:
                    _snapshot(p)
                    shutil.copy2(src, p)
                    info = _rebuild([p.stem], metadata=True)
                return self._json({"ok": True, "rebuild": info})
            return self._json({"ok": False, "error": "未知端点"}, 404)
        except PermissionError as e:
            return self._json({"ok": False, "error": str(e)}, 403)
        except Exception as e:                 # noqa: BLE001  任何异常都回给前端
            return self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)


def main() -> None:
    global _TOKEN, _READONLY
    ap = argparse.ArgumentParser(description="不全书 · 预览 + 站内编辑服务")
    ap.add_argument("--port", type=int, default=8899)
    ap.add_argument("--host", default="127.0.0.1",
                    help="监听地址（默认只本机；0.0.0.0 = 允许局域网/手机连）")
    ap.add_argument("--lan", action="store_true",
                    help="监听局域网，并生成一个 4 位编辑口令（等价于 --host 0.0.0.0）")
    ap.add_argument("--token", default="",
                    help="编辑口令；--lan 时若不给就随机生成一个 4 位数字")
    ap.add_argument("--readonly", action="store_true",
                    help="只读闸：所有写接口一律 403（**自动化测试必须用它起服务**，"
                         "否则漏挡一个请求就会真的写进 content/）")
    ap.add_argument("--content", default="",
                    help="覆盖 content 目录。**破坏性测试必须用它指向一份副本** —— "
                         "2026-09-24 的事故就是拿真实 content/ 跑的写接口测试。"
                         "配套的 site/ 默认取 <content>/../site，也可用 --site 指定。")
    ap.add_argument("--site", default="",
                    help="覆盖 site 目录（默认 <content>/../site）")
    args = ap.parse_args()

    _READONLY = bool(args.readonly)

    # ⚠️ 必须在 load_id_map() **之前**改这几个全局：下面全是按名字现取。
    if args.content:
        global CONTENT_DIR, SITE_DIR, BACKUP_DIR, TRASH_DIR, DRAFT_DIR
        CONTENT_DIR = Path(args.content).resolve()
        if not CONTENT_DIR.is_dir():
            print(f"[错误] --content 指向的目录不存在：{CONTENT_DIR}")
            raise SystemExit(2)
        SITE_DIR = (Path(args.site).resolve() if args.site
                    else CONTENT_DIR.parent / "site")
        # 备份与回收站也跟着走，别把测试写进真实 work/backups
        BACKUP_DIR = CONTENT_DIR.parent / "backups"
        TRASH_DIR = CONTENT_DIR.parent / "trash"
        DRAFT_DIR = CONTENT_DIR.parent / "edit-drafts"
        # ⚠️ **还要把 common 的也指过去**：`build_site.run_build(content_dir, out_dir)`
        #    虽然显式收 content 目录，但它内部 `C.load_categories()` /
        #    `C.load_site_config()` 读的是 `C.CONTENT_DIR`。只改本模块的话，
        #    构建会拿**真实**的分类表去校验**副本**的条目 —— 实测全部判成
        #    「分类越界」，id-map 直接是空的 `{}`，后面的删除测试全查不到 id。
        C.CONTENT_DIR = CONTENT_DIR
        print("=" * 62)
        print("⚠️  沙盒模式：content 指向副本，不会碰真实内容")
        print(f"    content → {CONTENT_DIR}")
        print(f"    site    → {SITE_DIR}")
        print("=" * 62)

    host = "0.0.0.0" if args.lan else args.host
    if args.lan:
        _TOKEN = args.token or "".join(random.choice("0123456789") for _ in range(4))
    elif args.token:
        _TOKEN = args.token

    load_id_map()
    ThreadingHTTPServer.allow_reuse_address = True
    httpd = ThreadingHTTPServer((host, args.port), functools.partial(EditHandler))

    print(f"静态目录 {C.rel(SITE_DIR)}　内容目录 {C.rel(CONTENT_DIR)}　条目 {len(_state['id_map'])}")
    if host in ("0.0.0.0", "::"):
        ip = lan_ip()
        print()
        print("  手机/局域网访问（与本机同一个 WiFi）：")
        print(f"      http://{ip}:{args.port}/index.htm")
        print(f"  编辑口令：{_TOKEN or '(未设)'}")
        print("      · 不输口令 = 只读（能看能搜，不能改）")
        print("      · 想改就在手机上点「启用编辑」输一次，之后自动记住")
        if _TOKEN:
            _maybe_qr(f"http://{ip}:{args.port}/index.htm")
        print()
        print("  ⚠️ 若手机连不上：Windows 防火墙会拦第一次监听 —— 弹窗里点「允许访问」，")
        print(f"     或管理员身份跑：netsh advfirewall firewall add rule name=\"BuQuanShu-{args.port}\" "
              f"dir=in action=allow protocol=TCP localport={args.port}")
    else:
        print(f"  本机访问： http://127.0.0.1:{args.port}/index.htm"
              + (f"　（编辑口令已启用）" if _TOKEN else ""))
    print("  按 Ctrl+C 停止。\n")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")


def _maybe_qr(url: str) -> None:
    """有 qrcode 库就顺手生成一张二维码（没有就算了，网址照样打印）。"""
    try:
        import qrcode                                    # noqa: PLC0415
    except ImportError:
        print("     （想扫码可 pip install qrcode pillow）")
        return
    try:
        img = qrcode.make(url)
        out = C.WORK_DIR / "preview-qr.png"
        C.WORK_DIR.mkdir(parents=True, exist_ok=True)
        img.save(str(out))
        print(f"     二维码：{C.rel(out)}")
    except Exception as e:                               # noqa: BLE001
        print(f"     （二维码生成失败：{e}）")


if __name__ == "__main__":
    main()
