#!/usr/bin/env python3
"""把公网收到的反馈拉到本地存档（给 AI 和用户看）。

读者在公网站点上提交的反馈存在 Cloudflare KV 里，接口是 <站点>/api/feedback
（函数本体在 functions/api/feedback.js）。本脚本带密钥把记录取回来，一条一个 .md
落到 work/feedback/inbox/。

【2026-10-13 第三十八轮，用户明令】云端标记机制整个废除。
老机制（拉 new → 在云端标 done）反复出事：标记静默失效旧账被拉回、
标记生效但本地没落档导致新反馈「消失」。新机制简单粗暴、不可能出这两类错：

  拉取 = state=all 全量拉 → 按 id 与本地（inbox+done）比对 → 本地没有的写进 inbox。
  **从不往云端写任何东西**。已处理与否只看本地：inbox=未处理，done=已处理。

用法：
    $PY tools\\fetch_feedback.py            # 全量拉，本地没有的落 inbox（唯一用法）
    $PY tools\\fetch_feedback.py --dry-run  # 只打印会写哪些文件，不落盘
    $PY tools\\fetch_feedback.py --limit 50
    $PY tools\\fetch_feedback.py --url https://别的域名 --key 临时密钥

地址：content/_meta/site.yml 的 base_url（换域名只改那一行）。
密钥：work/.secrets/feedback-key.txt（由 tools/setup_feedback_cloud.py 生成）。
只依赖标准库（urllib），不用 requests。
"""

from __future__ import annotations

import argparse
import json
import time
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

KEY_FILE = C.ROOT / "work" / ".secrets" / "feedback-key.txt"
FEEDBACK_DIR = C.ROOT / "work" / "feedback"
INBOX_DIR = FEEDBACK_DIR / "inbox"
DONE_DIR = FEEDBACK_DIR / "done"

TIMEOUT = 90   # 全量 500 条实测 32s+（Cloudflare KV 扫描慢），30s 会连挂三次
# 服务器（functions/api/feedback.js）那边单次上限就是 500，这里跟着对齐
MAX_LIMIT = 500
UA = "buquanshu-fetch-feedback/1.0 (+tools/fetch_feedback.py)"


class FetchError(Exception):
    """带着中文说明的网络/接口错误 —— 调用方打印它就行，不用打栈。"""


# ---------------------------------------------------------------- 网络

def mask(key: str) -> str:
    """日志里只露前 4 位：密钥不该整条留在终端回滚缓冲里。"""
    return (key[:4] + "…") if len(key) > 4 else "…"


def http_get_json(url: str) -> dict:
    """GET 一个 JSON 接口。任何失败都翻成 FetchError（中文说明）。
    网络层失败（URLError/OSError/超时，含读到一半断流）自动重试 3 次、指数退避——
    pages.dev 的 KV 扫描偶发读超时，单发必挂（8.0v-f，第七十九轮修复）。"""
    host = urllib.parse.urlsplit(url).netloc or url
    last_err: Exception | None = None
    for attempt in range(3):
        if attempt:
            time.sleep(2 ** attempt)                  # 2s、4s 退避
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            break
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", errors="replace")[:200]
            except Exception:                         # noqa: BLE001 —— 读错误正文失败不该盖住原错误
                detail = ""
            if e.code in (429, 500, 502, 503, 504, 520, 522, 524):
                last_err = FetchError("HTTP %s（可重试）：%s" % (e.code, detail or "（没有响应正文）"))
                continue
            if e.code == 401:
                raise FetchError("401 密钥不对：%s 里的值与线上 FEEDBACK_KEY 不一致"
                                 "（重跑 tools\\setup_feedback_cloud.py，或到控制台核对）" % C.rel(KEY_FILE))
            if e.code == 404:
                raise FetchError("404 接口不存在：functions/api/feedback.js 还没发布"
                                 "（先双击 发布到公网.cmd 再试）")
            raise FetchError("HTTP %s：%s" % (e.code, detail or "（没有响应正文）"))
        except (urllib.error.URLError, OSError) as e:
            # URLError（连不上/DNS）与 OSError（含 socket 读超时——KV 扫描慢时读到一半断流）
            last_err = e
            continue
    else:
        raise FetchError("连不上 %s（已重试 3 次）：%s（检查网络，或 site.yml 里的 base_url 是否写对）"
                         % (host, getattr(last_err, "reason", last_err)))

    try:
        data = json.loads(raw)
    except ValueError:
        raise FetchError("服务器返回的不是 JSON（拿到的是 %.60s…）—— 多半是 functions/ 还没部署，"
                         "请求被静态站点兜底成了首页" % raw.strip())
    if not isinstance(data, dict):
        raise FetchError("服务器返回的 JSON 结构不对（顶层不是对象）")
    if data.get("ok") is not True:
        raise FetchError("服务器拒绝了请求：%s %s"
                         % (data.get("error", "?"), data.get("msg", "")))
    return data


