#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
不全书式文本集合 —— 工具链公共模块

被 extract.py / make_queue.py / ingest.py / build_site.py / check.py / status.py 共用。
只依赖标准库，pyyaml 与 charset-normalizer 为可选增强（未装时给出明确提示）。

约定：
  · raw/            原始文件，只读，永不改动
  · work/extract/   L1 提取产物（带 === PAGE n === 分页标记的 markdown）
  · work/queue/     L2 待处理任务包
  · work/incoming/  L2 返回结果（人工/AI 产出）
  · content/        唯一真源（定稿 markdown + front matter）
  · assets/         站点图片
  · site/           构建产物，可随时删除重建
  · manifest.jsonl  源文件哈希 → 处理状态（增量依据）
"""

from __future__ import annotations

import codecs
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Iterator

# ---------------------------------------------------------------- 路径

ROOT = Path(__file__).resolve().parent.parent

RAW_DIR = ROOT / "raw"
WORK_DIR = ROOT / "work"
EXTRACT_DIR = WORK_DIR / "extract"
QUEUE_DIR = WORK_DIR / "queue"
INCOMING_DIR = WORK_DIR / "incoming"
REPORT_DIR = WORK_DIR / "reports"

CONTENT_DIR = ROOT / "content"
META_DIR = CONTENT_DIR / "_meta"
CATEGORIES_FILE = META_DIR / "categories.yml"
SITE_FILE = META_DIR / "site.yml"

ASSETS_DIR = ROOT / "assets"
SITE_DIR = ROOT / "site"
MANIFEST_FILE = ROOT / "manifest.jsonl"

SOURCE_EXT = {".docx", ".doc", ".txt", ".md", ".pdf"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".tif", ".tiff"}

# 分页标记：extract.py 写入、AI 读取、ingest.py 校验
PAGE_MARK_RE = re.compile(r"^[ \t]*={2,}[ \t]*PAGE[ \t]+(\d+)[ \t]*={2,}[ \t]*$", re.M | re.I)

ALL_DIRS = [RAW_DIR, EXTRACT_DIR, QUEUE_DIR, INCOMING_DIR, REPORT_DIR,
            CONTENT_DIR, META_DIR, ASSETS_DIR, SITE_DIR]

# front matter 必填 / 可选字段
REQUIRED_FM = ("title", "category")
FM_DEFAULTS: dict[str, Any] = {
    "id": "",
    "title_source": "heading",   # heading | filename | manual
    "order": 0,
    "tags": [],
    "source": {},                # {"file": "...", "pages": [起, 止]}
    "status": "draft",           # draft | reviewed
    "notes": "",
}


# ---------------------------------------------------------------- 基础工具

def ensure_dirs() -> None:
    """确保全部目录存在（幂等）。"""
    for d in ALL_DIRS:
        d.mkdir(parents=True, exist_ok=True)


def die(msg: str, code: int = 1):
    print(f"\n[错误] {msg}\n", file=sys.stderr)
    raise SystemExit(code)


def rel(path) -> str:
    """转成相对项目根目录的、正斜杠分隔的路径字符串。str 入参也兼容（2026-09-28）。"""
    path = Path(path)
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def iter_raw_files() -> Iterator[Path]:
    """遍历 raw/ 下所有受支持的源文件，按相对路径排序。"""
    if not RAW_DIR.exists():
        return
    found = [p for p in RAW_DIR.rglob("*") if p.is_file() and p.suffix.lower() in SOURCE_EXT]
    for p in sorted(found, key=lambda x: rel(x)):
        yield p


def iter_content_files() -> Iterator[Path]:
    """遍历 content/ 下所有条目（跳过 _meta 与下划线开头的文件）。"""
    if not CONTENT_DIR.exists():
        return
    found = []
    for p in CONTENT_DIR.rglob("*.md"):
        if "_meta" in p.parts or p.name.startswith("_"):
            continue
        found.append(p)
    for p in sorted(found, key=lambda x: rel(x)):
        yield p


# ---------------------------------------------------------------- 编码感知读写

_BOMS = ((codecs.BOM_UTF8, "utf-8-sig"),
         (codecs.BOM_UTF32_LE, "utf-32"),
         (codecs.BOM_UTF16_LE, "utf-16"),
         (codecs.BOM_UTF16_BE, "utf-16"))


def detect_encoding(data: bytes) -> str:
    """探测字节流的编码。中文 txt 大量是 GBK/GB18030，这里必须探测而不是猜。"""
    for bom, enc in _BOMS:
        if data.startswith(bom):
            return enc
    try:
        data.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        from charset_normalizer import from_bytes
        best = from_bytes(data).best()
        if best is not None and best.encoding:
            return best.encoding
    except Exception:
        pass
    for enc in ("gb18030", "big5", "cp950"):
        try:
            data.decode(enc)
            return enc
        except UnicodeDecodeError:
            continue
    return "utf-8"


def read_text(path: os.PathLike | str) -> str:
    """按探测到的编码读取文本，统一返回 str。

    注意：这里会把 CRLF / CR 一律归一成 LF。Windows 下手工编辑或 AI 输出的
    文件常带 \\r\\n，而正则以 `^...$` 匹配行尾时会因为 `\\r` 而失效，
    所以在读取层统一处理，避免各个脚本各写一遍。
    """
    data = Path(path).read_bytes()
    enc = detect_encoding(data)
    text = data.decode(enc, errors="replace")
    if "\r" in text:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text


def write_text(path: os.PathLike | str, text: str) -> None:
    """统一以 UTF-8 + LF 写盘，保证跨平台一致。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


