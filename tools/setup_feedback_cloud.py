#!/usr/bin/env python3
"""配置云端反馈收件箱（KV 命名空间 + 取件密钥）—— 一次性、幂等、永不中断发布。

读者在公网站点上提交的「错误反馈」会存进 Cloudflare KV。本脚本负责把这套收件箱配好：
建 KV 命名空间 → 把绑定（FEEDBACK）写进 wrangler 配置 → 生成取件密钥
（变量 FEEDBACK_KEY，本地存 work/.secrets/feedback-key.txt）。

两条设计原则：
  · **幂等**：已经配好时重复跑什么都不做 —— 不重复建命名空间、**不换密钥**
    （换 key 会让线上取件接口立刻 401）。想推倒重来，就删掉 wrangler 配置里的
    kv_namespaces 段和 work/.secrets/feedback-key.txt，再跑一次。
  · **永不中断发布**：token 没配、权限不足、网络不通、命令返回非 0，一律打印中文
    指引后正常退出（退出码 0）。它会被 deploy_cloudflare.py 在发布前顺手调用，
    把发布卡住比不配置糟得多。

用法：
    $PY tools\\setup_feedback_cloud.py              # 配置（发布脚本会自动调用）
    $PY tools\\setup_feedback_cloud.py --status     # 只报告状态：FEEDBACK_CLOUD=ready / missing
    $PY tools\\setup_feedback_cloud.py --dry-run    # 只打印将要执行的命令

token 从 deploy_cloudflare.py 那套地方找（环境变量 CLOUDFLARE_API_TOKEN，
或 work/.secrets/cloudflare-token.txt）；权限不足时按屏幕提示在控制台点几下即可。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
import deploy_cloudflare as D  # noqa: E402  （复用 read_token / read_account，别再抄一份）

try:  # 3.11+ 自带 TOML 解析；没有也不影响（只是少一道写盘前的自检）
    import tomllib  # type: ignore
except ImportError:  # pragma: no cover
    tomllib = None  # type: ignore

# 与 deploy_cloudflare.py 保持一致（同一个 Pages 项目）
PROJECT = "gurps-buquanshu"

NS_TITLE = "gurps-buquanshu-feedback"
BINDING = "FEEDBACK"
KEY_VAR = "FEEDBACK_KEY"

KEY_FILE = C.ROOT / "work" / ".secrets" / "feedback-key.txt"
# wrangler 4 的 `pages download config` 写出来的是 wrangler.toml，所以 TOML 也得认；
# 优先级按「越靠前越新」排：jsonc 是官方现在推荐的主格式。
CONFIG_NAMES = ("wrangler.jsonc", "wrangler.json", "wrangler.toml")

# 单条 wrangler 命令的超时（秒）：npx 首次可能要下包，给宽一点
WRANGLER_TIMEOUT = 300

TEMPLATE = """\
{
  // Cloudflare Pages 项目配置 —— 由 tools/setup_feedback_cloud.py 生成
  // 想跟控制台同步，可以跑：npx wrangler pages download config %(project)s
  "name": "%(project)s",
  "pages_build_output_dir": "./site",
  "compatibility_date": "%(date)s"
}
"""

MANUAL_HINT = """\
没能在云端把反馈收件箱配好 —— **不影响发布**，按下面任一种方式补上即可：

A) 换一个带 KV 权限的 token（推荐，一劳永逸）
   Cloudflare 控制台 → 右上头像 → My Profile → API Tokens → Create Token
   用自定义模板，权限里加上：Account → Workers KV Storage → Edit
   （Pages → Edit 继续保留）→ 复制 token 存进 work/.secrets/cloudflare-token.txt
   → 再跑一次本脚本。

B) 在控制台点几下（1 分钟）
   1. https://dash.cloudflare.com/?to=/:account/workers-and-pages → 进入项目 %(project)s
   2. Settings → Bindings → Add → KV namespace
        变量名（Variable name）填 %(binding)s
        KV 命名空间选 %(ns)s（列表里没有就先到 Workers & Pages → KV → Create 建一个，名字照抄）
   3. Settings → Variables and Secrets → Add → 类型选 Text
        名称填 %(keyvar)s，值填：
        %(key)s
   4. 重新发布一次（双击 发布到公网.cmd），functions/api/feedback.js 才会生效。

