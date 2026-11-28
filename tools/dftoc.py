#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
《地城奇幻》丛书（8 个分册）骨架生成 —— PDF 书签直接目标坐标 → 站点条目

与《怪诞》(weirdtoc.py)、《猎魔人》(hunternet_toc.py) 的差别：

  · 命名目标是 WPS 自动生成的 `wl0`/`wl1`/`wl10`…（`doc.resolve_names()` 能出东西，
    但**不是**基本集那种 `<文件>.indd:<锚点原文>:<编号>`）→ **book_skeleton.py 不可用**。
  · 但书签 `dest` 都是**直接目标**：`{'kind':1,'page':n,'to':Point(x,y)}`，带精确坐标。
    → 走「标题反查合成锚点（失败退回 dest 坐标）」这条路，同 weirdtoc。
  · 8 本**共用一个顶层分类** + 每本一个子文件夹（`地城奇幻/1 冒险者` …），
    所以建树要带 folder 层，比 weirdtoc 多一层。

⚠️ 三本不能自动跑：忍者（书签全平铺）、龙（0 书签且标题与正文同字号）、
   恶魔（docx）。它们走本节末尾的人工骨架。

用法：
  $PY tools\\dftoc.py --list                  # 列出 8 本与各自参数
  $PY tools\\dftoc.py --book 1                # 预演单本
  $PY tools\\dftoc.py --auto --dry-run        # 预演 5 本自动本
  $PY tools\\dftoc.py --auto --write          # 写施工图 + content/ 骨架
  $PY tools\\dftoc.py --emit-outline          # 打印三本人工骨架表（不写盘）
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C          # noqa: E402
import hunternet_toc as H   # noqa: E402  复用 norm / locate_title / 层级与页域逻辑

# ---------------------------------------------------------------- 配置

PDF_DIR = C.ROOT / "文本" / "GURPS地城奇幻"
ROOT_CATEGORY = "地城奇幻"


def book_root(book: dict) -> str:
    """该书条目的顶层分类（默认地城奇幻；独立成书可覆盖，如恐怖）。"""
    return book.get("root", ROOT_CATEGORY)


def book_pdf(book: dict) -> Path:
    r"""该书源文件路径（默认在 文本\GURPS地城奇幻\ 下；独立成书用 pdf_dir 覆盖）。"""
    base = C.ROOT / book["pdf_dir"] if book.get("pdf_dir") else PDF_DIR
    return base / book["file"]


def book_plan(book: dict) -> str:
    """施工图文件名（默认 df-plan-<key>.json）。"""
    return book.get("plan") or f"df-plan-{book['key']}.json"


def book_dir(book: dict) -> Path:
    """该书 content 目录（folder 为空串 = 独立成书，条目直接挂在顶层分类下）。"""
    parts = [p for p in (book_root(book), book.get("folder") or "") if p]
    return C.CONTENT_DIR.joinpath(*[C.safe_filename(p) for p in parts])

# 每本：key（也是施工图后缀）/ id 前缀 / 子文件夹名 / 源文件 / 要删的书名节点
#       / 版心与字号阈值（实测值，不用自动探测）
#
# ⚠️ head_size 一律 13.0：实测所有本的档位是 10.4|10.6 → 11.1|12.0 → 14.0/14.1/15.0/15.9，
#    13.0 正好落在中间那道空档。**不能**用 weirdtoc.detect_sizes 的「≥10% 才算正文档」
#    规则——盟友的 12.0 只占 2.4%、忍者的 12.0+11.1 只占 4.6%，会被误判成标题。
BOOKS: list[dict] = [
    {"key": "1", "prefix": "DF1", "folder": "1 冒险者", "file": "GURPS地城奇幻1：冒险者.pdf",
     "nodes": ("GURPS", "地城奇幻:冒险者"),
     "content_bottom": 779, "body_size": 10.4, "head_size": 13.0,
     "split_tail_headings": True},
    {"key": "2", "prefix": "DF2", "folder": "2 地城", "file": "GURPS地城奇幻2：地城.pdf",
     "nodes": ("GURPS地城奇幻2", "地城"),
     "content_bottom": 779, "body_size": 10.6, "head_size": 13.0},
    {"key": "3", "prefix": "DF3", "folder": "3 下一级", "file": "GURPS地城奇幻3：下一级.pdf",
     "nodes": ("GURPS地城奇幻3：下一级",),
     "content_bottom": 779, "body_size": 10.4, "head_size": 13.0},
    {"key": "5", "prefix": "DF5", "folder": "5 盟友", "file": "GURPS地城奇幻5：盟友.pdf",
     "nodes": ("地城奇幻5 盟友",),
     "content_bottom": 770, "body_size": 10.4, "head_size": 13.0,
     "split_tail_headings": True},
    {"key": "19", "prefix": "DF19", "folder": "19 咒语魔法", "file": "GURPS地城奇幻19：咒语魔法.pdf",
     "nodes": ("地城奇幻19", "咒语魔法", "INCANTATION MAGIC"),
     "content_bottom": 780, "body_size": 11.1, "head_size": 13.0},
]

# 忍者：书签全平铺在 L1，但内容有清楚的章/节层次 → 用**位置对齐的层级表**
# （按序号定层级，不用标题匹配，避开「忍者工具」「忍者滤镜」等同名歧义）
NINJA = {
    "key": "12", "prefix": "DF12", "folder": "12 忍者",
    "file": "Gurps4E-地城奇幻12-忍者.pdf",
    "content_bottom": 799, "body_size": 10.4, "head_size": 13.0,
    "levels": [1, 2, 2, 1, 2, 2, 3, 3, 3, 3,
               3, 3, 3, 3, 3, 3, 3, 3, 3, 3,
               3, 3, 3, 2, 3, 2, 3, 2, 3, 3,
               3, 3, 3, 2, 3, 1, 2, 3, 3, 2,
               2, 2, 2, 2, 3, 4, 4, 4, 4, 2] + [3] * 17,
    # 书签漏掉的两个真标题（字号 14.1pt，是货真价实的小节）——
    # 不补的话它们只能当正文内小标题埋在别人底下。按 (页, y) 归并回去。
    "inserts": [
        (1, 748.9, 2, "忍者氏族NINJA CLAN"),
        (5, 312.1, 3, "忍者能力表NINJA ABILITY TABLE"),
    ],
}

# ------------------------------------------------------------------
# 龙：**0 书签**，而且标题与正文**同字号**（都是 10.4）——
#      字号逻辑完全失效，也不好走 fill_from_pdf 的标题识别。
#      好在这本书的条目结构简单，人工把 52 条骨架列出来，
#      再按「页 + 整行精确匹配」把 y 坐标找出来喂给锚点，就能照常灌正文。
#      属性行（ST：25 等 9.5pt 三段）会被 fill_from_pdf 当表格捡走。
# ------------------------------------------------------------------
DRAGON = {
    "key": "M4", "prefix": "DFM4", "folder": "怪物4 龙",
    "file": "GURPS地城奇幻-怪兽4-龙.pdf",
    "content_bottom": 779, "body_size": 10.4, "head_size": 13.0,
    "title_raw": True, "cut": "dragon-manual",
    "entries": [
        (1, 2, "第一章——基于年龄的龙"),
        (2, 2, "小型龙"), (2, 3, "中型龙"), (2, 3, "大型龙"), (2, 4, "巨龙"),
        (1, 5, "第二章——龙的吐息"),
        (2, 6, "云吐息"),
        (3, 6, "酸性（Acid）"), (3, 6, "冰霜（Frost）"), (3, 6, "燃烧（Incendiary）"),
        (3, 7, "毒气（Poison-Gas）"), (3, 7, "毒雾（Poison-Mist）"), (3, 7, "火花（Spark）"),
        (3, 7, "蒸汽（Steam）"), (3, 7, "真空（Vacuum）"),
        (2, 8, "边栏：云的问题"),
        (2, 8, "锥形（Cone）"),
        (3, 9, "边栏：锥形吐息的力量"),
        (3, 9, "冷气（Cold）"), (3, 9, "腐蚀（Disintegration）"),
        (3, 10, "火焰（Fire）"), (3, 10, "高热（Heat）"), (3, 10, "冰（Ice）"),
        (3, 10, "闪电（Lightning）"), (3, 10, "魔力（Mana）"), (3, 10, "音波（Sonic）"),
        (1, 10, "第三章——设计你的龙"),
        (2, 10, "敏锐感官"),
        (2, 11, "强大的防御"),
        (3, 11, "伤害除免（DamageReduction）"),
        (2, 11, "边栏：其他的一切"), (2, 11, "特殊抵抗和免疫"),
        (2, 12, "致命的武器"), (2, 12, "更加强壮"), (2, 12, "有害吐息"),
        (2, 13, "边栏：例外证明了规则"), (2, 13, "毒液"), (2, 13, "边栏：龙的气质"),
        (2, 14, "龙魔法"), (2, 14, "很酷的能力"),
        (1, 15, "第四章——龙的行动"),
        (2, 15, "战术"),
        (2, 16, "尺寸"), (2, 16, "飞行"),
        (2, 17, "弱点"), (2, 17, "遭遇设计"),
        (2, 18, "边栏：招架问题"),
        (1, 18, "附录——非同寻常的龙"),
        (2, 18, "乔纳斯兄弟"),
        (2, 20, "毒龙西索克斯"), (2, 21, "三头龙"), (2, 22, "歼灭者"),
    ],
}

# ------------------------------------------------------------------
# 恶魔：docx，672 段**全是 Normal 样式**（没有任何标题样式可用）——
#      靠「短段 + 非列表项 + 非引导句」筛候选，最终由人工定 80 条骨架。
#      正文按**段号**切，2 张表按 XML 保序流转成 Markdown 插在正确位置。
#      ⚠️ 源文件是「粗校版」：正文有重复句与叠字，用户已确认照收不改。
# ------------------------------------------------------------------
DEMON = {
    "key": "M5", "prefix": "DFM5", "folder": "怪物5 恶魔",
    "file": "GURPS地城奇幻：怪物5 恶魔（粗校版）.docx",
    "title_raw": True,
    "unit": "段",
    "notes": "粗校版：正文含未校订的重复句与错字，照原样收录",
    # 表在文档流里的位置由 read_docx_sequence 保序给出，无需配置。
    "entries": [
        (1, 0, "1.如何召唤恶魔"),
        (2, 5, "边栏：有预谋的邪恶"),
        (2, 11, "恶魔的特征"),
        (3, 14, "恶魔是真正邪恶的*"), (3, 20, "恶魔是有魔力的"),
        (3, 25, "恶魔是超现实的"), (3, 30, "边栏：恶魔护身符"),
        (3, 35, "恶魔的思想是怪异的"), (3, 39, "恶魔不是活物"),
        (3, 44, "恶魔是，呃，恶魔*"),
        (2, 50, "基本恶魔类型"),
        # 注：「其他特征：其他值得注意的东西！」(段 56) 一度被当成小节，
        #     但它是 #51-55 那个「属性：…攻击：…防御：…缺陷：…」列表的第 5 项
        #     ——docx 里非粗体、无字号，是正文。留在「基本恶魔类型」的正文里。
        (3, 58, "恶魔生物"),
        (4, 62, "属性"), (4, 67, "攻击"), (4, 70, "防御"), (4, 79, "缺陷"), (4, 82, "其他特性"),
        (3, 86, "实体恶魔"),
        (4, 89, "属性"), (4, 102, "攻击"), (4, 108, "防御"), (4, 114, "缺陷"), (4, 118, "其他特性"),
        (3, 124, "半实体恶魔"),
        (4, 127, "属性"), (4, 135, "攻击"), (4, 140, "防御"), (4, 146, "缺陷"), (4, 151, "其他特性"),
        (3, 161, "虚体恶魔"),
        (3, 169, "边栏：邪恶的细节"),
        (2, 178, "恶魔的攻击"),
        (3, 189, "天生武器"),
        (3, 205, "毒素"),
        (4, 208, "毒液"), (4, 237, "毒云"),
        (3, 247, "接触攻击"),
        (3, 271, "元素攻击"),
        (4, 278, "光环"), (4, 282, "吐息"),
        (3, 297, "固有飞弹"),
        (3, 304, "灌注武器"),
        (3, 313, "元素恶魔"),
        (3, 317, "超凡效应"),
        (4, 320, "恐怖异能"), (4, 333, "黑暗意志"), (4, 341, "地狱英雄"),
        (2, 347, "恶魔的防御"),
        (3, 361, "伤害减免（DR）"), (3, 372, "无敌？"),
        (3, 376, "其他物理保护"), (3, 386, "超自然防御"),
        (2, 394, "恶魔的缺陷"),
        (3, 406, "依赖"), (3, 412, "神罚"), (3, 418, "枯竭"), (3, 422, "畏怖"),
        (3, 428, "脆弱"), (3, 433, "镇服"), (3, 437, "易感"), (3, 442, "易伤"),
        (3, 450, "弱点"), (3, 456, "限制"),
        (2, 463, "一切其他的东西"),
        (3, 467, "异形计划"), (3, 482, "显恶之迹"), (3, 494, "感知"),
        (3, 500, "特殊能力"), (3, 511, "精神问题"), (3, 518, "技能"),
        (2, 525, "恶魔魔法"),
        (1, 541, "2.快速恶魔制作"),
        (2, 544, "千足虫魔Centipedaur"),
        (2, 564, "如何阅读恶魔数据"),
        (2, 579, "恶魔种马Demon Stallion"), (2, 599, "恶魔泥怪Expituum"),
        (2, 619, "地狱火头骨Hellfire Skull"), (2, 637, "莉莉丝Lilithid"),
        (2, 658, "巫魇Zaffeer"),
    ],
}

# ------------------------------------------------------------------
# 恐怖（GURPS Horror 不完全汉化）：独立成书，条目直接挂顶层分类「恐怖」。
# 实测：235 页 / 410 书签（L1=8, L2=28, L3=111, L4=263）全部带精确坐标、
#       单栏、正文 10.4pt（标题 14.1/15.9/22/26.1pt，无 11~12pt 中间档）、
#       无页脚（版心到 y≈768）、中文占比 66.8%。
# L1 书签是光杆「第一章」~「第五章」，真章题在页面上（26.1pt 大字），
#       用 title_map 在**展示层**补上 —— 锚点查找仍用书签原文。
# ------------------------------------------------------------------
HORROR = {
    "key": "H", "prefix": "HB", "folder": "", "root": "恐怖",
    "pdf_dir": "文本", "file": "GURPS-Horror 不完全汉化.pdf",
    "plan": "horror-plan.json",
    "content_bottom": 768, "body_size": 10.4, "head_size": 13.0,
    "title_map": {
        "第一章": "第一章 破布与骸骨杂货店",
        "第二章": "第二章 暗夜徘徊者",
        "第三章": "第三章 黑暗剧场",
        "第四章": "第四章 不祥之兆，阴云密布",
        "第五章": "第五章 恐怖历险",
        # ---- 会被 strip_english 误剥的：Perk/TL 是要保留的术语（用户定的规则），
        #      另有两条是「中文句末标点跟着英文一起被吃掉」的修复。
        "新Perk NEW PERK": "新Perk",
        "军械修造/TL† Armoury/TL†": "军械修造/TL",
        "时事/TL† Current Affairs/TL†": "时事/TL",
        "电子操作/TL† Electronics Operation/TL†": "电子操作/TL",
        "危险品处理/TL† Hazardous Materials/TL†": "危险品处理/TL",
        "摄影/TL† Photography/TL†": "摄影/TL",
        "医师/TL† Physician/TL†": "医师/TL",
        "通灵板（TL5） Talking Board  (TL5)": "通灵板（TL5）",
        "基尔良摄像机（TL6） Kirlian Camera  (TL6)": "基尔良摄像机（TL6）",
        "通灵电话（TL6） Necrophone  (TL6)": "通灵电话（TL6）",
        "“振作起来，伙计！” “Snap Out Of It, Man!”": "“振作起来，伙计！”",
        "谁威胁到了谁？ Who Threatens Whom?": "谁威胁到了谁？",
    },
}

# ------------------------------------------------------------------ 《魔法》
#
# 源：文本/GURPS魔法.pdf，378 页，Word 2019 导出，单栏，中文 72%，**0 图片**，无页脚。
# 书签**只有 28 条 L1（章）**、无 L2/L3、无命名目标 → 层级必须靠字号重建（mode="font"）。
# 字号实测：26pt=章 / 18pt=法术名·大节(985) / 16pt=小节(163) / 14pt=炼金药剂名(74) / 12pt=正文。
# 版心 y 73.8–754.5（span 底 766.5），正文 x0=90（续行）/114（段首缩进）。
# 法术名是中英混排（「净化空气Purify Air」）→ 展示按站规剥英文，原名存 tags。
MAGIC = {
    "key": "MG", "prefix": "MG", "folder": "", "root": "魔法",
    "pdf_dir": "文本", "file": "GURPS魔法.pdf",
    "plan": "magic-plan.json",
    "mode": "font",
    "font_levels": [(17.0, 2), (15.0, 3), (13.0, 4)],
    "font_max": 19.0,               # 26pt 是章 → 已由书签提供，字号识别跳过
    "content_bottom": 770, "body_size": 12.0, "head_size": 13.0,
    "en_tags": True,
    # Word 导出的单栏版面：块尾会带上「下一条目标题」，必须让 fill_from_pdf
    # 把非前导的大字号行也当标题切出来，否则每条都拿到上一条的正文（详见开关注释）。
    "split_tail_headings": True,
}