# ---------------------------------------------------------------- YAML

def _yaml():
    try:
        import yaml  # noqa
        return yaml
    except ImportError:
        die("缺少 pyyaml。请执行：\n"
            r'  python -m pip install -r tools\requirements.txt')


def load_yaml(path: os.PathLike | str) -> Any:
    yaml = _yaml()
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def dump_yaml(obj: Any, flow: bool | None = None) -> str:
    """flow=None 时：短集合用行内样式（tags: [a, b]），嵌套结构用块样式。"""
    yaml = _yaml()
    return yaml.safe_dump(obj, allow_unicode=True, sort_keys=False,
                          default_flow_style=flow)


def load_categories() -> list[str]:
    """读取顶层分类枚举。"""
    if not CATEGORIES_FILE.exists():
        die(f"找不到分类枚举文件：{rel(CATEGORIES_FILE)}")
    data = load_yaml(CATEGORIES_FILE) or {}
    cats = data.get("categories") or []
    cats = [str(c).strip() for c in cats if str(c).strip()]
    if not cats:
        die("categories.yml 里 categories 为空，请先填写顶层分类清单。")
    return cats


def load_separators() -> list[dict]:
    """读取目录树的分隔条配置。

    分隔条是**纯装饰**：没有正文、不可点击、不进搜索索引，只用来把顶层分类分组
    （像 5e 不全书里的「——规则扩展——」）。返回 [{"before": 分类名, "text": 文字}]，
    按配置文件顺序；before 未命中 categories 的条目会被忽略（并提示）。
    """
    if not CATEGORIES_FILE.exists():
        return []
    data = load_yaml(CATEGORIES_FILE) or {}
    raw = data.get("separators") or []
    cats = load_categories()
    out: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        before = str(item.get("before") or "").strip()
        text = str(item.get("text") or "").strip()
        if not before or not text:
            continue
        if before not in cats:
            print(f"[警告] 分隔条「{text}」的 before=「{before}」不在 categories 列表里，已忽略。")
            continue
        if before in seen:          # 同一个位置只留第一条
            continue
        seen.add(before)
        out.append({"before": before, "text": text})
    return out


def load_site_config() -> dict:
    """读取站点配置，缺失项用默认值兜底。"""
    cfg: dict[str, Any] = {}
    if SITE_FILE.exists():
        cfg = load_yaml(SITE_FILE) or {}
    cfg.setdefault("title", "我的文本集合")
    cfg.setdefault("version", "")
    cfg.setdefault("default_page", "")
    cfg.setdefault("nav_width", 285)
    cfg.setdefault("font", {})
    cfg.setdefault("theme", {})
    cfg.setdefault("features", {})
    cfg.setdefault("content", {})
    return cfg


def check_category(category: str, cats: list[str] | None = None) -> tuple[bool, str]:
    """校验 category 的顶层是否命中枚举。返回 (是否合法, 顶层名)。"""
    cats = cats if cats is not None else load_categories()
    top = str(category or "").strip().split("/")[0]
    return (top in cats), top


# ---------------------------------------------------------------- 批处理入库护栏

