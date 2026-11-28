#!/usr/bin/env python3
"""把 site/ 发到 Cloudflare Pages（一条命令，不用再去网页上拖 zip）。

token 从这两处按顺序找：
  1) 环境变量  CLOUDFLARE_API_TOKEN
  2) 文件      work/.secrets/cloudflare-token.txt   （你手建，本脚本只读不打印）
没找到 token **不算失败**：直接打印「手动上传 3 步」并正常退出，
所以这个脚本可以无脑跑，不会把流程卡住。

token 怎么建（一次性）：
  Cloudflare 控制台 → 右上头像 → My Profile → API Tokens → Create Token
  → 模板选 **Edit Cloudflare Workers**（或者自定义：Account → Cloudflare Pages → Edit）
  → 复制 token 存进 work/.secrets/cloudflare-token.txt（一行，别带引号）

用法：
    $PY tools\\deploy_cloudflare.py                 # 发布 site/
    $PY tools\\deploy_cloudflare.py --dry-run       # 只打印要执行的命令
    $PY tools\\deploy_cloudflare.py --project 别的名字
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

DEFAULT_PROJECT = "gurps-buquanshu"
TOKEN_FILE = C.ROOT / "work" / ".secrets" / "cloudflare-token.txt"
ACCOUNT_FILE = C.ROOT / "work" / ".secrets" / "cloudflare-account.txt"

MANUAL = """\
没有找到 Cloudflare API token —— 跳过自动发布，改用手动上传（1 分钟）：

  1. 打开 https://dash.cloudflare.com/?to=/:account/workers-and-pages
  2. 进入项目 {project} → Create new deployment → Upload
  3. 拖入 {zip}（每次更新都要传一次整包，托管方那边是完整快照）

想让我以后一条命令直接发布（你就不用手传了）：
  把 token 存成 {token}
  （Cloudflare → My Profile → API Tokens → Create Token → 模板 Edit Cloudflare Workers）