# ------------------------------------------------------------------ 《灵能科技》
#
# 源：文本/GURPS 灵能科技.pdf，64 页，Word 2016 导出，单栏，0 图片，中文 71.5%。
# 书签 55 条（L1×5 / L2×10 / L3×40）全带精确坐标 → 走标准归一化流程。
# 字号：正文 10.6 / 标题 14·16 / 12pt 是中间档（542 字，head_size 13.0 正好排除）。
# 版心到 y≈767（无页脚）。
PSYTECH = {
    "key": "PY", "prefix": "PY", "folder": "", "root": "灵能科技",
    "pdf_dir": "文本", "file": "GURPS 灵能科技.pdf",
    "plan": "psytech-plan.json",
    "content_bottom": 768, "body_size": 10.6, "head_size": 13.0,
}

# ------------------------------------------------------------------ 《神恩》
#
# 源：文本/GURPS 神恩(书签版).pdf，21 页，WPS 导出，单栏（版心 x0=80），0 图片。
# 书签 61 条（L1×4 / L2×22 / L3×35）全带精确坐标。
# 字号：正文 10.4 / 标题 14.1·18·22 / 12pt 中间档 868 字。
# ⚠️ 有页脚（书名+页码，如「神恩9」在 y≈760），版心到 y≈762 —— content_bottom 取 765，
#    页脚那一行是否残留要看抽查结果。
DIVINE = {
    "key": "DV", "prefix": "DV", "folder": "", "root": "神恩",
    "pdf_dir": "文本", "file": "GURPS 神恩(书签版).pdf",
    "plan": "divine-plan.json",
    "content_bottom": 765, "body_size": 10.4, "head_size": 13.0,
}

# ------------------------------------------------------------------ 《火炮法术》
#
# 源：文本/GURPS火炮法术.pdf，82 页，WPS 导出，单栏，0 图片。
# **0 书签**，而且标题与正文**同字号（15.9pt）同粗细（无加粗）** —— 字号和粗体全失效，
# 唯一信号是**字体**：黑体 SimHei=大节(3) / 楷体 KaiTi=学派(30) / 仿宋+难度标记=法术(49)。
# → 走 mode="font_name"（见 levels_by_font_name）。
ARTILLERY = {
    "key": "AR", "prefix": "AR", "folder": "", "root": "火炮法术",
    "pdf_dir": "文本", "file": "GURPS火炮法术.pdf",
    "plan": "artillery-plan.json",
    "mode": "font_name",
    "font_levels": [("SimHei", 1), ("KaiTi", 2)],
    # 法术名：仿宋正文里以「（非常困难）」这类难度标记收尾的短行
    "spell_re": r"^.{2,22}[（(](?:非常困难|困难|极易|容易|普通)[）)]$",
    "content_bottom": 770, "body_size": 15.9, "head_size": 16.0,
}

# ------------------------------------------------------------------ 《大规模战斗》
#
# 源：文本/GURPS大规模战斗+Ver.C.1.0.0.pdf，46 页，**InDesign 16.0** 导出，
# **双栏**（左栏 x0≈60-68、右栏 x0≈313-340），**Letter 版面 612×792**，17 张插图。
# **0 书签**，但字号层次干净：36pt=章(23) / 24pt=节(62) → mode="font"。
# ⚠️ 每页页脚是 **30pt 的章节名**（Elements And Forces）+ 16pt 页码，
#    都落在 y≈748-783 —— 必须靠 content_bottom 过滤掉，否则 30pt 会被当成"节"。
MASSCMB = {
    "key": "MC", "prefix": "MC", "folder": "", "root": "大规模战斗",
    "pdf_dir": "文本", "file": "GURPS大规模战斗+Ver.C.1.0.0.pdf",
    "plan": "masscombat-plan.json",
    "mode": "font",
    # 36pt 既印「第X章」也印大节名，所以字号只给到 L2，章靠 level_overrides 提到 L1
    "font_levels": [(35.0, 2), (20.0, 3)],
    "level_overrides": [(r"^第[一二三四五六七八九十百0-9]+章", 1), (r"^附录", 1)],
    # 页眉角上印着 InDesign 的色板名（「Cyan」26.2pt MyriadPro），字号会误命中 → 只认正文衬线体
    "font_include": ["SourceHanSerifCN"],
    # ⚠️ head_size 要**高于 12pt**：本书 12pt 是表头/列表项（空战(Air)、装甲(Arm)…），
    #    设成 11 会让它们被当标题从表格里切走；标题最低是 24pt，13.0 正好留出空档。
    "content_bottom": 740, "body_size": 10.0, "head_size": 13.0,
}

# ------------------------------------------------------------------ 《武术》
#
# 源：文本/GURPS武术1.04.pdf，398 页 A4，Word 2016 导出，**单栏**，**0 图片**，
#      无页眉无页脚（全文无 9pt 行，y<70 与 y>780 皆空）→ content_bottom 放到 800。
# 书签 **298 条（L1×12 / L2×36 / L3×250）**，`/Names` 为 null（无锚点原文）→
#      走「标题反查合成锚点」，实测命中 **297/297**（删书名节点后）。
#
# ⚠️ 这本**不能**走 mode="font"，反直觉但已实测：书签在 L1/L2/L3 上是**完整的**——
#    26pt(29) / 24pt(143) / 22pt(13) 三个字号档的真标题，书签**漏 0 条**。
#    真正没进书签的是 **14pt 的 495 个技法/技能**（悬挂缩进 x0≈115/120），
#    以及 16pt 的边栏（书签已有 103 条，覆盖完整）。
#    用户 2026-09-22 决定：**14pt 技法不单独成条，留在父条目里当正文小标题**
#    （同《灵能科技》的 129 个条目内小标题）→ 所以走**标准书签分支**即可，
#    最终的 14pt 小标题由 fill_from_pdf 按 head_size=13.0 自动渲染成 `###`。
#
# 版式雷区（渲染 p229/p341/p360 确认）：
#  1. **边栏标题页面上印两次**：框外一行页面级居中 16pt 标题（书签指向它），
#     框内又印一行 16pt 标题 + 英文原名。两行**用词常常不同**——
#     实测 创造新流派/创建新流派、非正规攻击/非正统攻击、“道”VS“术”/“道”与“术”、
#     其他多重动作/其他多重操作 → 去重必须**模糊匹配**，全等式比对会漏。
#  2. 正文左缘：续行 x0=90、段首缩进 x0=111；边栏框内 x0≈95.7（与 90 只差 5.7）。
#  3. p359–364、p366 共 7 页武器表（单页最多 316 行）字号是**正文档 10.6pt**，
#     merge_tiny_table_runs（只认 ≤8.6pt）接不住 → 这 7 页要单独抽查/必要时影印。
#  4. Word 单栏导出 → 块尾会粘下一段的标题 → 必须开 split_tail_headings（同《魔法》）。
WUSHU = {
    "key": "MA", "prefix": "MA", "folder": "", "root": "武术",
    "pdf_dir": "文本", "file": "GURPS武术1.04.pdf",
    "plan": "wushu-plan.json",
    # ⚠️ **不删书名节点**：p1 是封面（「GURPS 武术 / 翻译版 / 翻译：76 号」），
    #    删掉的话这一页就成了无人认领的空白页、译者署名也丢了。
    #    《神恩》DV01-GURPS神恩 / 《灵能科技》PY01-GURPS 灵能科技 都是保留的，保持一致。
    # 书签漏掉的**真标题**（(页, y, 层级, 标题)）：p139 的边栏只有页面级标题、
    # 书签里没有。它是 16pt 居中标题，货真价实，故补成 L3（同章其余边栏的层级）。
    "inserts": [
        (139, 579.4, 3, "边栏：基本攻击"),
    ],
    "content_bottom": 800, "body_size": 10.6, "head_size": 13.0,
    "split_tail_headings": True,
    # **单栏书**：栏位探测会把「居中大标题 + 英文原名」（简介/INTRODUCTION/出版历史）
    # 聚成一个 ≥3 成员的簇、当成"第二栏"，于是标题被排到自己正文后面、
    # 每条内容的开头落进上一条（实测前两条整体串位一格）。置 true 强制单栏。
    "single_column": True,
    # **边栏标题印两遍**：框外一行页面级 16pt 标题、框内又印一行（常与英文原名粘在一起），
    # 两行用词常只差一个字（创造/创建、正规/正统）。不丢的话框内那行会被
    # assign_by_anchor 的 stop 规则当成"下一个标题"，边栏条目只剩 10~16 字、
    # 箱内正文全被上一条吞掉。置 true 用编辑距离判重、丢掉第二份。
    "dedupe_dup_headings": True,
    # 封面页（p1）只有「GURPS 武术/翻译版/翻译：76 号」三行短标题，默认判据会把它
    # 当成"整页表单"影印、还配一句错提示。置 true 让标题行也算"这页有文字"。
    "shots_count_headings": True,
    # 章节边界只认**真正的章**（category 含 1 个斜杠的封面页），不再让
    # 文件夹级封面页（角色模板 / 伤害和恢复 / 比赛类型…）封顶。
    # 否则「文件夹首页上的续排正文」没有正文节接得住，会被章封面整段捞走。
    "cap_depths": [1],
    # 封面页（node_page）与正文节**同池竞争**（见 fill_from_pdf.COVERS_IN_POOL）。
    # 不开的话，「文件夹首页上的上一节续排正文」既被 cap 卡掉、又轮不到封面页 →
    # 会掉给**章封面**（实测第四章章封面混进「宗教比武」「司法决斗」等比武竞赛的内容；
    # p42 上「边栏：作为PC开始学习」的箱内正文也被章封面吃掉）。
    "covers_in_pool": True,
    # 锚点合成时**优先取最短的命中**（= 真标题）。书签标题是短词时（「武器」），
    # 同页可能有恰好以它开头的正文段（p338 边栏箱内正文首句「武器不是在真空中进化的…」），
    # 按"最靠上"会挑中正文段 → 该边栏整段箱内正文被「武器」条目吃掉。
    "anchor_prefer_heading": True,
}

# ============================================================================
# 第六轮：三本新扩展（2026-09-23）
# ============================================================================

# ------------------------------------------------------------------ 《仪式路径魔法》
#
# 源：文本/GURPS仪式路径魔法ver1.10.pdf，115 页 A4，Acrobat PDFMaker 20（Word）导出，
#     单栏，0 图片，**真实文本层**（96044 字符 / 835 字符每页）。
# 书签 217 条（L1×6 / L2×106 / L3×59 / L4×46）**全部带精确坐标**（dest kind 全 = 1），
#   但 /Names 为空（resolve_names() = 0）→ 没有锚点原文，走「标题反查合成锚点」。
#   书签里**没有书名节点**（22pt「仪式路径魔法」不在书签里）→ 不需要 nodes。
#   字号三档书签漏 0 条 → 走默认书签分支，**不需要 mode="font"**。
# 字号：12pt 正文(98.66%) / 14pt 节(左对齐 x0=118.1) / 16pt 大节(居中) / 22pt 书名+章(居中)。
# ⚠️ 22pt/16pt 是**居中**的（x0 落在 130~270），与正文 88.9/112.9 差得远 →
#    前 40 页里有 7 页出现 >60pt 的横向空档，栏位探测会把它当成「第二栏」，
#    标题就会被排到自己正文后面（《武术》同款坑）→ 必须 single_column。
# 版心：无页脚，正文排到 y≈751 → content_bottom 765。
RITUALPATH = {
    "key": "RP", "prefix": "RP", "folder": "", "root": "仪式路径魔法",
    "pdf_dir": "文本", "file": "GURPS仪式路径魔法ver1.10.pdf",
    "plan": "ritualpath-plan.json",
    "content_bottom": 765, "body_size": 12.0, "head_size": 13.0,
    "single_column": True,        # 居中 22pt/16pt 标题会污染 x0 栏位聚类
    "split_tail_headings": True,  # Word 单栏导出，块尾会粘下一条标题（同《魔法》）
}

# ------------------------------------------------------------------ 《元科技》
#
# 源：文本/GURPS元科技.pdf，46 页 A4，Microsoft Word 2019 导出，0 图片，
#     **真实文本层**（58815 字符 / 1278 字符每页）。
# 书签 70 条（L1×3 / L2×44 / L3×23）全带坐标；/Names 为空 → 标题反查（实测锚点 68/70，
#   未命中的 2 条是「物品普及性的缩放成本」「Perks」，预演时再看要不要补 inserts）。
# 字号：12pt 正文(94.70%) / 14pt **表格标题 + 索引行** / 16pt 小节(左对齐 x0=90~95.4) /
#       22pt 大节 / 26pt 章 + p1「引言」。
# ⚠️ 14pt 比书签「多」的 54 条**全是**「名字 ＋ 见PBxx」的索引行与表格标题，
#    按用户给《武术》定的口径（粒度偏粗）**不单独成条**，留作正文小标题 —— 不要补。
# ⚠️ 26pt 的「引言」不在书签里、也属封面页性质，不成条。
# ⚠️ **表格页会被聚成 4 个假栏**：p6 的 SM 尺寸表 x0 = 90/201.8/279.8/378.9 →
#    按栏排序会把表格行整体打乱 → 必须 single_column。
# 版心：无页脚，正文排到 y≈755 → content_bottom 765。
METATECH = {
    "key": "MT", "prefix": "MT", "folder": "", "root": "元科技",
    "pdf_dir": "文本", "file": "GURPS元科技.pdf",
    "plan": "metatech-plan.json",
    "content_bottom": 765, "body_size": 12.0, "head_size": 13.0,
    "single_column": True,        # p6 的 SM 尺寸表被聚成 4 个假栏
    "split_tail_headings": True,
}

# ------------------------------------------------------------------ 《天生武器》
#
# 源：文本/GURPS天生武器.pdf，**4 页** A4，Microsoft Word 2019 导出，0 图片，
#     **真实文本层**（5636 字符 / 1409 字符每页），**0 书签**，**真双栏**
#     （左右栏同一 y 成对出现，如 p1 y=168.0 同时有 x=111.0 与 x=308.3）。
# 字号：18pt 篇名「天生武器」(p1 居中) / 14pt 大节×2（特殊情况、范例能力）/
#       12pt **一个字号两种用途**：4 行非粗体**引文**（罗根：…／——《金刚狼2》）＋
#            4 行粗体**真小节标题**（天生武器 / 天生武器和近战部位 / 天生武器与技能 / 天生还是固有?）/
#       10.6pt 正文(96.37%，里面还有同字号粗体小标题：特殊增强因子 / 特殊限制因子 / 价值多样) /
#       9.0pt 署名 + 脚注 / 7.6pt 免责声明。
# ⚠️ 纯字号判据必然误伤一边（12pt 混用）→ 改用**粗体**分辨：
#    `font_include` 是字体名子串白名单，引文是 DengXian、真标题是 DengXian-Bold，
#    用 ["Bold"] 精确滤出 7 个真标题；10.6pt 的粗体小标题被 font_levels 的 11.0 下限挡住。
# ⚠️ **不要走 entries / cut:"dragon-manual"**：
#    `read_pdf_lines()` 按 (y,x) 排序**不分栏**，本书左右栏 y 完全相同 → 正文逐行交错绞碎；
#    而且 p1 有两个都叫「天生武器」的标题（18pt 篇名 + 12pt 小节），
#    `locate_exact()` 用 next(...) 取第一个精确匹配 → 第一条空、第二条吞掉整本，**且不报错**。
# ⚠️ 作者/译者署名与免责声明在 p1，按新规矩归**封面页**，灌完正文后从首条正文里剔掉。
NATURALWEAPON = {
    "key": "NW", "prefix": "NW", "folder": "", "root": "天生武器",
    "pdf_dir": "文本", "file": "GURPS天生武器.pdf",
    "plan": "naturalweapon-plan.json",
    "mode": "font",
    # 层级用**全部 L2 顶层 + L3 子级**的形态，**刻意不产出 L1**：
    #   18pt 篇名「天生武器」= 书名（= 分类名），让它成条会在目录里多出一层
    #   `天生武器 › 天生武器`（用户 2026-09-23 明确反对这种无意义套娃）→ 用 font_max 跳掉；
    #   12pt 粗体「天生武器」（优势本体）本来该跟 14pt 平级，
    #   所以 17.0 那道阈值也给 2 级 —— 它排在「特殊情况」之前、无子级 → 直接挂顶层分类。
    # font_levels: 18pt 被 font_max 挡掉；14pt（特殊情况/范例能力）→ 2；12pt 粗体 → 3。
    "font_levels": [(17.0, 2), (13.0, 2), (11.0, 3)],
    "font_include": ["Bold"],     # 排除 12pt 非粗体引文（DengXian vs DengXian-Bold）
    "font_max": 17.0,             # 跳过 18pt 篇名（= 书名，不该成条）
    "content_bottom": 765, "body_size": 10.6, "head_size": 13.0,
    "shots_count_headings": True,  # p1 只有标题行，别被当成「整页影印」
}