# ---------------------------------------------------------------- 存档格式

def stamp_for(rec: dict) -> str:
    """文件名前缀用记录自带的时间（读者提交的那一刻），解析不了才退回本机当前时间。"""
    ts = str(rec.get("ts") or "").strip()
    if ts:
        try:
            return datetime.fromisoformat(ts).strftime("%Y%m%d-%H%M%S")
        except ValueError:
            pass
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def slug_for(rec: dict) -> str:
    """文件名里的页面短名：先用页面路径（本来就是 ASCII 的条目 id），再退回标题。"""
    page = str(rec.get("page") or "").strip()
    stem = Path(page).stem if page else ""
    if not stem:
        stem = str(rec.get("page_title") or "").strip()
    return C.safe_filename(stem, "feedback")


def _block(v) -> str:
    s = str(v if v is not None else "").strip()
    return s if s else "（未填写）"


def front_matter(meta: dict) -> str:
    """按 common.dump_front_matter 的围栏风格输出 front matter，但**强制块样式**。

    为什么不直接调 C.dump_front_matter：它内部走 dump_yaml(flow=None)，字段全是短标量时
    YAML 会折成一行 `{id: …, ts: …, handled: false}` —— 人眼难读，而且 handled 不在行首，
    后面「标记已处理」就没法按行改写。flow=False 让一行一个字段，和 content/ 里的条目一致。
    """
    return "---\n" + C.dump_yaml(meta, flow=False).rstrip("\n") + "\n---\n\n"


def archive_text(rec: dict) -> str:
    """一条反馈 = 一个带 front matter 的 markdown（字段顺序与 common.dump_front_matter 一致）。"""
    meta: dict = {}
    for k in ("id", "ts", "page", "page_title"):
        s = str(rec.get(k) or "").strip()
        if s:                                         # 空字段不写，跟 dump_front_matter 一个口径
            meta[k] = s
    # 问题类型（2026-10-08 加）：老记录没有这个字段，归档时补「未分类」
    if rec.get("category"):
            meta["category"] = str(rec["category"]).strip()
    meta["handled"] = bool(rec.get("handled", False))
    body = ("## 原文\n\n" + _block(rec.get("quote")) + "\n\n"
            "## 错误原因\n\n" + _block(rec.get("reason")) + "\n\n"
            "## 修改建议\n\n" + _block(rec.get("suggest")) + "\n")
    return front_matter(meta) + body


def warn_stale_done() -> int:
    """done\\ 里还有 handled:false 的存档 = 状态不一致（人已移入 done，标记却没翻）。

    2026-10-08 对账发现 29 条历史遗留。这里只**警告**不改动——统一的对账/翻标记
    用 tools/feedback_report.py --fix-handled。返回不一致条数。
    """
    n = 0
    if DONE_DIR.is_dir():
        for p in sorted(DONE_DIR.rglob("*.md")):
            try:
                meta, _ = C.parse_front_matter(C.read_text(p))
            except OSError:
                continue
            if meta.get("handled") is False:
                n += 1
    if n:
        print(f"[警告] {C.rel(DONE_DIR)} 里有 {n} 条 handled: false（已归档却没翻标记），"
              f"跑 tools/feedback_report.py --fix-handled 可一次性修正。")
    return n


