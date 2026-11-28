#!/usr/bin/env python3
"""反馈箱本地报告 / 对账工具（2026-10-08 第二十七轮加）。

数据源：work/feedback/inbox\（待处理）与 work/feedback/done\（已归档）——
一条反馈一个 .md（front matter 字段见 tools/fetch_feedback.py archive_text）。

报告做什么：
  · 总览（待处理/已处理/分类分布）
  · 按 页面 分组列出，热点页面（≥2 条）排前并标注
  · 同页面下 quote/reason 相近的条目提示「疑似重复」
  · 每条带 [待处理]/[已处理] 标记，支持 --status / --page / --category 过滤

对账做什么（fix_aet 历史遗留：done目录里 29 条 handled: false）：
  --fix-handled   把 done目录里 handled: false 一次性翻成 true（人移入 done 即视为已处理，
                  先备份）。这是本地状态修正。
  --sync-cloud    读云端 state=all，对「本地已归档、云端还是 false」的记录逐条
                  ?done=<id> 补标记。需要网络与密钥（同 fetch_feedback.py）。

用法：
    $PY tools/feedback_report.py                       # 全量报告
    $PY tools/feedback_report.py --status inbox        # 只看待处理
    $PY tools/feedback_report.py --page 泄漏            # 按页面路径/短名过滤
    $PY tools/feedback_report.py --category 错字        # 按类型过滤（老记录=未分类）
    $PY tools/feedback_report.py --fix-handled         # 本地对账（备份后翻标记）
    $PY tools/feedback_report.py --sync-cloud          # 云端补标记
只依赖标准库。
"""
from __future__ import annotations

import argparse
import difflib
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

FEEDBACK_DIR = C.ROOT / "work" / "feedback"
INBOX_DIR = FEEDBACK_DIR / "inbox"
DONE_DIR = FEEDBACK_DIR / "done"
CATS = ("内容错误", "错字", "译文问题", "排版", "其他建议")


def norm(s) -> str:
    return re.sub(r"\s+", "", str(s or ""))


def _section(body: str, name: str) -> str:
    """取归档正文里的「## <name>」小节内容（fetch_feedback.py 的存档格式）。"""
    m = re.search(r"^## %s\s*\n+(.+?)(?=\n\n## |\Z)" % re.escape(name), body, re.S | re.M)
    if not m:
        return ""
    s = m.group(1).strip()
    return "" if s in ("（未填写）", "（无）") else s


def load_records() -> list[dict]:
    """读全部反馈；status = inbox(待处理) / done(已处理)。"""
    out: list[dict] = []
    for d, status in ((INBOX_DIR, "inbox"), (DONE_DIR, "done")):
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*.md")):
            try:
                meta, body = C.parse_front_matter(C.read_text(p))
            except OSError:
                continue
            rec = {
                "path": p, "status": status, "meta": meta, "body": body,
                "id": str(meta.get("id") or ""),
                "ts": str(meta.get("ts") or ""),
                "page": str(meta.get("page") or ""),
                "page_title": str(meta.get("page_title") or ""),
                # 老记录没有 category 字段 → 未分类
                "category": str(meta.get("category") or "").strip() or "未分类",
                "handled": meta.get("handled") is True,
                # quote/reason 在正文分节里（front matter 只有 id/ts/page/title/category/handled）
                "quote": norm(_section(body, "原文")),
                "reason": _section(body, "错误原因"),
                "suggest": _section(body, "修改建议"),
            }
            out.append(rec)
    return out


def one_line(s, w=44) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= w else s[:w] + "…"


# ---------------------------------------------------------------- 报告

def report(recs: list[dict]) -> int:
    if not recs:
        print("反馈箱是空的（%s 与 %s 都没有 .md）" % (C.rel(INBOX_DIR), C.rel(DONE_DIR)))
        return 0

    n_in = sum(1 for r in recs if r["status"] == "inbox")
    n_done = len(recs) - n_in
    stale = sum(1 for r in recs if r["status"] == "done" and not r["handled"])
    cats: dict[str, int] = {}
    for r in recs:
        cats[r["category"]] = cats.get(r["category"], 0) + 1
    print("总览：%d 条（待处理 %d / 已处理 %d）" % (len(recs), n_in, n_done))
    if stale:
        print("⚠ done\\ 里有 %d 条 handled: false（跑 --fix-handled 修正）" % stale)
    print("分类分布：" + "、".join(f"{k} {v}" for k, v in sorted(cats.items(), key=lambda x: -x[1])))

    # 按页面分组；热点（≥2）在前
    groups: dict[str, list[dict]] = {}
    for r in recs:
        key = r["page"] or f"（未知页面 {r['path'].name}）"
        groups.setdefault(key, []).append(r)
    order = sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))

    print()
    for page, items in order:
        hot = "  [热点 ×%d]" % len(items) if len(items) >= 2 else ""
        print("■ %s%s" % (page, hot))
        # 相似提示：同页面内 quote/reason 相近的组合
        dup_pairs: set[tuple[int, int]] = set()
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a = items[i]["quote"] or norm(items[i]["reason"])
                b = items[j]["quote"] or norm(items[j]["reason"])
                if a and b and difflib.SequenceMatcher(None, a[:80], b[:80]).ratio() >= 0.72:
                    dup_pairs.add((i, j))
        for i, it in enumerate(items):
            tag = "[已处理]" if it["status"] == "done" else "[待处理]"
            dup = " ⚠疑似重复:" + "、".join("#%d" % (j + 1) for a, j in dup_pairs if a == i) \
                if any(i in pair for pair in dup_pairs) else ""
            print("  %2d. %s [%s] %s%s" % (i + 1, tag, it["category"],
                                           one_line(it["reason"]) or one_line(it["quote"]), dup))
            if it["quote"]:
                print("      原文：%s" % one_line(it["quote"], 60))
    print()
    print("共 %d 个页面、%d 条反馈。" % (len(groups), len(recs)))
    return 0