# ------------------------------------------------------------------ 《4 版杂志》7 篇 PDF
#
# 源：文本/杂志/*.pdf，13 个文件里的 7 个 PDF（另有 4 txt 走 sptoc.py、2 docx 走 process_demon）。
# 共同画像（7 本实测一致）：**WPS 文字导出、0 书签、resolve_names() 空、单栏**（正文 x0 只有
#     90/111 两簇）、全文 FangSong 仿宋、**无页眉无页脚**（正文最深 y1≈758）、0 图片、无巨型表。
# 字号五档：22pt 篇名 / 15.9（个别书 18.0）大节 / 14.1 节 / **12.0 优势·技法名** / 10.4 正文。
#     （地城圣徒另有 4 行 9.9pt「最低反应：…」，低于正文档，灌正文时不会成标题。）
# ⚠️ 只能走 `mode="font"` 字号建骨架（0 书签，默认书签分支用不了）。
# ⚠️ 12pt **各自成条**（L4）——用户 2026-09-24 拍板；所以 `head_size` 必须压到 11.3，
#     卡在 10.4 正文与 12.0 条目名之间，`fill_from_pdf` 才会把 12pt 行渲染成 `###`
#     （先例规律 = 卡在正文档与条目名档之间：《魔法》13.0 配 14pt、《火炮法术》16.0 配 15.9）。
# ⚠️ 22pt 篇名 = 分类名，**不产出 L1**（同《天生武器》，防 `杂志X › 杂志X` 套娃）→ `font_max` 跳掉；
#     它在 `fill_from_pdf` 里是 `head`（BIG_SIZE=26 是硬编码），会落进 p1 所属条目渲染 `###`，不丢内容。
# ⚠️ 7 本统开 `single_column`：气巫术 p4/p13 的多列表格 x0 达 145-427，不开会聚出假栏
#     （《元科技》p6 同款）；纯 90/111 两簇的书开着也不改变行为（21 < 聚类容差 26，本就同簇）。
# ⚠️ `split_tail_headings` 必开：WPS 导出 = Word 同款块尾粘标题（魔法/武术/元科技先例）。
# ⚠️ 施工图必须带 `single_column`，否则 `audit_text.py` 的顺序指标会像《灵能科技》那样虚高。
MAG_PDF_COMMON = {
    "folder": "", "pdf_dir": "文本/杂志",
    "mode": "font",
    "font_levels": [(15.0, 2), (13.0, 3), (11.0, 4)],
    "font_max": 19.0,                 # 22pt 篇名（= 分类名）不成条
    "content_bottom": 765, "body_size": 10.4, "head_size": 11.3,
    "single_column": True, "split_tail_headings": True,
    "en_tags": True, "shots_count_headings": True,
    # 标题清尾 + 剔纯英文假条目（见 _mag_title_cleanup 的注释）
    "mag_title_cleanup": True,
}


def _mag(key: str, root: str, file: str) -> dict:
    """7 本杂志 PDF 的配置只有 key/prefix/root/file 不同，其余共用 MAG_PDF_COMMON。"""
    d = dict(MAG_PDF_COMMON)
    d.update({"key": key, "prefix": key, "root": root, "file": file,
              "plan": f"mag-{key.lower()}-plan.json"})
    return d


MAG_PDFS = [
    _mag("ZDS",  "杂志3-36 地城圣徒",            "GURPS杂志3-36 地城圣徒.pdf"),
    _mag("ZZG",  "杂志3-36 力量提升：灌注",      "杂志3-36 力量提升：灌注.pdf"),
    _mag("ZST",  "杂志3-50 圣徒力量提升",        "杂志3-50 圣徒力量提升.pdf"),
    _mag("ZMK",  "杂志3-60 秘法骑士力量提升",    "GURPS杂志3-60 秘法骑士力量提升.pdf"),
    _mag("ZHXJ", "杂志3-83 清晰记忆 关于HT的改动", "GURPS杂志3-83 清晰记忆 关于HT的改动.pdf"),
    _mag("ZQ",   "杂志3-105 气巫术",             "GURPS杂志3-105 气巫术.pdf"),
    _mag("ZC",   "杂志3-105 超级巫术",           "GURPS杂志3-105 超级巫术.pdf"),
]

# ------------------------------------------------------------------ 《太空船》
#
# 源：文本/太空船/，2026-09-28 入库。多册共用顶层分类（同地城奇幻，folder 分册）。
# 版式：WPS / Word 导出、**单栏**、书签齐全且全部带 dest 坐标（119/104/78/47/5/5 条）
# → 走**默认书签分支**（normalize 删书名节点 + synth_anchors 标题反查）。
#
# ⚠️ 主书底本取舍（三版书签结构完全一致，段落级重合 99%）：
#     「GURPS太空船1最新勘误版.pdf」为底本 —— 引擎数值是勘误后的（聚变炬 TL9 0.02G、
#     高推力 ×2/½ΔV、流线型飞行器表 1G 起），与官方勘误一致；
#     99 页旧版（WPS，仅 9% 段落重合）与「太空船修订」版（未勘误数值）**不入库**。
# ⚠️ 「太空船2-8新系统.pdf」只取其太空船7 部分（p3-28）：p1-2 的太空船4 部分
#     （机械腿/新设计特征）与《太空船4》docx 第三章同内容不同译（0 重合），取 docx4
#     （更全，含建造小型太空器与导弹设计）→ skip_titles 整棵剔除。
# ⚠️ 「太空船4：太空机甲.txt」跳过：是 docx4 太空机甲节的另一份独立翻译（仅 2 行重合）。
SHIP_COMMON = {
    "root": "太空船", "pdf_dir": "文本/太空船",
    "single_column": True, "split_tail_headings": True,
}

def _ship(key: str, folder: str, file: str, *, nodes=(), body: float = 10.6,
          head: float = 11.3, bottom: float = 768, **extra) -> dict:
    d = dict(SHIP_COMMON)
    d.update({"key": key, "prefix": key, "folder": folder, "file": file,
              "plan": f"ship-{key.lower()}-plan.json",
              "nodes": nodes, "content_bottom": bottom,
              "body_size": body, "head_size": head})
    d.update(extra)
    return d

SHIP_BOOKS = [
    # 主书（简介+四章，105 页 119 书签；五~八章未译）
    _ship("S1", "1 太空船（勘误版）", "GURPS太空船1最新勘误版.pdf",
          nodes=("GURPS太空船", "目录")),
    _ship("S2", "2 贸易", "GURPS 太空船2 .pdf",       # 文件名 .pdf 前有空格
          body=9.0, head=10.5, bottom=790),
    _ship("S3", "3 军舰", "GURPS太空船3：军舰（勉强能看版）.pdf",
          body=9.0, head=10.5, bottom=790),
    # 太空船7 只剩两块：4 页的第三章片段 + 新系统集（skip_titles 剔太空船4 部分）
    _ship("S7A", "7 分歧与超常科技/第三章 生化飞船与太空怪物",
          "GURPS太空船7：分歧与超常科技  第三章：奇幻飞船 生化飞船与太空怪物.pdf",
          nodes=("生化飞船与太空怪物",), bottom=765),
    _ship("S7B", "7 分歧与超常科技/新系统（设计）", "太空船2-8新系统.pdf",
          nodes=("太空船7",), bottom=768,
          skip_titles=("太空船4", "机械腿（TL9）[船体!]", "新设计特征")),
    _ship("SDESIGN", "航天器设计表", "GURPS 航天器设计表.pdf",
          nodes=("GURPS航天器设计表",), body=11.1, bottom=790),
]

# ------------------------------------------------------------------ 《力量提升》
#
# 源：文本/力量提升/，2026-10-05 第二十三轮入库。Power-Ups 系列 5 册**共用顶层分类**
#（用户 2026-10-05 拍板，同太空船/地城奇幻模式，folder 分册）。命名按规范 §1.9 剥「GURPS」。
# 版式：WPS 导出、单栏、**书签齐全**（21/28/68/117/73 条，实测探针 work/probe_powerups.py）
# → 全走默认书签分支（normalize 删书名节点 + synth_anchors 标题反查）。
# ⚠️ 各卷字号不同（实测）：PU2 正文 9.0（条目名 10.4/11.0 中间档、标题 12.0/14.2）；
#     PU7 正文 9.0（边栏 8.5、标题 12.3/13.3）；PU4/PU5/PU8 正文 10.6（标题 14/16）。
#     → body/head 逐卷给；head_size=正文里应渲染 ### 的字号下界。
# ⚠️ 书名页节点（PU4/PU5/PU8 的书名 L1、PU7 的「目录」）用 nodes 剔；
#     PU2 书签直接从「介绍」开始、无书名节点。
PU_COMMON = {
    "root": "力量提升", "pdf_dir": "文本/力量提升",
    "single_column": True, "split_tail_headings": True,
}

def _pu(key: str, folder: str, file: str, *, nodes=(), body: float = 10.6,
        head: float = 13.0, bottom: float = 768, **extra) -> dict:
    d = dict(PU_COMMON)
    d.update({"key": key, "prefix": key, "folder": folder, "file": file,
              "plan": f"pu-{key.lower()}-plan.json",
              "nodes": nodes, "content_bottom": bottom,
              "body_size": body, "head_size": head})
    d.update(extra)
    return d

PU_BOOKS = [
    # 2026-10-08 第二十八轮补录 PU1（用户点名「力量提升1灌注」）；22 页书签 55 条，
    # 标题前导空格（「 灌注技能概述」「 曲线射击」）→ strip_title_spaces 清洗；
    # 正文 10.4pt、节 14.1/15.9pt，页脚无（y>770 空）→ 默认 bottom 768 即可。
    _pu("PU1", "1 灌注", "power-up1 灌注0.01.pdf",
        strip_title_spaces=True, en_tags=True,
        body=10.4, head=13.0),
    # 2026-10-08 第二十九轮补录 PU3（用户点名「力量提升3天赋第一章」）；23 页 0 书签 →
    # mode="font"：36/22pt 书名页由封面承担（nodes 不适用 font 分支，用 font_max 跳掉）；
    # 21.95=章（font_max 20 跳掉，章题「第一章天赋TALENTS」由 pre/章节点承担——实测章在 p2
    # 与引言同级，全收 L2 层）；18=大节 L2、14.1=小节 L3、12=节题 L4；正文 10.4。页脚无。
    _pu("PU3", "3 天赋（第一章）", "力量提升3 天赋 第一章.pdf",
        mode="font",
        font_levels=[(17.0, 2), (13.5, 3), (11.5, 4)],
        font_max=20.0,
        en_tags=True,
        body=10.4, head=13.0),
    _pu("PU2", "2 Perk", "GURPS力量提升2-Perk.pdf",
        # 页脚=16pt 章名+页码 y761-777（实测），777 会把页脚捞进正文流渲染成假标题
        body=9.0, head=11.5, bottom=750),
    _pu("PU4", "4 增强因子", "GURPS力量提升4：增强因子.pdf",
        nodes=("GURPS 力量提升4：增强因子",), bottom=766),
    _pu("PU5", "5 冲动购买", "GURPS力量提升5：冲动购买.pdf",
        nodes=("力量提升5", "冲动购买 IMPULSE BUYS"), bottom=767),
    _pu("PU7", "7 通配技能（完全翻译版）", "GURPS力量提升7：通配技能。完全翻译版.pdf",
        # 页脚=16pt 章名+页码 y747 起（实测）
        nodes=("目录",), body=9.0, head=12.0, bottom=740),
    _pu("PU8", "8 限制因子", "GURPS力量提升8：限制因子.pdf",
        nodes=("GURPS力量提升8：限制因子",), bottom=762),
]

# ------------------------------------------------------------------ 《行星数据记录表》
#
# 源：文本/，2026-10-08 第二十六轮入库。与「太空船/航天器设计表」（SDESIGN）同作者
# （亚伦·阿克曼），是《GURPS 太空》世界设计章（原书 p74-123）的**填写用记录单**，
# 用户拍板独立成顶层（与「太空船」分开）。
# 版式：单栏表单、书签 38 条（2 个书名 L1 + 36 个「步骤N」L2）→ 默认书签分支。
# ⚠️ 两个 L1 书名节点全剔：节点「行星数据记录表」与顶层分类**同名**，留着会
#    产出 `行星数据记录表/行星数据记录表/…` 套娃；剔掉后 36 个步骤成为 L1 直达顶层
#    （同《天生武器》22pt 篇名不产 L1 的口径）。书名页的题字与引言段由首条承接
#    （同 SDESIGN01 先例）。
# ⚠️ 书签里有一条**纯页码引用**的噪声节点「(见第119-121页，另见第87-88页)」
#    （原文折行下半截被做成书签）→ skip_titles 剔掉。
# ⚠️ 正文 10.4pt、步骤标题 14.1pt（MicrosoftYaHei-Bold）→ head_size 卡 12.0。
# ⚠️ 版心高：表单下划线排到 y≈768 → content_bottom 790（同 SDESIGN）。
# ⚠️ 全部 35 条书签标题尾部带「（见第N页…）」出页引用 → strip_ref_paren 剥掉
#    （展示/目录不再带引用；正文里的说明文字照旧保留）。
PDS = {
    "key": "PDS", "prefix": "PDS", "folder": "", "root": "行星数据记录表",
    "pdf_dir": "文本", "file": "GURPS 太空 行星数据记录表.pdf",
    "plan": "pds-plan.json",
    "nodes": ("《GURPS 太空》", "行星数据记录表"),
    "skip_titles": ("(见第119-121页，另见第87-88页)",),
    "content_bottom": 790, "body_size": 10.4, "head_size": 12.0,
    "single_column": True, "split_tail_headings": True,
    "strip_ref_paren": True,
}

# ------------------------------------------------------------------ 《Reborn Rebirth》
#
# 源：文本/日本扩展/，2026-10-08 第二十六轮入库（日本扩展组）。
# 版式：单栏、横排、书签 93 条（L1×61 / L2×29 / L3×3）→ 默认书签分支。
# ⚠️ 书签缺「前言」「Reborn Rebirth 的世界观」两个真标题（p2 起的地基性正文），
#    用 inserts 补（同《武术》p139 边栏先例）。世界观六小节在原书里**与正文同字号
#    （11.1pt）无任何版式信号**，不另立条目，留在「Reborn Rebirth 的世界观」条目内。
# ⚠️ 书名节点「GURPS·Reborn Rebirth」用 nodes 剔（同力量提升口径）；书名页 24pt 题字
#    由首条「前言」承接（同 SDESIGN01 先例）。
# ⚠️ 第一章「快速开始」源件内只有译者注（未翻译和截图）——照录，不做处理。
# ⚠️ 正文 11.1pt、节标题 15.9pt、章标题 18pt、篇标题 24pt → head_size 卡 12.5
#    （正文内 14.1pt 小标题「财富」「级别」等会渲染成 ###）。
REBORN = {
    "key": "RB", "prefix": "RB", "folder": "", "root": "Reborn Rebirth",
    "pdf_dir": "文本/日本扩展", "file": "GURPS·Reborn Rebirth 1.1ver.pdf",
    "plan": "reborn-plan.json",
    "nodes": ("GURPS·Reborn Rebirth",),
    "inserts": [(2, 164.9, 1, "前言"),
                (2, 583.7, 1, "Reborn Rebirth 的世界观")],
    "content_bottom": 790, "body_size": 11.1, "head_size": 12.5,
    "single_column": True,
    "title_map": {"范本舞台/神户＜collage＞": "范本舞台/神户＜collage＞",
                  "范本舞台/神户": "范本舞台/神户＜collage＞"},
}


# ------------------------------------------------------------------ 《神秘猫》
#
# 源：文本/日本扩展/，2026-10-08 第二十六轮入库（日本扩展组）。
# 版式：单栏、书签 126 条（L1×2 / L2×50 / L3×70 / L4×4）→ **人工层级表**（同忍者先例）。
# ⚠️ 书签含 13 条噪声，全部 drop_idx 丢掉（按原始下标）：
#    · idx 0 书名节点「GURPS·神秘猫」；
#    · idx 7~15 是 p14-16「品种决定测试」的 9 道题面（被出版方误做成 L2 书签），
#      它们会把真正的 2-3~2-7 小节（idx 17~24）挤成 L3 之外的同级噪声；
#    · idx 25/26 是 2-7 表内的「1.根据毛色决定/2.经常被取的猫名字」表头（正文小节）；
#    · idx 34「说人话······15CP」是 3-2-3 之后的特征小标题（正文小节，非节）。
#    ⚠️ 不能用 skip_titles：drop_subtrees 的「剔子树」语义会把题面后面更深层级的
#    真小节（2-3~2-7）连带剔掉。
# ⚠️ 敌人区（idx 89~125）原书层级错乱：组标签「A.狗」是 L4 却挂在 L3 之上、
#    具体敌人数值是 L3，与编号序相反 → 层级表按**语义**重排（组标签 L3 / 敌人数值 L4），
#    组内保持书签顺序（见下表：A.狗=3、凶暴的野狗=4…）。
# ⚠️ 正文 11.1pt、节标题 14.1pt、篇名 15.9/22/24pt → head_size 卡 12.5
#    （10.4pt 的表头/示例段不进标题）。
MCAT = {
    "key": "MCAT", "prefix": "MCAT", "folder": "", "root": "神秘猫",
    "pdf_dir": "文本/日本扩展", "file": "GURPS·神秘猫.pdf",
    "plan": "mc-plan.json",
    "drop_idx": [0] + list(range(7, 17)) + [25, 26, 34],
    # 源件漏做的书签（正文里是 14.1/15.9pt 的真标题）→ inserts 补录。
    # 坐标取自实测 span（y=行顶）。E.鸟 与 A.狗 同级（节，L3），其下鹫/鸦/鸡 L4。
    "inserts": [
        (35, 274.1, 4, "3-4-2-2.运动系技能"),
        (36, 520.0, 4, "3-4-2-5.语言系技能"),
        (40, 380.2, 4, "3-4-2-9.战斗系技能"),
        (60, 750.7, 4, "猫钓竿"),
        (67, 732.5, 4, "温柔大型狗"),
        (68, 739.9, 4, "黄鼠狼"),
        (70, 421.1, 4, "马"),
        (70, 596.5, 4, "牛"),
        (71, 73.2, 3, "E.鸟"),
        (71, 104.9, 4, "鹫"),
        (71, 311.3, 4, "鸦"),
        (71, 517.7, 4, "鸡"),
        (73, 731.5, 4, "兽医"),
        (74, 136.1, 4, "机动车/摩托车/自行车"),
    ],
    "levels": [
            1, 1, 2, 2, 1, 2, 2, 2, 3, 3, 3, 2, 2, 2, 1, 2, 3, 2, 3, 3, 3, 2, 3, 3, 3,
            2, 3, 3, 4, 4, 4, 4, 4, 4, 4, 4, 2, 2, 3, 3, 3, 2, 3, 3, 3, 4, 4, 4, 4, 2,
            3, 3, 3, 3, 3, 3, 3, 3, 3, 1, 2, 2, 2, 3, 2, 2, 1, 2, 2, 3, 3, 2, 3, 3, 2,
            1, 2, 3, 4, 4, 4, 3, 4, 4, 4, 3, 4, 4, 4, 3, 3, 4, 4, 2, 3, 3, 3, 3, 3, 2,
            3, 3, 3, 3, 3, 3, 3, 3, 2, 3, 3, 3
    ],
    "content_bottom": 790, "body_size": 11.1, "head_size": 12.5,
    "single_column": True,
    # 书签标题带出版方残留空格（「1. 1 …（ 5CP ）」），按原书印刷形态清洗展示层
    "strip_title_spaces": True,
}

