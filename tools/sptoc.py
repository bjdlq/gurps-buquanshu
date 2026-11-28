#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
《SP系统（稳定点）》纯文本 → 站点条目

这份资料是**散装 txt**（不是 PDF），而且缩进在源文件里已经被压平了：
正文段落和标题同样顶格，`·你受到了损伤:+1SP。` 这类列表项和 `新优势` 这类标题
长得一模一样。所以**不能靠启发式认标题**，只能人工定骨架（下面的 OUTLINE 表）。

OUTLINE 每项 = (层级, 在原文里用于定位的标题前缀, 展示用标题, 可选的点数注记)。
定位用**前缀**而不是行号：源文件里加了空行/改了换行也不影响。

产出：直接写 content/SP系统（稳定点）/**，status=draft（内容已经在这儿了，
      不需要再跑 fill_from_pdf.py）。

用法：
  $PY tools\\sptoc.py            # 预演：打印骨架与每条的正文长度
  $PY tools\\sptoc.py --write    # 写盘
  $PY tools\\sptoc.py --write --force   # 覆盖已存在的条目
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

# ---------------------------------------------------------------- 配置

SRC = C.ROOT / "文本" / "GURPS 4e - sp系统.txt"
CATEGORY = "SP系统（稳定点）"
ID_PREFIX = "SP"

# (层级, 定位前缀, 展示标题, 点数注记)
#   层级 1 = 文章总纲（它自己就是分类节点的页面）
#   层级 2 = 节；层级 3 = 小节
# 定位前缀必须是**原文里顶格那一行的开头**，用前缀匹配。
OUTLINE: list[tuple[int, str, str, str]] = [
    (1, "遵守规则，否则就发疯", "遵守规则，否则就发疯", ""),
    (2, "稳定点 Stability Points", "稳定点（SP）", "±2 点 / ±1 SP"),
    (2, "长期稳定点 Long-Term", "长期稳定点（LSP）", "2 点 / -1 LSP"),
    (2, "变得不稳定的途径", "变得不稳定的途径", ""),
    (3, "文化冲击 Culture Shock", "文化冲击", ""),
    (3, "药物使用与戒断", "药物使用与戒断", ""),
    (3, "恐惧 Fear", "恐惧", ""),
    (3, "边栏:我失去了控制", "边栏：我失去了控制", ""),
    (3, "给超自然异能供能和防御攻击", "给超自然异能供能和防御攻击", ""),
    (3, "边栏:施展黄衣之王的凝视", "边栏：施展黄衣之王的凝视需要花费多少？！", ""),
    (3, "精神不安 Mental Disturbance", "精神不安", ""),
    (3, "炮弹休克 Shell-Shock", "炮弹休克", ""),
    (3, "社交孤立 Social Isolation", "社交孤立", ""),
    (3, "持续的精神努力", "持续的精神努力", ""),
    (2, "损失 SP的影响", "损失 SP 的影响", ""),
    (3, "少于1/3SP至1SP", "少于 1/3 SP 至 1 SP", ""),
    (3, "0SP至-1倍SP", "0 SP 至 -1 倍 SP", ""),
    (3, "-1倍SP或更少", "-1 倍 SP 或更少", ""),
    (3, "边栏：更严厉的SP损失惩罚", "边栏：更严厉的 SP 损失惩罚", ""),
    (2, "恢复稳定点", "恢复稳定点", ""),
    (2, "新优势", "新优势", ""),
    (3, "头脑清醒", "头脑清醒", "5 或 15 点"),
    (2, "原有优势", "原有优势", ""),
    (3, "伤害减免", "伤害减免", ""),
    (3, "治疗（见基本集59页）", "治疗", ""),
    (3, "固有攻击", "固有攻击", ""),
    (3, "抵抗力（见基本集80页）", "抵抗力", ""),
    (3, "恐惧（见基本集93页）", "恐惧", ""),
    (2, "新劣势", "新劣势", ""),
    (3, "精神失常", "精神失常", "-5 点 / 每级"),
    (2, "新修正因子", "新修正因子", ""),
    (3, "动摇", "动摇", "每级 +20% / +0%"),
    (2, "范例能力", "范例能力", ""),
]


def nospace(s: str) -> str:
    return re.sub(r"[\s\u3000]+", "", str(s or ""))


# ---------------------------------------------------------------- 解析

def read_lines() -> list[str]:
    if not SRC.exists():
        C.die(f"找不到源文件：{SRC}")
    return C.read_text(SRC).splitlines()


def locate(lines: list[str], prefix: str, start: int) -> int:
    """从 start 行开始找**以 prefix 开头**的那一行，返回行号（0 基）。

    ⚠️ 不能要求「顶格」——这份源文件的缩进已经乱掉了：
       正文段落顶格，而 `头脑清醒` 缩进 2、`伤害减免`/`精神失常`/`动摇` 缩进 1。
       前缀是人工给的、且按顺序前进，所以直接按前缀找第一处即可。
    """
    key = nospace(prefix)
    for i in range(start, len(lines)):
        ln = lines[i]
        if not ln.strip():
            continue
        if nospace(ln).startswith(key):
            return i
    return -1


BULLET_RE = re.compile(r"^[·•]\s*")
# 源文件里有几处「孤立的句号」自成一个段落（第 98、121 行就是一个单独的「。」），
# 那是原文折行留下的残渣，要并回上一段，不能让它变成独立段落。
LONE_PUNCT_RE = re.compile(r"^[。．.，,；;：:！!？?、]+$")


def clean_body(raw: list[str]) -> str:
    """把一段原文行整理成 Markdown。

    · 源文件缩进已被压平，统一去掉行首空白，靠空行分段；
    · 以 `·` 开头的行是列表项 → 转成 Markdown 列表，**连续的行之间不留空行**，
      否则渲染出来是一个个独立的单元素列表；
    · 孤立的标点行并回上一段；
    · 其余非空行各自成段。
    """
    paras: list[str] = []
    buf: list[str] = []          # 暂存的连续列表项

    def flush():
        if buf:
            paras.append("\n".join(buf))
            buf.clear()

    for ln in raw:
        s = ln.strip()
        if not s:
            flush()
            continue
        if BULLET_RE.match(s):
            buf.append("- " + BULLET_RE.sub("", s, count=1).strip())
            continue
        if LONE_PUNCT_RE.match(s):
            # 孤立标点：接在上一条列表项或上一段末尾
            if buf:
                buf[-1] += s
            elif paras:
                paras[-1] += s
            continue
        flush()
        paras.append(s)
    flush()
    return "\n\n".join(p for p in paras if p).strip()


def build() -> tuple[list[dict], list[tuple[str, str, int]]]:
    lines = read_lines()
    # 先定位每一节的起始行
    spans: list[tuple[int, str, str, str, int]] = []
    cursor = 0
    for lv, prefix, title, note in OUTLINE:
        i = locate(lines, prefix, cursor)
        if i < 0:
            spans.append((lv, prefix, title, note, -1))
            continue
        spans.append((lv, prefix, title, note, i))
        cursor = i + 1

    missing = [(t, p) for _lv, p, t, _n, i in spans if i < 0]
    if missing:
        C.die("以下标题在源文件里没找到："
              + "、".join(f"{t}（前缀 {p}）" for t, p in missing))

    items: list[dict] = []
    # 每个「文件夹」节点的分类路径；栈里是 (level, folder_path)
    stack: list[tuple[int, str]] = []

    for idx, (lv, _prefix, title, note, i) in enumerate(spans):
        end = spans[idx + 1][4] if idx + 1 < len(spans) else len(lines)
        body = clean_body(lines[i + 1:end])
        has_children = (idx + 1 < len(spans)) and (spans[idx + 1][0] > lv)
        if note:
            body = f"**{note}**\n\n{body}" if body else f"**{note}**"

        # 出栈：把层级不比自己浅的祖先弹掉
        while stack and stack[-1][0] >= lv:
            stack.pop()
        parent_path = stack[-1][1] if stack else None

        if lv == 1:
            own_path = CATEGORY
            node_page = True
        elif has_children:
            own_path = f"{parent_path}/{title}"
            node_page = True
        else:
            own_path = parent_path or CATEGORY
            node_page = False

        subs = []
        if has_children:
            subs = [spans[j][2] for j in range(idx + 1, len(spans))
                    if spans[j][0] > lv
                    and not any(spans[k][0] <= lv for k in range(idx + 1, j))]

        item = {
            "id": f"{ID_PREFIX}{idx + 1:02d}-{C.safe_filename(title, 'x')[:40]}",
            "title": title, "category": own_path, "order": idx + 1,
            "subs": subs, "node_page": node_page,
            "body": body, "level": lv,
        }
        items.append(item)
        stack.append((lv, own_path))

    return items, []


# ---------------------------------------------------------------- 写盘

def write_items(items: list[dict], force: bool = False) -> tuple[int, int]:
    created = skipped = 0
    for it in items:
        target_dir = C.CONTENT_DIR.joinpath(
            *[C.safe_filename(s) for s in it["category"].split("/")])
        target = target_dir / f"{it['id']}.md"
        if target.exists() and not force:
            skipped += 1
            continue
        meta = {
            "id": it["id"], "title": it["title"], "title_source": "heading",
            "category": it["category"], "order": it["order"], "tags": [],
            "source": {"file": SRC.name, "key": C.rel(SRC)},
            "status": "draft",
            "notes": ("含小节：" + "、".join(it["subs"])) if it["subs"] else "",
        }
        if it["node_page"]:
            meta["node_page"] = True
        C.write_text(target, C.dump_front_matter(meta, it["body"]))
        created += 1
    return created, skipped


def main() -> None:
    ap = argparse.ArgumentParser(description="《SP系统（稳定点）》txt → content/")
    ap.add_argument("--write", action="store_true", help="写盘")
    ap.add_argument("--force", action="store_true", help="覆盖已存在的条目")
    args = ap.parse_args()

    items, _ = build()
    print(f"《SP系统（稳定点）》骨架 {len(items)} 条"
          f"（文件夹页 {sum(1 for i in items if i['node_page'])}）\n")
    for it in items:
        print("  %-3s %-30s %-34s len=%-5d %s"
              % (it["id"], it["title"][:30], it["category"], len(it["body"]),
                 "[封面页]" if it["node_page"] else ""))

    empty = [it["title"] for it in items if not it["body"].strip()]
    if empty:
        print("\n⚠️ 正文为空的条目：" + "、".join(empty))

    if not args.write:
        print("\n（未写盘。加 --write 执行）")
        return
    created, skipped = write_items(items, force=args.force)
    C.print_report("SP系统 入库完成", [
        ("写入条目", created), ("已存在跳过", skipped),
        ("分类", CATEGORY),
        ("下一步", "build_site.py"),
    ])


if __name__ == "__main__":
    main()