配好之后：浏览器打开 https://%(project)s.pages.dev/api/feedback
看到 {"ok":false,"error":"need key",...} 就说明函数已经部署成功了。
"""


# ---------------------------------------------------------------- wrangler 配置（文本级）

def strip_jsonc(text: str) -> str:
    """剥掉 JSONC 的注释与尾随逗号，让 json.loads 能直接吃。

    ⚠️ 不能图省事写 re.sub(r"//.*", "")：站点配置里遍地是 `https://…`，
       一刀切会把字符串里的值也切掉。这里按字符走一遍，只在字符串外认注释。
    """
    out: list[str] = []
    i, n = 0, len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:      # 转义序列：连下一个字符一起抄
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def jsonc_load(text: str):
    """解析 JSONC；解析不了返回 None（调用方据此决定要不要退回文本判断）。"""
    try:
        return json.loads(strip_jsonc(text))
    except (ValueError, TypeError):
        return None


def find_config() -> Path | None:
    """找出项目根现有的 wrangler 配置（按 CONFIG_NAMES 的顺序取第一个）。"""
    for name in CONFIG_NAMES:
        p = C.ROOT / name
        if p.is_file():
            return p
    return None


def is_toml(path: Path) -> bool:
    return path.suffix.lower() == ".toml"


def detect_indent(text: str) -> str:
    """跟着原文件的缩进走（tab 还是几个空格），免得合并后一半 tab 一半空格。"""
    m = re.search(r"^([ \t]+)\S", text, re.M)
    if not m:
        return "  "
    ws = m.group(1)
    return "\t" if "\t" in ws else ws


def config_state(text: str, toml: bool) -> tuple[bool, bool]:
    """文本级判断：(有没有 FEEDBACK 的 KV 绑定, 有没有 FEEDBACK_KEY 变量)。

    刻意不做完整解析 —— 配置里可以有注释、可以有尾随逗号，而我们只关心
    「这两项在不在」。判断和合并都走文本，原文件的注释与字段顺序才能原样留着。
    """
    if toml:
        # ⚠️ 两种写法都要认：顶层 `[[kv_namespaces]]` 和 `[[env.production.kv_namespaces]]`。
        #    只认前者的话，这个脚本会在**每次发布时**都往文件里再追加一份重复块
        #    （2026-09-23 实际发生过）。而且真正生效的只有 env.production 里那份 ——
        #    文件里一旦有 [env.production] 段，顶层配置不会被它继承。
        has_b = bool(re.search(r"^\s*\[\[\s*(?:env\.production\.)?kv_namespaces\s*\]\]", text, re.M)) and \
            bool(re.search(r'^\s*binding\s*=\s*"FEEDBACK"\s*$', text, re.M))
        has_k = bool(re.search(r"^\s*FEEDBACK_KEY\s*=", text, re.M))
    else:
        has_b = bool(re.search(r'"kv_namespaces"\s*:', text)) and \
            bool(re.search(r'"binding"\s*:\s*"FEEDBACK"', text))
        has_k = bool(re.search(r'"FEEDBACK_KEY"\s*:', text))
    return has_b, has_k


def _jsonc_add_member(text: str, member: str, indent: str) -> str:
    """在顶层 `}` 之前插入一个成员（会自动补前一个成员缺的逗号）。"""
    stripped = text.rstrip()
    if not stripped.endswith("}"):
        raise ValueError("wrangler 配置顶层不是以 } 结尾，不敢乱插（手工改过？）")
    close = len(stripped) - 1
    head = stripped[:close].rstrip()
    comma = "" if (not head or head.endswith(("{", ","))) else ","
    return head + comma + "\n" + indent + member + "\n" + text[close:]


def _jsonc_push_array(text: str, key_re: str, item: str) -> str:
    """往已存在的数组值里塞一项（插在 `[` 后面，空数组就不加逗号）。"""
    m = re.search(key_re, text)
    if not m:
        raise ValueError(f"没找到 {key_re}")
    at = m.end() - 1                                  # 指向 [
    empty = text[at + 1:].lstrip().startswith("]")
    return text[:at + 1] + (item if empty else item + ", ") + text[at + 1:]


def _jsonc_push_object(text: str, key_re: str, member: str) -> str:
    """往已存在的对象值里塞一个键（插在 `{` 后面，空对象就不加逗号）。"""
    m = re.search(key_re, text)
    if not m:
        raise ValueError(f"没找到 {key_re}")
    at = m.end() - 1                                  # 指向 {
    empty = text[at + 1:].lstrip().startswith("}")
    return text[:at + 1] + (" " + member if empty else " " + member + ", ") + text[at + 1:]


def jsonc_merge(text: str, ns_id: str, key: str) -> str:
    """把 KV 绑定与取件密钥合并进 wrangler.jsonc。

    **只在文本层插入，不整体重写**：jsonc 里的注释、字段顺序、缩进全部原样保留
    （json.dumps 回写会把注释全丢掉，用户下次打开会一脸问号）。
    """
    has_b, has_k = config_state(text, toml=False)
    indent = detect_indent(text)

    if not has_b:
        item = '{ "binding": "%s", "id": "%s" }' % (BINDING, ns_id)
        if re.search(r'"kv_namespaces"\s*:\s*\[', text):
            text = _jsonc_push_array(text, r'"kv_namespaces"\s*:\s*\[', item)
        else:
            text = _jsonc_add_member(
                text, '"kv_namespaces": [\n%s%s%s\n%s]' % (indent, indent, item, indent), indent)

    if not has_k:
        member = '"%s": "%s"' % (KEY_VAR, key)
        if re.search(r'"vars"\s*:\s*\{', text):
            text = _jsonc_push_object(text, r'"vars"\s*:\s*\{', member)
        else:
            text = _jsonc_add_member(text, '"vars": { %s }' % member, indent)

    return text


def _toml_set_var(text: str, name: str, value: str, section: str = "vars") -> str:
    """把 name = "value" 放进 [<section>] 表：有表就插在表头后面，没有才新建一张。

    section 默认 "vars"；文件里有 [env.production] 时要传 "env.production.vars" ——
    顶层表不会被环境继承，写错地方等于没写。
    """
    m = re.search(r"^\[%s\][ \t]*(?:#.*)?$" % re.escape(section), text, re.M)
    if m:                                             # 已有这张表：插在表头下一行，别插到别的表里
        eol = text.find("\n", m.end())
        eol = len(text) if eol < 0 else eol + 1
        return text[:eol] + '%s = "%s"\n' % (name, value) + text[eol:]

    if section == "vars":
        m = re.search(r"^[ \t]*vars[ \t]*=[ \t]*\{", text, re.M)
        if m:                                         # 行内写法 vars = { ... }：塞进花括号
            at = m.end() - 1
            empty = text[at + 1:].lstrip().startswith("}")
            ins = '%s = "%s"' % (name, value)
            return text[:at + 1] + " " + ins + ("" if empty else ", ") + text[at + 1:]

    if not text.endswith("\n"):
        text += "\n"
    return text + '\n[%s]\n%s = "%s"\n' % (section, name, value)


def toml_merge(text: str, ns_id: str, key: str) -> str:
    """把 KV 绑定与取件密钥追加进 wrangler.toml（同样只在文本末尾追加，不动原文）。

    ⚠️ 为什么必须支持 TOML：`wrangler pages download config` 导出的就是 wrangler.toml。
       这时候要是再生成一个 wrangler.jsonc，wrangler 会因为「同时存在两份配置」直接报错，
       反而把发布搞挂 —— 宁可在 TOML 里追加两张表。

    ⚠️ 文件里已经有 [env.production] 段时，必须写进那个环境里：
       `[[env.production.kv_namespaces]]` + `[env.production.vars]`。
       写到顶层的话 wrangler 会警告「vars exists at the top level, but not on env.production.
       This is not what you probably want, since vars is not inherited by environments」，
       实际效果就是**函数读不到这些变量**（2026-09-23 实测：带上正确密钥也返回 401）。
    """
    has_b, has_k = config_state(text, toml=True)
    scoped = bool(re.search(r"^\[env\.production\][ \t]*(?:#.*)?$", text, re.M))
    prefix = "env.production." if scoped else ""
    out = text
    if not has_b:
        if not out.endswith("\n"):
            out += "\n"
        out += ('\n# 公网错误反馈收件箱（tools/setup_feedback_cloud.py 追加）\n'
                '[[%skv_namespaces]]\n'
                'binding = "%s"\n'
                'id = "%s"\n' % (prefix, BINDING, ns_id))
    if not has_k:
        out = _toml_set_var(out, KEY_VAR, key,
                            section="env.production.vars" if scoped else "vars")
    return out


def merge_config(path: Path, text: str, ns_id: str, key: str) -> str:
    """按文件格式合并，并在返回前自检一遍语法（宁可不动，也不能写坏配置）。"""
    if is_toml(path):
        merged = toml_merge(text, ns_id, key)
        if tomllib is not None:
            try:
                tomllib.loads(merged)
            except Exception as e:                    # noqa: BLE001 —— 自检失败一律不动原文件
                raise ValueError("合并后的 wrangler.toml 语法自检没过：%s" % e)
    else:
        merged = jsonc_merge(text, ns_id, key)
        if jsonc_load(text) is not None and jsonc_load(merged) is None:
            raise ValueError("合并后的 wrangler 配置解析不了（已放弃写入，原文件没动）")
    return merged


def key_from_config(text: str) -> str:
    """从配置文本里抠出 FEEDBACK_KEY 的值（JSONC 与 TOML 两种写法都认）。"""
    m = re.search(r'"?%s"?\s*[:=]\s*"([^"]*)"' % KEY_VAR, text)
    return (m.group(1) if m else "").strip()


# ---------------------------------------------------------------- wrangler 子进程

def npx_path() -> str:
    # ⚠️ Windows 上 npx 实际是 npx.cmd，subprocess 不走 shell 时必须给完整路径，
    #    否则报 WinError 2「系统找不到指定的文件」（deploy_cloudflare.py 里踩过）。
    return shutil.which("npx") or shutil.which("npx.cmd") or shutil.which("npx.ps1") or "npx"


def wrangler_env(token: str) -> dict:
    """照抄 deploy_cloudflare.py 的环境处理，再多一个 CI=true。

    CI=true 让 wrangler 走「非交互」分支：不会停在提问上把自动化挂住，
    也不会自作主张往配置文件里写东西（改配置这件事由本脚本自己做）。
    """
    cache = C.ROOT / "work" / ".npm-cache"
    cache.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["CLOUDFLARE_API_TOKEN"] = token
    env["NPM_CONFIG_CACHE"] = str(cache)
    env["npm_config_cache"] = str(cache)
    acc = D.read_account()
    if acc:
        env["CLOUDFLARE_ACCOUNT_ID"] = acc
    env.setdefault("WRANGLER_HOME", str(C.ROOT / "work" / ".wrangler"))
    env["WRANGLER_SEND_METRICS"] = "false"
    env["CI"] = "true"
    return env


def run_wrangler(args: list[str], env: dict, dry_run: bool = False) -> tuple[int, str]:
    """跑一条 `npx --yes wrangler …`，返回 (返回码, 输出)。**绝不抛异常**。"""
    cmd = [npx_path(), "--yes", "wrangler", *args]
    print("执行：" + " ".join(cmd))
    if dry_run:
        return 0, ""
    try:
        r = subprocess.run(cmd, env=env, cwd=str(C.ROOT), stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=WRANGLER_TIMEOUT)
    except FileNotFoundError:
        return 127, "找不到 npx：请确认 Node.js 装好了（命令行里能跑 npx -v）"
    except subprocess.TimeoutExpired:
        return 124, "命令超时（%d 秒）：网络不通或 Cloudflare 没响应" % WRANGLER_TIMEOUT
    except OSError as e:
        return 126, "命令没能启动：%s" % e
    out = (r.stdout or "")
    if r.stderr:
        out += ("\n" if out else "") + r.stderr
    return r.returncode, out


def tail(text: str, lines: int = 12) -> str:
    """只留最后几行：wrangler 的报错前面常有一大串无关输出。"""
    rows = [ln for ln in (text or "").splitlines() if ln.strip()]
    if not rows:
        return ""
    return "\n".join("    " + ln for ln in rows[-lines:])


def parse_kv_list(out: str) -> str:
    """从 `wrangler kv namespace list` 的 JSON 里挑出我们那个命名空间的 id。"""
    data = None
    try:
        data = json.loads(out)
    except ValueError:
        i, j = out.find("["), out.rfind("]")
        if 0 <= i < j:
            try:
                data = json.loads(out[i:j + 1])
            except ValueError:
                data = None
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and str(item.get("title", "")).strip() == NS_TITLE:
                return str(item.get("id", "")).strip()
    # 兜底：JSON 结构对不上时，就在标题附近找 32 位十六进制
    m = re.search(re.escape(NS_TITLE) + r'".{0,300}?([0-9a-f]{32})', out, re.S)
    return m.group(1) if m else ""


def extract_hex_id(out: str) -> str:
    m = re.search(r"\b([0-9a-f]{32})\b", out or "")
    return m.group(1) if m else ""


# ---------------------------------------------------------------- 本地密钥文件

def current_key() -> str:
    """读本地已有的密钥；没有就返回空串（**不生成**，用于打印指引）。"""
    if KEY_FILE.is_file():
        return C.read_text(KEY_FILE).strip()
    return ""


def load_or_make_key(dry_run: bool) -> tuple[str, bool]:
    """返回 (密钥, 是不是新生成的)。**已有文件就沿用** —— 换 key 等于让线上立刻 401。"""
    old = current_key()
    if old:
        return old, False
    new = secrets.token_urlsafe(24)
    if not dry_run:
        C.write_text(KEY_FILE, new + "\n")
    return new, True


def reconcile_key_file(cfg: Path, cfg_text: str, dry_run: bool) -> None:
    """让本地密钥文件跟配置里的 FEEDBACK_KEY 对齐（取件脚本只认这个文件）。

    只在文件缺失时补写；文件已存在就不动 —— 真不一致时宁可打个警告让人来定，
    因为「线上生效的是哪个 key」取决于最近一次发布，脚本猜不出来。
    """
    val = key_from_config(cfg_text)
    if not val:
        return
    old = current_key()
    if old:
        if old != val:
            print("[警告] %s 里的 key 与 %s 里的 %s 不一致：线上取件会 401。"
                  % (C.rel(KEY_FILE), C.rel(cfg), KEY_VAR))
            print("       要么删掉密钥文件重跑本脚本，要么把两边改成同一个值。")
        return
    if dry_run:
        print("（试运行）会按配置补写 %s" % C.rel(KEY_FILE))
        return
    C.write_text(KEY_FILE, val + "\n")
    print("已按配置把取件密钥补写到 %s" % C.rel(KEY_FILE))


# ---------------------------------------------------------------- 状态 / 配置流程

def status_line() -> str:
    """一行机器可读状态：`FEEDBACK_CLOUD=ready` / `FEEDBACK_CLOUD=missing`。

    给 deploy_cloudflare.py 抓取用，所以**只有这一种格式**（别的说明都另起一行）。
    只看本地配置，不联网 —— 发布流程里不该为了问一句话先等网络。
    """
    try:
        cfg = find_config()
        if cfg is None:
            return "FEEDBACK_CLOUD=missing"
        has_b, has_k = config_state(C.read_text(cfg), toml=is_toml(cfg))
        return "FEEDBACK_CLOUD=" + ("ready" if (has_b and has_k) else "missing")
    except Exception:                                 # noqa: BLE001 —— 状态行永远给得出来
        return "FEEDBACK_CLOUD=missing"


def report_status() -> int:
    """只报告状态（给 deploy_cloudflare.py 判断用），不联网、不写盘。"""
    try:
        cfg = find_config()
        print(status_line())
        if cfg is None:
            print("  （项目根还没有 wrangler 配置，跑一次 %s 即可）"
                  % C.rel(Path(__file__).resolve()))
            return 0
        text = C.read_text(cfg)
        has_b, has_k = config_state(text, toml=is_toml(cfg))
        print("  %s：KV 绑定 %s / 密钥变量 %s"
              % (C.rel(cfg), "有" if has_b else "缺", "有" if has_k else "缺"))
        if has_k and not KEY_FILE.is_file():
            print("  [警告] 线上有密钥变量，本地却没有 %s，tools/fetch_feedback.py 取不了件"
                  % C.rel(KEY_FILE))
    except Exception as e:                            # noqa: BLE001 —— 状态查询绝不能让发布挂掉
        print("FEEDBACK_CLOUD=missing")
        print("  （读配置时出错：%s）" % e)
    return 0


def bootstrap_config(env: dict, dry_run: bool) -> Path | None:
    """项目根还没有 wrangler 配置：先按官方方式把控制台里的配置导出来。

    导出失败（权限不足 / 项目名不对 / 网络不通）不算致命：用内置模板顶上，
    字段只有 name + pages_build_output_dir + compatibility_date，够 Pages 发布用了。
    """
    if dry_run:
        print("（试运行）会先执行：npx --yes wrangler pages download config %s" % PROJECT)
        print("（试运行）失败的话改用内置模板 wrangler.jsonc")
        return None

    code, out = run_wrangler(["pages", "download", "config", PROJECT], env)
    cfg = find_config()
    if code == 0 and cfg is not None:
        print("已从控制台导出项目配置 → %s" % C.rel(cfg))
        return cfg

    if out:
        print(tail(out))
    print("导出控制台配置没成功，改用内置模板 wrangler.jsonc")

    path = C.ROOT / "wrangler.jsonc"
    if path.is_file():                                # 万一上一步其实写出来了
        return path
    C.write_text(path, TEMPLATE % {"project": PROJECT,
                                   "date": datetime.now().strftime("%Y-%m-%d")})
    print("已写入内置模板 %s" % C.rel(path))
    return path


def ensure_namespace(env: dict) -> str:
    """拿到（或新建）反馈用的 KV 命名空间 id；拿不到返回空串（调用方打指引）。"""
    code, out = run_wrangler(["kv", "namespace", "list"], env)
    if code == 0:
        ns = parse_kv_list(out)
        if ns:
            print("复用已有的 KV 命名空间 %s（id %s）" % (NS_TITLE, ns))
            return ns
    else:
        print("`wrangler kv namespace list` 没跑通：")
        print(tail(out))

    code, out = run_wrangler(["kv", "namespace", "create", NS_TITLE], env)
    if code == 0:
        ns = extract_hex_id(out)
        if ns:
            print("已新建 KV 命名空间 %s（id %s）" % (NS_TITLE, ns))
            return ns
        print("建命名空间的命令成功了，但输出里没找到 id：")
        print(tail(out))
    else:
        print("`wrangler kv namespace create` 没跑通：")
        print(tail(out))

    # 兜底：create 可能「其实建好了但报错」（比如并发、或已经存在），再列一次
    code, out = run_wrangler(["kv", "namespace", "list"], env)
    if code == 0:
        ns = parse_kv_list(out)
        if ns:
            print("从命名空间列表里找到了 %s（id %s）" % (NS_TITLE, ns))
            return ns
    return ""


def show_manual_hint() -> None:
    """打印「手动补几下」的指引；密钥直接打出来，因为控制台里要手填。"""
    print()
    print(MANUAL_HINT % {
        "project": PROJECT,
        "binding": BINDING,
        "keyvar": KEY_VAR,
        "ns": NS_TITLE,
        "key": current_key() or "（还没生成：重跑一次本脚本会生成并存在 %s）" % C.rel(KEY_FILE),
    })


def configure(dry_run: bool) -> int:
    token = D.read_token()
    if not token:
        print("没找到 token，跳过云端反馈配置（公网仍可看能读，只是反馈按钮会降级成本地排队）")
        print(status_line())
        return 0

    print("=" * 64)
    print("  配置云端反馈收件箱（Cloudflare Pages + KV）")
    print("=" * 64)

    # 1) 已经配好了吗 —— 幂等的第一道闸
    cfg = find_config()
    cfg_text = C.read_text(cfg) if cfg else ""
    if cfg_text:
        reconcile_key_file(cfg, cfg_text, dry_run)
        has_b, has_k = config_state(cfg_text, toml=is_toml(cfg))
        if has_b and has_k:
            print("已配置好：%s 里已有 KV 绑定 %s 与 %s，什么都不用做。"
                  % (C.rel(cfg), BINDING, KEY_VAR))
            print("FEEDBACK_CLOUD=ready")
            return 0

    # 2) 密钥：本地没有就生成（已有就沿用，绝不换 key）
    key, fresh = load_or_make_key(dry_run)
    if fresh and dry_run:
        print("（试运行）本地还没有密钥，真跑时会生成一个写进 %s" % C.rel(KEY_FILE))
    elif fresh:
        print("已生成取件密钥 → %s（不回显；万一自动配置失败，脚本会把它打出来好让你手填）"
              % C.rel(KEY_FILE))
    else:
        print("沿用已有取件密钥 %s" % C.rel(KEY_FILE))

    # 3) wrangler 配置：没有就先从控制台导，导出不了就用内置模板
    if cfg is None:
        cfg = bootstrap_config(wrangler_env(token), dry_run)
    if dry_run:
        print("（试运行）接下来会：npx --yes wrangler kv namespace list"
              "（列表里没有 %s 就 create）" % NS_TITLE)
        print("（试运行）然后把绑定 %s 与变量 %s 合并进 %s"
              % (BINDING, KEY_VAR, C.rel(cfg) if cfg else "wrangler.jsonc"))
        print("（试运行：没联网，也没写任何文件）")
        print(status_line())
        return 0
    if cfg is None:
        show_manual_hint()
        print(status_line())
        return 0
    print("目标配置文件：%s" % C.rel(cfg))

    # 4) KV 命名空间
    ns_id = ensure_namespace(wrangler_env(token))
    if not ns_id:
        print()
        print("没拿到 KV 命名空间的 id —— 多半是 token 少了 `Workers KV Storage: Edit` 权限。")
        show_manual_hint()
        print(status_line())
        return 0

    # 5) 合并进配置文件（文本插入，原注释与字段顺序不动）
    text = C.read_text(cfg)
    try:
        merged = merge_config(cfg, text, ns_id, key)
    except Exception as e:                            # noqa: BLE001 —— 配置改坏了比不配更糟
        print("[警告] 没能安全地改动 %s：%s" % (C.rel(cfg), e))
        print("       已跳过自动写入，配置原样未动。")
        show_manual_hint()
        print(status_line())
        return 0

    if merged == text:
        print("配置里已经有这两项，无需改动。")
    elif dry_run:
        print("（试运行）会在 %s 里插入：" % C.rel(cfg))
        print(tail(merged, 30))
    else:
        C.write_text(cfg, merged)
        print("已更新 %s：KV 绑定 %s + 变量 %s" % (C.rel(cfg), BINDING, KEY_VAR))

    print()
    print("云端反馈收件箱已就绪：")
    print("  · KV 绑定    %s" % BINDING)
    print("  · 取件密钥   %s（存在 %s，不回显）" % (KEY_VAR, C.rel(KEY_FILE)))
    print("  · 发布一次后探活：https://%s.pages.dev/api/feedback" % PROJECT)
    print("      看到 {\"ok\":false,\"error\":\"need key\",...} 就说明函数部署成功了")
    print("  · 拉反馈：双击 看看反馈.cmd（等价于 %s --done）"
          % C.rel(Path(__file__).resolve().parent / "fetch_feedback.py"))
    print("FEEDBACK_CLOUD=ready")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="配置云端反馈收件箱（KV + 取件密钥）")
    ap.add_argument("--dry-run", action="store_true", help="只打印将要执行的命令")
    ap.add_argument("--status", action="store_true",
                    help="只报告状态：FEEDBACK_CLOUD=ready / missing（不联网、不写盘）")
    args = ap.parse_args()

    if args.status:
        return report_status()

    try:
        return configure(args.dry_run)
    except Exception as e:                            # noqa: BLE001 —— 绝不中断发布
        print()
        print("[警告] 配置云端反馈时出错：%s" % e)
        try:
            show_manual_hint()
        except Exception:                             # noqa: BLE001
            print(MANUAL_HINT % {"project": PROJECT, "binding": BINDING, "keyvar": KEY_VAR,
                                 "ns": NS_TITLE, "key": "（重跑本脚本会生成）"})
        print(status_line())
        return 0


if __name__ == "__main__":
    sys.exit(main())