# ------------------------------------------------------------------ 《末日之后》
#
# 源：文本/，2026-10-08 第二十七轮入库。After the End 系列 2 册**共用顶层分类**
#（用户 2026-10-08 拍板，同太空船/力量提升模式，folder 分册）。命名按规范 §1.9
# 剥「泛统/《》/（未完成版）」修饰；「未完成」信息进封面页「底本与缺失说明」。
# 版式：Word 导出、单栏 A4（595x842）、**书签齐全**（废土 76 条 L1~L6 / 新世界 156 条
# L1~L4，实测探针 work/probe_aftertheend.py）→ 全走默认书签分支（normalize 删书名
# 节点 + synth_anchors 标题反查）。
# ⚠️ 正文 12.0pt（SimSun/Verdana 混排）、小节 14.1pt、章 18pt → head_size 卡 13.0。
# ⚠️ 两册页脚区（y>755）无文字（抽样 5 页实测）→ content_bottom 790。
# ⚠️ 废土：书名 L1 与「目录」用 nodes 剔；「医生[150]」等 8 个模板的方括号点数是
#    原书记法，**保留**（strip_cost 只吃「N点」不吃「[N]」，正好不动它）；
#    5 条「边栏:」半角冒号用 title_map 转全角（同《武术》MA0301 先例——半角冒号
#    进 safe_filename 会变下划线，id 难看）。
# ⚠️ 新世界：编号书签空格噪声（「1 . 末日」「2. 3 疾病」「3. 4 发明 、 升级 、 修理」）
#    用 strip_title_spaces 清洗（只动展示层，锚点查找用书签原文）；
#    「2.0.1」「3.2.2.5」「3.6.1.3」等跳号与「2.3. 3 秘藏」挂第三章下的编号错位
#    系**源件如此**，如实保留（对应用户「（占位符N）」的处理口径），详见自检报告。
# ------------------------------------------------------------------ 《夜之造物》
#
# 源：文本/GURPS夜之造物vol.1.pdf（35 页）+ GURPS夜之造物vol.2.pdf（25 页），
# 4 版扩展怪物精选（Creatures of the Night 系列译文，vol.2 书名页署名「渣翻：索相」）。
# 两册共用顶层（用户拍板同末日之后模式，folder 分册「1」「2」）。
# vol.1：**书签 75 条全带坐标**（L1 生物名 + L1 副标题句噪声 + L2 小节）→ 默认书签分支；
#    L1 副标题句（「一种巨大无脑的鼻涕虫…」等 11 条）是 16pt 印在生物名下的说明句，
#    不该成条 → skip_titles 剔（drop_subtrees 只剔该标题自身，L2 小节不受影响——
#    但副标题句后若紧跟 L2 会被连带，实测副标题句全是叶子，安全）；
#    书签空格噪声（「 在墓地」「泰拉诺德(Tellanode )」「哈瑞德(Harri ad)」）
#    用 strip_title_spaces 清洗；「冒险点子的」(肩负巨人章) 是源件截断，照录。
# vol.2：**0 书签**；字号三档干净：22pt 生物名（居中）/ 16pt 节题（左对齐 x=90）/ 10.5pt
#    正文；页脚 9pt 页码 y>760 → content_bottom 750；⚠️ p6 有 22pt **竖排边栏**
#    （巨魔的冒险…），x≈406 —— 会按字号被判成生物名 → 用 level_overrides 不行
#    （它匹配标题文本），改为 font_page_range 排除 p6（见下）。14pt 是冒险点子的小标题
#    → 归 L3。
# 字号档：22→L2（生物名，folder 分册顶层由封面承担）、16→L3、14→L3；font_max 19 跳掉
#    p1 的 22pt 篇名「GURPS夜之造物」与 p2 的 22pt「目录/关于GURPS/简介」……
#    ⚠️ 不行：p2-p3 的「关于 GURPS」「简介」「关于作者」也是真条目。vol.2 无书签，
#    22pt 生物名必须成条 → 不设 font_max，p1 篇名/p2 目录用 font_page_range 排除。

YZC_COMMON = {
    "root": "夜之造物", "pdf_dir": "文本",
    "single_column": True, "split_tail_headings": True,
}

def _yzc(key: str, folder: str, file: str, **extra) -> dict:
    d = dict(YZC_COMMON)
    d.update({"key": key, "prefix": key, "folder": folder, "file": file,
              "plan": f"yzc-{key.lower()}-plan.json",
              "content_bottom": 750, "body_size": 10.5, "head_size": 13.0})
    d.update(extra)
    return d

# ------------------------------------------------------------------ 《魔法分册》
#
# 2026-10-08 第二十九轮：用户给的 5 份法术分册译文 = 《GURPS 魔法》各章的另译
# （火=第9章、土=第7章、水=第25章、植物=第21章〔PDF 首行自证〕、金=第8章〔按内容定〕），
# 与库内《魔法》对应章存在同名法术，新顶层「魔法分册」folder 分册并存供对照（封面注明）。
# 5 份格式各异，只有植物是 PDF（走本文件 mode="font"），其余 4 份 txt/docx 走 magtoc/magtoc_docx。
# 植物：11 页 0 书签；16pt=法术名（中英各一 span，折行合并）+ 12pt 正文；单栏；无页脚。
# 「二十一章-植物系法术」是章题 → 不成条（font_max 17 跳掉，16pt 仍收）。
# ⚠️ 16pt 档里章题与法术名混排 → font_levels [(15,2)] 全收，章题用 skip_titles 剔除。
MGSPELL = {
    "key": "MGS", "prefix": "MGS", "folder": "植物系法术", "root": "魔法分册",
    "pdf_dir": "文本", "file": "gurps-植物系法术.pdf",
    "plan": "mgspell-plant-plan.json",
    "mode": "font",
    "font_levels": [(15.0, 2)],
    "font_max": 20.0,
    "content_bottom": 760, "body_size": 12.0, "head_size": 13.0,
    "en_tags": True,
    "split_tail_headings": True,
    "skip_titles": ("二十一章-植物系法术",),
}

YZC_BOOKS = [
    _yzc("YZC1", "1", "GURPS夜之造物vol.1.pdf",
         nodes=("GURPS 夜之造物",),
         strip_title_spaces=True, en_tags=True,
         skip_titles=(
             "一种巨大无脑的鼻涕虫， 在墓地之下挖洞， 吞咽着棺材和尸体",
             "以动物形态秘密守护某人的人",
             "使人瘫痪并喂给沉睡之神的地底丧尸。",
             "东西都会被咬",
             "引起地震的小小爬行动物",
             "在城堡之下沉睡的类人生物",
             "吸血， 四足， 带有特殊内脏器官的野兽",
             "一组无形的荚， 赋予附近人特殊的力量。",
             "一种高大的两足群居动物， 以吃石头为生",
         )),
    _yzc("YZC2", "2", "GURPS夜之造物vol.2.pdf",
         mode="font",
         font_levels=[(20.0, 2), (15.0, 3), (13.5, 3)],
         font_page_excludes={1: "篇名", 2: "目录/关于/简介"},
         en_tags=True,
         # vol.2 特有的噪声形态与对策（实测 probe_yzc + 骨架 dry-run）：
         # ① p6 的 22pt **竖排边栏**「巨魔的冒险更注重于它造成的…」（无书签兜底）
         #    被折行合并并成一条长标题 → skip_titles 剔整条；
         # ② 16pt 印在生物名下的**说明句**（同 vol.1 的 L1 副标题句）成条 → skip_titles 剔；
         # ③ 「TheHovergland」「GiantStrikeworms」是上一条 16pt 中文标题**另起一行的
         #    英文重排**（本册英文紧贴中文无空格，en_tags 剥不到）→ mag_title_cleanup
         #    会剔「纯英文标题」条目；
         # ④ 标题中英混排无空格（「指挥者和卵TheCommanderandtheEgg」）——
         #    展示层保留原样（剥英文会误伤中文），英文进 tags 由 en_tags 处理能剥的。
         skip_titles=(
             "巨魔的冒 险更注重 于它造成 的社会和 政治冲突 而不是直 接的冲 突。",
             "利用社会冲突揽财的精神控制小恶魔",
             "一种邪恶的生物，充当召唤恶魔的接生婆",
             "一只凶猛的野兽从黑暗中冲出，攻击",
             "那些粗心大意的人。",
             "沉睡在海底的大型类人生物，睡在一张有魔法符号的床上。",
             "一条庞大的飞虫，向着它的猎物俯冲。",
             "能让受害者缩小的神秘爬行生物",
         ),
         mag_title_cleanup=True),
]

AET_COMMON = {
    "root": "末日之后", "pdf_dir": "文本",
    "single_column": True, "split_tail_headings": True,
}

def _aet(key: str, folder: str, file: str, *, nodes=(), body: float = 12.0,
         head: float = 13.0, bottom: float = 790, **extra) -> dict:
    d = dict(AET_COMMON)
    d.update({"key": key, "prefix": key, "folder": folder, "file": file,
              "plan": f"aet-{key.lower()}-plan.json",
              "nodes": nodes, "content_bottom": bottom,
              "body_size": body, "head_size": head})
    d.update(extra)
    return d

AET_BOOKS = [
    _aet("AET1", "1 废土", "泛统-《末日之后1：废土》.pdf",
         nodes=("《末日之后1：废土》", "目录"),
         en_tags=True,
         title_map={"边栏:超越启示录": "边栏：超越启示录",
                    "边栏:末日是怎么来的？": "边栏：末日是怎么来的？",
                    "边栏:不合适技能": "边栏：不合适技能",
                    "边栏:浩克装备": "边栏：浩克装备",
                    "边栏:劣势限制": "边栏：劣势限制",
                    "边栏:新限制因子：专精": "边栏：新限制因子：专精",
                    "边栏:弹药复装": "边栏：弹药复装",
                    "体力值FATIGUE POINTS (FP与LFP)": "体力值 FATIGUE POINTS（FP与LFP）",
                    "新Perk": "新 Perk"}),
    _aet("AET2", "2 新世界", "泛统-末日之后2：新世界（未完成版）.pdf",
         nodes=("泛统-末日之后2：新世界", "目录"),
         strip_title_spaces=True),
]

# 全部书目（--book / --prune / --list 用）；--auto 仍只指地城奇幻 5 本自动本
ALL_BOOKS = BOOKS + [NINJA, DRAGON, DEMON, HORROR, MAGIC, MGSPELL,
                     PSYTECH, DIVINE, ARTILLERY, MASSCMB, WUSHU,
                     RITUALPATH, METATECH, NATURALWEAPON] + MAG_PDFS + SHIP_BOOKS + PU_BOOKS + [PDS, REBORN, MCAT] + AET_BOOKS + YZC_BOOKS


# ---------------------------------------------------------------- 书签读取

def read_bookmarks(doc) -> tuple[list[tuple[int, str, int]], list[dict]]:
    """读书签，返回 ([(level, title, page)], [dest 坐标])。"""
    toc = doc.get_toc(simple=False)
    flat: list[tuple[int, str, int]] = []
    dests: list[dict] = []
    for t in toc:
        lv, title, page = t[0], str(t[1] or ""), int(t[2])
        # ⚠️ 2026-10-05《力量提升》实测：部分 PDF 导出器的书签标题尾部带 **NUL（\x00）**
        #    （pymupdf get_toc 原样返回）——strip() 去不掉、safe_filename 会把每个 \x00
        #    换成下划线（id 变「Named_____________________」）、控制字符还会进 front matter。
        #    在读取源头剥掉所有控制字符（书签标题里不该有它们）。
        title = re.sub(r"[\x00-\x1f\x7f]", "", title).strip()
        d = t[3] if len(t) > 3 and isinstance(t[3], dict) else {}
        to = d.get("to")
        dests.append({
            "page": int(d.get("page", page - 1)) + 1,
            "x": float(getattr(to, "x", 0.0) or 0.0),
            "y": float(getattr(to, "y", 0.0) or 0.0),
        })
        flat.append((lv, title, page))
    return flat, dests


def drop_subtrees(flat: list[tuple[int, str, int]], skip_titles) -> list[tuple[int, str, int]]:
    """按标题**剔除整棵书签子树**（默认分支、normalize 之前用）。

    2026-09-28《太空船2-8新系统》用：它的「太空船4」部分（机械腿/新设计特征）
    与《太空船4》docx 第三章是同内容不同译（0 重合），取 docx4（更全），
    PDF 里这两页的 3 条书签整棵剔掉，避免全库出现双份。
    命中标题后，后续**层级更深**的书签全部连带剔除；遇到同层或更浅的恢复。
    """
    if not skip_titles:
        return flat
    skip = {H.loose(t) for t in skip_titles}
    out: list[tuple[int, str, int]] = []
    killing = 0
    for lv, t, p in flat:
        if killing:
            if lv > killing:
                continue
            killing = 0
        if H.loose(t) in skip:
            killing = lv
            continue
        out.append((lv, t, p))
    return out


def normalize(flat, nodes=(), promote=False) -> list[tuple[int, str, int]]:
    """删书名节点 + 把最顶层压到 L1。**深度保持原样**。

    形态：
      1) L1 有 2~3 个书名节点 → 按 `nodes` 删掉
      2) L1 仅 1 个书名 → 删掉即得
      3) 书名独占 L1（盟友）→ promote=True，整体上提一级

    ⚠️ 比对用 `H.loose`（连标点一起去掉）而不是 `H.norm`（只去空白）：
       本书的书名节点带**全角冒号**（`GURPS地城奇幻2：`），用 norm 比会漏掉，
       结果书里那个"书名节点"留在树里当了一个空章。
    """
    drop = {H.loose(t) for t in (nodes or ())}
    out = [(lv, t, p) for lv, t, p in flat if H.loose(t) not in drop]
    if not out:
        return []
    if promote:
        out = [(max(1, lv - 1), t, p) for lv, t, p in out]
    base = min(lv for lv, _, _ in out)
    if base > 1:
        out = [(lv - base + 1, t, p) for lv, t, p in out]
    return out


def realign_dests(raw, book, dests, use_nodes: bool = True) -> list[dict]:
    """把书签 dests 与 drop_subtrees + normalize 之后的 flat **重新对齐**。

    ⚠️ 2026-10-08《行星数据记录表》实测的**潜伏 bug**：`read_bookmarks` 返回的
       flat 与 dests 是平行数组，而 `drop_subtrees` / `normalize` 会删掉若干书签，
       删完后 flat 短了、dests 还是全长 —— `synth_anchors` 按 `dests[i]` 取兜底坐标时
       整体错位。锚点命中的条目走 `locate_title` 不受影响，而 **miss 的条目会拿到
       别的书签的坐标**（实测 PDS15 的兜底坐标落到了 PDS13 的位置：p4 而非 p6）。
       对大量标题命不中的表单书（PDS 7/35 miss）会把 fill 的切分点全带偏。
    这里按**与 drop_subtrees / normalize 完全相同的规则**重放一遍过滤，把保留下来的
    原始下标映射回 dests，返回与 flat 等长的新数组。

    `use_nodes=False` 用于 levels 分支：那条路**不执行** normalize 的 nodes 过滤。
    """
    keep: list[int] = []
    skip = {H.loose(t) for t in (book.get("skip_titles") or ())}
    killing = 0
    for i, (lv, t, _p) in enumerate(raw):
        if killing:
            if lv > killing:
                continue
            killing = 0
        if H.loose(t) in skip:
            killing = lv
            continue
        keep.append(i)
    if use_nodes:
        drop = {H.loose(t) for t in (book.get("nodes") or ())}
        keep = [k for k in keep if H.loose(raw[k][1]) not in drop]
    return [dests[k] for k in keep if k < len(dests)]


def apply_levels(flat, levels: list[int], dests=(), inserts=()):
    """按位置表赋层级（人工骨架用；书签顺序是固定的，比标题匹配可靠）。

    `inserts` 是**书签漏掉**的标题：`(页, y, 层级, 标题)`。忍者这本的 PDF 书签
    漏了「忍者氏族」「忍者能力表」两个真标题（它们字号 14.1pt，是货真价实的小节），
    不补的话只能当正文内小标题埋在别人底下。按 (页, y) 归并回去即可。

    ⚠️ 归并后校验原有书签的**相对次序不变**——书签顺序等于页面顺序（实测 67/67），
       哪天不成立这里会直接报错，而不是悄悄把条目换位。
    """
    if len(levels) != len(flat):
        C.die(f"层级表长度 {len(levels)} 与书签数 {len(flat)} 不一致")
    rows = []
    for i, ((_lv, t, p), lv) in enumerate(zip(flat, levels)):
        y = float(dests[i]["y"]) if i < len(dests) else 0.0
        rows.append({"key": (p, y), "lv": lv, "title": t, "page": p, "orig": i})
    for p, y, lv, t in inserts:
        rows.append({"key": (p, float(y)), "lv": lv, "title": t, "page": p, "orig": None})
    order = sorted(range(len(rows)), key=lambda k: rows[k]["key"])
    got = [rows[k]["orig"] for k in order if rows[k]["orig"] is not None]
    if got != list(range(len(flat))):
        C.die("插入漏掉的标题后，原有书签的次序被打乱了——请复核 inserts 的 (页, y)")
    out = [(rows[k]["lv"], rows[k]["title"], rows[k]["page"]) for k in order]
    base = min(lv for lv, _, _ in out)
    if base > 1:
        out = [(lv - base + 1, t, p) for lv, t, p in out]
    return out


