#!/usr/bin/env python3
"""文本清洗器：修 PDF 抽取留下的排版毛病（幂等、可回滚）。

只作用于 `content/**/*.md` 的**正文**（front matter 除 R3b 的 title 外原样保留）。

  R2 软连字符还原   `Direct-ion` → `Direction`
                     ⚠️ 用**全库词表**判定：只有「连起来那个词在别处出现过」才合并，
                        否则不动（避免把 well-being 合成 wellbeing）。
  R3 标题中英同行   `#### 绝对方向感` + `*Absolute Direction*`
                     → `#### 绝对方向感 Absolute Direction`
                     **R3b**：若这个中文标题正好是**本条目自己的标题**（正文首块 == front
                     matter 的 title），则把英文并进 `title`，两个块都删掉 ——
                     否则 build_site 的「首标题与 title 相同才剥掉」判据会失配，
                     页面上会出现「H1 中文 + H3 中文 英文」两个标题。
  R1 合并无谓换行   上一段**没有句末标点**（顿号/逗号结尾算"被硬拆"）、
                     下一段又不是新块（标题/表格/列表/HTML/短标签/整行加粗）→ 合成一段
  R4 类型数字还原   行尾 `1`~`5`（可 `2/3`）→ `（心理・生理）`
                     映射 1异种 2心理 3生理 4社会 5超自然（原书是图标，PDF 里被抽成数字）
  R5 空格清洗       用户 2026-09-23：「取消无意义的空格，尤其是数字前后，代表骰子的
                     xd 后面，等等之类地方」。十条子规则见 R5_SUBS；
                     **明确不动**：拉丁/数字之间的空格（属性表 `ST: 38  HP: 38` 的对齐）、
                     中文与拉丁之间的空格（`d6 HP`、`p.B192`）、代码围栏内。
  R6 优劣因子加粗   用户 2026-09-23：「对优劣势部分的『特殊增强/限制因子』和每个增强/
                     限制因子的名字（中+英）和冒号，都要加粗，避免文本太多太乱」。
                     → `**特殊增强因子**` / `**吸收(Absorption)：**你的DR…`

用法：
    python tools/text_fix.py                       # 全库 dry-run，报告 → work/reports/textfix-dry.md
    python tools/text_fix.py --book 泛统第四版基本集（角色）
    python tools/text_fix.py --rules R1,R5
    python tools/text_fix.py --write               # 写盘（每文件先快照到 work/backups/textfix-<时间>/）
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

ALL_RULES = ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9")

# ---- 判据 ------------------------------------------------------------------

# 真正的句末才算「说完了」；顿号/逗号结尾恰恰是被硬拆的证据
TERMINAL = re.compile(r"[。！？；：”」』）)\]}>%…]\s*$")
# 下一段若是这些东西开头，说明是**新块**，不能跟上一段合并
NEW_BLOCK = re.compile(r"^\s*(#{1,6}\s|\||[-*+•]\s|\d+[.、)]\s|<|\*\*|&|＞|——)")  # noqa: E501
# 形如「类别：常规」的短标签行
LABEL_ONLY = re.compile(r"^[^：:]{1,14}[：:]")
CJK = re.compile(r"[\u4e00-\u9fff]")
LATIN_ONLY_LINE = re.compile(r"^\*[^*\n]+\*$")
HEADING = re.compile(r"^(#{1,6})\s*(.+?)\s*$")
SOFT_HYPHEN = re.compile(r"([A-Za-z]{2,})-([a-z]{1,})")
TYPE_TAIL = re.compile(r"(?<![0-9pP.．:：/\-])([1-5](?:\s*/\s*[1-5])?)\s*$")
TYPE_LINE = re.compile(r"^[\u4e00-\u9fff（）()·、A-Za-z0-9 .\-/]{1,40}$")
TYPE_MAP = {"1": "异种", "2": "心理", "3": "生理", "4": "社会", "5": "超自然"}
FENCE = "```"

# ---- R3 的「英文副标题」判据 ----------------------------------------------
# 曾经只认 `*English*`（斜体独立行）这一种形态；实测还有 `#### English` 这种
# 「标题 + 英文标题」的形态（武术 77 处）。但放宽会吃进一堆**假英语标题**：
#   `see p. B67`（交叉引用）、`IQ/VH`（技能难度码）、`TL`（表头）、`CF+9。`（数值行）、
#   `Weapon / Damage / Acc`（被拍平成三行的表格表头）。
# 所以用「形态 + 黑名单 + 后一块还是不是短拉丁行」三重过滤。
EN_HEAD_STOP = re.compile(
    r"^(?:see\b|See\b|SEE\b|见\b"
    r"|[pP]{1,2}\.\s*\d"
    r"|B\d+"
    r"|[A-Za-z]{1,4}$"
    r"|(?:IQ|DX|HT|Per|Will|ST)\s*/\s*(?:VH|H|A|E|VE)$"
    r"|[A-Z]{2,}[+\-]?\d)")

# short_mode 时**单独**放行单字原文（`Yig` 伊格 / `Cop` 警官 / `Games` 游戏）
# 之后要再过的一道黑名单：**单字拉丁词**里真正会当标题原文的只有专名/术语，
# 下面这些是结构噪声（表格表头、货币、时间单位）。多词的行不受它影响。
_SHORT_WORD_STOP = re.compile(
    r"^(?:td|th|tr|no|yes|ok|gm|pc|npc|tl|st|dx|iq|ht|per|will|"
    r"id|hp|fp|wp|cp|sp|x|y|z)$", re.I)

# short_mode 的硬噪声：页码 / 交叉引用 / 技能难度码 / 图标编号。
# 这四类无论多短都不是「标题的英文原文」。
# ⚠️ 最后那条编号规则要排除**带点的缩写**：`U.S.A.` 美国 是真原文标注，
#    而 `HT13` 是图标编号 —— 只看「≥2 个大写字母 + 数字」会把前者一起吃掉
#    （实测《克苏鲁朋克》的 美国 被误判成噪声）。带点的一律不认作编号。
_EN_NOISE_RE = re.compile(
    r"^(?:see\b|See\b|SEE\b|见\b"
    r"|[pP]{1,2}\.\s*\d"
    r"|B\d+"
    r"|(?:IQ|DX|HT|Per|Will|ST)\s*/\s*(?:VH|H|A|E|VE)$"
    r"|(?![A-Za-z.]*\.[A-Za-z.])[A-Z]{2,}[+\-]?\d)")
SHORT_LATIN_LINE = re.compile(r"^[A-Za-z][A-Za-z0-9 /%().,'’\-]{0,16}$")


def is_en_subtitle(block: str, nxt: str | None = None, short_mode: bool = False) -> str:
    """这一块是不是「中文标题的英文原文」。是就返回英文原文，否则返回 ''。

    `short_mode=True`：放宽到**短词也算**（`Index` / `Islam` / `China` / `Cop` / `Yig`）。
    ⚠️ 默认 **False**，R3/R3b 的行为一个字都不变 —— 那两个规则是**全库批量**跑的，
    放宽会让正文里的一切短拉丁行都变成「标题的原文」（`Weapon`/`TL`/`No` 这类被拍平的
    表头、数值行都在射程内）。只在**单本书的标题合并**脚本里显式打开：
    《克苏鲁朋克》的 神话地名辞典 / 怪物图鉴 / 参考书目 里，原文就是单字
    （`N'Kai` 纳卡伊、`R'lyeh` 拉莱耶、`Yig` 伊格、`Games` 游戏），
    用默认口径会被静默跳过（实测 15 条）。
    放宽后仍然过 `EN_HEAD_STOP` 黑名单与「后一块还是短拉丁行」判据。
    """
    t = block.strip()
    if HEADING.match(t):
        t = HEADING.match(t).group(2)
    t = re.sub(r"^[*_`]+|[*_`]+$", "", t.strip()).strip()
    if not t or CJK.search(t):
        return ""
    if re.search(r"[。｜|　]", t):
        return ""
    letters = len(re.findall(r"[A-Za-z]", t))
    words = [w for w in re.split(r"\s+", t) if re.search(r"[A-Za-z]", w)]
    if short_mode:
        # ⚠️ 这里**不能**直接用 EN_HEAD_STOP：里面那条 `[A-Za-z]{1,4}$` 是为正文设计的
        #    （挡住 `TL`/`No`/`OK` 之类的短噪声），但它会把 `Cop` 警官 / `Yig` 伊格 /
        #    `Games` 游戏 这类**真原文**一起拉黑（实测 2 条被静默跳过）。
        #    所以 short_mode 自己判：≥3 个字母、单字词过 _SHORT_WORD_STOP，
        #    外加页码/交叉引用/难度码/图标编号这四类硬噪声。
        if letters < 3 or not words:
            return ""
        if len(words) == 1 and _SHORT_WORD_STOP.match(t):
            return ""
        if _EN_NOISE_RE.match(t):
            return ""
    else:
        if EN_HEAD_STOP.match(t):
            return ""
        if letters < 6 or (len(words) < 2 and letters < 6):
            return ""
    # 后一块还是「短的纯拉丁行」→ 这是被拍平的表格表头（Weapon/Damage/Acc），不是副标题
    if nxt is not None:
        n2 = nxt.strip()
        if n2 and not CJK.search(n2) and SHORT_LATIN_LINE.match(n2):
            return ""
    return t


# ---- R5 空格清洗 -----------------------------------------------------------
# 顺序有意义：先处理骰式与英文引用，再处理数字↔中文，最后收边角。
R5_SUBS: list[tuple[re.Pattern, str, str]] = [
    ("骰式 d 两侧", re.compile(r"(?<=\d)[ \u3000]*d[ \u3000]*(?=\d)"), "d"),
    ("xd 后接中文", re.compile(r"(?<=\dd)[ \u3000]+(?=[\u4e00-\u9fff])"), ""),
    ("数字后接中文", re.compile(r"(?<=[0-9])[ \u3000]+(?=[\u4e00-\u9fff])"), ""),
    ("中文后接数字", re.compile(r"(?<=[\u4e00-\u9fff])[ \u3000]+(?=[0-9])"), ""),
    ("汉字间多空格", re.compile(r"(?<=[\u4e00-\u9fff])[ ]{2,}(?=[\u4e00-\u9fff])"), ""),
    ("全角标点前", re.compile(r"[ \u3000]+(?=[。，、；：！？）》」』】…])"), ""),
    ("句读后前导", re.compile(r"(?<=[。，、；：！？（《「『【])[ \u3000]+"), ""),
    ("括号内首空格", re.compile(r"(?<=[（(])[ \u3000]+"), ""),
    ("括号内尾空格", re.compile(r"[ \u3000]+(?=[）)])"), ""),
    ("p. 数字", re.compile(r"\b([pP])\.\s+(?=\d)"), r"\1."),
    ("行尾空格", re.compile(r"[ \t\u3000]+$", re.M), ""),
]

# ---- R9 基本集页码汉化 ------------------------------------------------------
# 用户 2026-09-23：「很多文本里会出现出处的页数标注 p.B.xxx，这里的 b 是 basic set，
#   也就是基本集，所以这个该翻译成基本集第 xxx 页，而不要翻译成第 Bxxx 页」。
# 按「从具体到宽泛」的顺序替换；**不动**本页页码（第16-17页）、p.25 这类书内页码、
# TL/SM 等标识。全库实测：第B<n>页 1205、裸 B<n>页 393、p./pp. B<n> 192、
# 糊掉的 PB<n> 330、（B<n>）3。
def _r9(page: str, page2: str | None = None) -> str:
    return f"基本集第{page}-{page2}页" if page2 else f"基本集第{page}页"


R9_SUBS: list[tuple[str, re.Pattern, object]] = [
    # ① 第B424页 / 第 B258 页 / 第B61-62页。
    #    ⚠️「页」必须可选：原文里有 `第B272-274`（省了「页」）、
    #    `参见第 B474、B476页`（两个引用共用一个「页」）这种写法，
    #    强制要「页」的话规则 ⑦ 只吃掉 `B272-274`、把「第」剩在原地 →
    #    变成「第基本集第272-274页」这种半截话。
    ("第B<n>",
     # 2026-10-29 第六十四轮：译文可能已经写了「基本集第B18页」——前面的版本会把
     # 「第B18页」换成「基本集第18页」，产出「基本集基本集第18页」。现在连前缀
     # 一起匹配：已有「基本集」就只剥 B，没有才补前缀。
     re.compile(r"(基本集)?[ \u3000]*第[ \u3000]*B[ \u3000]*(\d+)(?:[ \u3000]*[-–—~][ \u3000]*(\d+))?[ \u3000]*页?"),
     lambda m: (f"{m.group(1)}第{m.group(2)}" if m.group(1)
                else f"基本集第{m.group(2)}")
               + (f"-{m.group(3)}" if m.group(3) else "") + "页"),
    # ② p./pp. → 基本集第n页。
    #    ⚠️ 这里**不能用 `\b`**：Python 的 `\w` 含汉字，所以 `见p. B59` 里
    #    「见」和「p」之间**没有**词边界 → `\b` 一挂，紧跟汉字的 `p. B59` 全漏掉
    #    （实测《仪式路径魔法》的「见p. B59」）。改成「前面不是拉丁字母」。
    #    句点还可能是全角 `。` 或 `．`（原文里真出现过 `(p。B345)`）。
    ("p. B<n>",
     re.compile(r"(?<![A-Za-z])[pP]{1,2}[.。．][ \u3000]*B\.?[ \u3000]*(\d+)(?:[ \u3000]*[-–—~][ \u3000]*(\d+))?"),
     lambda m: _r9(m.group(1), m.group(2))),
    # ③ 糊掉的 PB120（本来是 (p.B120)）
    ("PB<n>",
     re.compile(r"(?<![A-Za-z0-9])[pP]B[ \u3000]*(\d+)(?:[ \u3000]*[-–—~][ \u3000]*(\d+))?"),
     lambda m: _r9(m.group(1), m.group(2))),
    # ④ （B20）/ (B20)
    ("（B<n>）",
     re.compile(r"[（(][ \u3000]*B[ \u3000]*(\d+)[ \u3000]*[）)]"),
     lambda m: f"（{_r9(m.group(1))}）"),
    # ⑤ 见B345页 / 参见B428页 / 查阅B12页
    ("见B<n>页",
     re.compile(r"(见|参见|查阅)[ \u3000]*B[ \u3000]*(\d+)(?:[ \u3000]*[-–—~][ \u3000]*(\d+))?[ \u3000]*页"),
     lambda m: m.group(1) + _r9(m.group(2), m.group(3))),
    # ⑥ 兜底裸形：影响(B20页)、B517页、B120页的
    ("裸B<n>页",
     re.compile(r"(?<![A-Za-z0-9第])B[ \u3000]*(\d+)(?:[ \u3000]*[-–—~][ \u3000]*(\d+))?[ \u3000]*页"),
     lambda m: _r9(m.group(1), m.group(2))),
    # ⑦ **连「页」都没有的裸引用**：`参见B424)`、`(基本集第267页、B271、B507)`、
    #    特质速查表里的 `| B34 |`（原书那一列就只有页码）。
    #    边界用「前后都不是字母数字」—— `LIGHT CLUB 271` 里 B 前面是 U，不会中招。
    #    ⚠️ 2026-10-31 第六十七轮：lookbehind 加 `%`——百分号编码的中文路径里
    #    `assets/%E6%B3%95…` 的「B3」会被当成裸页码改成「基本集第3页」，把图片
    #    引用改坏（AA02 实测踩中；十六进制只有 A-F，`B+数字` 恰好是合法编码片段）。
    ("裸B<n>",
     re.compile(r"(?<![A-Za-z0-9%])B[ \u3000]*(\d+)(?:[ \u3000]*[-–—~][ \u3000]*(\d+))?(?![0-9A-Za-z])"),
     lambda m: _r9(m.group(1), m.group(2))),
    # ⑧ 页码后面**直接粘着**另一个词的（表格里 `B56DR1-2(硬皮-40%)`）。
    #    只认「B+数字+大写字母」这一种：`LIGHT CLUB 271` 里 B 前面是 U，不会中招。
    #    lookbehind 加 `%`（同 ⑦：不吃百分号编码里的 B+数字）。
    ("裸B<n>+词",
     re.compile(r"(?<![A-Za-z0-9%])B[ \u3000]*(\d+)(?=[A-Z])"),
     lambda m: _r9(m.group(1))),
]
# 整段就是一条英文交叉引用（`see p. B67`）时把 see 一并翻掉
R9_SEE_LINE = re.compile(r"^see\s+", re.M)


# ---- R6 优劣势因子加粗 ------------------------------------------------------
FACTOR_LABEL = re.compile(r"^\*{0,2}(特殊增强因子|特殊限制因子)\*{0,2}$")
# `吸收(Absorption)：正文` / `ESP：正文` / `属性降低(Attribute Penalty):正文`
FACTOR_HEAD = re.compile(
    r"^([^：:\n]{1,24}?)([（(][^（()）\n]{1,40}[)）])?([：:])(?=\S)")
FACTOR_LABEL_TAIL = re.compile(r"(?<=[。！？.）)])(特殊增强因子|特殊限制因子)\s*$")
# 已经写成 `**名字：**正文` 的（**不成立**的 Markdown，见 md_conv._emph_md）→ 改写成内联 HTML
BROKEN_FACTOR_BOLD = re.compile(r"^\*\*([^*\n]{2,60}?)\*\*(?=\S)")
# 小节的结束信号：标题块，或者「短、无冒号、无句读」的裸小节名
BARE_SECTION = re.compile(r"^[^\s：:，。；！？]{2,14}$")


def bold_emph(text: str) -> str:
    """把一段文本包成加粗，且**保证渲染得出来**。

    ⚠️ `**名字：**正文` 在 CommonMark 里**不成立**：收尾的 `**` 前面是标点、后面是汉字
    → 不是「右翼」分隔符 → 整串被当普通文字，页面上直接显示 `**名字：**正文`
    （2026-09-23 实测：优劣势因子加粗 415 处全都没渲染出来）。
    所以「以标点收尾」的加粗一律写成内联 HTML `<strong>…</strong>`。
    """
    if text and text[-1] in "：:，,。、；;！!？?）)】]」』》〉…—–-%":
        return f"<strong>{text}</strong>"
    return f"**{text}**"

# ---- R7 逐字碎块合并 --------------------------------------------------------
# PDF 的「分散对齐」把中文行按字拆行，抽取后变成
#     [para] / 共 / 同 / 创 / 作 / [para]
# 这种一字一块（实测全库 3000 处，地城奇幻/魔法/基本集最重）。
# 判据刻意保守：只认 **1~3 字、纯汉字、不含标点** 的块，且必须成串（≥2 块）
# 或者紧跟在**没说完的**上一段后面，才动。
CJK_FRAG = re.compile(r"^[\u4e00-\u9fff]{1,3}$")


def _blank(parts: list[str], i: int) -> None:
    """把第 i 个块（连同它后面的分隔符）清空；越界就只清块本身。"""
    if 0 <= i < len(parts):
        parts[i] = ""
    if 0 <= i + 1 < len(parts):
        parts[i + 1] = ""


def merge_char_fragments(parts: list[str]) -> list[tuple[int, str, str]]:
    """把 parts 里成串的单字块合并。返回 [(下标, 改前, 改后), ...]，就地改 parts。"""
    log: list[tuple[int, str, str]] = []
    i = 0
    while i < len(parts):
        if i % 2:                       # 奇数位是分隔符
            i += 1
            continue
        t = parts[i].strip()
        if not CJK_FRAG.match(t):
            i += 1
            continue
        # 收集连续的单字块
        run_idx = [i]
        j = i + 2
        while j < len(parts) and CJK_FRAG.match(parts[j].strip()):
            run_idx.append(j)
            j += 2
        run_text = "".join(parts[k].strip() for k in run_idx)
        # ⚠️ 只认真·逐字拆分。三重判据（都是拿实测样例调的）：
        #   ① **首块必须是单字** —— 表格被拍平留下的「皮护腿 / 腿」「铁手套 / 手」
        #      「速度 / 注」首块是 2~3 字，全部挡掉；
        #   ② **至少两块是单字** —— 「注 / 赶车」这种一单一双的也挡掉；
        #   ③ 拼起来 ≥3 字。
        #   真碎块（共/同/创/作、次/要/属性、轻/微/劣/势、越/多/越）三条全过。
        if len(parts[run_idx[0]].strip()) != 1:
            i += 2
            continue
        one_char = sum(1 for k in run_idx if len(parts[k].strip()) == 1)
        if len(run_idx) < 2 or one_char < 2 or len(run_text) < 3:
            i += 2
            continue
        prev_i = i - 2
        nxt_i = j
        prev = parts[prev_i].strip() if prev_i >= 0 else ""
        nxt = parts[nxt_i].strip() if nxt_i < len(parts) else ""
        before = f"[{','.join(parts[k].strip() for k in run_idx)}]"

        # ① 上一段没说完 → 接到上一段后面（并可继续与下一段合并）
        if prev and not TERMINAL.search(prev) and len(prev) >= 20 \
                and not prev.startswith("#") and not prev.startswith("|") \
                and not prev.rstrip().endswith(tuple("0123456789")):
            merged = prev + run_text
            if nxt and CJK_HEAD.match(nxt) and not NEW_BLOCK.match(nxt) \
                    and not TERMINAL.search(merged):
                merged = merged + nxt
                log.append((prev_i, f"{before} + 次段「{nxt[:16]}」", merged[-52:]))
                _blank(parts, nxt_i)
            else:
                log.append((prev_i, before, merged[-52:]))
            parts[prev_i] = merged
            for k in run_idx:
                _blank(parts, k)
            i = nxt_i + 2
            continue
        # ② 上一段说完了（或没有上一段）→ 把这一串自己并成一块
        if len(run_idx) >= 2:
            log.append((i, before, run_text))
            parts[i] = run_text
            for k in run_idx[1:]:
                _blank(parts, k)
        i = j + 2
    return log


CJK_HEAD = re.compile(r"^[\u4e00-\u9fff]")
# 与 build_site.render_topic 里那句「首标题与 title 相同就剥掉」用的归一化**必须一致**，
# 否则 R3b 判据会与构建行为错位（页面多出一个重复标题）。
TITLE_NORM = re.compile(r"[\s\u3000：:·，,。、；;（）()【】\[\]「」『』!！?？—\-–]+")


def norm_title(s: str) -> str:
    return TITLE_NORM.sub("", str(s or ""))

# ---- R1 的判据（宁可漏，不可错：合并错了会把正文揉成一团）--------------------
# 上一段以这些字符结尾 → 这句话显然没说完
PUNCT_CONT = "，、,；;（(【[「『“\"'"
WORD_CONT = set("的和与在是了为于由从对把被使让而且或并则就也都很不没有时以及因如若但"
                "用向至到等某各该此其之者取令亦即故经据依按随沿除含系称属归计共分每")
# 下一段以这些字开头 → 它接不上新句子（典型是「面，并且…」「间中依然起效」）
NEXT_CANT_START = "面的了间"
# 这些是真连字符（不是换行断词），永远不合并
KEEP_PREFIX = {
    "black", "self", "half", "semi", "anti", "fast", "all", "off", "fine", "snub",
    "rifle", "hollow", "second", "otherwise", "non", "co", "well", "low", "high",
    "multi", "pre", "post", "meta", "one", "two", "three", "day", "night", "hand",
}


def split_front(text: str) -> tuple[str, str]:
    """返回 (front_matter 含结尾分隔线, body)。"""
    if not text.startswith("---"):
        return "", text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return "", text
    return "---" + parts[1] + "---", parts[2]


def join_pair(prev: str, nxt: str) -> str:
    p, n = prev.rstrip(), nxt.lstrip()
    # 两边都是拉丁字母/数字 → 中间补一个空格，其余直接接（中文不需要空格）
    if re.search(r"[A-Za-z0-9]$", p) and re.match(r"[A-Za-z0-9]", n):
        return p + " " + n
    return p + n


def can_merge(prev: str, nxt: str) -> tuple[bool, str]:
    """能不能把 nxt 接到 prev 后面。返回 (可以吗, 判据名)。

    刻意保守：只有「上一段明显没说完」+「下一段明显接得上」同时成立才合并。
    宁可漏掉几处，也不要把鸣谢页的人名行、列表项揉成一团。
    """
    p, n = prev.rstrip(), nxt.lstrip()
    if not p or not n or FENCE in p or FENCE in n:
        return False, ""
    if p.startswith("#") or n.startswith("#"):
        return False, ""
    if p.endswith("|") or n.startswith("|") or p.startswith("|"):
        return False, ""
    # 2026-10-29 第六十四轮两条保守闸（只挡合并不产生新改动，全库安全）：
    # ① 引文块的行结构不动（§3.5.3 多段引文每行都要 >，把出处并进上一行会破坏块）
    if p.startswith(">") or n.startswith(">"):
        return False, ""
    # ② 「0 — 部落的大多数成员」这类等级/清单行是合法的独立短行，不是断句
    if re.match(r"^-?\d+\s*[—–-]\s", n):
        return False, ""
    # ③ 句号/问号/叹号后跟闭引号 = 句子已完（「…一切。"」「…地方？"」），不是续行
    if re.search(r"[。！？.!?][”\"」』]$", p):
        return False, ""
    if NEW_BLOCK.match(n):
        return False, ""
    if len(p) < 14 or TERMINAL.search(p):
        return False, ""
    if LABEL_ONLY.match(n) and len(n) < 30:
        return False, ""
    if re.fullmatch(r"\*\*[^*]{1,20}\*\*", n):      # 整行加粗 = 小标题
        return False, ""
    if len(n) < 4:
        return False, ""
    tail, head = p[-1], n[0]
    if tail in PUNCT_CONT:
        return True, "标点续行"
    if tail in WORD_CONT:
        return True, "虚词续行"
    if re.search(r"[A-Za-z]$", p) and re.match(r"[a-z]", n):
        return True, "英文断词"
    if re.search(r"[A-Z]\.$", p) and re.match(r"[A-Z]", n):
        return True, "缩写+姓名"
    if head in NEXT_CANT_START and CJK.search(n[1:2] or ""):
        return True, "残句续行"
    return False, ""


def fix_type_digits(line: str) -> tuple[str, str]:
    """行尾类型数字 → （生理・异种）。返回 (新行, 说明) 或 (原行, '')。"""
    s = line.rstrip()
    stripped = s.lstrip("#").strip()
    if not CJK.search(stripped) or "[" in stripped or ";" in stripped or ":" in stripped:
        return line, ""
    if not TYPE_LINE.match(stripped):
        return line, ""
    m = TYPE_TAIL.search(stripped)
    if not m:
        return line, ""
    tail = m.group(1)
    if not re.match(r"[\u4e00-\u9fff）)]", stripped[: m.start()].rstrip()[-1:] or ""):
        return line, ""
    if sum(ch.isdigit() for ch in stripped) != len(re.findall(r"[0-9]", tail)):
        return line, ""
    names = [TYPE_MAP[d] for d in sorted(set(re.findall(r"[1-5]", tail)))]
    head = s[: s.rindex(stripped) + m.start()].rstrip()
    return head + "（" + "・".join(names) + "）", "类型标记 " + tail + " → " + "・".join(names)


def process_body(body: str, rules: tuple[str, ...], vocab: set[str],
                 meta: dict | None = None) -> tuple[str, list[tuple[str, str, str]]]:
    """返回 (新正文, [(规则, 改前, 改后), ...])。

    `meta` 传进来时 R3b 会**就地改写 front matter 的 title**（英文副标题并进标题）。
    """
    changes: list[tuple[str, str, str]] = []

    # ---------- R2 软连字符（整篇文本级替换） ----------
    if "R2" in rules:
        def repl(m: re.Match) -> str:
            a, b = m.group(1), m.group(2)
            if a.lower() in KEEP_PREFIX:
                return m.group(0)                 # 已知真连字符前缀（self/half/black…）
            if len(a) >= 3 and len(b) >= 3 and a.lower() in vocab and b.lower() in vocab:
                return m.group(0)                 # 两截各自都是完整单词 → 真连字符（large-scale）
            if (a + b).lower() in vocab:
                return a + b                      # 连起来在别处出现过 → 确认是换行断词
            return m.group(0)

        def r2_line(line: str) -> str:
            if FENCE in line or line.lstrip().startswith("<"):
                return line
            # 2026-10-29 第六十四轮：URL 里的连字符是域名本体（yo-star.com 曾被
            # 连成 yostar.com——恰好在词表里），含 URL 的行整行跳过 R2。
            if "://" in line:
                return line
            new = SOFT_HYPHEN.sub(repl, line)
            if new != line:
                changes.append(("R2", line.strip()[:70], new.strip()[:70]))
            return new

        body = "\n".join(r2_line(ln) for ln in body.split("\n"))

    # ---------- R5 空格清洗（行级；不动代码围栏与 HTML 行） ----------
    if "R5" in rules:
        in_fence = False
        out_lines = []
        for ln in body.split("\n"):
            if ln.lstrip().startswith(FENCE):
                in_fence = not in_fence
                out_lines.append(ln)
                continue
            if in_fence or (ln.lstrip().startswith("<") and not CJK.search(ln)):
                out_lines.append(ln)
                continue
            new = ln
            for _name, rx, rep in R5_SUBS:
                new = rx.sub(rep, new)
            if new != ln:
                changes.append(("R5", ln.strip()[:70], new.strip()[:70]))
            out_lines.append(new)
        body = "\n".join(out_lines)

    # ---------- R9 基本集页码汉化（行级，要在 R5 之后跑：先把空格收干净再匹配） ----------
    if "R9" in rules:
        in_fence = False
        out_lines = []
        for ln in body.split("\n"):
            if ln.lstrip().startswith(FENCE):
                in_fence = not in_fence
                out_lines.append(ln)
                continue
            if in_fence or (ln.lstrip().startswith("<") and not CJK.search(ln)):
                out_lines.append(ln)
                continue
            new = ln
            for _name, rx, fn in R9_SUBS:
                new = rx.sub(fn, new)
            # ⑩ 范围页去重前缀：译者半手工形态「基本集第475-B477页」经「裸B<n>页」
            #    展开后会产出「基本集第475-基本集第477页」——范围里重复的前缀
            #    收敛为单个（第七十轮 猎魔人力量提升1 实测，猎698）。
            new = re.sub(r"基本集第(\d+)-基本集第(\d+)页", r"基本集第\1-\2页", new)
            if new != ln:
                changes.append(("R9", ln.strip()[:70], new.strip()[:70]))
            out_lines.append(new)
        body = "\n".join(out_lines)
        # 整段就是一条交叉引用（`see p. B67`）时把 see 也翻掉
        if "see " in body:
            new_body = R9_SEE_LINE.sub("见", body)
            if new_body != body:
                changes.append(("R9", "see p. B… → 见基本集第…页", "see → 见"))
                body = new_body

    # ---------- 分块（保留原始空行分隔符，只动要合并的地方） ----------
    parts = re.split(r"(\n{2,})", body)

    # ---------- R8 去掉正文首行的「重复裸标题」 ----------
    # 页面上 H1 由 front matter 的 title 注入，若正文第一块**又是一模一样的标题**
    # （不是 # 号标题，而是普通一行），页面就会把标题显示两遍。
    # 实测全库 160 条（火炮法术 80、地城奇幻 47、基本集 23…）。
    if "R8" in rules and meta is not None and parts:
        first = parts[0].strip()
        title = str(meta.get("title") or "")
        if first and not first.startswith("#") and title and len(first) <= 40 \
                and norm_title(first) == norm_title(title):
            changes.append(("R8", f"删掉与标题重复的首行：{first[:40]}", "（已删）"))
            parts[0], parts[1] = "", ""

    # ---------- R7 逐字碎块合并（必须在 R3/R1 之前：先把块拼回整段） ----------
    if "R7" in rules:
        for _i, before, after in merge_char_fragments(parts):
            changes.append(("R7", before, "…" + after))

    # ---------- R3 标题中英同行 ----------
    if "R3" in rules:
        # ⚠️ 顺序不能反：**R3b 必须先在原样的首块上判定**。
        #    若先跑 R3a，首块会先被就地改成「中文 英文」，
        #    于是 R3b 的「首块 == title」判据失配 → title 不改 →
        #    build_site 的去重判据也失配 → 页面上出现
        #    「H1 中文」+「H3 中文 英文」两个标题（重复）。
        # R3b：正文本体首块就是**本条目自己的标题**时，把英文并进 front matter 的 title，
        #      两个块都删掉（H1 由 title 承载）。
        if meta is not None and len(parts) >= 3:
            first = parts[0].strip()
            hf = HEADING.match(first)
            if hf and CJK.search(hf.group(2)) and not re.search(r"[A-Za-z]", hf.group(2)):
                if norm_title(hf.group(2)) == norm_title(str(meta.get("title") or "")):
                    nxt = parts[2].strip()
                    en = is_en_subtitle(nxt, parts[4] if len(parts) > 4 else None)
                    if en:
                        old_title = str(meta.get("title") or "")
                        meta["title"] = f"{old_title} {en}"
                        changes.append(("R3b", f"title: {old_title}  ⏎  {nxt[:48]}",
                                        f"title: {meta['title']}"))
                        # ⚠️ **只能清这三格**：parts[0]=中文标题、[1]=分隔符、[2]=英文块。
                        #    parts[3] 是英文块与正文之间的分隔符、parts[4] 是**正文第一段** ——
                        #    多清了这两格会直接删掉整段正文（2026-09-23 踩过：83 个条目的
                        #    第一段被吞，武术行覆盖 96.6% → 95.4%、错位 19 → 86）。
                        #    前导残留的 "\n\n" 由函数末尾的 lstrip("\n") 收掉。
                        parts[0], parts[1], parts[2] = "", "", ""

        # R3a：正文里**其余**位置的「中文标题 ⏎ 英文块」。首块若已由 R3b 清空则不在其列。
        i = 0
        while i < len(parts) - 2:
            a, b = parts[i], parts[i + 2]
            ha = HEADING.match(a.strip())
            if ha and LATIN_ONLY_LINE.match(b.strip()) and CJK.search(a):
                en = b.strip()[1:-1].strip()
                if en and not re.search(r"[A-Za-z]", a):
                    new = a.rstrip() + " " + en
                    changes.append(("R3", (a.strip() + " ⏎ " + b.strip())[:72], new.strip()[:72]))
                    parts[i], parts[i + 1], parts[i + 2] = new, "", ""
                    i += 2
                    continue
            if ha and not re.search(r"[A-Za-z]", ha.group(2)):
                en = is_en_subtitle(b.strip(), parts[i + 4] if i + 4 < len(parts) else None)
                if en:
                    new = a.rstrip() + " " + en
                    changes.append(("R3", (a.strip() + " ⏎ " + b.strip())[:72], new.strip()[:72]))
                    parts[i], parts[i + 1], parts[i + 2] = new, "", ""
                    i += 2
                    continue
            i += 2

    # ---------- R6 优劣势因子加粗 ----------
    if "R6" in rules:
        # 先把「…。特殊限制因子」这种**粘在段尾**的标签拆出来独自成行，**并当场加粗**。
        # ⚠️ 拆出来的标签是同一个块里的两行（不是新块），所以下面的小节扫描必须按**行**找标签，
        #    否则「小节从哪开始」判不出来 → 后面的因子名全都加不上粗
        #    （2026-09-23 实测：《天生武器》两个标签拆开了却没变粗、因子名也没加粗）。
        for i, blk in enumerate(parts):
            if i % 2 or not blk.strip():
                continue
            m = FACTOR_LABEL_TAIL.search(blk.rstrip())
            if m and blk.strip() != m.group(1):
                head = blk.rstrip()[: m.start()].rstrip()
                bold = "**" + m.group(1) + "**"
                parts[i] = head + "\n\n" + bold
                changes.append(("R6", f"拆出粘在段尾的「{m.group(1)}」并加粗",
                                (head[-40:] if head else "") + " ⏎ " + bold))

        # 再逐块处理：标签本身加粗 + 小节内每个因子名（中+英）与冒号加粗
        i = 0
        in_section = False
        while i < len(parts):
            if i % 2:
                i += 1
                continue
            raw = parts[i]
            if not raw.strip():
                i += 1
                continue
            lines = raw.split("\n")
            touched = False
            for k, ln in enumerate(lines):
                t = ln.strip()
                if not t:
                    continue
                if FACTOR_LABEL.match(t):
                    if not t.startswith("**"):
                        lines[k] = "**" + t.strip("*") + "**"
                        changes.append(("R6", t, lines[k]))
                    in_section = True
                    touched = True
                    continue
                if HEADING.match(t) or (in_section and BARE_SECTION.match(t) and "：" not in t):
                    in_section = False
                    continue
                if in_section and len(t) >= 6:
                    # 已经写成 `**名字：**正文`（不成立的 Markdown）→ 改写成内联 HTML
                    mb = BROKEN_FACTOR_BOLD.match(t)
                    if mb and "<strong>" not in t:
                        lines[k] = bold_emph(mb.group(1)) + t[mb.end():]
                        changes.append(("R6", t[:60], lines[k][:60]))
                        touched = True
                        continue
                    if t.startswith("<strong>") or t.startswith("**"):
                        continue
                    m = FACTOR_HEAD.match(t)
                    if m:
                        head, en, colon = m.group(1), m.group(2) or "", m.group(3)
                        rest = t[m.end():]
                        if rest:
                            lines[k] = bold_emph(f"{head}{en}{colon}") + rest
                            changes.append(("R6", t[:60], lines[k][:60]))
                            touched = True
            if touched:
                parts[i] = "\n".join(lines)
            i += 2

    # ---------- R1 合并无谓换行 ----------
    if "R1" in rules:
        i = 0
        while i < len(parts) - 2:
            a, b = parts[i], parts[i + 2]
            if a.strip() and b.strip():
                ok, why = can_merge(a, b)
                if ok:
                    new = join_pair(a, b)
                    changes.append(("R1", ("[%s] …%s」+「%s…" % (why, a.rstrip()[-20:], b.lstrip()[:20]))[:80],
                                    ("…" + new[-56:])[:80]))
                    parts[i], parts[i + 1], parts[i + 2] = new, "", ""
                    continue                 # 继续尝试与下一块合并（三段以上的折行）
            i += 2

    # ---------- R4 类型数字（标题行自动改；其余只进报告等人工确认） ----------
    if "R4" in rules:
        out = []
        for blk in parts:
            if not blk.strip() or FENCE in blk or blk.lstrip().startswith("<"):
                out.append(blk)
                continue
            lines = blk.split("\n")
            for k, ln in enumerate(lines):
                new, why = fix_type_digits(ln)
                if not why:
                    continue
                if ln.lstrip().startswith("#"):
                    changes.append(("R4", ln.strip()[:64] + "  →  " + why, new.strip()[:64]))
                    lines[k] = new
                else:
                    changes.append(("R4", ln.strip()[:64] + "  →  " + why,
                                    "（非标题行，未自动改，人工确认）"))
            out.append("\n".join(lines))
        parts = out

    text = "".join(parts)
    # R3b / R8 会把开头清空 → 去掉多余前导空行
    if "R3" in rules or "R8" in rules:
        text = text.lstrip("\n")
    return text, changes


def main() -> None:
    ap = argparse.ArgumentParser(description="文本清洗（默认 dry-run）")
    ap.add_argument("--book", default="", help="只处理某个顶层分类")
    ap.add_argument("--rules", default=",".join(ALL_RULES))
    ap.add_argument("--write", action="store_true", help="真正写盘（默认只出报告）")
    ap.add_argument("--samples", type=int, default=3, help="报告里每书每规则样例条数")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    rules = tuple(r.strip().upper() for r in args.rules.split(",") if r.strip())
    bad = [r for r in rules if r not in ALL_RULES]
    if bad:
        C.die(f"未知规则：{bad}（可选 {ALL_RULES}）")

    root = C.CONTENT_DIR
    targets = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("_"))
    if args.book:
        # 2026-10-29 第六十四轮：民间扩展组的书物理放在 content/民间扩展/<书名>/ 下
        # （奇物大收集先例），顶层 iterdir 匹配不到 —— 改成按目录名全库匹配。
        targets = sorted(p for p in root.rglob(args.book)
                         if p.is_dir() and not any(part.startswith("_") for part in p.parts))
        if not targets:
            C.die(f"找不到分类：{args.book}")

    # 词表：全库出现过的英文词（≥4 字母），用于 R2 判定
    vocab: set[str] = set()
    if "R2" in rules:
        for f in root.rglob("*.md"):
            for w in re.findall(r"[A-Za-z]{4,}", f.read_text(encoding="utf-8")):
                vocab.add(w.lower())
        print(f"词表：{len(vocab)} 个英文词")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = C.ROOT / "work" / "backups" / f"textfix-{stamp}"
    counts: Counter = Counter()
    per_book: dict[str, Counter] = defaultdict(Counter)
    samples: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    titles_changed: list[str] = []
    touched: list[str] = []
    n_files = n_changed = 0

    for book in targets:
        for f in sorted(book.rglob("*.md")):
            text = f.read_text(encoding="utf-8")
            meta, body = C.parse_front_matter(text)
            if not meta:
                continue
            meta = C.normalize_fm(meta)
            n_files += 1
            old_title = str(meta.get("title") or "")
            new_body, changes = process_body(body, rules, vocab, meta)
            if not changes:
                continue
            n_changed += 1
            for rule, before, after in changes:
                counts[rule] += 1
                per_book[book.name][rule] += 1
                bucket = samples[book.name][rule]
                if len(bucket) < args.samples:
                    bucket.append(f"{f.name} · {before}  ⇒  {after}")
            if args.write:
                rel = f.relative_to(C.ROOT)
                dst = backup_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dst)
                # ⚠️ 一律走 common 的 YAML 往返：R3b 会改 title，
                #    自己拼 front matter 会丢 source 这类嵌套块（2026-09-23 踩过）。
                C.write_text(f, C.dump_front_matter(meta, new_body))
                touched.append(str(rel))
                if str(meta.get("title")) != old_title:
                    titles_changed.append(f"{rel}：{old_title} → {meta['title']}")

    # ---------------- 报告 ----------------
    out = [f"# 文本清洗报告（{'已写盘' if args.write else 'DRY-RUN'}）", ""]
    out.append(f"- 扫描 {n_files} 条，命中 {n_changed} 条")
    out.append("- 规则：R1 合并无谓换行 / R2 软连字符 / R3 标题中英同行 / R4 类型数字"
               " / R5 空格清洗 / R6 优劣因子加粗")
    out.append("")
    all_rules = list(rules) + [r for r in sorted(counts) if r not in rules]
    out.append("| 规则 | 改动处数 | " + " | ".join(b.name for b in targets) + " |")
    out.append("|---|---|" + "---|" * len(targets))
    for r in all_rules:
        row = [str(per_book[b.name].get(r, 0)) if per_book[b.name].get(r, 0) else "·" for b in targets]
        out.append(f"| {r} | **{counts.get(r, 0)}** | " + " | ".join(row) + " |")
    out.append("")
    for r in all_rules:
        out.append(f"## {r} —— {counts.get(r, 0)} 处")
        out.append("")
        for b in targets:
            for s in samples[b.name].get(r, []):
                out.append(f"- {s}")
        out.append("")
    if titles_changed:
        out.append(f"## R3b 改写了 title 的条目（{len(titles_changed)} 条）\n")
        for t in titles_changed[:80]:
            out.append(f"- {t}")
        out.append("")
    if args.write:
        out.append(f"## 备份\n\n{backup_dir.relative_to(C.ROOT)}（{len(touched)} 个文件）")
    dst = Path(args.out) if args.out else (C.REPORT_DIR / ("textfix.md" if args.write else "textfix-dry.md"))
    dst.write_text("\n".join(out), encoding="utf-8")

    print(f"扫描 {n_files} 条，命中 {n_changed} 条；报告 {dst}")
    for r in rules:
        print(f"  {r} {counts.get(r, 0):>6} 处")
    if args.write:
        print(f"备份：{backup_dir}")
    else:
        print("（dry-run，未写盘；加 --write 执行）")


if __name__ == "__main__":
    main()
