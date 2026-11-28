#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""百度 / 搜狗主动推送（有 token 才可用；token 从 work/.secrets/ 读）。

| 引擎 | 接口 | 凭据文件 | 取凭据 |
|---|---|---|---|
| 百度 | http://data.zz.baidu.com/urls?site=…&token=… | baidu-token.txt | 搜索资源平台 → 普通收录 → API 提交 |
| 搜狗 | https://fpush.sogou.com/v1/site/push/…（见平台文档） | sogou-token.txt | 搜狗站长平台 → 推送 |

没 token 时**不是错误**：打印「去哪儿拿 token」并正常退出。
站点必须先完成站长平台验证（见 work/DEPLOY-搜索引擎收录.md）。

用法：
    python tools/push_search.py --baidu        # 推近 48h 改动（默认）
    python tools/push_search.py --sogou
    python tools/push_search.py --baidu --all  # 首次全量
    python tools/push_search.py --baidu --dry
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import common as C  # noqa: E402

SEC = ROOT / "work/.secrets"
STATE = ROOT / "work/reports/push-search-state.json"

HOWTO = """\
没有找到 {name} 的推送 token（{path}）。拿 token 的步骤：
  {steps}
拿到后把 token 存进 {path}（一行，别带引号），再跑一次本脚本。
（不做主动推送也能被收录——sitemap 已就绪，只是慢一些。）
"""


def load_cfg() -> dict:
    text = C.read_text(C.CONTENT_DIR / "_meta/site.yml")
    try:
        import yaml
        return yaml.safe_load(text) or {}
    except Exception:  # noqa: BLE001
        return {}


def collect_urls(base: str, hours: int, all_: bool) -> list[str]:
    state = {}
    if STATE.exists():
        try:
            state = json.loads(STATE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            state = {}
    pushed = state.get("pushed") or {}
    cutoff = time.time() - hours * 3600
    out = []
    topics = ROOT / "site/topics"
    for f in C.CONTENT_DIR.rglob("*.md"):
        rel = f.relative_to(C.CONTENT_DIR)
        if rel.parts and rel.parts[0] == "_meta":
            continue
        if not all_ and f.stat().st_mtime < cutoff:
            continue
        stem = C.safe_filename(f.stem)
        if not (topics / f"{stem}.htm").exists():
            continue
        url = f"{base}/topics/{stem}.htm"
        if not all_ and pushed.get(url):
            continue
        out.append(url)
    return sorted(set(out))


def save_state(urls: list[str]) -> None:
    state = {}
    if STATE.exists():
        try:
            state = json.loads(STATE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            state = {}
    pushed = state.get("pushed") or {}
    for u in urls:
        pushed[u] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"pushed": pushed}, ensure_ascii=False, indent=1),
                     encoding="utf-8")


def push_baidu(base: str, urls: list[str]) -> bool:
    tf = SEC / "baidu-token.txt"
    if not tf.exists():
        print(HOWTO.format(
            name="百度", path=C.rel(tf),
            steps="  1. https://ziyuan.baidu.com/ → 用户中心 → 站点管理 → 添加站点并验证\n"
                  "  2. 普通收录 → API 提交 → 复制 token"))
        return False
    token = tf.read_text(encoding="utf-8").strip()
    host = base.split("//", 1)[-1]
    api = f"http://data.zz.baidu.com/urls?site={urllib.parse.quote(host)}&token={token}"
    data = ("\n".join(urls)).encode("utf-8")
    req = urllib.request.Request(
        api, data=data, headers={"Content-Type": "text/plain"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read().decode("utf-8", "replace")
        print("百度返回：", body[:400])
        return '"success"' in body
    except Exception as e:  # noqa: BLE001
        print("!! 百度推送失败：", e)
        return False


def push_sogou(base: str, urls: list[str]) -> bool:
    tf = SEC / "sogou-token.txt"
    if not tf.exists():
        print(HOWTO.format(
            name="搜狗", path=C.rel(tf),
            steps="  1. https://zhanzhang.sogou.com/ → 站点管理 → 添加站点并验证\n"
                  "  2. 推送 → 获取推送 token（接口地址以平台当时文档为准）"))
        return False
    print("!! 搜狗推送接口随平台改版变动，请按上述页面当时给出的接口填写 "
          "work/.secrets/sogou-token.txt 并参考 tools/push_search.py 的 push_sogou()")
    return False


def main() -> None:
    ap = argparse.ArgumentParser(description="百度/搜狗主动推送")
    ap.add_argument("--baidu", action="store_true")
    ap.add_argument("--sogou", action="store_true")
    ap.add_argument("--hours", type=int, default=48)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()
    if not (args.baidu or args.sogou):
        args.baidu = True
    cfg = load_cfg()
    base = str(cfg.get("base_url") or "").rstrip("/")
    if not base:
        print("!! site.yml 缺 base_url")
        return
    urls = collect_urls(base, args.hours, args.all)
    print(f"待推 {len(urls)} 条")
    for u in urls[:10]:
        print("   ", u)
    if args.dry or not urls:
        return
    ok_any = False
    if args.baidu:
        ok_any = push_baidu(base, urls) or ok_any
    if args.sogou:
        ok_any = push_sogou(base, urls) or ok_any
    if ok_any:
        save_state(urls)
        print("已记录到", C.rel(STATE))


if __name__ == "__main__":
    main()