# ---------------------------------------------------------------- 锚点合成

def synth_anchors(doc, flat, dests) -> tuple[list[dict], list[str]]:
    """补出 {page, x, y, text}。

    1) `locate_title` 在本页/前后一页找到标题 span → 用它（有原文，最可靠）
    2) 找不到 → 退回书签自带的 dest 坐标（text 留空，anchor_cut 会按 y 吸附）
    """
    anchors: list[dict] = []
    miss: list[str] = []
    for i, (_lv, title, page) in enumerate(flat):
        got = None
        used_page = page
        for probe_title in (title, strip_cost(title)):
            if not probe_title:
                continue
            for cand in (page, page - 1, page + 1):
                if not (1 <= cand <= doc.page_count):
                    continue
                got = H.locate_title(doc[cand - 1], probe_title)
                if got:
                    used_page = cand
                    break
            if got:
                break
        if got:
            anchors.append({"page": used_page, "x": got["x"], "y": got["y"],
                            "text": got["text"]})
        else:
            d = dests[i] if i < len(dests) else {"page": page, "x": 0.0, "y": 0.0}
            anchors.append({"page": d["page"], "x": d["x"], "y": d["y"], "text": ""})
            miss.append(title)
    return anchors, miss


# ---------------------------------------------------------------- 标题清洗

# 尾部「成本」表达式的补漏：`N 或 N 点`、`N点每级`（无斜杠）等写法 common 那边没覆盖全。
# 前缀的破折号/空格一并吃掉（「猫式落体——9 点」→「猫式落体」）。
_COST_TAIL_RE = re.compile(
    r"[\s]*[—\-–~·]*\s*"
    r"\d+(?:\.\d+)?(?:\s*(?:/|或|、)\s*\d+(?:\.\d+)?)*\s*点"
    r"(?:\s*[/／]?\s*每?[^\s，,。；;]{0,4}级)?(?:\s*\+.*)?\s*$"
)
# 结尾是「（…N 点…）」形态 → 括号里的点数是**名称的一部分**（如「边栏：刺客（250 点）」），
# 不能当尾巴剥掉。
_BRACKETED_TAIL = re.compile(r"[（(][^（()）]*[)）]\s*$")
# 中英混排兜底：标题里还有中文、却以一段 ≥4 字母的英文收尾 → 那截是没剥干净的英文名。
# ⚠️ 必须在 `strip_english` **之前**跑，但**只在英文前面不是汉字时**才动手：
#    · 「杀戮打击 1 或 2 Killing Strike」——`或` 也是汉字，`strip_english` 会从 `或`
#      后面切，把「 2」一起丢掉（实测切成了「杀戮打击 1 或」）→ 需要预剥离。
#    · 「法阵The Formation」——英文紧跟在汉字 `阵` 后面，`strip_english` 本来就切得对
#      （→「法阵」）；若也预剥离会先吃掉 ` Formation`，只剩「法阵The」。
#    所以用后顾断言卡住：英文前面是汉字时**不预剥离**，交给 strip_english。
_TRAILING_EN_RE = re.compile(r"(?<![A-Za-z\u4e00-\u9fff])\s+[A-Za-z][A-Za-z'’\- ]{3,}\s*$")
# 尾部的页码引用（折行或写法不规整，common 那边的规则吃不到）：「誓言——见 B160 页」
_REF_TAIL_RE = re.compile(r"[\s]*[—\-–]*\s*见\s*[^。；;\n]{1,24}页\s*$")


def strip_cost(t: str) -> str:
    """剥掉标题尾部的点数/成本/页码引用，但**保留括号里的点数**。"""
    s = str(t or "")
    m = _BRACKETED_TAIL.search(s)
    if m and re.search(r"\d", m.group(0)) and "点" in m.group(0):
        head = C.strip_bookmark_suffix(s[:m.start()]).strip()
        s = (head + m.group(0)).strip()
    else:
        # ⚠️ 顺序要紧：先用自己的宽规则剥（能吃掉「9 或 18 点」），
        #    再交给 common 兜底——common 的规则会**只吃掉最后一个数**，
        #    留下「增强招架 1 或 2（全武器）——9 或」这种残尾。
        for pat in (_REF_TAIL_RE, _COST_TAIL_RE):
            s = pat.sub("", s).strip()
        s = C.strip_bookmark_suffix(s)
        for pat in (_REF_TAIL_RE, _COST_TAIL_RE):
            s = pat.sub("", s).strip()
    # 收尾清理：去空括号、统一「： 」、剪掉尾部残留的破折号/空格
    s = re.sub(r"[（(]\s*[)）]", "", s)
    s = s.replace("： ", "：").replace(" ：", "：").replace(":  ", "：")
    s = re.sub(r"[\s·—\-–~]+$", "", s)
    return s.strip()


# ---------------------------------------------------------------- 《4 版杂志》标题清尾
#
# 杂志文章的标题行常把「英文原名 + 期刊栏目名 / 交叉引用 / 点数」黏在**同一行**：
#     「灌注优势THEIMBUEADVANTAGE参见力量提升1,P4」
#     「巫术权能SorcerousEmpowerment魔导学:巫术,P4-5」
#     「高效灌注EFFICIENTIMBUEMENT7 点/技能」
#     「圣者Beatified见杂志#3/36:地城奇幻,P10」
# 常规的 `strip_english` 只剥**尾部**英文，这里英文后面还跟着中文 → 剥不掉。
# 施工图里写 `"mag_title_cleanup": True` 才生效（《4 版杂志》7 本专用），别的书零回归。
_MAG_TAIL_RES = [
    # 尾部交叉引用：参见…，P112 / 见杂志#3/36:地城奇幻,P10 / 见神恩,P4
    re.compile(r"[（(]?(?:参见|见)[^，,。；;]*[，,]\s*[Pp＃#]?\s*\.?\s*\d+(?:\s*[-–]\s*\d+)?\s*[）)]?\s*$"),
    re.compile(r"[（(]?见[^，,。；;]*[，,]?\s*[Pp]\.?\s*\d+(?:\s*[-–]\s*\d+)?\s*[）)]?\s*$"),
    # 期刊栏目名：魔导学:巫术,P4-5
    re.compile(r"魔导学\s*[:：][^，,]*[，,]?\s*[Pp]\.?\s*\d+(?:\s*[-–]\s*\d+)?\s*$"),
    # 孤立的页码引用：，P4-5
    re.compile(r"[，,]\s*[Pp]\.?\s*\d+(?:\s*[-–]\s*\d+)?\s*$"),
    # 点数：7 点/技能、12 点/技能
    re.compile(r"\d+\s*点\s*/\s*\S+\s*$"),
]


def _mag_title_cleanup(s: str) -> str:
    """《4 版杂志》标题清尾（见 _MAG_TAIL_RES 的注释）。循环剥到不再变化为止。"""
    for _ in range(4):
        t = s
        for r in _MAG_TAIL_RES:
            t = r.sub("", t).strip()
        if t == s:
            break
        s = t
    # 尾巴剥掉后，原本被中文挡住的英文副标题现在到了尾部 → 再剥一次英文
    if re.search(r"[\u4e00-\u9fff]", s):
        s2 = H.strip_english(s).strip()
        if s2:
            s = s2
    # 「水下打击水下打击通用DX/极难」这类**同名字重复**（原文排版重复）→ 折叠一次
    m = re.match(r"^(.{2,14}?)\1+", s)
    if m:
        s = m.group(1) + s[len(m.group(0)):]
    return s.strip() or s


def clean_display(t: str) -> str:
    """展示用标题：剥尾部成本/页码 → 英文残尾兜底 → 剔原书错字 → 剥英文副标题。

    ⚠️ 必须在**锚点合成之后**调用——锚点靠标题原文去页面上搜。
    """
    s = strip_cost(t)
    if re.search(r"[\u4e00-\u9fff]", s):
        s = _TRAILING_EN_RE.sub("", s).strip()
    s = H.strip_english(H.apply_title_fixes(s)).strip()
    return s or str(t).strip()


# 尾部「（见…页…）」引用括号（PDS 全表 35 条书签都带）：整块（含括号）剥掉。
# 与 _REF_TAIL_RE 的区别：那个只吃「见…页」本身，括号会剩下来（`步骤1：概念 （`）。
_REF_PAREN_TAIL_RE = re.compile(r"\s*[（(]\s*见[^（()）]*[)）]\s*$")


def strip_ref_paren(t: str) -> str:
    """剥掉尾部整块的「（见第N页…）」引用（施工图里写 strip_ref_paren 才生效）。"""
    s = str(t or "")
    for _ in range(3):
        s2 = _REF_PAREN_TAIL_RE.sub("", s).strip()
        if s2 == s:
            break
        s = s2
    return s


# 书签标题里的**出版方残留空格**（神秘猫的 126 条书签大量出现）：
#   书签 = 「1. 1 神秘猫基本套装 （ 5CP ）」「2-1. 品种决定测试」「5 . 猫战 ！」
#   原书印 = 「1.1 神秘猫基本套装（5CP）」「2-1.品种决定测试」「5.猫战！」
_SPACE_FIXES = [
    (re.compile(r"(?<=\d)\s*\.\s*"), "."),          # 「1. 1」→「1.1」「5 . 猫战」→「5.猫战」
    (re.compile(r"（\s+"), "（"),                    # 「（ 5CP 」→「（5CP」
    (re.compile(r"\s+）"), "）"),
    (re.compile(r"\s+([！？，。：；、·])"), r"\1"),      # 「猫战 ！」→「猫战！」
    # 标点**后**的残留空格（2026-10-08 末日之后2 加：「人不为己 ， 天诛地灭」前半句
    # 由上一条吃掉，后半句「， 天」要靠这条）—— 只动展示层，不影响锚点。
    (re.compile(r"([！？，。：；、·])\s+"), r"\1"),
    (re.compile(r"([\u4e00-\u9fff])\s+([\u4e00-\u9fff])"), r"\1\2"),  # 汉字间空格
]


def strip_title_spaces(t: str) -> str:
    """书签标题的空格清洗（施工图里写 strip_title_spaces 才生效）。

    ⚠️ 只动展示层（title_of），锚点查找用书签原文（locate_title 自己会去空白）。
    """
    s = str(t or "")
    for _ in range(3):
        t2 = s
        for r, rep in _SPACE_FIXES:
            t2 = r.sub(rep, t2)
        if t2 == s:
            break
        s = t2
    return s.strip()


def tidy_raw(t: str) -> str:
    """人工骨架表里的标题只做最轻的整理 —— **不剥英文、不剥点数**。

    这些标题是照原书目录人工核过的成品，例如「酸性（Acid）」「伤害除免（DamageReduction）」
    「无敌？」。`strip_english` 会把括号里的英文当译名吃掉（实测「酸性（Acid）」→「酸性」），
    所以人工本一律走这条通路。

    只做两件中性的事：
      · 压空白；
      · 中英之间补一个空格（源文件里 `恶魔种马Demon Stallion` 是黏在一起的）。
    """
    s = re.sub(r"[\s\u3000]+", " ", str(t or "")).strip()
    s = re.sub(r"([\u4e00-\u9fff])([A-Za-z])", r"\1 \2", s)
    s = re.sub(r"([A-Za-z0-9])([\u4e00-\u9fff])", r"\1 \2", s)
    s = s.replace("： ", "：").replace(" ：", "：")
    return s.strip()


def locate_exact(doc, page: int, title: str) -> dict | None:
    """在指定页上按**整行精确匹配**定位标题，返回 {x, y, text}。

    用于人工骨架（龙）：那里没有书签可用，但每条都写明了页码，
    而标题在原书里是**独立成行**的，所以整行匹配比包含匹配可靠得多
    （`毒液` 在 p13 出现 3 次，包含匹配会选到正文段落上去）。
    退不到精确匹配时再退回「包含且最早出现」。
    """
    if not (1 <= page <= doc.page_count):
        return None
    key = H.norm(title)
    fallback = None
    for b in doc[page - 1].get_text("dict")["blocks"]:
        if b.get("type") != 0:
            continue
        for l in b["lines"]:
            spans = [s for s in l["spans"] if s["text"].strip()]
            if not spans:
                continue
            t = "".join(s["text"] for s in spans).strip()
            if not t:
                continue
            if H.norm(t) == key:
                return {"x": round(l["bbox"][0], 1), "y": round(l["bbox"][1], 1),
                        "text": t}
            if fallback is None and key and key in H.norm(t):
                fallback = {"x": round(l["bbox"][0], 1), "y": round(l["bbox"][1], 1),
                            "text": t}
    return fallback


_LATIN_TAIL_RE = re.compile(r"^[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]*"
                            r"(?:[（(](?:VH|H|A|E|V)?[）)])?\s*(.*)$", re.S)
_DIFF_PREFIX_RE = re.compile(r"^\s*[（(](?:VH|H|A|E|V)[）)]\s*")


def latin_of(t: str) -> str:
    """取标题里**最后一个中文字之后**的那截作为英文原名。

    例：「净化空气Purify Air」→「Purify Air」
        「辐射吐息（VH）Breathe Radiation」→「Breathe Radiation」（难度标记要剥）
        「（种族）变身术Transform Body」→「Transform Body」

    为什么取「最后的中文字之后」而不是「第一段 ASCII」：难度标记
    「（VH）」也是 ASCII，从头扫会把它当成原名开头，得到「VH）Breathe Radiation」。
    """
    s = str(t or "").strip()
    if not s:
        return ""
    idx = -1
    for i, ch in enumerate(s):
        if "\u4e00" <= ch <= "\u9fff":
            idx = i
    tail = s[idx + 1:] if idx >= 0 else s
    # 难度标记可能在前面还夹着别的东西（「/TL（VH） Permanent Machine Possession/TL」），
    # 所以是在**开头一小段里搜**，而不是只匹配行首。
    m = re.search(r"[（(](?:VH|H|A|E|V)[）)]", tail[:16])
    if m:
        tail = tail[m.end():]
    tail = tail.strip()
    if tail[:1] in "（(":
        # 成对括号整体剥（「力量等级（POWER LEVEL）」→「POWER LEVEL」，2026-10-08 末日之后加；
        # 只在确有前引号时才动尾引号，防止「Illusion (Art)」这类被误伤半截）
        tail = tail[1:].strip()
        if tail[-1:] in "）)":
            tail = tail[:-1].strip()
    else:
        tail = re.sub(r"^[（(）)\]\s、，,]+", "", tail)   # 「创造 （土）Summon…」→ 前面的「）」
    tail = tail.replace("“", "").replace("”", "").replace('"', "").replace("'", "")
    tail = tail.strip()
    # 至少要有一个拉丁字母才算原名；纯点数/缩写（「（36CP）」）不算
    if not re.search(r"[A-Za-z]", tail):
        return ""
    if re.fullmatch(r"[（(]?[0-9A-Z]{1,6}[）)]?", tail):
        return ""
    return tail


def read_pdf_lines_ex(doc) -> list[tuple]:
    """同 read_pdf_lines，但多带一个**字体名**（按字体建骨架时要用）。

    返回 (页, y, x0, 字号, 字体名, 文本, 是否粗体)。
    单独开一个函数而不是给 read_pdf_lines 加字段：龙那边是按 6 元组解包的，
    加字段会直接 ValueError。
    """
    out: list[tuple] = []
    for pno in range(doc.page_count):
        rows = []
        for b in doc[pno].get_text("dict")["blocks"]:
            if b.get("type") != 0:
                continue
            for l in b["lines"]:
                spans = [s for s in l["spans"] if s["text"].strip()]
                if not spans:
                    continue
                t = "".join(s["text"] for s in spans).strip()
                if not t:
                    continue
                rows.append((round(l["bbox"][1], 1), round(l["bbox"][0], 1),
                             round(max(s["size"] for s in spans), 1),
                             "|".join(sorted({(s["font"] or "") for s in spans})), t,
                             any("Bold" in (s["font"] or "") for s in spans)))
        rows.sort(key=lambda r: (r[0], r[1]))
        for y, x, sz, fo, t, bold in rows:
            out.append((pno + 1, y, x, sz, fo, t, bold))
    return out