def guard_batch_targets(tool: str, roots: list[str], gen_rel_paths: list[str]) -> None:
    """批处理入库工具（magtoc / magtoc_docx）的**写盘前护栏**。

    2026-09-28 一天里出了两起同类事故，都是「此前会话改了盘上结构、工具配置没跟」，
    重跑批处理时旧书被按过时配置重建：
      · ZSH：分类改名成「杂志3-26 水下优势」，工具 root 还是旧名 → 24 条写进错误目录；
      · ZDSG：盘上删过 L1 改成平铺，工具仍生成 L1 → 17 条子条目进了多余子目录。
    两条护栏（dry-run 也执行）：
      1. root 的顶层段必须在 categories.yml 里；
      2. root 树下**已存在**的 .md 若不在本次生成目标里 → 会变孤儿 → die。
    gen_rel_paths：本次将写入/跳过的目标路径（用 rel() 的口径，相对项目根）。
    """
    cats = load_categories()
    for root in roots:
        top = str(root).split("/")[0]
        if top not in cats:
            die(f"[{tool}] root「{root}」的顶层「{top}」不在 categories.yml 里。\n"
                f"  分类名改过就同步改工具配置，不要按旧名硬写。")
    gen = set(gen_rel_paths)
    # 2026-10-09：多册共用顶层（魔法分册=植物系走 dftoc、火/金走 magtoc）时，
    # 各工具只写自己的 folder；guard 的孤儿检查收窄到「本次目标涉及的 folder 前缀」，
    # 免得把兄弟工具（dftoc）管的条目误判成孤儿。roots 传「魔法分册」时若 gen_paths
    # 全部在「魔法分册/子目录」下，则以这些子目录前缀为准。
    prefixes = {"/".join(gp.replace("\\", "/").split("/")[:-1]) for gp in gen_rel_paths}
    prefixes = {p for p in prefixes if p}
    orphans: list[str] = []
    for root in roots:
        base = CONTENT_DIR.joinpath(*[safe_filename(s) for s in str(root).split("/")])
        if not base.is_dir():
            continue
        for dp, _dn, fn in os.walk(base):
            for f in fn:
                if not f.endswith(".md"):
                    continue
                if f.endswith("封面.md"):
                    continue  # 封面页归 gen_cover_pages.py 管，不属于入库工具的骨架
                rp = rel(os.path.join(dp, f))
                if rp in gen:
                    continue
                if prefixes and any(rp == pf or rp.startswith(pf + "/") for pf in prefixes):
                    orphans.append(rp)
    if orphans:
        orphans.sort()
        die(f"[{tool}] 以下 {len(orphans)} 个已有条目不在本次骨架的目标里（会成为孤儿）：\n"
            + "\n".join("   " + p for p in orphans[:12])
            + ("\n   …" if len(orphans) > 12 else "")
            + "\n  盘上布局和工具配置漂移了 —— 先人工核对，别硬写。")


# ---------------------------------------------------------------- 哈希

