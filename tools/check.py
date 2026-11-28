#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
全库体检 —— 内容、资源、状态三方对账。

检查项：
  · front matter 必填字段、分类是否命中枚举、id 是否唯一
  · 正文引用的图片文件是否存在
  · 站内 *.md 链接是否指向真实存在的条目
  · manifest 与 content/ 是否对得上（有没有孤儿产物、有没有漏入库的页）
  · 任务包里还没处理的包
  · site/ 是不是比 content/ 旧（忘了重新构建）

用法：
  $PY tools\\check.py
  $PY tools\\check.py --quiet      # 只输出问题
退出码：发现问题返回 1，干净返回 0（方便以后接 CI）
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

# 图片引用：两种 Markdown 形态 —— `![](<assets/… 带空格 …/x.png>)`（路径含空格时必须用尖括号，
# 否则 CommonMark 整条语法失效）与老写法 `![](assets/x.png)`；外加正文里的 `<img src=…>`。
# ⚠️ 老版三个正则都写的是 `([^)\s]+)`，**永远匹配不到带空格的路径**（详细证据见 build_site.py
#    资产同步那段注释），于是这三处整页影印图的「图片不存在」体检、站内链接体检全都静默漏掉了。
IMG_REF_RE = re.compile(
    r"!\[[^\]]*\]\(\s*<([^>]+)>\s*\)"
    r"|!\[[^\]]*\]\(([^)\s]+)\)"
    r"|<img\b[^>]*?\bsrc=[\"']([^\"']+)[\"']", re.I)
MD_LINK_RE = re.compile(
    r"\[[^\]]*\]\(\s*<([^>]+?\.md)(?:#[^>]*)?>\s*\)"
    r"|\[[^\]]*\]\(([^)\s]+\.md)(?:#[^)]*)?\)")
PACK_FILE_RE = re.compile(r"^\d+\.md$")
# 「标题里塞了一整段正文」：标题样式在 topic.css 里**永远是粗体**，
# 所以用户会以为「取消了加粗没生效」。段首退格把段落并进标题就是这么来的。
HEADING_LINE_RE = re.compile(r"^#{1,6}\s*(.+?)\s*$", re.M)
# 编辑器曾经把 nav.pager 写进正文（2026-09-23 事故）→ 老文件里可能还有残留
PAGER_LEFTOVER_RE = re.compile(r"^\[[‹›][^\]]*\]\([^)]*\)", re.M)
# `**名字：**正文` 这种加粗在 CommonMark 里**不成立**：收尾的 `**` 前面是标点、后面是汉字，
# 不构成「右翼」分隔符 → 整串当普通文字输出，页面上直接显示 `**名字：**正文`。
# 正确写法是内联 `<strong>名字：</strong>正文`（见 text_fix 的 R6 与 md_conv._emph_md）。
# ⚠️ 后面**紧跟着标点、空白或星号**时都是合法的 —— `**狂轰滥炸！**（75 条）`、
#    `***加粗又斜体***`（开头的 `***` 是斜体+加粗）都能正常渲染，别误报。
# （第七十八轮起改用 CommonMark 分隔符配对模拟，取代单条正则：旧正则会把
#   `**甲**夹着的正文，**乙**`（相邻两组合法粗体中间夹一段以标点收尾的普通文本）
#   误判成未渲染粗体 —— 2026-11-10 第七十七轮《魔法物品 2》实测 11 处假阳性。）
_TRAIL_PUNCT = r"\s*，。、；：！？（）【】「」『』《》〈〉…—\-–%·．,.;:!?)\]}」』\"'”’"
# CommonMark 的「Unicode 标点」判定取 ASCII 标点全集 + 常用 CJK 标点
# （简化的 punctuation 集；判定目的只是配对模拟，个别罕见符号漏掉不影响保守性）
import string as _string

_BOLD_PUNCT = set(_string.punctuation) | set("，。、；：！？（）【】「」『』《》〈〉…—·．“”‘’%￥")