def levels_by_font_name(doc, book: dict) -> tuple[list[tuple], list[dict], list[str], list[str]]:
    """按**字体**重建层级（字号与粗体都失效时用；《火炮法术》专用）。

    那本书标题与正文**同为 15.9pt、同为非粗体**，字号逻辑完全无效，唯一信号是字体：
      · 黑体 SimHei = 大节（介绍 / 火炮的艺术 / 狂轰滥炸！）
      · 楷体 KaiTi  = 学派（气系法术 / 动物法术 / …）
      · 仿宋正文里以「（非常困难）」这类**难度标记收尾**的短行 = 法术名

    `font_levels`: [(字体名片段, 层级), …] 按序匹配（大小写敏感，PDF 里是 SimHei/KaiTi）。
    `spell_re`  : 匹配法术名行的正则，归到 font_levels 最深一层的下一层。
    返回 (flat, anchors, miss, merged_log)。
    """
    rules = book.get("font_levels") or []
    spell_re = re.compile(book["spell_re"]) if book.get("spell_re") else None
    spell_lv = max([lv for _f, lv in rules] or [0]) + 1
    cbottom = float(book.get("content_bottom") or 1e9)
    lines = read_pdf_lines_ex(doc)

    heads: list[tuple] = []
    for p, y, x, sz, fo, t, _bold in lines:
        if y > cbottom:
            continue
        hit = None
        for frag, lv in rules:
            if frag in fo:
                hit = (lv, "f:" + frag)
                break
        if hit is None and spell_re and spell_re.match(t):
            hit = (spell_lv, "spell")
        if hit is None:
            continue
        heads.append((p, y, hit[0], t, x, sz, hit[1]))
    heads.sort(key=lambda h: (h[0], h[1]))

    merged: list[tuple] = []
    log: list[str] = []
    for h in heads:
        if merged:
            pv = merged[-1]
            same = pv[0] == h[0] and pv[2] == h[2] and pv[6] == h[6]
            gap = h[1] - pv[1]
            same_col = abs(h[4] - pv[4]) <= max(pv[5], h[5])
            if same and same_col and 0 < gap < max(pv[5], h[5]) * 2.2:
                nt = pv[3].rstrip() + " " + h[3].lstrip()
                log.append(f"p{h[0]} {pv[3][:24]} + {h[3][:24]} -> {nt[:40]}")
                merged[-1] = (h[0], h[1], h[2], nt, pv[4], pv[5], pv[6])
                continue
        merged.append(h)

    flat = [(lv, t, p) for p, _y, lv, t, _x, _sz, _s in merged]
    anchors = [{"page": p, "x": x, "y": y, "text": t}
               for p, y, _lv, t, x, _sz, _s in merged]
    miss = [t for _p, y, _lv, t, _x, _sz, _s in merged if y <= 0]
    return flat, anchors, miss, log


def build_items(roots, anchors, book_key, folder, prefix, raw: bool = False,
                root: str = "", title_map: dict | None = None,
                en_tags: bool = False, title_cleanup: bool = False,
                ref_paren: bool = False, space_cleanup: bool = False):
    """把任意深度的树摊平成站点条目（带 folder 层）。

    分类规则：
      · 有子节点（文件夹）→ category = **它自己的完整路径**（父路径 + 自己的标题）
      · 叶子 → category = **父节点的完整路径**
    ⚠️ 封面页写成父路径会让同一 folder 下多个封面互相覆盖（曾丢 39 条章引言）。

    raw=True 时标题只做 `tidy_raw`（人工骨架表里的标题本来就是成品，
       再过 clean_display 会被 strip_english 吃掉「（Acid）」这类中英并称）。
    root="" 用默认顶层分类；folder="" 表示独立成书（条目直接挂顶层分类）。
    en_tags=True 时把标题里的英文原名写进 `tags`（《魔法》的法术名是中英混排，
       展示层按站规剥掉英文，但原名要留个检索入口 —— 侧栏「索引」页会显示并过滤）。
    title_map 是「书签标题 → 展示标题」的覆盖表，**只影响展示** ——
       锚点查找仍用书签原文（ Horror 的 L1 书签是光杆「第一章」，
       页面上的真章题「破布与骸骨杂货店」只在展示层补上）。
    """
    items: list[dict] = []
    counter = [0]
    base_cat = f"{root}/{folder}" if folder else (root or ROOT_CATEGORY)

    def take() -> int:
        counter[0] += 1
        return counter[0]

    def title_of(t) -> str:
        s = (tidy_raw(t) if raw else clean_display(t)) or str(t).strip()
        if ref_paren:
            s = strip_ref_paren(s)
        if space_cleanup:
            s = strip_title_spaces(s)
        if title_cleanup:
            s = _mag_title_cleanup(s)
        tm = title_map or {}
        if tm:
            key = str(t).strip()
            # 同时支持原文精确匹配与去空白匹配（原书签里可能有双空格）
            hit = tm.get(key) or tm.get(H.norm(key))
            if hit:
                return hit
        return s

    def tags_of(t) -> list[str]:
        if not en_tags:
            return []
        s = latin_of(t)
        return [s] if s else []

    def walk(node, parent_path, idx_path):
        title = title_of(node["title"])
        kids = node.get("children") or []
        my_path = f"{parent_path}/{title}"
        short = prefix + "".join(f"{i:02d}" for i in idx_path)
        anchor = anchors[node["idx"]]
        if kids:
            items.append({
                "id": f"{short}-{C.safe_filename(title, 'x')[:40]}",
                "title": title, "category": my_path,
                "order": take(), "pages": [node["page"], node["end"]],
                "chapter": parent_path.rsplit("/", 1)[-1],
                "subs": [title_of(k["title"]) for k in kids],
                "tags": tags_of(node["title"]),
                "anchor": anchor, "node_page": True,
            })
            for i, k in enumerate(kids, 1):
                walk(k, my_path, idx_path + [i])
        else:
            items.append({
                "id": f"{short}-{C.safe_filename(title, 'x')[:40]}",
                "title": title, "category": parent_path,
                "order": take(), "pages": [node["page"], node["end"]],
                "chapter": parent_path.rsplit("/", 1)[-1],
                "subs": [], "tags": tags_of(node["title"]),
                "anchor": anchor,
            })

    for i, r in enumerate(roots, 1):
        walk(r, base_cat, [i])
    return items, counter[0]


def guard_plan_targets(plan: dict, gen: list[str], tool: str = "dftoc.py") -> None:
    """施工图 ↔ 盘上 的写盘前护栏（2026-09-29 加，配合 `common.guard_batch_targets`）。

    为什么 PDF 通路也要有：`write_stubs` 的老口径是「目标文件已存在就跳过」，
    一旦**此前会话改过盘上结构、施工图没跟着改**，重跑就会把旧书按过时结构重建
    （2026-09-28 的两起事故：水下优势分类改名、死灵工具删 L1，各写坏 24 / 18 条）。
    这里补两条只读检查：
      1. 施工图 root 的顶层分类必须在 `content/_meta/categories.yml` 里；
      2. 施工图**自己的目标目录**下**已存在**的 .md 若不在本次生成目标里 → 会变孤儿 → die。
    ⚠️ 检查范围只能用「本施工图写到的那几个目录」，**不能**用整个 root：
       地城奇幻是 19 册共用一个顶层 root，每册一份施工图 —— 按 root 扫会把另外 18 册
       的 749 个条目全报成孤儿（实测第一版就是这个假阳性）。
    gen：本次施工图会写/跳过的目标路径（rel 口径，相对项目根）。
    """
    root = str(plan.get("root") or "")
    cats = C.load_categories()
    # 真正要紧的是**每条 item 的顶层分类**存不存在（那才是会被写到的目录）。
    # `root` 只作参考：历史施工图里 root 可能还是「泛统基本集」这种**已经拆开的旧名**
    # （skeleton-plan.json 就是：root 旧、351 条 item 的分类都是现在的「（角色）/（战役）」），
    # 那种情况不该拦 —— 它 rerun 会写对地方。
    tops = sorted({str(it.get("category") or "").split("/")[0] for it in plan.get("items") or []})
    bad_tops = [t for t in tops if t and t not in cats]
    if bad_tops:
        C.die(f"{tool}：施工图里有 {len(bad_tops)} 个顶层分类不在 categories.yml 里："
              + "、".join(bad_tops[:4]) + " —— 多半是分类改过名而施工图没跟")
    top = root.split("/")[0]
    if not top:
        C.die(f"{tool}：施工图缺少 root（{plan.get('pdf')}）")
    if top not in cats:
        print(f"  （{tool} 提示：施工图 root「{top}」不是现有分类，但 item 分类都有效，按旧名放行）")
    want = {p.replace("\\", "/") for p in gen}
    dirs = {Path(p).parent for p in want}
    if not dirs:
        return
    orphans: list[str] = []
    for d in sorted(dirs):
        if not d.exists():
            continue
        for p in sorted(d.rglob("*.md")):
            if p.name.endswith("封面.md"):
                continue          # 封面页由 work/gen_cover_pages.py 管，施工图本来就不列
            if C.rel(p) not in want:
                orphans.append(C.rel(p))
    if orphans:
        C.die(f"{tool}：{root} 的施工图目录下有 {len(orphans)} 个条目不在本次目标里（会变孤儿）："
              + "、".join(orphans[:5]) + ("…" if len(orphans) > 5 else ""))


def write_stubs(plan: dict, force: bool = False, status: str = "stub",
                unit: str = "") -> tuple[int, int]:
    created = skipped = 0
    # ① 先把目标路径算全，**写盘前**跑护栏（护栏必须在第一个 write 之前，否则已经写坏了）
    targets: list[tuple[Path, dict]] = []
    for it in plan["items"]:
        target_dir = C.CONTENT_DIR.joinpath(
            *[C.safe_filename(s) for s in it["category"].split("/")])
        targets.append((target_dir / f"{it['id']}.md", it))
    guard_plan_targets(plan, [C.rel(t) for t, _it in targets])

    # ② 再写
    for target, it in targets:
        if target.exists() and not force:
            skipped += 1
            continue
        src = {"file": Path(plan["source_file"]).name, "key": plan["pdf"],
               "pages": it["pages"]}
        if unit:
            src["unit"] = unit
        meta = {
            "id": it["id"], "title": it["title"], "title_source": "heading",
            "category": it["category"], "order": it["order"],
            "tags": list(it.get("tags") or []),
            "source": src,
            "status": status,
            "notes": ("含小节：" + "、".join(it["subs"])) if it.get("subs") else "",
        }
        if plan.get("notes"):
            meta["notes"] = (meta["notes"] + "；" if meta["notes"] else "") + plan["notes"]
        if it.get("node_page"):
            meta["node_page"] = True
        C.write_text(target, C.dump_front_matter(meta, ""))
        created += 1
    return created, skipped


# ---------------------------------------------------------------- 单本处理

def process(book: dict, write: bool = False, force: bool = False) -> dict | None:
    import pymupdf

    pdf = book_pdf(book)
    if not pdf.exists():
        C.die(f"找不到源文件：{pdf}")

    doc = pymupdf.open(str(pdf))
    dests: list[dict] = []
    if book.get("mode") == "font":
        flat, anchors, miss, merged_log = levels_by_font(doc, book)
        how = f"字号重建（{len(flat)} 条）"
        if merged_log:
            print(f"    折行合并 {len(merged_log)} 处（--show-merge 看明细）")
            if book.get("show_merge"):
                for m in merged_log:
                    print("      · " + m)
    elif book.get("mode") == "font_name":
        flat, anchors, miss, merged_log = levels_by_font_name(doc, book)
        how = f"按字体重建（{len(flat)} 条）"
    elif book.get("entries"):
        # 人工骨架：页码由配置给定，落点靠「页 + 整行精确匹配」现场定位
        flat = [(lv, t, p) for lv, p, t in book["entries"]]
        anchors, miss = [], []
        for _lv, t, p in flat:
            g = locate_exact(doc, p, t)
            if g:
                anchors.append({"page": p, "x": g["x"], "y": g["y"], "text": g["text"]})
            else:
                anchors.append({"page": p, "x": 90.0, "y": 0.0, "text": ""})
                miss.append(t)
        how = f"人工骨架（{len(flat)} 条）"
    else:
        raw, dests = read_bookmarks(doc)
        raw0 = list(raw)
        # `drop_idx`：按**原始下标**丢弃噪声书签（平坦/dests 同步丢）。
        # 为什么不用 skip_titles：drop_subtrees 是「剔整棵子树」语义，被剔标题的
        # 后续更深层级会连带丢掉 —— 神秘猫的题面噪声（L2）后面的 2-3~2-7（L3）
        # 会被误杀；且书签名（L1）也会连带剔光全部子节点。
        # 用法见 神秘猫（题面 9 条 + 表头/表内小节）。
        di = set(book.get("drop_idx") or ())
        if di:
            raw = [x for i, x in enumerate(raw) if i not in di]
            dests = [d for i, d in enumerate(dests) if i not in di]
            raw0 = [x for i, x in enumerate(raw0) if i not in di]
        raw = drop_subtrees(raw, book.get("skip_titles"))
        if book.get("levels"):
            # ⚠️ dests 与 raw 平行：skip_titles 剔过书签后必须同步重放过滤，
            #    否则 apply_levels 里按 dests[i] 取 y 坐标会整体错位（同 normalize 分支的坑）。
            if book.get("skip_titles"):
                dests = realign_dests(raw0, book, dests, use_nodes=False)
            flat = apply_levels(raw, book["levels"], dests, book.get("inserts", ()))
            ins = len(book.get("inserts", ()))
            how = (f"人工层级表（{len(raw)} 条书签"
                   + (f" + 补 {ins} 条" if ins else "") + "）")
        else:
            flat = normalize(raw, book.get("nodes", ()), book.get("promote", False))
            how = "归一化"
            # ⚠️ 2026-10-08 修正：删过书签（skip_titles / nodes）之后，dests 还是全长、
            #    flat 已经短了 —— 锚点 miss 的条目按 dests[i] 取兜底坐标会整体错位。
            #    重放过滤把两者对齐（PDS 实测 7 条 miss 的兜底页全错）。
            if book.get("skip_titles") or book.get("nodes"):
                dests = realign_dests(raw0, book, dests)

    lv_count: dict[int, int] = {}
    for lv, _, _ in flat:
        lv_count[lv] = lv_count.get(lv, 0) + 1

    # ⚠️ 2026-10-08 修复《神秘猫》实测的**双插 bug**：`levels` 分支的
    #    `apply_levels(..., inserts)` 已经把 inserts 并进 flat，而下面那段「归并 inserts」
    #    对同一份清单**又插一遍** → 每条 inserts 在树上出现两份（id 递号 01/02，条目重复）。
    #    修法：inserts 只认「未被分支消费掉」的剩余量。levels 分支消费后清空；
    #    normalize 分支（无 levels）保持原行为（由下面的循环插入）。
    pending_inserts = [] if book.get("levels") else list(book.get("inserts") or ())

    # entries / font / font_name 分支的 anchors 已各自合成（后两者直接带精确坐标，
    # 走 synth_anchors 反而会因为 dests 为空而全部 miss）
    # 「锚点优先认标题」：书签标题是短词时，同页可能有**恰好以它开头的正文段**，
    # locate_title 按"最靠上"会挑中正文段 → 切分点被吸进正文中间。
    # 只对显式配置的书打开（《武术》），处理完立刻复位，避免 --auto 多本之间串味。
    H.PREFER_SHORT_TITLE = bool(book.get("anchor_prefer_heading"))
    try:
        if not book.get("entries") and not book.get("mode"):
            anchors, miss = synth_anchors(doc, flat, dests)
        # `inserts`：书签里**漏掉的真标题**，按 (页, y) 归并回骨架。
        # 归并前先在 flat 里找插入点（跨页以页为准，同页比 y），再分别插 flat / anchors，
        # 两者下标始终对齐。
        # ⚠️ 这是**新增可选键**，别的书不配 → 行为与今天完全一致（零回归）。
        # 用法见 WUSHU（《武术》p139 的「边栏：基本攻击」只有页面级标题、书签没收）。
        for _p, _y, _lv, _t in sorted(pending_inserts, key=lambda r: (r[0], r[1])):
            _y = float(_y)
            _idx = len(flat)
            for _k, (_klv, _kt, _kp) in enumerate(flat):
                _ky = float(anchors[_k].get("y") or 0.0)
                if _kp > _p or (_kp == _p and _ky > _y):
                    _idx = _k
                    break
            _g = H.locate_title(doc[_p - 1], _t)
            flat.insert(_idx, (_lv, _t, _p))
            anchors.insert(_idx, {
                "page": _p,
                "x": float(_g["x"]) if _g else 90.0,
                "y": float(_g["y"]) if _g else _y,
                "text": _g["text"] if _g else _t,
            })
    finally:
        H.PREFER_SHORT_TITLE = False
    hit = len(flat) - len(miss)

    entries = H.assign_end_pages(flat, doc.page_count)
    roots = H.group_children(entries)
    pdf_rel = C.rel(pdf)
    items, n = build_items(roots, anchors, book["key"], book.get("folder", ""),
                           book["prefix"], raw=bool(book.get("title_raw")),
                           root=book_root(book), title_map=book.get("title_map"),
                           en_tags=bool(book.get("en_tags")),
                           title_cleanup=bool(book.get("mag_title_cleanup")),
                           ref_paren=bool(book.get("strip_ref_paren")),
                           space_cleanup=bool(book.get("strip_title_spaces")))
    # 《4 版杂志》：剔除「纯英文标题」的假条目 —— 那是中文标题下面**另起一行印的英文副标题**
    # （14.1pt 与中文标题同档），被字号骨架误收成独立条目，正文为空。
    # ⚠️ 只在显式配置的书里生效；剔除的清单会打印出来供人工复核。
    if book.get("mag_title_cleanup"):
        _bad = [it for it in items
                if not it.get("node_page")
                and not re.search(r"[\u4e00-\u9fff]", it["title"])]
        if _bad:
            items = [it for it in items if it["id"] not in {x["id"] for x in _bad}]
            n -= len(_bad)
            print("    剔除纯英文标题（是上一条中文名的英文副标题，不是独立条目）："
                  + "、".join(x["title"][:28] for x in _bad))
    n_node = sum(1 for it in items if it.get("node_page"))

    pages_cov = len({p for it in items for p in range(it["pages"][0], it["pages"][1] + 1)})
    print(f"  {(book.get('folder') or book_root(book)):<12} {doc.page_count:>3} 页  {how:<18} "
          f"层级 {dict(sorted(lv_count.items()))}")
    print(f"    锚点命中 {hit}/{len(flat)}"
          + (f"（{len(miss)} 条退回坐标兜底）" if miss else "")
          + f"　条目 {len(items)}（封面页 {n_node}）　页码覆盖 {pages_cov}/{doc.page_count}")
    if miss:
        print("    未命中：" + "、".join(miss[:6]) + ("…" if len(miss) > 6 else ""))

    plan = {
        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "pdf": pdf_rel, "source_file": pdf_rel,
        "pdf_pages": doc.page_count, "root": book_root(book),
        "content_bottom": book["content_bottom"],
        "body_size": book["body_size"], "head_size": book["head_size"],
        "items": items,
    }
    if book.get("title_raw"):
        plan["title_raw"] = True
    if book.get("split_tail_headings"):
        plan["split_tail_headings"] = True
    if book.get("single_column"):
        plan["single_column"] = True
    if book.get("dedupe_dup_headings"):
        plan["dedupe_dup_headings"] = True
    if book.get("shots_count_headings"):
        plan["shots_count_headings"] = True
    if book.get("cap_depths"):
        plan["cap_depths"] = list(book["cap_depths"])
    if book.get("covers_in_pool"):
        plan["covers_in_pool"] = True
    if book.get("anchor_prefer_heading"):
        plan["anchor_prefer_heading"] = True
    if book.get("strip_ref_paren"):
        plan["strip_ref_paren"] = True
    doc.close()

    if write:
        out = C.REPORT_DIR / book_plan(book)
        C.REPORT_DIR.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        created, skipped = write_stubs(plan, force=force)
        print(f"    施工图 {C.rel(out)}　新建 stub {created}（跳过 {skipped}）")
    return plan