def sha1_text(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def sha1_file(path: os.PathLike | str, chunk: int = 1 << 20) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while True:
            block = f.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


# ---------------------------------------------------------------- manifest

def load_manifest() -> list[dict]:
    """读取 manifest.jsonl（每行一个 JSON 对象，损坏行会被跳过并统计）。"""
    if not MANIFEST_FILE.exists():
        return []
    entries, bad = [], 0
    for line in MANIFEST_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            bad += 1
            continue
        if isinstance(obj, dict):
            entries.append(obj)
    if bad:
        print(f"[警告] manifest.jsonl 有 {bad} 行无法解析，已跳过。")
    return entries


def manifest_index() -> dict[str, dict]:
    """以 key（通常是源文件相对路径）为索引。"""
    return {e.get("key", ""): e for e in load_manifest() if e.get("key")}


def save_manifest(entries: list[dict]) -> None:
    """整体重写 manifest.jsonl，按 key 排序，保证 diff 稳定。"""
    entries = sorted(entries, key=lambda e: str(e.get("key", "")))
    lines = [json.dumps(e, ensure_ascii=False, sort_keys=True) for e in entries]
    MANIFEST_FILE.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def upsert_manifest(entry: dict) -> None:
    """按 key 插入或更新一条记录，然后重写文件。"""
    key = str(entry.get("key", ""))
    if not key:
        die("manifest 记录缺少 key 字段。")
    entries = [e for e in load_manifest() if e.get("key") != key]
    entries.append(entry)
    save_manifest(entries)


# ---------------------------------------------------------------- front matter

_FM_RE = re.compile(r"^\ufeff?[ \t]*---[ \t]*\r?\n(.*?)\r?\n[ \t]*---[ \t]*\r?\n?", re.S)


def parse_front_matter(text: str) -> tuple[dict, str]:
    """拆出 front matter 与正文。无 front matter 时返回 ({}, 原文)。"""
    m = _FM_RE.match(text)
    if not m:
        return {}, text
    try:
        meta = load_yaml_from_string(m.group(1))
    except Exception:
        return {}, text
    if not isinstance(meta, dict):
        meta = {}
    return meta, text[m.end():]


def load_yaml_from_string(s: str) -> Any:
    yaml = _yaml()
    return yaml.safe_load(s)


def dump_front_matter(meta: dict, body: str = "") -> str:
    """按固定字段顺序输出 front matter + 正文。"""
    ordered: dict[str, Any] = {}
    for k in ("id", "title", "title_source", "category", "order", "tags", "source", "status", "notes"):
        if k in meta and meta[k] not in (None, "", [], {}):
            ordered[k] = meta[k]
    for k, v in meta.items():
        if k not in ordered and v not in (None, "", [], {}):
            ordered[k] = v
    return "---\n" + dump_yaml(ordered).rstrip("\n") + "\n---\n\n" + body.lstrip("\n")


def normalize_fm(meta: dict) -> dict:
    """补齐缺失字段，保证入库条目结构一致。"""
    out = dict(FM_DEFAULTS)
    out.update({k: v for k, v in (meta or {}).items() if v is not None})
    if not isinstance(out.get("tags"), list):
        out["tags"] = [str(out["tags"])] if out.get("tags") else []
    if not isinstance(out.get("source"), dict):
        out["source"] = {}
    return out


# ---------------------------------------------------------------- 标题体检（编辑器写回与 check.py 共用）

# 标题行：`#### 火焰Fire`。**不**用 MULTILINE —— 调用方逐行喂进来。
HEADING_LINE_RE = re.compile(r"^(#{1,6})\s*(.+?)\s*$")
# 句末标点：被段首退格并进标题的正文一定带这些；多语长标题往往不带。
_HEADING_STOP_RE = re.compile(r"[。！？]")
# 标题里塞正文的两种判据：
#   · 像正文：≥120 字，或 ≥60 字且带句末标点（与 check.py 一致）
#   · 明显并段：新标题以旧标题开头、且多出 ≥24 字（旧标题来自写盘前的正文）
_HEADING_STRONG_LEN = 120
_HEADING_STRONG_MIN = 60
_MERGED_EXTRA_MIN = 24


def plain_heading(text: str) -> str:
    """去掉标题里允许的行内强调符号，留下用于判断/拆分的文字。"""
    return re.sub(r"[*_`]", "", str(text or "")).strip()


def _norm_heading(text: str) -> str:
    """比较用：去强调符号、去所有空白（`火焰 Fire` 与 `火焰Fire` 视为同一标题）。"""
    return re.sub(r"\s+", "", plain_heading(text))


def heading_is_strong(text: str) -> bool:
    """这个标题的长度/标点是否已经像一整段正文。"""
    t = plain_heading(text)
    return len(t) >= _HEADING_STRONG_LEN or (
        len(t) >= _HEADING_STRONG_MIN and _HEADING_STOP_RE.search(t) is not None)


def iter_heading_lines(body: str):
    """逐行产出 (行号, 级别, 标题原文)，跳过围栏代码块里的 `#`。"""
    fence = ""
    for lineno, line in enumerate(str(body or "").splitlines(), 1):
        s = line.lstrip()
        if s.startswith("```") or s.startswith("~~~"):
            token = s[:3]
            if not fence:
                fence = token
            elif token == fence:
                fence = ""
            continue
        if fence:
            continue
        m = HEADING_LINE_RE.match(line)
        if m:
            yield lineno, len(m.group(1)), m.group(2)


def _old_heading_keys(old_body: str) -> list[tuple[str, str]]:
    keys = []
    for _, _, text in iter_heading_lines(old_body or ""):
        n = _norm_heading(text)
        # 太短的旧标题（「水」「火」）做前缀会误伤，至少 4 个字才算特征。
        if len(n) >= 4:
            keys.append((n, plain_heading(text)))
    keys.sort(key=lambda x: len(x[0]), reverse=True)
    return keys


def heading_bloat_items(body: str, old_body: str = "") -> list[dict]:
    """标出「标题其实是整段正文」的行，给 UI/报告用机器可读结构。

    返回项：line / level / text / preview / kind(long|merged) /
            old_heading / extra_chars。
    """
    olds = _old_heading_keys(old_body)
    out: list[dict] = []
    for lineno, level, raw in iter_heading_lines(body or ""):
        text = plain_heading(raw)
        if not text:
            continue
        kind = "long" if heading_is_strong(text) else ""
        old_heading = ""
        extra = 0
        norm = _norm_heading(text)
        for old_norm, old_text in olds:
            if norm.startswith(old_norm):
                extra = len(norm) - len(old_norm)
                if extra >= _MERGED_EXTRA_MIN:
                    kind = "merged"
                    old_heading = old_text
                    break
        if not kind:
            continue
        out.append({
            "line": lineno,
            "level": level,
            "text": text,
            "preview": text[:42] + ("…" if len(text) > 42 else ""),
            "kind": kind,
            "old_heading": old_heading,
            "extra_chars": extra,
        })
    return out


def repair_headings(body: str, old_body: str = "") -> tuple[str, list[dict]]:
    """把「标题里塞正文」的行拆成「短标题 + 正文段落」。

    保守策略（拆错也比整段消失好，且只动确实超标的行）：
      1. 旧标题前缀：旧正文里同一标题的开头 + 多出 ≥24 字 → 在前缀处切开；
      2. 无旧标题可依时：第一个句末标点（位置 ≥20）后切开；
      3. 都没有 → 不动，交给 force 强存。
    返回 (new_body, fixes)。fixes 的每项含 line / before / heading / rest_len / kind。
    """
    items = {it["line"]: it for it in heading_bloat_items(body, old_body)}
    if not items:
        return body, []
    lines = str(body or "").splitlines()
    out: list[str] = []
    fixes: list[dict] = []
    for i, line in enumerate(lines, 1):
        it = items.get(i)
        if not it:
            out.append(line)
            continue
        text = it["text"]
        heading = ""
        rest = ""
        if it["kind"] == "merged" and it["old_heading"]:
            # 用「去掉空白后的下标 → 原串下标」映射，避免把 `火焰 Fire` 切成半截
            chars: list[str] = []
            pos: list[int] = []
            for idx, ch in enumerate(text):
                if not ch.isspace():
                    chars.append(ch)
                    pos.append(idx)
            norm = "".join(chars)
            old_norm = _norm_heading(it["old_heading"])
            if norm.startswith(old_norm):
                cut = pos[len(old_norm) - 1] + 1
                heading = text[:cut].strip()
                rest = text[cut:].strip()
        if not rest:
            stops = [m.start() for m in _HEADING_STOP_RE.finditer(text) if m.start() >= 20]
            if stops:
                cut = stops[0] + 1
                heading = text[:cut].strip()
                rest = text[cut:].strip()
        if not heading or len(heading) < 4 or len(rest) < 8:
            out.append(line)
            continue
        out.extend([f"{'#' * it['level']} {heading}", "", rest])
        fixes.append({
            "line": i,
            "before": it["preview"],
            "heading": heading,
            "rest_len": len(rest),
            "kind": it["kind"],
        })
    new_body = "\n".join(out)
    if fixes:
        new_body = re.sub(r"\n{3,}", "\n\n", new_body).strip()
    return new_body, fixes


# ---------------------------------------------------------------- 编辑器写回校验

# 与 check.py 同一套判据（图片引用 / 站内 .md 链接），供 preview_server 保存前调用
EDIT_IMG_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)|<img\b[^>]*?\bsrc=[\"']([^\"']+)[\"']", re.I)
EDIT_MD_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+\.md)(?:#[^)]*)?\)")


def validate_fm(meta: dict, body: str = "", cats: list[str] | None = None,
               self_id: str = "") -> list[str]:
    """编辑器写回前的轻量校验，返回警告列表（空列表 = 通过）。

    与 check.py 的口径一致：front matter 可解析、title/category 非空、
    分类命中枚举、图片文件存在、站内 .md 链接指向已知条目。
    这里**不做** id 唯一性检查（全库唯一性由 check.py 兜底，单条目校验做不了）。
    """
    warns: list[str] = []
    if not meta:
        warns.append("front matter 无法解析（YAML 语法错误？）——已取消保存")
        return warns
    if not str(meta.get("title") or "").strip():
        warns.append("title 为空")
    cat = str(meta.get("category") or "").strip()
    if not cat:
        warns.append("category 为空")
    elif cats:
        ok, top = check_category(cat, cats)
        if not ok:
            warns.append(f"分类「{top}」不在 categories.yml 枚举内")
    for m in EDIT_IMG_RE.finditer(body or ""):
        ref = (m.group(1) or m.group(2) or "").strip()
        if not ref or ref.startswith(("http://", "https://", "data:")):
            continue
        from urllib.parse import unquote
        if not (ROOT / unquote(ref)).exists():
            warns.append(f"图片不存在：{unquote(ref)}")
    # 站内链接：链接目标是否存在需要全库信息（id-map），这里只校验写法合法；
    # 指向是否存在交给调用方（preview_server 持有 id-map）校验。
    for m in EDIT_MD_LINK_RE.finditer(body or ""):
        target = m.group(1).strip()
        if not target or target.startswith(("http://", "https://")):
            continue
        stem = re.sub(r"\.md\s*$", "", target.split("#", 1)[0])
        if not stem:
            warns.append(f"站内链接为空：{target}")
    return warns


# ---------------------------------------------------------------- 提取产物元信息

EXTRACT_META_RE = re.compile(r"^[ \t]*<!--extract:\s*(\{.*?\})\s*-->[ \t]*$", re.M)


def parse_extract_meta(text: str) -> tuple[dict, str]:
    """解析 extract.py 写在产物首行的元信息注释。
    返回 (meta, 去掉该行后的正文)；没有该注释时返回 ({}, 原文)。"""
    m = EXTRACT_META_RE.search(text)
    if not m:
        return {}, text
    try:
        meta = json.loads(m.group(1))
    except json.JSONDecodeError:
        meta = {}
    body = (text[:m.start()] + text[m.end():]).lstrip("\n")
    return (meta if isinstance(meta, dict) else {}), body


# ---------------------------------------------------------------- 命名与分页

_ILLEGAL_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_filename(name: str, fallback: str = "untitled") -> str:
    """把标题转成安全的文件名片段（保留中文，去掉非法字符）。

    ⚠️ 只剥**尾部 ASCII 点**（strip(".") 遇空格即停，所以「接续新肢 . . .」→
    「接续新肢 . . 」，与 2026-09-28 起盘上既有文件名一致，别改成 rstrip(". ")——
    那会让重跑时生成名 ≠ 盘上名，触发护栏孤儿误报）。文件名有 `.md` 后缀保护，
    尾空格无害；**目录段**必须另走 safe_dirname（Windows 剥目录尾点/尾空格）。
    ⚠️ 半角 `%` 换成全角 `％`：文件名进 URL 后，`%` 会被浏览器编码成 `%25`，
    而 **Cloudflare Pages 不把 `%25` 还原成 `%`** —— 那个页面直接变成首页兜底
    （2026-10-06 实测：《力量提升8》23 条「-40%」类 id 全部取不到，已批量改全角）。
    全角 `％` 编码成 `%EF%BC%85`，可正常取。保留此行为防未来重灌再引入。
    """
    s = _ILLEGAL_CHARS.sub("_", str(name or "")).strip().strip(".")
    s = re.sub(r"\s+", " ", s)
    s = s.replace("%", "％")
    return s[:80] or fallback


def safe_dirname(name: str, fallback: str = "untitled") -> str:
    """目录段专用的安全名：在 safe_filename 之上再剥尾部点/空格。

    Windows 会剥掉路径组件的尾点/尾空格——mkdir 建出的目录名与 open 用的
    名字会不一致（FileNotFoundError，2026-10-02 阴谋论「…And So It Came to
    Pass ...」条目目录踩中）。文件名不受影响（有后缀），所以只有目录用它。
    """
    s = safe_filename(name, fallback)
    s = s.rstrip(". ")
    return s or fallback


# 标题/书签尾部的「点数」「页码引用」——原书里这些是**另起一行**印的，
# 所以整串去页面上搜是搜不到的，必须先剥掉再比。
# 例：「自动机 Automata 7点」「无需呼吸 Doesn’t Breathe 见p.B49」
#     「发明奇才 Gadgeteer 见pp. B56-57」「核抑制 Nuclear Suppression 90/105/120/135/150点」
_BOOKMARK_SUFFIX_RE = re.compile(
    r"(?:"
    r"见\s*pp?\.?\s*B?\s*\d+(?:\s*[-–]\s*\d+)?"                           # 见p.B49 / 见pp. B56-57
    r"|见《[^》]*》(?:[，,]?\s*pp?\.?\s*\d+(?:\s*[-–]\s*\d+)?)?"              # 见《GURPS异能》，pp94-95 / 折行时页码在下半截，也得剥
    r"|见\s*(?:下|上)文|见\s*(?:下|上)"                                    # 见下 / 见上文
    r"|\d+(?:\.\d+)?(?:\s*/\s*\d+(?:\.\d+)?)*\s*点(?:\s*/\s*每?[^\s，,。；;]{0,4}级)?(?:\s*\+.*)?"  # 7点 / 90/105点/级 / 28点/每级 / 6点/等级 / 5点/每额外等级
    # 残缺成本：原书把「8 或 12点」折成两行，页面上那行只剩「8 或」。
    # 例：地城奇幻5 的「蟒蛇ANACONDA8 或」——剥掉才露出「蟒蛇ANACONDA」，
    #     下一步中英剥离得到「蟒蛇」，正好与条目标题一致，站点的重复标题去重才会生效。
    # ⚠️ 前瞻 `(?=[\s·—\-–~]*$)` 是这个分支的**命门**：没有它，「杀戮打击 1 或 2 Killing
    #    Strike——4 或 8 点」会在「1 或」处命中（因为后面到行尾全是非汉字），
    #    把「1 或 2」整段吃掉（实测标题会退化成「杀戮打击」）。加了前瞻就只认真正在行尾的。
    r"|\d+(?:\.\d+)?(?:\s*(?:/|或|、|&)\s*\d+(?:\.\d+)?)*\s*(?:/|或|、|&)(?=[\s·—\-–~]*$)"
    r")"
    r"[^\u4e00-\u9fff]*$",
    re.S,
)


def strip_bookmark_suffix(t: str) -> str:
    """剥掉标题尾部的「N点 / 见p.Bxx / 见《书》pp.x-y」。

    只剥**尾部**，绝不碰中间的英文名——「发明奇才 Gadgeteer 见pp. B56-57」
    要变成「发明奇才 Gadgeteer」，把 Gadgeteer 留着给中英剥离那一步判断。

    ⚠️ 整串就是页码引用时（「见p.B49」——原书标题折行，后半截自成一个块）
       返回**空串**，调用方据此把这一行整条丢掉。

    三个地方共用：书签定位（hunternet_toc / weirdtoc）、标题展示、正文小标题。
    """
    s = str(t or "")
    for _ in range(3):            # 可能连着两段（「幻象 Illusion 见《GURPS异能》，pp94-95」）
        s2 = _BOOKMARK_SUFFIX_RE.sub("", s).strip()
        if s2 == s:
            break
        s = s2
        if not s:
            break
    return s


def make_content_id(source_rel: str, index: int, explicit: str = "") -> str:
    """生成稳定 id：优先用显式指定的，否则 = 源文件名（不含扩展名）+ 两位序号。"""
    if explicit:
        return safe_filename(explicit)
    stem = Path(source_rel).stem
    return f"{safe_filename(stem)}-{index:02d}"


def split_pages(text: str) -> list[tuple[int, str]]:
    """按 === PAGE n === 标记切分，返回 [(页码, 该页文本), ...]。
    找不到任何标记时返回 [(1, 全文)]。"""
    matches = list(PAGE_MARK_RE.finditer(text))
    if not matches:
        return [(1, text)]
    out: list[tuple[int, str]] = []
    for i, m in enumerate(matches):
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        out.append((int(m.group(1)), text[start:end]))
    return out


# ---------------------------------------------------------------- 报告

def print_report(title: str, rows: list[tuple[str, Any]], width: int = 34) -> None:
    print(f"\n=== {title} ===")
    for label, value in rows:
        pad = " " * max(1, width - len(str(label)))
        print(f"  {label}{pad}{value}")
    print()


def count_files(directory: Path, suffixes: tuple[str, ...] | None = None) -> int:
    if not directory.exists():
        return 0
    n = 0
    for p in directory.rglob("*"):
        if not p.is_file():
            continue
        if suffixes and p.suffix.lower() not in suffixes:
            continue
        n += 1
    return n


if __name__ == "__main__":
    ensure_dirs()
    print(f"项目根目录：{ROOT}")
    print(f"顶层分类：{', '.join(load_categories())}")