# ---------------------------------------------------------------- 对账

def fix_handled(recs: list[dict]) -> int:
    """done目录里 handled: false → true（先备份）。"""
    targets = [r for r in recs if r["status"] == "done" and not r["handled"]]
    if not targets:
        print("done\\ 里没有 handled: false 的记录，无需对账。")
        return 0
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = C.ROOT / "work" / "backups" / ("feedback-fix-%s" % stamp)
    changed = 0
    for r in targets:
        if WRITE:
            b = backup / r["path"].relative_to(FEEDBACK_DIR)
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(r["path"], b)
        text = C.read_text(r["path"])
        new = re.sub(r"(?m)^handled: false[ \t]*$", "handled: true", text, count=1)
        if new != text:
            if WRITE:
                C.write_text(r["path"], new)
            changed += 1
    print("%s done\\ 里 handled:false → true：%d 条%s"
          % ("（写盘）" if WRITE else "（dry-run）", changed,
             ("，备份 → %s" % C.rel(backup)) if WRITE and changed else ""))
    return 0


def sync_cloud() -> int:
    """对「本地已归档、云端还是 false」的记录补 ?done=<id>。"""
    try:
        import fetch_feedback as FF
    except ImportError:
        print("[错误] 找不到 tools/fetch_feedback.py")
        return 1
    api = FF.endpoint_of(argparse.Namespace(url=""))
    key = FF.load_key(argparse.Namespace(key=""))
    if not api or not key:
        print("[错误] 缺接口地址或密钥（同 fetch_feedback.py 的要求）")
        return 1
    local_done_ids = {r["id"] for r in load_records() if r["status"] == "done" and r["id"]}
    print("取件：%s（state=all）" % api)
    try:
        import urllib.parse
        data = FF.http_get_json("%s?%s" % (api, urllib.parse.urlencode(
            {"key": key, "format": "json", "state": "all", "limit": 500})))
    except FF.FetchError as e:
        print("[错误] %s" % e)
        return 1
    items = [x for x in (data.get("items") or []) if isinstance(x, dict)]
    todo = [x["id"] for x in items
            if x.get("handled") is not True and str(x.get("id") or "") in local_done_ids]
    print("云端 %d 条；其中本地已归档但云端未标记的 %d 条。" % (len(items), len(todo)))
    ok = fail = 0
    import urllib.parse
    for rid in todo:
        try:
            FF.http_get_json("%s?%s" % (api, urllib.parse.urlencode({"key": key, "done": rid})))
            ok += 1
        except FF.FetchError as e:
            fail += 1
            print("  [警告] %s：%s" % (rid, e))
    print("云端补标记：成功 %d，失败 %d。" % (ok, fail))
    return 1 if fail else 0


WRITE = False


def main() -> int:
    global WRITE
    ap = argparse.ArgumentParser(description="反馈箱本地报告 / 对账")
    ap.add_argument("--status", default="all", choices=["all", "inbox", "done"],
                    help="过滤：all/inbox/done（默认 all）")
    ap.add_argument("--page", default="", help="按页面路径或短名过滤（包含匹配）")
    ap.add_argument("--category", default="", help="按问题类型过滤（老记录=未分类）")
    ap.add_argument("--fix-handled", action="store_true",
                    help="把 done\\ 里 handled:false 翻成 true（先备份；--write 才写盘）")
    ap.add_argument("--sync-cloud", action="store_true",
                    help="对本地已归档、云端未标记的记录补 ?done=<id>（需网络）")
    ap.add_argument("--write", action="store_true", help="配合 --fix-handled 真正写盘")
    args = ap.parse_args()
    WRITE = args.write

    if args.fix_handled:
        return fix_handled(load_records())
    if args.sync_cloud:
        return sync_cloud()

    recs = load_records()
    if args.status == "inbox":
        recs = [r for r in recs if r["status"] == "inbox"]
    elif args.status == "done":
        recs = [r for r in recs if r["status"] == "done"]
    if args.page:
        key = norm(args.page)
        recs = [r for r in recs if key in norm(r["page"]) or key in norm(r["page_title"])]
    if args.category:
        recs = [r for r in recs if r["category"] == args.category]
    return report(recs)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except KeyboardInterrupt:
        print("\n[中断] 已取消。")
        sys.exit(130)
    except Exception as e:                            # noqa: BLE001
        print("\n[错误] %s" % e)
        sys.exit(1)