# ---------------------------------------------------------------- 恶魔（docx）

def read_docx_sequence(path) -> list[tuple[str, int, object]]:
    """按**文档真实顺序**读出段落与表格（python-docx 的 .paragraphs 会漏掉表格）。

    返回 [("p", 段号, 文本) | ("t", 表序号, 行×列)]。
    """
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    d = docx.Document(str(path))
    seq: list[tuple[str, int, object]] = []
    pi = ti = 0
    for child in d.element.body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            seq.append(("p", pi, Paragraph(child, d).text.strip()))
            pi += 1
        elif tag == "tbl":
            tb = Table(child, d)
            seq.append(("t", ti, [[c.text.strip() for c in r.cells] for r in tb.rows]))
            ti += 1
    return seq


def render_docx_chunk(chunk: list[tuple[str, int, object]]) -> str:
    """把一段文档流渲染成 Markdown：`•` 列表项合成列表，表格转 Markdown 表。"""
    import fill_from_pdf as F

    paras: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        if buf:
            paras.append("\n".join(buf))
            buf.clear()

    for kind, _idx, obj in chunk:
        if kind == "t":
            flush()
            # ⚠️ 单元格里可能带硬换行（「Demon of Old (Monsters 1,\np. 10)」），
            #    直接吐出去会把 Markdown 表格**拦腰切断**，必须先压成单行。
            rows = [[re.sub(r"\s+", " ", str(c or "")).strip() for c in r] for r in obj]
            md = F.md_table(rows)
            if md:
                paras.append(md)
            continue
        t = str(obj or "").strip()
        if not t:
            flush()
            continue
        if t[0] in "•·":
            buf.append("- " + t.lstrip("•· ").strip())
            continue
        flush()
        paras.append(t)
    flush()
    return "\n\n".join(p for p in paras if p).strip()


def process_demon(book: dict, write: bool = False, force: bool = False) -> dict:
    """恶魔：docx 无任何标题样式 → 按**段号**人工骨架切段，直接写 content。"""
    src = book_pdf(book)
    if not src.exists():
        C.die(f"找不到源文件：{src}")
    seq = read_docx_sequence(src)
    pos: dict[int, int] = {idx: i for i, (k, idx, _) in enumerate(seq) if k == "p"}
    ents = book["entries"]

    # 表格不用手动插：read_docx_sequence 是按 XML 保序读的，表本来就在它该在的位置，
    # 按段号切段自然会把它带进所属条目。（先前又按 tables_after 注入过一次，
    # 实测《属性》里的 ST 表整张出现了两遍。）
    n_tables = sum(1 for k, _i, _o in seq if k == "t")

    chunks: list[tuple[tuple, list]] = []
    for n, (lv, pi, title) in enumerate(ents):
        start = pos[pi] + 1
        end = pos[ents[n + 1][1]] if n + 1 < len(ents) else len(seq)
        chunks.append(((lv, pi, title), list(seq[start:end])))

    flat = [(lv, t, pi) for lv, pi, t in ents]
    lv_count: dict[int, int] = {}
    for lv, _, _ in flat:
        lv_count[lv] = lv_count.get(lv, 0) + 1
    entries = H.assign_end_pages(flat, max(pos.values()) + 1)
    roots = H.group_children(entries)
    items, n_item = build_items(roots, [None] * len(flat), book["key"],
                                book.get("folder", ""), book["prefix"], raw=True,
                                root=book_root(book))

    # ⚠️ 不能按标题找对应条目：恶魔这边重名很多（「属性」「攻击」「防御」「缺陷」
    #    「其他特性」在 4 个子类下各出现一次），按标题匹配只会全部落到第一个上。
    #    build_items 是**前序遍历**，产出顺序与 flat 完全一致，用下标一一对应。
    if len(items) != len(chunks):
        C.die(f"条目数 {len(items)} 与切段数 {len(chunks)} 不一致")
    bodies = {items[n]["id"]: render_docx_chunk(c) for n, (_ent, c) in enumerate(chunks)}

    src_rel = C.rel(src)
    pages_cov = len({p for it in items for p in range(it["pages"][0], it["pages"][1] + 1)})
    print(f"  {book['folder']:<12} {len(seq):>4} 段  人工骨架（{len(flat)} 条）"
          f"　层级 {dict(sorted(lv_count.items()))}")
    print(f"    条目 {n_item}（封面页 {sum(1 for it in items if it.get('node_page'))}）"
          f"　段覆盖 {pages_cov}/{max(pos.values()) + 1}"
          f"　表格 {n_tables} 张（按文档序随段落切分）")
    empty = [i for i, b in bodies.items() if len(b.strip()) < 30]
    print(f"    有内容 {len(items) - len(empty)} 条，几乎为空 {len(empty)} 条")
    for e in empty[:8]:
        it = next(x for x in items if x["id"] == e)
        print(f"      · {e}  {it['title']}")

    plan = {
        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "pdf": src_rel, "source_file": src_rel, "root": book_root(book),
        "title_raw": True, "notes": book.get("notes", ""),
        "items": items,
    }
    if write:
        out = C.REPORT_DIR / book_plan(book)
        C.REPORT_DIR.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        # ⚠️ 写盘前的结构护栏（与 write_stubs 同一条）：**恶魔这一支原来是裸写**。
        #    病根见 guard_plan_targets 的注释：盘上结构被后续会话改过、施工图没跟 →
        #    「目标已存在就跳过」这条保证失效，重跑会把旧书按过时结构重建
        #    （2026-09-28 的两起事故）。**必须在第一个 write 之前跑。**
        _targets = []
        for _it in items:
            _d = C.CONTENT_DIR.joinpath(
                *[C.safe_filename(s) for s in _it["category"].split("/")])
            _targets.append(_d / f"{_it['id']}.md")
        guard_plan_targets(plan, [C.rel(t) for t in _targets])
        created = skipped = 0
        for it in items:
            target_dir = C.CONTENT_DIR.joinpath(
                *[C.safe_filename(s) for s in it["category"].split("/")])
            target = target_dir / f"{it['id']}.md"
            if target.exists() and not force and (target.stat().st_size > 0):
                skipped += 1
                continue
            meta = {
                "id": it["id"], "title": it["title"], "title_source": "heading",
                "category": it["category"], "order": it["order"], "tags": [],
                "source": {"file": src.name, "key": src_rel, "pages": it["pages"],
                           "unit": book.get("unit", "")},
                "status": "draft", "notes": book.get("notes", ""),
            }
            if it.get("subs"):
                meta["notes"] = ("含小节：" + "、".join(it["subs"]) + "；"
                                 + meta["notes"]).strip("；")
            if it.get("node_page"):
                meta["node_page"] = True
            C.write_text(target, C.dump_front_matter(meta, bodies[it["id"]] + "\n"))
            created += 1
        print(f"    施工图 {C.rel(out)}　写入条目 {created}（跳过 {skipped}）")
    return plan


# ---------------------------------------------------------------- 龙（标题与正文同字号）

def read_pdf_lines(doc) -> list[tuple[int, float, float, float, str, bool]]:
    """整本 PDF 的行，按 (页, y, x) 排好。

    返回 (页, y, x0, 字号, 文本, 是否粗体)。
    ⚠️ 这里**不用** fill_from_pdf 那套分栏/表格识别：龙这本书的属性块
       （ST/DX/IQ 三栏，9.5pt）和正文在 y 上是**交错**的（实测 p2 的属性行
       y=362.5 夹在正文 y=355.4 与 y=371.0 之间），表格重建会把它切成
       缺值的半张表，还会把「基本移动：6（空中移动13）」甩到正文末尾。
    """
    out: list[tuple[int, float, float, float, str, bool]] = []
    for pno in range(doc.page_count):
        rows = []
        for b in doc[pno].get_text("dict")["blocks"]:
            if b.get("type") != 0:
                continue
            for l in b["lines"]:
                spans = [s for s in l["spans"] if s["text"].strip()]
                if not spans:
                    continue
                t = "".join(s["text"] for s in spans).strip()
                if not t:
                    continue
                rows.append((round(l["bbox"][1], 1), round(l["bbox"][0], 1),
                             round(max(s["size"] for s in spans), 1), t,
                             any("Bold" in (s["font"] or "") for s in spans)))
        rows.sort(key=lambda r: (r[0], r[1]))
        for y, x, sz, t, bold in rows:
            out.append((pno + 1, y, x, sz, t, bold))
    return out


def levels_by_font(doc, book: dict) -> tuple[list[tuple], list[dict], list[str], list[str]]:
    """按**字号**重建层级（书签只有章、没有下层时用）。

    章标题优先取**书签 L1**：它带精确坐标，而且比页面上的文字更规范
    （《魔法》的 26pt 是「第一章-魔法总纲PRINCIPLES OF MAGIC」短横线版，
     书签里是「第一章：魔法总纲」）。其余层级按 `font_levels` 的字号阈值判定。

    `font_levels`: [(字号下限, 层级), …]，降序；第一个命中的生效。
    例：`[(17.0, 2), (15.0, 3), (13.0, 4)]`。

    ⚠️ 标题会**折行**（26pt 45 行 → 28 章；16pt「…CASTING SPELLS WHILE」+
    「MAINTAINING OTHER SPELLS」）。合并判据：同页 + 同层级 + y 差 < 字号×2.2
    （16pt 折行差 31.2 < 35.2 ✓，两条独立标题差 62.4 > 35.2 ✓）。
    只合并**同来源**的相邻行，书签与字号标题之间不合并。

    返回 (flat, anchors, miss, merged_log)。
    """
    levels = book["font_levels"]
    lines = read_pdf_lines_ex(doc)
    raw, dests = read_bookmarks(doc)
    cbottom = float(book.get("content_bottom") or 1e9)
    keep_fonts = book.get("font_include") or ()
    overrides = [(re.compile(p), lv) for p, lv in (book.get("level_overrides") or [])]

    heads: list[tuple] = []        # (page, y, level, title, x, size, src)
    for i, (lv, t, p) in enumerate(raw):
        if lv != 1:
            continue
        d = dests[i] if i < len(dests) else {}
        y = float(d.get("y") or 0.0)
        heads.append((p, y, 1, t, float(d.get("x") or 90.0), 0.0, "bm"))
    fmax = float(book.get("font_max", 1e9))
    for p, y, x, sz, fo, t, _bold in lines:
        # ⚠️ 版心之外的行整段丢掉：本书（大规模战斗）每页页脚印着 **30pt 的章节名**，
        #    不过滤的话 30pt 会被判成"节"，每页多出一条假条目。
        if y > cbottom:
            continue
        # font_page_excludes：整页排除（{页号: 备注}）。vol.2 的 p1 篇名/p2 目录页
        # 的 22pt 大字会被字号分支判成生物名（无书签兜底），整页跳过最稳。
        if p in (book.get("font_page_excludes") or {}):
            continue
        # skip_titles：字号分支同样支持（MGSPELL 章题「二十一章-植物系法术」不成条）
        if t in (book.get("skip_titles") or ()):
            continue
        # ⚠️ 字体白名单：那本书的页眉角上印着 InDesign 的**色板名**（「Cyan」，26.2pt
        #    MyriadPro），字号正好落进节标题的区间，只能靠字体排除。
        if keep_fonts and not any(f in fo for f in keep_fonts):
            continue
        # ⚠️ 章那一级的**超大字号要跳过**：章标题已经由书签提供了，
        #    不跳过的话 26pt 的 45 行又会被判成 L2，多出 20 来条假章节。
        if sz > fmax:
            continue
        lv = None
        for thr, cand in levels:
            if sz >= thr:
                lv = cand
                break
        if lv is None:
            continue
        # 同一字号里混着"章"和"大节"时（36pt 既印章名也印大节名），用标题形态再分一次
        for pat, olv in overrides:
            if pat.match(t):
                lv = olv
                break
        heads.append((p, y, lv, t, x, sz, "font"))
    heads.sort(key=lambda h: (h[0], h[1]))

    merged: list[tuple] = []
    log: list[str] = []
    for h in heads:
        if merged:
            pv = merged[-1]
            same = pv[0] == h[0] and pv[2] == h[2] and pv[6] == h[6]
            gap = h[1] - pv[1]
            limit = max(pv[5], h[5]) * 2.2
            # ⚠️ 还必须**同栏**：双栏书里左右栏的标题 y 常常只差十几个点
            #    （《大规模战斗》p7 左栏「运输重量(WT)」y=495.2 与右栏「费用」y=482.6
            #     只差 12.6），光看 y 差会把两栏的标题并成一个。
            #    折行的行内 x 基本不变（居中标题最多偏半个字），所以用「x 差 <= 字号」当同栏判据。
            same_col = abs(h[4] - pv[4]) <= max(pv[5], h[5])
            if same and same_col and 0 < gap < limit:
                nt = pv[3].rstrip() + " " + h[3].lstrip()
                log.append(f"p{h[0]} {pv[3][:24]} + {h[3][:24]} -> {nt[:40]}")
                merged[-1] = (h[0], h[1], h[2], nt, pv[4], pv[5], pv[6])
                continue
        merged.append(h)

    flat = [(lv, t, p) for p, _y, lv, t, _x, _sz, _s in merged]
    anchors = [{"page": p, "x": x, "y": y, "text": t}
               for p, y, _lv, t, x, _sz, _s in merged]
    miss = [t for p, y, _lv, t, _x, _sz, _s in merged
            if y <= 0 and p <= doc.page_count]
    return flat, anchors, miss, log


_LABEL_RE = re.compile(r"^([A-Za-z][A-Za-z ]{0,12}|[\u4e00-\u9fff]{1,8})[：:]")


def render_attr_rows(lines: list[tuple]) -> list[str]:
    """把属性块的行重排成紧凑文本（每行一条属性，列间两个空格）。

    属性块的排布是「3 列 × 5 行」，但导出时有的单元格会折行，且折行碎片的
    y 会落到**下一行**上（实测「动13）」在 y=385.3，而它的前半截
    「基本移动：6（空中移」在 y=374.2）。所以：

      1) 按 y 分行（容差 4.5pt，把「SM：+3」并回 HT 那一行）；
      2) 把每个单元格按 x 聚类归到列；
      3) 没有「名：」标签的碎片，并到**上方最近的同列**单元格上。
    """
    lines = sorted(lines, key=lambda r: (r[1], r[0]))          # (y, x)
    rows: list[dict] = []
    for x, y, t in lines:
        if rows and abs(rows[-1]["y"] - y) <= 4.5:
            rows[-1]["cells"].append((x, t))
        else:
            rows.append({"y": y, "cells": [(x, t)]})
    if not rows:
        return []
    centers: list[float] = []
    for x in sorted(x for r in rows for x, _ in r["cells"]):
        if not centers or x - centers[-1] > 20:
            centers.append(x)
    grid: dict[tuple[int, int], str] = {}
    for ri, r in enumerate(rows):
        for x, t in sorted(r["cells"]):
            ci = min(range(len(centers)), key=lambda i: abs(centers[i] - x))
            if not _LABEL_RE.match(t):
                up = max((k for k in grid if k[1] == ci and k[0] < ri), default=None)
                if up is not None:
                    grid[up] += t
                    continue
            grid[(ri, ci)] = t
    out = []
    for ri in range(len(rows)):
        cells = [grid.get((ri, ci), "") for ci in range(len(centers))]
        cells = [c for c in cells if c]
        if cells:
            out.append("   ".join(cells))
    return out


def _join_text(a: str, b: str) -> str:
    """续行拼接：中西文之间按需补一个空格，中文之间直接接上。"""
    if not a:
        return b
    if re.search(r"[A-Za-z0-9]$", a) and re.match(r"^[A-Za-z0-9]", b):
        return a + " " + b
    return a + b