def mark_handled_text(text: str) -> str:
    """把已归档 .md 的 front matter 里 handled 翻成 true。

    【2026-10-13 起】云端标记已废除，这个函数只被 feedback_report.py --fix-handled
    的本地对账间接依赖（概念上的用途），保留以免破坏 import。
    """
    return re.sub(r"(?m)^handled: false[ \t]*$", "handled: true", text, count=1)


def existing_ids() -> set[str]:
    """inbox 与 done 里所有已归档记录的 id —— 去重就靠它。

    ⚠️ 按 id 去重，不是按文件名：同一条反馈的时间戳/短名变了也不该再存一份。
    """
    ids: set[str] = set()
    for d in (INBOX_DIR, DONE_DIR):
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*.md")):
            try:
                meta, _ = C.parse_front_matter(C.read_text(p))
            except OSError:
                continue
            rid = str(meta.get("id") or "").strip()
            if rid:
                ids.add(rid)
    return ids


def short_reason(rec: dict, width: int = 40) -> str:
    """一句话摘要用：把换行压平，太长就截断。"""
    s = re.sub(r"\s+", " ", str(rec.get("reason") or "")).strip()
    if not s:
        return "（没写原因）"
    return s if len(s) <= width else s[:width] + "…"


# ---------------------------------------------------------------- 主流程

def unique_path(stamp: str, slug: str) -> Path:
    """撞名就加序号：同页面同一秒的两条反馈不该互相覆盖。"""
    p = INBOX_DIR / ("%s-%s.md" % (stamp, slug))
    n = 2
    while p.exists():
        p = INBOX_DIR / ("%s-%s-%d.md" % (stamp, slug, n))
        n += 1
    return p


def load_key(args: argparse.Namespace) -> str:
    if args.key.strip():
        return args.key.strip()
    if KEY_FILE.is_file():
        return C.read_text(KEY_FILE).strip()
    return ""


def endpoint_of(args: argparse.Namespace) -> str:
    cfg = C.load_site_config()
    base = (args.url or str(cfg.get("base_url") or "")).strip()
    if not base:
        return ""
    base = base.rstrip("/")
    # 允许 --url 直接给完整接口地址，也可以只给站点根
    return base if base.endswith("/api/feedback") else base + "/api/feedback"


