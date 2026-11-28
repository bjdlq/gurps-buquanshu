#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""IndexNow 主动推送（必应/Yandex 系，**免账号**）。

原理：站点根目录放一个 `<key>.txt`（内容=key），之后向
`https://api.indexnow.org/indexnow` POST 一批 URL 即完成「有新内容」通知。
key 由 build_site 构建时生成/读取（见 emit_seo），存在
`work/.secrets/indexnow-key.txt`。

增量策略：默认只推**本次改动的条目**（按 md 的 mtime，默认 2 天内），
记录已推清单到 `work/reports/indexnow-state.json`，重复运行不会重复推。

用法：
    python tools/indexnow_submit.py                 # 推近 2 天改动（dry-run 可加 --dry）
    python tools/indexnow_submit.py --hours 48
    python tools/indexnow_submit.py --all           # 全量（首次接入时用一次）
    python tools/indexnow_submit.py --dry           # 只看要推什么，不发请求
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import common as C  # noqa: E402

STATE = ROOT / "work/reports/indexnow-state.json"
KEY_FILE = ROOT / "work/.secrets/indexnow-key.txt"
ENDPOINT = "https://api.indexnow.org/indexnow"


def load_cfg() -> dict:
    text = C.read_text(C.CONTENT_DIR / "_meta/site.yml")
    try:
        import yaml
        return yaml.safe_load(text) or {}
    except Exception as e:  # noqa: BLE001
        print("!! 读 site.yml 失败：", e)
        return {}


def main() -> None:
    ap = argparse.ArgumentParser(description="IndexNow 主动推送")
    ap.add_argument("--hours", type=int, default=48, help="推最近 N 小时内改动过的条目")
    ap.add_argument("--all", action="store_true", help="推全库（首次接入用一次）")
    ap.add_argument("--dry", action="store_true", help="只打印，不发请求")
    ap.add_argument("--limit", type=int, default=10000, help="单次最多推多少条")
    args = ap.parse_args()

    cfg = load_cfg()
    base = str(cfg.get("base_url") or "").rstrip("/")
    if not base:
        print("!! site.yml 没写 base_url")
        return
    key = ""
    if KEY_FILE.exists():
        key = KEY_FILE.read_text(encoding="utf-8").strip()
    if not key:
        key = str((cfg.get("seo") or {}).get("indexnow_key") or "").strip()
    if not key:
        print("!! 没有 IndexNow key（先跑一次构建生成 work/.secrets/indexnow-key.txt）")
        return

    state = {}
    if STATE.exists():
        try:
            state = json.loads(STATE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            state = {}
    pushed = state.get("pushed") or {}

    now = time.time()
    cutoff = now - args.hours * 3600
    urls: list[str] = []
    for f in C.CONTENT_DIR.rglob("*.md"):
        rel = f.relative_to(C.CONTENT_DIR)
        if rel.parts and rel.parts[0] == "_meta":
            continue
        try:
            mt = f.stat().st_mtime
        except OSError:
            continue
        if not args.all and mt < cutoff:
            continue
        # 与构建的 url 口径一致：topics/<安全 id>.htm
        # ⚠️ 2026-11-21 第八十二轮修：旧版用**文件名**（f.stem）当 id，文件名≠id 的书
        #    （如 金字塔特辑 PYR201-正义执行者.md，id=PYR201）整批被静默跳过，IndexNow
        #    只推了封面 1 条。URL 一律由 front matter 的 id 决定（build_site 同口径）。
        try:
            meta, _ = C.parse_front_matter(C.read_text(f))
        except Exception:
            meta = {}
        page_id = str(meta.get("id") or "").strip() or f.stem
        topics = ROOT / "site/topics"
        stem = page_id          # build_site 的 URL 口径是 it.id 原样，别再套 safe_filename
        cand = topics / f"{stem}.htm"
        if not cand.exists():
            continue
        url = f"{base}/topics/{stem}.htm"
        if not args.all and pushed.get(url):
            continue
        urls.append(url)
        if len(urls) >= args.limit:
            break

    urls = sorted(set(urls))
    print(f"待推送 {len(urls)} 条（hours={args.hours}, all={args.all}）")
    for u in urls[:15]:
        print("   ", u)
    if len(urls) > 15:
        print(f"    …共 {len(urls)} 条")
    if args.dry or not urls:
        return
    if not urls:
        return

    payload = {
        "host": base.split("//", 1)[-1].split("/", 1)[0],
        "key": key,
        "keyLocation": f"{base}/{key}.txt",
        "urlList": urls,
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        ENDPOINT, data=data,
        headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            code = r.status
            print(f"IndexNow 返回 {code}（200/202 = 成功接收）")
            ok = code in (200, 202)
    except Exception as e:  # noqa: BLE001
        print("!! 推送失败：", e)
        return
    if not ok:
        return
    for u in urls:
        pushed[u] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"pushed": pushed}, ensure_ascii=False, indent=1),
                     encoding="utf-8")
    print("已记录到", STATE)


if __name__ == "__main__":
    main()