# 行首形态：编号条目（「1.变换形态（人类）：」「6-重新再投两次。」）
_NUM_ITEM_RE = re.compile(r"^\d+\s*[.、．)）]\s*\S|^\d+\s*[-—–]\s*\S")
# 行首形态：「名：」标签行（「内在防御：…」「分类：凡裔Mundane。」「技能：」）
_LEAD_LABEL_RE = re.compile(r"^[A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff ]{1,9}[：:]")
_SENT_END_RE = re.compile(r"[。！？…”』」）]$")


def render_dragon_slice(lines: list[tuple]) -> str:
    """一段（两个标题之间）→ Markdown 正文。

    分段判据（原书正文首行缩进到 x≈111，续行回到 x≈90）：
      · `x >= 105`            → 段首缩进，新段
      · `1.` / `6-` 开头的行   → 编号条目，新段（原书里它们不缩进）
      · 上一行以句末标点收尾，且本行以「名：」开头 → 新段
        （「内在防御：…」「分类：…」这类注记行也不缩进，但确实另起一段）

    属性块（字号 ≤9.7）单独攒起来，等**下一段真正开始**时才吐出去——
    这样它会落在该在的位置，而不会插进某段中间。
    """
    paras: list[str] = []
    cur: list[str] = []
    attrs: list[tuple] = []

    def flush_para() -> None:
        if cur:
            s = ""
            for frag in cur:
                s = _join_text(s, frag)
            if s.strip():
                paras.append(s.strip())
            cur.clear()

    def flush_attrs() -> None:
        if attrs:
            blk = render_attr_rows([(x, y, t) for _p, y, x, _s, t, _b in attrs])
            if blk:
                # 用列表渲染：Markdown 会把单个换行折成空格，一段属性就糊成一坨了；
                # 加 "- " 让每一行属性（ST/HP/基本速度…）各占一行。
                paras.append("\n".join("- " + b for b in blk))
            attrs.clear()

    for _p, y, x, size, t, _b in lines:
        if size <= 9.7:                      # 属性行
            attrs.append((_p, y, x, size, t, _b))
            continue
        starts_new = x >= 105
        if not starts_new and _NUM_ITEM_RE.match(t):
            starts_new = True
        if not starts_new and cur and _SENT_END_RE.search(cur[-1]) \
                and _LEAD_LABEL_RE.match(t):
            starts_new = True
        if starts_new:
            flush_para()
            flush_attrs()
        cur.append(t)
    flush_para()
    flush_attrs()
    return "\n\n".join(p for p in paras if p).strip()


def process_dragon(book: dict, write: bool = False, force: bool = False) -> dict:
    """龙：0 书签 + 标题与正文**同字号** → 人工骨架 + 专用切段。

    走不了 fill_from_pdf：它的标题判定靠字号，这里完全没有字号差；
    表格识别也会被交错的属性块带偏。但条目结构简单，按标题精确位置切片即可。
    """
    import pymupdf

    src = book_pdf(book)
    if not src.exists():
        C.die(f"找不到源文件：{src}")
    doc = pymupdf.open(str(src))
    lines = read_pdf_lines(doc)

    ents = book["entries"]
    # 精确定位每条标题所在的行；同时校验顺序单调（防止命中正文里的同名行）
    head_idx: list[int] = []
    miss: list[str] = []
    for _lv, page, title in ents:
        key = H.norm(title)
        hit = next((i for i, (p, _y, _x, _s, t, _b) in enumerate(lines)
                    if p == page and H.norm(t) == key), None)
        if hit is None:
            miss.append(title)
            hit = next((i for i, (p, _y, _x, _s, t, _b) in enumerate(lines)
                        if p == page and key in H.norm(t)), None)
        head_idx.append(hit)
    if any(h is None for h in head_idx):
        C.die("以下标题没能在指定页上定位到：" + "、".join(miss))

    # 单调性检查（命中正文同名行会立刻暴露）
    order = [(lines[h][0], lines[h][1]) for h in head_idx]
    bad = [(ents[i][2], order[i - 1], order[i])
           for i in range(1, len(order)) if order[i] < order[i - 1]]
    if bad:
        C.die("标题顺序不单调，可能命中了正文里的同名行：" + str(bad[:3]))

    flat = [(lv, t, p) for lv, p, t in ents]
    lv_count: dict[int, int] = {}
    for lv, _, _ in flat:
        lv_count[lv] = lv_count.get(lv, 0) + 1
    entries = H.assign_end_pages(flat, doc.page_count)
    roots = H.group_children(entries)

    anchors = []
    for i, h in enumerate(head_idx):
        p, y, x, _s, t, _b = lines[h]
        anchors.append({"page": p, "x": x, "y": y, "text": t})
    items, n_item = build_items(roots, anchors, book["key"], book.get("folder", ""),
                                book["prefix"], raw=True,
                                root=book_root(book), title_map=book.get("title_map"))

    slices = []
    for i, h in enumerate(head_idx):
        end = head_idx[i + 1] if i + 1 < len(head_idx) else len(lines)
        slices.append(lines[h + 1:end])          # 标题行**不进正文**

    if len(items) != len(slices):
        C.die(f"条目数 {len(items)} 与切片数 {len(slices)} 不一致")
    bodies = {items[n]["id"]: render_dragon_slice(sl)
              for n, sl in enumerate(slices)}

    src_rel = C.rel(src)
    lv_show = dict(sorted(lv_count.items()))
    print(f"  {(book.get('folder') or book_root(book)):<12} {doc.page_count:>3} 页　行 {len(lines):>4}"
          f"　人工骨架（{len(flat)} 条）　层级 {lv_show}")
    print(f"    标题定位 {len(flat)}/{len(flat)}"
          f"　条目 {n_item}（封面页 {sum(1 for it in items if it.get('node_page'))}）")
    lens = sorted(bodies.values(), key=len)
    print(f"    正文长度：中位 {len(lens[len(lens)//2])}　最短 {len(lens[0])}"
          f"　最长 {len(lens[-1])}　合计 {sum(len(b) for b in lens)}")
    empty = [i for i, b in bodies.items() if len(b.strip()) < 30]
    if empty:
        print(f"    几乎为空 {len(empty)} 条：{empty[:6]}")
    doc.close()

    for n, it in enumerate(items):
        it["content_len"] = len(bodies[it["id"]])
    plan = {
        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "pdf": src_rel, "source_file": src_rel, "root": book_root(book),
        "title_raw": True, "cut": "dragon-manual",
        "items": items,
    }
    if write:
        out = C.REPORT_DIR / book_plan(book)
        C.REPORT_DIR.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        # ⚠️ 写盘前的结构护栏（同 write_stubs）：**龙这一支原来也是裸写**。
        #    见 guard_plan_targets 的注释（「目标已存在就跳过」在结构漂移后失效）。
        _targets = []
        for _it in items:
            _d = C.CONTENT_DIR.joinpath(
                *[C.safe_filename(s) for s in _it["category"].split("/")])
            _targets.append(_d / f"{_it['id']}.md")
        guard_plan_targets(plan, [C.rel(t) for t in _targets])
        created = skipped = 0
        for it in items:
            target_dir = C.CONTENT_DIR.joinpath(
                *[C.safe_filename(s) for s in it["category"].split("/")])
            target = target_dir / f"{it['id']}.md"
            if target.exists() and not force:
                skipped += 1
                continue
            meta, _ = C.parse_front_matter(C.read_text(target)) if target.exists() else ({}, "")
            meta = C.normalize_fm(meta) if meta else {}
            meta.update({
                "id": it["id"], "title": it["title"], "title_source": "heading",
                "category": it["category"], "order": it["order"],
                "source": {"file": src.name, "key": src_rel, "pages": it["pages"]},
                "status": "draft",
            })
            meta.setdefault("tags", [])
            meta["notes"] = ("含小节：" + "、".join(it["subs"])) if it.get("subs") else ""
            if it.get("node_page"):
                meta["node_page"] = True
            C.write_text(target, C.dump_front_matter(meta, bodies[it["id"]] + "\n"))
            created += 1
        print(f"    施工图 {C.rel(out)}　写入条目 {created}（跳过 {skipped}）")
    return plan


def prune_book(key: str, write: bool = False) -> tuple[int, int, list[str]]:
    """删掉本书 content 目录下**不在施工图里**的文件（标题洗牌后的残骸）。

    改标题清洗规则、改书名节点，都会让 id 位移，上一次写盘留下的文件就成了孤儿
    ——它们仍是 stub/draft，会白白混进站点，还会造成 id 重复（实测龙的
    「锥形」与「锥形（Cone）」两个目录各躺着一份同名条目）。
    只按「stem 不在施工图 id 集合里」判定，空目录顺手收掉。
    """
    for b in ALL_BOOKS:
        if b["key"] != key:
            continue
        root = book_dir(b)
        plan_file = C.REPORT_DIR / book_plan(b)
        if not plan_file.exists():
            C.die(f"没有施工图 {C.rel(plan_file)}，先跑 --book {key} --write")
        want = {it["id"] for it in
                json.loads(plan_file.read_text(encoding="utf-8"))["items"]}
        # ⚠️ 判据要用**完整路径**而不是文件名：同一本书里 rglob 到的两个文件可能同 id
        #    （实测龙的 `锥形/` 与 `锥形（Cone）/` 各躺着一份 `DFM4020301-边栏：…`，
        #     只比 stem 会认为两份都"在施工图里"，孤儿就删不掉）。
        #    也**不能用 exists() 判断**——site/ 里可能有同名残留。
        expected = set()
        for it in json.loads(plan_file.read_text(encoding="utf-8"))["items"]:
            d = C.CONTENT_DIR.joinpath(
                *[C.safe_filename(s) for s in it["category"].split("/")])
            expected.add((d / f"{it['id']}.md").resolve())
        stale = []
        for f in root.rglob("*.md"):
            if f.resolve() not in expected:
                meta, _ = C.parse_front_matter(C.read_text(f))
                stale.append((f, str(meta.get("status") or "")))
        if write:
            for f, _st in stale:
                f.unlink()
            for d in sorted((p for p in root.rglob("*") if p.is_dir()),
                            key=lambda p: -len(p.parts)):
                try:
                    if not any(d.iterdir()):
                        d.rmdir()
                except Exception:
                    pass
        return (len(want), sum(1 for _ in root.rglob("*.md")),
                [C.rel(f) for f, _st in stale])
    C.die(f"没有 key = {key} 的配置")


def main() -> None:
    ap = argparse.ArgumentParser(description="《地城奇幻》骨架生成")
    ap.add_argument("--list", action="store_true", help="列出配置")
    ap.add_argument("--book", default="", help="只处理某一个 key（1/2/3/5/12/19/M4/M5/H）")
    ap.add_argument("--auto", action="store_true", help="处理 5 本自动本")
    ap.add_argument("--manual", action="store_true", help="处理 2 本人工骨架本（龙 / 恶魔）")
    ap.add_argument("--horror", action="store_true", help="处理恐怖（GURPS Horror，自动书签）")
    ap.add_argument("--prune", default="", metavar="KEY",
                    help="删掉该本 content 目录下不在施工图里的孤儿文件（KEY=1/2/…/M5）")
    ap.add_argument("--dry-run", action="store_true", help="只预演，不写盘（默认）")
    ap.add_argument("--write", action="store_true", help="写施工图 + content 骨架")
    ap.add_argument("--force", action="store_true", help="覆盖已存在的 stub")
    ap.add_argument("--emit-outline", action="store_true",
                    help="打印忍者/龙/恶魔 三本的人工骨架表（不写盘）")
    args = ap.parse_args()

    if args.prune:
        n_want, n_have, stale = prune_book(args.prune, write=args.write)
        print(f"  施工图 {n_want} 条　磁盘 {n_have} 个 md　孤儿 {len(stale)} 个"
              + ("（已删除）" if args.write else "（加 --write 删除）"))
        for x in stale[:14]:
            print(f"      · {x}")
        if len(stale) > 14:
            print(f"      …… 另有 {len(stale) - 14} 个")
        return

    if args.list:
        print(f"默认顶层分类 {ROOT_CATEGORY}　默认源目录 {C.rel(PDF_DIR)}\n")
        for b in ALL_BOOKS:
            print("  key %-4s prefix %-5s root %-10s folder %-12s %s" % (
                b["key"], b["prefix"], book_root(b), b.get("folder") or "(独立成书)",
                b["file"]))
        print("\n  人工骨架本：12 忍者（层级表）/ M4 怪物4 龙（页+整行匹配）"
              "/ M5 怪物5 恶魔（docx 段号）；H 恐怖走自动书签。")
        return

    if args.emit_outline:
        emit_outline()
        return

    if args.book:
        sel = [b for b in ALL_BOOKS if b["key"] == args.book]
        if not sel:
            C.die(f"没有 key = {args.book} 的配置（可选：{[b['key'] for b in ALL_BOOKS]}）")
        targets = sel
    elif args.manual:
        targets = [DRAGON, DEMON]
    elif args.auto:
        targets = BOOKS
    elif args.horror:
        targets = [HORROR]
    else:
        C.die("请用 --list / --auto / --manual / --horror / --book K / --emit-outline 指定要做什么")

    root_show = "/".join(sorted({book_root(b) for b in targets}))
    print(f"=== 《{root_show}》{'写盘' if args.write else '预演'} ===\n")

    def run(b: dict, w: bool):
        if b.get("cut") == "dragon-manual":
            return process_dragon(b, write=w, force=args.force)
        if b.get("entries") and b["file"].lower().endswith(".docx"):
            return process_demon(b, write=w, force=args.force)
        return process(b, write=w, force=args.force)

    if args.write:
        total_new = 0
        for b in targets:
            plan = run(b, True)
            if plan:
                total_new += len(plan["items"])
        print(f"\n合计条目 {total_new}")
    else:
        for b in targets:
            run(b, False)


# ---------------------------------------------------------------- 人工骨架（三本）

def emit_outline() -> None:
    """打印 忍者 / 龙 / 恶魔 三本的人工骨架表，等用户确认。"""
    import pymupdf

    # --- 忍者：层级表已固化，直接展示切分结果 ---
    print("=" * 78)
    print("【12 忍者】书签全平铺 → 人工层级表（%d 条）" % len(NINJA["levels"]))
    print("=" * 78)
    doc = pymupdf.open(str(PDF_DIR / NINJA["file"]))
    raw, _ = read_bookmarks(doc)
    flat = apply_levels(raw, NINJA["levels"])
    for lv, t, p in flat:
        print("  %sL%d p%-3d %s" % ("  " * (lv - 1), lv, p, clean_display(t) or t))
    doc.close()

    # --- 龙 / 恶魔：打印标题候选，供人工定层级 ---
    print()
    print("=" * 78)
    print("【M4 怪物4 龙】无书签 + 标题与正文同字号 → 需要人工骨架")
    print("=" * 78)
    doc = pymupdf.open(str(PDF_DIR / "GURPS地城奇幻-怪兽4-龙.pdf"))
    print("  已确认的章（`第X章——` 前缀）：")
    for i in range(doc.page_count):
        for b in doc[i].get_text("dict")["blocks"]:
            if b.get("type") != 0:
                continue
            for l in b["lines"]:
                t = "".join(s["text"] for s in l["spans"]).strip()
                if re.match(r"^第[一二三四五六七八九十]+章", t):
                    print("    p%-3d %s" % (i + 1, t))
    print("  候选小节（正文左缘 x<92、短行、无句末标点；排除属性行/表格行）：")
    seen = 0
    for i in range(doc.page_count):
        for b in doc[i].get_text("dict")["blocks"]:
            if b.get("type") != 0:
                continue
            for l in b["lines"]:
                t = "".join(s["text"] for s in l["spans"]).strip()
                if not (t and 2 <= len(t) <= 22 and l["bbox"][0] < 92):
                    continue
                if t[-1] in "。！？；：,;.!?":
                    continue
                if re.match(r"^(ST|DX|IQ|HT|HP|Will|Per|FP|SM|DR|Dodge|Parry|Move|Speed|闪避|攻击|防御)", t):
                    continue
                if not re.search(r"[\u4e00-\u9fff]", t):
                    continue
                print("    p%-3d y=%-5.0f %s" % (i + 1, l["bbox"][1], t))
                seen += 1
    print("    （共 %d 条候选）" % seen)
    doc.close()

    print()
    print("=" * 78)
    print("【M5 怪物5 恶魔】docx，672 段全 Normal 样式 → 需要人工骨架")
    print("=" * 78)
    try:
        import docx
    except ImportError:
        print("  python-docx 未安装，跳过")
        return
    d = docx.Document(str(PDF_DIR / "GURPS地城奇幻：怪物5 恶魔（粗校版）.docx"))
    paras = [x.text.strip() for x in d.paragraphs]
    print("  章（`数字.` 开头）：")
    for i, t in enumerate(paras):
        if re.match(r"^\d+[.、]\s*\S", t) and len(t) <= 30:
            print("    #%-4d %s" % (i, t))
    print("  边栏：")
    for i, t in enumerate(paras):
        if t.startswith("边栏"):
            print("    #%-4d %s" % (i, t[:50]))
    print("  候选小节（≤22 字、非列表项、非引导句）：")
    n = 0
    for i, t in enumerate(paras):
        if not (2 <= len(t) <= 22):
            continue
        if re.match(r"^\d+\s*[-—–,、.]", t):      # 「3-高痛阈。」这类列表项
            continue
        if t[-1] in "。：:":                        # 句末标点 / 引导句
            continue
        print("    #%-4d %s" % (i, t))
        n += 1
    print("    （共 %d 条候选；正文段落 %d 段，另有短段 %d 条被判为列表项/引导句）"
          % (n, len(paras), len([p for p in paras if 0 < len(p) <= 22]) - n))
    print("  表格：%d 张" % len(d.tables))


if __name__ == "__main__":
    main()