"""


def read_token() -> str:
    tok = (os.environ.get("CLOUDFLARE_API_TOKEN") or "").strip()
    if tok:
        return tok
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text(encoding="utf-8", errors="replace").strip()
    return ""


def read_account() -> str:
    """Account ID：账户级 token 必须显式给 wrangler，否则它可能挑错账号。"""
    acc = (os.environ.get("CLOUDFLARE_ACCOUNT_ID") or "").strip()
    if acc:
        return acc
    if ACCOUNT_FILE.exists():
        return ACCOUNT_FILE.read_text(encoding="utf-8", errors="replace").strip()
    return ""


def latest_zip() -> str:
    dist = C.ROOT / "work" / "dist"
    zips = sorted(dist.glob("*.zip"), key=lambda p: p.stat().st_mtime)
    return C.rel(zips[-1]) if zips else "work\\dist\\泛统不全书-site-<日期>.zip"


def _default_timeout() -> int:
    """单次 wrangler 运行的默认上限（秒）；0 表示不设上限。"""
    raw = (os.environ.get("WRANGLER_TIMEOUT") or "").strip()
    if not raw:
        return 1800
    try:
        return max(0, int(raw))
    except ValueError:
        print(f"（WRANGLER_TIMEOUT={raw!r} 不是整数，改用默认 1800s）")
        return 1800


def _kill_tree(proc: subprocess.Popen) -> None:
    """Windows 上 taskkill /T 杀掉 node 子进程树；其他平台直接 kill。"""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=False)
    else:
        proc.kill()


def run_logged(tag: str, cmdline: list[str], *, env: dict, log: Path,
               timeout: int | None, cwd: Path | None = None) -> tuple[int, str]:
    """跑一次 wrangler：**输出同时进控制台与日志**，并强制加超时。

    ⚠️ 2026-10-03 的教训：原来这里是裸 `subprocess.run(cmd, env=env)` ——
       wrangler 的输出只进控制台，而用户是**双击运行、窗口一关就什么都没了**。
       那次发布失败（`_npx` 半装）事后只能靠 `work/.npm-cache/_logs/` 里
       npm 的 `verbose exit 1` 反推，**wrangler 到底报了什么一个字都没留下**。
       所以现在必须落盘（`项目规范.md` §5：发布/部署类脚本必须留痕）。

    ⚠️ 第八十五轮补超时：`subprocess.run` 没有 timeout，npx 在慢 registry/audit
       上可无限挂起（第八十四轮实测 30 分钟零输出）。超时后杀掉整个进程树、
       返回 124，让调用方继续走「直连 cli.js」/「清缓存重试」自愈链。
    """
    t0 = time.time()
    proc = subprocess.Popen(cmdline, env=env, cwd=str(cwd or C.ROOT),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    timed_out = False
    try:
        out, _ = proc.communicate(timeout=timeout)
        code = proc.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        _kill_tree(proc)
        partial = exc.output or ""
        if isinstance(partial, bytes):
            partial = partial.decode("utf-8", "replace")
        try:
            rest, _ = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            rest, _ = proc.communicate()
        note = (f"\n[deploy] 超时：{timeout}s 内未结束，已终止 wrangler 进程树"
                f"（WRANGLER_TIMEOUT 可调，0=不限）。\n")
        out = partial + (rest or "") + note
        code = 124
    out = out or ""
    dt = time.time() - t0
    print(out, end="" if out.endswith("\n") else "\n")
    status = f"退出码 {code} 用时 {dt:.1f}s"
    if timed_out:
        status += "（超时）"
    with log.open("a", encoding="utf-8") as f:
        f.write(f"\n===== [{tag}] {datetime.now():%Y-%m-%d %H:%M:%S} "
                f"{status} =====\n")
        f.write("命令：" + " ".join(cmdline) + "\n")
        f.write(out)
    return code, out


def main() -> None:
    ap = argparse.ArgumentParser(description="发布 site/ 到 Cloudflare Pages")
    ap.add_argument("--site", default=str(C.SITE_DIR))
    ap.add_argument("--project", default=DEFAULT_PROJECT)
    ap.add_argument("--branch", default="main")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--wrangler", default="",
                    help="钉住 wrangler 版本（如 4.147.0）；默认读 "
                         "work/.secrets/wrangler-version.txt，没有就用 latest")
    ap.add_argument("--timeout", type=int, default=_default_timeout(),
                    help="单次 wrangler 运行上限（秒）；默认 1800，环境变量 "
                         "WRANGLER_TIMEOUT 可覆盖；0=不设上限")
    ap.add_argument("--direct", action="store_true",
                    help="跳过 npx，直接用本地 wrangler-dist/cli.js（慢 registry / 离线时最快）")
    args = ap.parse_args()

    site = Path(args.site)
    if not (site / "index.htm").exists():
        C.die(f"没找到 {site}/index.htm，先跑 tools/build_site.py")

    token = read_token()
    if not token:
        print(MANUAL.format(project=args.project, zip=latest_zip(),
                            token=C.rel(TOKEN_FILE)))
        return

    # ⚠️ npm 的缓存默认写 %LOCALAPPDATA%，在受限沙箱里会被拒；指到仓库内即可。
    cache = C.ROOT / "work" / ".npm-cache"
    cache.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["CLOUDFLARE_API_TOKEN"] = token
    env["NPM_CONFIG_CACHE"] = str(cache)
    env["npm_config_cache"] = str(cache)
    acc = read_account()
    if acc:
        env["CLOUDFLARE_ACCOUNT_ID"] = acc
    # wrangler 会往用户目录写配置/度量，指到仓库内，免得在受限环境下失败
    env.setdefault("WRANGLER_HOME", str(C.ROOT / "work" / ".wrangler"))
    env["WRANGLER_SEND_METRICS"] = "false"
    # wrangler 打包 1 万+ 文件时默认堆偏小；DSH 沙箱/受限终端实测会在 38 MB 处
    # 「Committing semi space failed」。放宽堆上限，npx 与直连 cli.js 共用。
    _node_opts = env.get("NODE_OPTIONS", "").strip()
    env["NODE_OPTIONS"] = (_node_opts + " --max-old-space-size=2048 --max-semi-space-size=64").strip()

    # ⚠️ Windows 上 npx 实际是 npx.cmd，subprocess 不走 shell 时必须给完整路径，
    #    否则报 WinError 2「系统找不到指定的文件」（踩过）。
    npx = shutil.which("npx") or shutil.which("npx.cmd") or shutil.which("npx.ps1") or "npx"

    # wrangler 版本：默认 latest，可用 `--wrangler <版本>` 或
    # work/.secrets/wrangler-version.txt 钉住。见下面 `_npx_state_ok` 的注释。
    ver_file = C.ROOT / "work" / ".secrets" / "wrangler-version.txt"
    spec = args.wrangler or (ver_file.read_text(encoding="utf-8").strip()
                             if ver_file.exists() else "wrangler")
    if not spec.startswith("wrangler"):
        spec = "wrangler@" + spec
    cmd = [npx, "--yes", spec, "pages", "deploy", str(site),
           "--project-name", args.project, "--branch", args.branch,
           "--commit-dirty=true"]
    print("执行：" + " ".join(cmd))
    if spec == "wrangler":
        print("（用 latest：wrangler 一发新版就会重装约 40 MB；中途失败会留下半装缓存，"
              "下面 [自检] 会自动处理）")
    print(f"（token 已读取：{'环境变量' if os.environ.get('CLOUDFLARE_API_TOKEN') else C.rel(TOKEN_FILE)}，"
          f"长度 {len(token)}，不回显）")
    if args.dry_run:
        return

    # 云端反馈收件箱：发布前确认 KV 绑定与取件密钥就位。
    # ⚠️ 幂等（已配好时连 npx 都不跑），而且**任何失败都不挡发布** ——
    #    没有它站点照常能看，只是「⚑ 反馈」在公网上会降级成浏览器本地排队。
    try:
        import setup_feedback_cloud as S
        S.configure(dry_run=False)
    except Exception as e:                      # noqa: BLE001
        print(f"（云端反馈配置跳过：{e}）")

    # ---------------- 发布：留痕 + 前置自检 + 失败自愈 ----------------
    log_dir = C.ROOT / "work" / "reports"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = log_dir / f"deploy-{datetime.now():%Y%m%d-%H%M%S}.log"
    npx_dir = cache / "_npx"

    timeout = args.timeout if args.timeout > 0 else None

    def _run_once(tag: str, run_cmd: list[str] | None = None) -> tuple[int, str]:
        """跑一次 wrangler（输出落盘 + 超时杀进程树，实现见 run_logged）。"""
        return run_logged(tag, run_cmd or cmd, env=env, log=log, timeout=timeout)

    with log.open("w", encoding="utf-8") as f:
        f.write(f"发布日志（deploy_cloudflare.py）\n"
                f"时间：{datetime.now():%Y-%m-%d %H:%M:%S}\n"
                f"项目：{args.project}　分支：{args.branch}\n"
                f"站点：{site}\nwrangler：{spec}\nnpx：{npx}\n")
    print(f"日志 → {C.rel(log)}")

    # ① 前置自检：`_npx` 半装（wrangler 装了一半）→ 直接清掉，让 npx 重装。
    #    这就是第十六轮 ⑦ 记的那个坑的手工修法，现在自动化。
    if npx_dir.is_dir() and not _npx_state_ok(npx_dir):
        print("[自检] `_npx` 缓存不完整（wrangler 半装）→ 先删掉，让 npx 重新装")
        shutil.rmtree(npx_dir, ignore_errors=True)

    # ③ 受限沙箱直连：npx 的 wrangler.js 启动器用 IPC（stdio[3]="ipc"）拉起真正的
    #    cli.js；DSH 沙箱禁止命名管道，spawn 直接 EPERM。绕开启动器，直接跑 cli.js。
    direct_cmd: list[str] | None = None
    _node = shutil.which("node")
    _local_cli = C.ROOT / "work" / "wrangler-local" / "node_modules" / "wrangler" / "wrangler-dist" / "cli.js"
    _cli_candidates = sorted(npx_dir.glob("*/node_modules/wrangler/wrangler-dist/cli.js"))
    if _local_cli.exists():
        _cli_candidates.insert(0, _local_cli)   # 优先复用仓库内已装好的 wrangler
    if _node and _cli_candidates:
        direct_cmd = [_node, "--no-warnings", str(_cli_candidates[0]), "pages", "deploy", str(site),
                      "--project-name", args.project, "--branch", args.branch,
                      "--commit-dirty=true"]
        print(f"（直连 cli.js 候选：{C.rel(_cli_candidates[0])}）")

    if args.direct:
        if not direct_cmd:
            C.die("--direct 需要本地 wrangler；先跑一次 npx wrangler 或检查 "
                  "work/wrangler-local/node_modules/wrangler/wrangler-dist/cli.js")
        print("执行（--direct，跳过 npx）：" + " ".join(direct_cmd))
        code, out = _run_once("直连 cli.js", direct_cmd)
    else:
        code, out = _run_once("第 1 次")
    if code != 0 and direct_cmd and not args.direct:
        print("[自愈] npx 启动器失败（沙箱 IPC / 堆上限）→ 直连 wrangler-dist/cli.js 重试")
        code, out = _run_once("直连 cli.js", direct_cmd)
    if code != 0:
        # ② 自愈一次：输出里有安装痕迹 → 多半是半装缓存，清了重试。
        if any(k in out for k in ("postinstall", "npm error", "ENOENT", "EBUSY", "reify")):
            print("[自愈] 像是 npx 装 wrangler 时失败 → 清 `_npx` 后重试一次")
            shutil.rmtree(npx_dir, ignore_errors=True)
            code, out = _run_once("重试")
        if code != 0:
            print("\n" + "=" * 62)
            print("发布失败。照这个顺序排查：")
            print(f"  1. 看本次日志（wrangler 的完整输出都在里面）：{C.rel(log)}")
            print(f"  2. 最常见病根 = npx 缓存半装 → 清掉后**再双击一次 发布到公网.cmd**：")
            print(f"       Remove-Item '{npx_dir}' -Recurse -Force")
            print(f"  3. 还不行：确认 token 没过期（{C.rel(TOKEN_FILE)}）、")
            print(f"     网络能到 registry.npmjs.org；npm 自己的 debug 日志在 work/.npm-cache/_logs/")
            print("=" * 62)
            C.die(f"发布失败（退出码 {code}）。日志：{C.rel(log)}")

    print("\n发布完成。线上地址：https://%s.pages.dev/" % args.project)
    print(f"（本次完整输出已存：{C.rel(log)}）")

    # 发布后的收尾（2026-10-06 第二十四轮）：
    #  ① IndexNow 主动推送（必应/Yandex 系免账号）——通知「有新内容」；
    #  ② 线上复验探针（robots/sitemap/404 各拉一次，状态码不对就提示）。
    # ⚠️ 两者都**绝不挡发布**：站点已经上去了，这两步只是把收录推一把。
    _post_publish(args.project)


def _post_publish(project: str) -> None:
    """发布后的推送与线上探针；任何异常都只提示、不改退出码。"""
    import urllib.request
    try:
        import indexnow_submit as IX
        print("\n[IndexNow] 推送本次改动（必应/Yandex 系）…")
        argv = sys.argv
        try:
            sys.argv = ["indexnow_submit.py"]
            IX.main()
        finally:
            sys.argv = argv
    except SystemExit:
        pass
    except Exception as e:                      # noqa: BLE001
        print(f"（IndexNow 推送跳过：{e}）")

    print("\n[线上探针] 复验 robots / sitemap / 404 …")
    base = f"https://{project}.pages.dev"
    probes = [("/robots.txt", 200), ("/sitemap.xml", 200), ("/", 200),
              ("/no-such-page-xyz", 404)]
    for path, want in probes:
        url = base + path
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (probe)"})
            with urllib.request.urlopen(req, timeout=20) as r:
                code = r.status
        except urllib.error.HTTPError as e:     # 4xx/5xx：URL 正常打开了，取状态码
            code = e.code
        except Exception as e:                  # noqa: BLE001
            print(f"   {path}: 连接失败 {e}")
            continue
        mark = "OK" if code == want else f"!! 期望 {want}"
        print(f"   {path}: {code} {mark}")


def _npx_state_ok(npx_dir: Path) -> bool:
    """`_npx` 缓存里是不是**装完整**的 wrangler。

    判据（三样都要有）：
      · 至少一个 `<hash>/node_modules/wrangler/package.json` 且能读出 `version`；
      · 同一个 hash 目录下有 `node_modules/.bin/wrangler.cmd`（Windows 的可执行入口）；
      · `node_modules/workerd` 也在（wrangler 依赖它，缺了跑不起来）。

    ⚠️ 为什么要有这个：`npx --yes wrangler` 用 latest，wrangler 一发新版就重装约 40 MB。
       中途失败（网络抖动/被中断）会留下**半装**的 `_npx`：`wrangler/` 是新的、
       `undici/`、`sharp/`、`esbuild/` 还是旧的（2026-10-03 实测就是这个状态），
       于是 wrangler 启动即失败，而且**一个字都不输出**、退出码 1。
       实测那个目录：`wrangler/`、`miniflare/` 是当天 17:34 的，
       `undici/`、`sharp/`、`esbuild/` 还是 9/29 的 —— 混版。
    """
    import json
    if not npx_dir.is_dir():
        return False
    for hash_dir in npx_dir.iterdir():
        nm = hash_dir / "node_modules"
        pkg = nm / "wrangler" / "package.json"
        if not pkg.exists():
            continue
        try:
            # ⚠️ `utf-8-sig`：npm 写的 package.json 不带 BOM，但**手工/脚本造的**常带，
            #    用严格 utf-8 解析会抛「Unexpected UTF-8 BOM」→ 把完好的缓存误判成半装
            #    （实测踩过：自测夹具被 PowerShell 的 `-Encoding UTF8` 写了个 BOM）。
            json.loads(pkg.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not (nm / ".bin" / "wrangler.cmd").exists():
            continue
        if not (nm / "workerd").is_dir():
            continue
        return True
    return False


if __name__ == "__main__":
    main()