def _bold_flanking(body: str, pos: int, side: str) -> bool:
    """CommonMark `**` 分隔符的左翼/右翼判定（简化：处理 ** 不处理 ***）。"""
    before = body[pos - 1] if pos > 0 else ""
    after = body[pos + 2] if pos + 2 < len(body) else ""
    if side == "left":
        if not after or after.isspace():
            return False
        if after not in _BOLD_PUNCT:
            return True
        return (not before) or before.isspace() or before in _BOLD_PUNCT
    else:  # right
        if not before or before.isspace():
            return False
        if before not in _BOLD_PUNCT:
            return True
        return (not after) or after.isspace() or after in _BOLD_PUNCT


def find_unrenderable_bold(body: str) -> str | None:
    """模拟 CommonMark 的 ** 配对：返回第一个「配不上对」的 ** 附近文本，无则 None。
    配对成功的粗体必然渲染；残留的未配对 ** 会按字面输出（真·不渲染）。"""
    positions = [m.start() for m in re.finditer(r"(?<!\*)\*\*(?!\*)", body)]
    open_pos: int | None = None
    for pos in positions:
        if open_pos is None:
            if _bold_flanking(body, pos, "left"):
                open_pos = pos
        elif _bold_flanking(body, pos, "right"):
            open_pos = None  # 配对成功
    if open_pos is not None:
        return body[max(0, open_pos - 12):open_pos + 34]
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description="全库体检")
    ap.add_argument("--quiet", action="store_true", help="只输出发现的问题")
    args = ap.parse_args()

    C.ensure_dirs()
    problems: list[str] = []
    notes: list[str] = []

    cats = C.load_categories()
    manifest = C.manifest_index()
    items = list(C.iter_content_files())

    # ---------------- front matter ----------------
    ids: dict[str, list[str]] = {}
    by_id: dict[str, Path] = {}
    by_status: dict[str, int] = {}
    node_page_tops: set[str] = set()
    no_source = 0
    for p in items:
        rel = C.rel(p)
        meta, body = C.parse_front_matter(C.read_text(p))
        if not meta:
            problems.append(f"{rel}：缺少 front matter")
            continue
        meta = C.normalize_fm(meta)
        cid = str(meta.get("id") or "").strip()
        title = str(meta.get("title") or "").strip()
        cat = str(meta.get("category") or "").strip()
        if not title:
            problems.append(f"{rel}：title 为空")
        if not cid:
            problems.append(f"{rel}：id 为空")
        else:
            ids.setdefault(cid, []).append(rel)
            by_id[cid] = p
        ok, top = C.check_category(cat, cats)
        if not ok:
            problems.append(f"{rel}：分类「{top}」不在 categories.yml 枚举内")
        if meta.get("node_page") and "/" not in cat:
            node_page_tops.add(cat)
        st = str(meta.get("status") or "draft")
        by_status[st] = by_status.get(st, 0) + 1
        if not (meta.get("source") or {}).get("file"):
            no_source += 1

        # 图片引用（三种形态：尖括号 / 裸写法 / <img src>）
        for m in IMG_REF_RE.finditer(body):
            ref = (m.group(1) or m.group(2) or m.group(3) or "").strip()
            if not ref or ref.startswith(("http://", "https://", "data:")):
                continue
            if not (C.ROOT / unquote(ref)).exists():
                problems.append(f"{rel}：图片不存在 → {unquote(ref)}")

        # 站内 md 链接 —— ⚠️ 这里**不能**顺手查（见下面第二遍的注释）

        # 「标题里塞了正文」—— 段首退格把整段并进标题的典型症状
        # ⚠️ 判据要带**句末标点**：被塞进去的正文一定含 。！？
        #    而多语标题本来就长 —— 例：《力量提升4》的
        #    `基于（不同属性），自己检定 滥强度1 +20% Based on (Different Attribute),Own Roll`
        #    是「中文 + 费用 + 英文原名」的**正确形态**（规范 §3.1.1），
        #    老版只看 60 字阈值会把它当问题（2026-10-06 误报修复）。
        #    >=120 字无论有没有标点都报：那不可能是个标题。
        #    判据与 preview_server 共用 C.heading_is_strong，避免两边阈值漂移。
        for _, _level, raw_heading in C.iter_heading_lines(body):
            if C.heading_is_strong(raw_heading):
                text = re.sub(r"[*_`]", "", raw_heading)
                problems.append(f"{rel}：标题里塞了一整段正文（{len(text)} 字）→ {text[:32]}…")
            plain_heading = re.sub(r"[*_`\s]", "", raw_heading)
            if plain_heading in ("特殊增强因子", "特殊限制因子"):
                problems.append(f"{rel}：{plain_heading}是优势/劣势的附属块，"
                                f"要写成正文加粗段落（**{plain_heading}**），不要做成标题（规范 §3.11.7）")

        # 编辑器粘贴 Word/网页时带进来的剪贴板标记（2026-10-23 事故：
        # 坏 HTML 里的注释被 md_conv 当正文写出，正文里出现 StartFragment/EndFragment）。
        for marker in ("StartFragment", "EndFragment"):
            if marker in body:
                problems.append(f"{rel}：正文里残留剪贴板标记 {marker}"
                                f"（编辑器粘贴带进来的，删掉即可）")
                break

        # 编辑器上一页/下一页残留（导航块不属于正文，构建时会自己生成）
        if PAGER_LEFTOVER_RE.search(body):
            problems.append(f"{rel}：正文里有「上一页/下一页」残留"
                            f"（编辑器写回的老毛病，删掉即可）")

        m = find_unrenderable_bold(body)
        if m:
            problems.append(f"{rel}：这种加粗在页面上不会渲染 → {m.strip()[:44]}"
                            f"（要写成 <strong>…：</strong>，见 text_fix 的 R6）")

        # 空正文叶子（规范 §1.10）：非 node_page 且非 stub 的条目正文不许为空 ——
        # 白板页要给「本页没有正文」提示或补正文；源书本身无正文的按惯例写
        # 「（源书此节无正文…）」进正文（第二十五轮先例）。
        if not body.strip() and not meta.get("node_page") and st != "stub":
            problems.append(f"{rel}：正文为空（非 node_page 非 stub）—— 补正文或按规范 §1.10 标注")

    # ---------------- 站内链接（**必须第二遍**）----------------
    # ⚠️ 这个检查以前写在上面那个循环里，于是**结果取决于文件顺序**：
    #    `by_id` 是边扫边建的，一个文件链接到排在它**后面**的条目时，
    #    查的时候目标还没进表 → 报「指向不存在的条目」。
    #    2026-09-24 实测：《火炮法术》的 `AR02-火炮的艺术`（第 2814 个）链接
    #    `AR0202`/`AR0203`（第 2816/2817 个），一遍扫描报 2 条、两遍扫描报 0 条 ——
    #    用户发布时看到的那个"不存在"就是这条假报（`发布到公网.cmd` 不看退出码，
    #    所以照常传完了）。第十轮的 README 声称修过，代码里其实没有。
    for p in items:
        rel = C.rel(p)
        meta, body = C.parse_front_matter(C.read_text(p))
        if not meta:
            continue
        for m in MD_LINK_RE.finditer(body):
            # 形态见 MD_LINK_RE：1 = 尖括号写法，2 = 裸写法
            href = (m.group(1) or m.group(2) or "")
            stem = Path(unquote(href)).stem
            if stem not in by_id:
                problems.append(f"{rel}：站内链接指向不存在的条目 → {unquote(href)}")

    # 顶层分类必须有点得动的封面页（漏了不会报错，但一级目录标题会点不动 —— 静默失败）
    decl_tops = ((cats.get("categories") if isinstance(cats, dict) else cats) or [])
    for top in decl_tops:
        # categories.yml 里另有 5 个**空占位分类**（速查与指南 / 扩展与资源 / 模组与战役 /
        # 翻译与术语 / 其余杂项），content/ 下连目录都没有 —— 那不是漏建封面页，跳过。
        if not (C.CONTENT_DIR / top).is_dir():
            continue
        cover = C.CONTENT_DIR / top / f"{top}封面.md"
        # SP系统（稳定点）走「第一个条目兼任」的合法做法（category = 分类名 + node_page），
        # 所以只要该分类下**有**任何 node_page 条目就算合格。
        if cover.exists() or top in node_page_tops:
            continue
        notes.append(f"顶层分类「{top}」没有封面页（content/{top}/{top}封面.md）"
                     f" → 目录里这个一级标题可能点不动；跑 "
                     f"work/gen_cover_pages.py --only {top}")

    for cid, where in ids.items():
        if len(where) > 1:
            problems.append(f"id 重复「{cid}」：{', '.join(where)}")

    # ---------------- manifest 对账 ----------------
    raw_keys = {C.rel(p) for p in C.iter_raw_files()}
    for key, rec in sorted(manifest.items()):
        if key not in raw_keys:
            notes.append(f"manifest 里的源文件已不在 raw/：{key}")
        ext = rec.get("extract")
        if ext and not (C.ROOT / ext).exists():
            notes.append(f"提取产物已丢失：{ext}（源文件改动后可重跑 extract.py）")
        total = int(rec.get("pages_total") or 0)
        done = len(set(rec.get("pages_done") or []))
        if rec.get("stage") == "extract_failed":
            problems.append(f"提取失败：{key} —— {rec.get('error', '')}")
        elif total and done < total:
            notes.append(f"未处理完：{key}（已入库 {done}/{total} 页）")
        for it in (rec.get("items") or []):
            if not (C.ROOT / it).exists():
                notes.append(f"manifest 记录的条目已不存在：{it}")

    # ---------------- 队列 ----------------
    index_file = C.QUEUE_DIR / "_index.json"
    pending_packs: list[str] = []
    if index_file.exists():
        try:
            idx = json.loads(index_file.read_text(encoding="utf-8"))
            pending_packs = [k for k, v in sorted(idx.items()) if v.get("status") != "ingested"]
        except json.JSONDecodeError:
            problems.append("work/queue/_index.json 解析失败")
    incoming = [p for p in C.INCOMING_DIR.rglob("*.md")
                if "_done" not in p.parts and not p.name.startswith("_")] \
        if C.INCOMING_DIR.exists() else []

    # ---------------- 施工图 ↔ 盘上（结构漂移体检，2026-09-29 加）----------------
    # 为什么要有这一条：批处理入库工具靠「目标文件已存在就跳过」保证旧书零写入，
    # 一旦盘上结构被后续会话改过、而**施工图/工具配置没跟着改**，这个判断就失效 ——
    # 9/28 一天里出了两起（水下优势分类改名、死灵工具删 L1），各写坏 24 / 18 条。
    # 这里只报**提示**（不判红）：施工图是历史文件，允许落后，但要让人一眼看见。
    import json as _json
    plan_drift: list[str] = []
    ids_pages = {}
    for p in items:
        meta, _b = C.parse_front_matter(C.read_text(p))
        if not meta:
            continue
        cid = str(meta.get("id") or "").strip()
        nums = ((meta.get("source") or {}).get("pages") or [])
        if cid and isinstance(nums, list) and nums:
            ids_pages[cid] = [int(x) for x in nums if isinstance(x, (int, float, str)) and str(x).isdigit()]
    cats = set(cats)
    plan_files = sorted(C.REPORT_DIR.glob("*-plan*.json"))
    for pf in plan_files:
        try:
            d = _json.loads(pf.read_text(encoding="utf-8"))
        except (OSError, _json.JSONDecodeError):
            plan_drift.append(f"{pf.name}：解析失败")
            continue
        root = str(d.get("root") or "").split("/")[0]
        if root and root not in cats:
            plan_drift.append(f"{pf.name}：顶层分类「{root}」不在 categories.yml 里")
        diff = 0
        gone = 0
        for it in d.get("items") or []:
            cid = str(it.get("id") or "")
            pg = [int(x) for x in (it.get("pages") or []) if str(x).isdigit()]
            if cid not in ids_pages:
                gone += 1
                continue
            if pg and ids_pages[cid] and (pg[0], pg[-1]) != (ids_pages[cid][0], ids_pages[cid][-1]):
                diff += 1
        if gone or diff:
            plan_drift.append(f"{pf.name}：{gone} 条施工图条目盘上已无、{diff} 条 pages 与盘上不一致")
    if plan_drift:
        notes.append("施工图 ↔ 盘上 有漂移（%d 份）：%s" % (len(plan_drift), "；".join(plan_drift[:4])))

    # ---------------- 目录树：没有下级的条目不许画三角（2026-09-30 加）----------------
    # 用户报过很多次的同一个问题：目录里「有页面、但底下什么都没有」的条目被画了一个
    # 永远展不开的三角（克苏鲁朋克的 引言/索引、武术的 简介、超英的 原型…实测 24 个）。
    # 根因在 build_site.py：`d` 永远是 key（空数组 `[]` 也是），而前端写的是
    # `node.d ? buildFolder : buildLeaf` —— `[]` 是 truthy。见 项目规范.md §2.1。
    # 这里对**构建产物**再验一遍（check.py 本来就要求 site/ 不比 content/ 旧）：
    # 有下级的节点必须有非空 d；有页面但没有下级的节点不许带 d，也不许带 auto 之外的标记。
    tree_file = C.SITE_DIR / "contents.htm"
    if tree_file.exists():
        import json as _json2
        try:
            _html = tree_file.read_text(encoding="utf-8")
            _m = re.search(r"var TREE\s*=\s*(\[.*?\]);", _html, re.S)
            _tree = _json2.loads(_m.group(1)) if _m else []
        except (OSError, ValueError):
            _tree = []
        bad_shape: list[str] = []

        def _walk_shape(nodes: list, path: str) -> None:
            for n in nodes:
                if "sep" in n:
                    continue
                name = n.get("n") or n.get("t") or "?"
                here = f"{path}/{name}"
                if "d" in n:
                    if not n["d"]:
                        bad_shape.append(here)
                    else:
                        _walk_shape(n["d"], here)
                elif "u" not in n:
                    bad_shape.append(here + "（既没有页面也没有下级）")
        _walk_shape(_tree, "")
        if bad_shape:
            problems.append(
                "目录树里 %d 个条目「有页面却画着三角」（空的下级数组）：%s"
                % (len(bad_shape), "、".join(bad_shape[:5]))
                + " —— 见 项目规范.md §2.1，修 build_site.py 的 clean()")

    # ---------------- 站点新鲜度 ----------------
    site_index = C.SITE_DIR / "index.htm"
    if items:
        if not site_index.exists():
            notes.append("还没构建过站点（site/index.htm 不存在），运行 build_site.py")
        else:
            newest_content = max((p.stat().st_mtime for p in items), default=0)
            if site_index.stat().st_mtime < newest_content:
                notes.append("content/ 比 site/ 新，建议重新运行 build_site.py")

    # ---------------- 输出 ----------------
    if not args.quiet:
        print("=" * 60)
        print(f"  内容 {len(items)} 条　|　源文件 {len(raw_keys)} 个　|　"
              f"任务包 {len(pending_packs)} 待处理　|　{datetime.now():%Y-%m-%d %H:%M}")
        print("=" * 60)
        print(f"\n  待填充(stub)：{by_status.get('stub', 0)}　"
              f"待核对(draft)：{by_status.get('draft', 0)}　"
              f"已核对(reviewed)：{by_status.get('reviewed', 0)}")
        print(f"  缺少 source.file：{no_source} 条")

    if problems:
        print(f"\n[问题] {len(problems)} 项")
        for x in problems[:40]:
            print(f"  ✘ {x}")
        if len(problems) > 40:
            print(f"  …… 另有 {len(problems) - 40} 项")
    elif not args.quiet:
        print("\n[问题] 无")

    if notes and not args.quiet:
        print(f"\n[提示] {len(notes)} 项")
        for x in notes[:20]:
            print(f"  · {x}")
        if len(notes) > 20:
            print(f"  …… 另有 {len(notes) - 20} 项")

    if pending_packs and not args.quiet:
        print(f"\n[待处理任务包] {len(pending_packs)} 个，第一个："
              f"work\\queue\\{pending_packs[0]}.md")
    if incoming and not args.quiet:
        print(f"\n[待收纳] work\\incoming\\ 里有 {len(incoming)} 个文件，运行 ingest.py")

    if not args.quiet:
        print()
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