def main() -> int:
    ap = argparse.ArgumentParser(description="把公网反馈全量拉到 work/feedback/inbox/（本地去重，不写云端）")
    ap.add_argument("--done", action="store_true",
                    help="（已废弃，仅为兼容旧调用保留；不做任何事）")
    ap.add_argument("--all", action="store_true",
                    help="（已废弃：现在永远全量拉；仅为兼容旧调用保留）")
    ap.add_argument("--dry-run", action="store_true", help="只打印会写哪些文件，不落盘")
    ap.add_argument("--limit", type=int, default=0, help="最多取几条（默认 500，上限 %d）" % MAX_LIMIT)
    ap.add_argument("--url", default="", help="覆盖接口地址（默认 site.yml 的 base_url + /api/feedback）")
    ap.add_argument("--key", default="", help="覆盖取件密钥（默认读 %s）" % C.rel(KEY_FILE))
    args = ap.parse_args()

    api = endpoint_of(args)
    if not api:
        print("[错误] 没有接口地址：content/_meta/site.yml 里 base_url 是空的，用 --url 指定一个。")
        return 1

    key = load_key(args)
    if not key:
        print("[错误] 没有取件密钥，取不了件。按下面任一种方式补上：")
        print("  1. 跑一次 tools\\setup_feedback_cloud.py（会自动生成密钥并配到云端）")
        print("  2. 到 Cloudflare 控制台 → 项目 → Settings → Variables 复制 FEEDBACK_KEY，")
        print("     写成一行（不要引号）存进 %s" % C.rel(KEY_FILE))
        print("  3. 临时用参数传：--key 你的密钥")
        return 1

    limit = args.limit if args.limit and args.limit > 0 else MAX_LIMIT
    limit = min(limit, MAX_LIMIT)
    warn_stale_done()
    # 永远全量拉：云端状态不可信（历史上标记静默失效过），去重只认本地 id。
    query = urllib.parse.urlencode({"key": key, "format": "json", "state": "all", "limit": limit})

    print("取件（全量）：%s?format=json&state=all&limit=%d&key=%s" % (api, limit, mask(key)))
    # 2026-10-14 第四十二轮：网络超时自动重试 3 次。此前单次超时即失败——用户双击脚本时
    # 反馈「没拉到」，实际是请求没成功、新反馈一直留在云端（云端正因新机制从不写、不会丢）。
    data = None
    last_err = None
    for attempt in range(1, 4):
        try:
            data = http_get_json(api + "?" + query)
            break
        except FetchError as e:
            last_err = e
            if attempt < 3:
                print("  [重试] 第 %d 次请求失败（%s），5 秒后重试…" % (attempt, e))
                import time
                time.sleep(5)
    if data is None:
        print("\n[错误] 三次尝试均失败：%s" % last_err)
        print("请检查网络后重跑本脚本；反馈数据在云端不会丢。")
        return 1

    items = data.get("items") or []
    if not isinstance(items, list):
        print("[错误] 服务器返回的 items 不是列表，接口版本可能对不上。")
        return 1
    if not items:
        print("云端没有任何反馈。")
        return 0

    known = existing_ids()
    new_n = skip_n = fail_n = 0
    rows: list[tuple[str, str, str]] = []

    for rec in items:
        if not isinstance(rec, dict):
            continue
        rid = str(rec.get("id") or "").strip()
        page = str(rec.get("page") or "").strip() or "(未知页面)"
        summary = short_reason(rec)

        if rid and rid in known:
            # 本地已经有（inbox 或 done）：什么都不做。去重只认 id，与云端状态无关。
            skip_n += 1
            continue

        path = unique_path(stamp_for(rec), slug_for(rec))
        text = archive_text(rec)
        if args.dry_run:
            print("  （试运行）会写入 %s" % C.rel(path))
        else:
            try:
                INBOX_DIR.mkdir(parents=True, exist_ok=True)
                C.write_text(path, text)
            except OSError as e:
                fail_n += 1
                rows.append(("[失败] ", page, "写文件失败：%s" % e))
                continue
        new_n += 1
        rows.append(("[新增] ", page, summary))

    # ---- 汇总（没有云端标记、没有回查 —— 没有可以静默失效的环节）----
    print()
    print("新增 %d 条，本地已有 %d 条，失败 %d 条" % (new_n, skip_n, fail_n))
    if rows:
        print("-" * 56)
        for tag, page, summary in rows:
            print("%s%s · %s" % (tag, page, summary))
    if new_n and not args.dry_run:
        print()
        print("存档：%s" % C.rel(INBOX_DIR))
        print("（改完稿把对应的 .md 移到 %s 就算归档；id 会一直参与去重）" % C.rel(DONE_DIR))
    if args.dry_run:
        print("\n（试运行：什么都没写）")
    return 1 if fail_n else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except KeyboardInterrupt:
        print("\n[中断] 已取消。")
        sys.exit(130)
    except Exception as e:                            # noqa: BLE001 —— 绝不把栈甩给用户
        print("\n[错误] 拉取反馈时出错：%s" % e)
        sys.exit(1)
