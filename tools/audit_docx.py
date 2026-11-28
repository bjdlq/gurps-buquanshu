#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""docx 源 ↔ content/ 对源审计 —— 第三十一轮新增（规范 §5.14）。

背景（用户 2026-10-11 连环反馈后立项）：`audit_text.py` / `audit_pages.py` 只吃
**PDF 施工图**，docx/txt 通路入库的书（丧尸、飓风、战术射击、魔法分册……）从来没有
对源核对 —— 「表格没做、段内拍平、正文放错条目」在现有闸门下不可见。这就是
「错位/表格/换行屡禁不止」的系统性根因。

本工具做什么：给定一本 docx 书（源 docx 路径 + content 顶层分类名），把
`magtoc_docx.read_docx()` 读出的**全部非空段落与表格内容**作为语料，逐条核对
content/ 里的条目正文：

  缺行    源 docx 里的一行（≥14 字）在整本书的条目正文里找不到（松匹配）。
  空条目  正文 < 40 字的非节点条目。
  孤儿表  源 docx 里 ≥3 行 × ≥2 列的真表格，其单元格内容在 content 侧找不到
          （表格没做 / 压扁的信号）。
  劈字    content 侧 1~2 字的孤立段落 ≥8 个连片（碎段-劈字信号）。

判据刻意宽松（只抓「整行丢失」，不做顺序检查）：docx 的段落边界就是渲染边界，
错位问题主要靠逐条通读；本工具的价值是把**丢内容**变成可复跑的常驻闸门。

用法：
    $PY tools/audit_docx.py --file "文本/GURPS战术射击.docx" --book 战术射击 [--end-seq N]
    $PY tools/audit_docx.py --all        # 跑 BOOKS 里登记的全部 docx 书

报告写 work/reports/audit-docx-<书名>.md（含逐条证据）。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import common as C  # noqa: E402

# docx 通路的书（源文件 ↔ content 顶层分类）。
# ⚠️ 第六十六轮起 start_seq/end_seq 一律是**非空段（ne）序号**（见 load_docx docstring）；
#   与 magtoc_docx.BOOKS 的 end_seq（raw 绝对下标）语义不同，不可互相抄写。
#   旧 raw 值已全部换算并经 --all 前后对比验证（基线存 work/r66_入库/baseline-audit/）。
BOOKS = [
    {"file": "文本/GURPS战术射击.docx", "book": "战术射击（未人工校对）", "end_seq": 1110},
    {"file": "文本/泛统丧尸(中文版).docx", "book": "丧尸（未人工校对）"},
    # 封二版权区与目录页按第二十二轮拍板不入库 → start_seq 截（本文档无空段，raw=ne）
    {"file": "文本/泛统丧尸：第一天（中文翻译）.docx", "book": "丧尸：第一天（未人工校对）", "start_seq": 219},
    {"file": "文本/GURPS飓风 第一章：风暴前夕.docx", "book": "飓风"},
    # （源路径曾误写为「文本/阈值限制魔法.docx」——实际文件名带 GURPS 前缀，
    #   导致此书从未被 --all 审计过，2026-10-30 第六十六轮修正）
    {"file": "文本/GURPS阈值限制魔法.docx", "book": "阈值限制魔法"},
    {"file": "文本/另类仪式路径魔法.docx", "book": "另类仪式路径魔法"},
    {"file": "文本/土系魔法.docx", "book": "魔法分册"},
    {"file": "文本/水系法术.docx", "book": "魔法分册"},
    {"file": "文本/阴谋论/GURPS阴谋论（前两章）.docx", "book": "阴谋论"},
    {"file": "文本/阴谋论/GURPS阴谋论 第三章 阴谋组织ILLUMINATED GROUPS.docx", "book": "阴谋论"},
    {"file": "文本/阴谋论/GURPS阴谋论第四章.docx", "book": "阴谋论"},
    # DF-Spells（第七十五轮）：目录占位 ne 0-1 不入 audit；正文含速查页，从 ne 2（速查 H1，raw 3）起。
    #   语料中段的 书名/版权页+手工目录（raw 36-127，~100 行）与书尾 法术记录单版权行（raw 2138-2142）
    #   按规范不入库 → exempt_re 剔除（目录行以 ……页码 结尾）
    {"file": "文本/GURPS地城奇幻/GURPS地城奇幻 - Spells.docx", "book": "地城奇幻/法术（未人工校对）",
     "start_seq": 2, "skip_headings": True,
     "exempt_re": [r"……\s*\d+$", r"^作者 SEAN PUNCH", r"^内页插图", r"^基于 Steve Jackson",
                   r"均为 Steve Jackson Games", r"^未经出版商许可", r"^审稿：Jason",
                   r"版权 © 2017", r"^\[全书完\]$", r"^本表仅供个人使用", r"^法术记录单",
                   # 以下 5 条已人工核实存在：前者是 Normal 样式的节标题（标题入 frontmatter）；
                   # 后 4 条因《功绩》→《功业》术语归一（第七十五轮）致 4-gram 失配
                   r"^魔法仪式（Magic Rituals）$", r"^就觅食（", r"^以十倍正常消耗",
                   r"目标恶心；见", r"目标被物理震慑（"]},
    # DF-MagicItems（第七十六轮）：目录/版权区 ne 1-86 不入 audit，正文从 ne 87（书首题词，raw 87）起。
    #   subs = 入库术语归一（《功绩》→《功业》r75 同源、delver 定名 §3.1.4a、武技→武术、elixir 补译）；
    #   exempt = 译者 HTML 注释、封底广告（§3.8 同类）、被拆的署名行、3 处等级缩放行（正文已还原成
    #   Markdown 表）、5 个 Normal 样式的特殊武器附魔标题（已提升为标题入 frontmatter）
    {"file": "文本/GURPS地城奇幻/GURPS地城奇幻 - Magic Items.docx", "book": "地城奇幻/魔法物品（未人工校对）",
     "start_seq": 87, "skip_headings": True,
     "subs": [["《功绩》", "《功业》"], ["探窟织带", "探索织带"], ["探窟者", "探索者"],
              ["《GURPS武技：角斗士》", "《GURPS武术：角斗士》"], ["《GURPS武技》", "《GURPS武术》"],
              ["的 elixir 和", "的灵药和"]],
     "exempt_re": [r"^<!--", r"^【封底广告】", r"^——泽菲拉，法师 \[1\]",
                   r"^天生战争领袖等级", r"^圣洁等级", r"^生存专家等级",
                   r"^腐蚀武器（Corrosive Weapon）$", r"^舞动武器（Dancing Weapon）$",
                   r"^神圣武器（Holy Weapon）$", r"^隐形（Invisibility）$",
                   # 施法物品表重复行（=魔法抗性，print R 段无独立 Resistance 行，第七十六轮删）
                   r"^抵抗（Resistance）"]},
    # DF-MagicItems2（第七十七轮）：书名/封底文案/版权/目录 ne 0-85 不入 audit，正文从 ne 86
    #   （关于DFRPG H2，raw 87）起，封底广告 ne 864 起截断（§3.8 同类）。
    #   subs = 入库术语归一（功业/delver 定名）；
    #   exempt = 拍平还原成 Markdown 表的神奇背包随机表 36 格（P0126-131）与里拉琴法术表
    #   12 格（P0496-497）——表行在 content 侧成表，4-gram 断裂属预期
    {"file": "文本/GURPS地城奇幻/GURPS地城奇幻 - Magic Items 2.docx", "book": "地城奇幻/魔法物品 2（未人工校对）",
     "start_seq": 86, "end_seq": 864, "skip_headings": True,
     "subs": [["《功绩》", "《功业》"], ["《探窟者即来！》", "《探索者即来！》"],
              ["探窟者", "探索者"], ["探窟", "探索"]],
     "exempt_re": [r"^[1-6],[1-6]", r"^\*仅对 IQ 6\+", r"^†仅对活物",
                   # 壶框 4 规格（P0434）已按 print 拆回 4 段（麻烦之壶页内 gbox）
                   r"^一加仑壶",
                   # 全量自检（第七十七轮）修复引入的预期 4-gram 断裂：粗体标记形态变化
                   # （书名剥粗体、lead 转 <strong>、意志：* 修正、编号列表拆段）——
                   # 内容完整性经 44 页产物级对读人工确认
                   r"^ST：3　HP：3", r"^特性：敏锐视觉 3", r"^一种外侧开刃",
                   r"^帕特\*：变为", r"^近战；特殊抵抗", r"^描述：该物品详尽",
                   r"^喙（16）：1 点大型贯通", r"^IQ-5：鉴赏家", r"^由护身符维持的实体",
                   r"^可调节：护目镜通常只为"]},
    # DF-Monsters 2（第七十八轮）：两套目录+credits/版权（raw 0-111）与封底 W23 广告（raw 408-419）
    #   不入库；正文 raw 112（关于 GURPS H2）至 raw 407（稀有样本段，ne 405，中间含软泥表 T00 记录）。
    #   subs = delver 定名（§3.1.4a）；拆段/粗体 triage 不需 exempt（4-gram 命中率制）
    {"file": "文本/GURPS地城奇幻/GURPS地城奇幻 - Monsters 2 - Icky Goo.docx", "book": "地城奇幻/怪物2 黏糊糊（未人工校对）",
     "start_seq": 110, "end_seq": 406, "skip_headings": True,
     # 本 docx 模板标题 styleId 是 3/4/5（Heading 1/2/3），skip_headings 只认
     # Heading1..9 —— 按《明日方舟》先例用 skip_styles 补跳（第七十八轮）
     "skip_styles": ["3", "4", "5"],
     "subs": [["探窟者", "探索者"], ["探窟", "探索"]]},
    # DF-Adventure 1（第七十九轮）：Word 目录占位/版权页/手写目录（raw 0-33，含 Contents 引文与
    #   书首简介→封面页）与制作名单（raw 45/51→封面页）不入 audit；正文 raw 34（推荐用书 H2）
    #   至 T6 宝物表（ne 961 止，含 7 表记录）。标题 styleId 即 Heading1/2/3，无需 skip_styles；
    #   拆段（引文尾挂×3、蜥蜴王）/gbox/图片锚不需 exempt（4-gram 命中率制）
    {"file": "文本/GURPS地城奇幻/GURPS地城奇幻 Adventure 1 - Mirror Of The Fire Demon.docx", "book": "地城奇幻/冒险1 火魔之镜（未人工校对）",
     "start_seq": 33, "end_seq": 961, "skip_headings": True,
     "subs": [["探窟者", "探索者"]],
     # 两行制作名单并入封面页「制作」行（重排+英文化名规整），预期转换
     "exempt_re": [r"^美术总监 SAMUEL MITSCHKE", r"^e23 经理 STEVEN MARSH"]},
    # DF13：封面/校对说明/静态目录不入 audit，正文从 ne 157（引言 H1，raw 171）起
    {"file": "文本/GURPS地城奇幻/GURPS地城奇幻 13 - Loadouts.docx", "book": "地城奇幻/13 配装（未人工校对）", "start_seq": 157, "skip_headings": True},
    # DF11：封面/校对说明/静态目录不入 audit，正文从 ne 101（引言 H2，raw 114）起
    {"file": "文本/GURPS地城奇幻/GURPS地城奇幻 11 - Power-Ups.docx", "book": "地城奇幻/11 力量提升（未人工校对）", "start_seq": 101, "skip_headings": True},
    # 第八十轮同轮把地城奇幻 5 本精校 docx 书整册标（未人工校对）（用户明令），下列 book 路径已同步。
    # CEP（第八十轮，2026-11-19）：书首扉页/版权（raw 0-5）/两套目录（raw 25-108）/e23 广告
    #   （raw 20-21、896-907）不入 audit；正文 raw 109（引言 H1）至 raw 895（王老五备注，ne 918
    #   止，含 28 表记录）。书名定名 subs（版权页法律文本 raw 18 不在区间内，天然不受影响）
    {"file": "文本/GURPS_奇术学：中国元素力量_重译.docx", "book": "魔导学：中国元素异能（未人工校对）",
     "start_seq": 105, "end_seq": 918, "skip_headings": True,
     "subs": [["《GURPS魔导学：中国元素力量》", "《魔导学：中国元素异能》"],
              ["《中国元素力量》", "《魔导学：中国元素异能》"]],
     # 两张被 docx 拍平的数据行按 §3.7.10 重建为 Markdown 表（r80 build split_para）；
     # 三轮对读修复的 3 段（技法统一/体质度措辞/T20 框内 does not benefit）——build POST_FIXES 预期转换
     "exempt_re": [r"^间隔——限制：", r"^由于你减轻了体重", r"^以下新技巧可以提升元素能力的效力",
                   r"舒适区上限增加体质度", r"^金系Perk"]},
    # DF14：封面/版权/校对说明/静态目录不入 audit，正文从 ne 140（引言 H1，raw 156）起。
    #   ⚠️ 旧登记 raw 250/1173 是回写校对稿**之前**的 docx 下标——照抄会把语料起点
    #   落到书中间（灵能能力列表）、end 越过书尾等于没截；当前 docx 书尾即怪物条目、
    #   无索引/广告区，故不设 end_seq（2026-10-30 第六十六轮按当前文件重测）
    {"file": "文本/GURPS地城奇幻/GURPS地城奇幻 14 - Psi.docx", "book": "地城奇幻/14 灵能（未人工校对）",
     "start_seq": 140, "skip_headings": True},
    # 金字塔特辑（第八十二轮，2026-11-21）：书首 Word 目录+版权+制作名单 ne 0-652 不入 audit，
    #   正文从 ne 653（引言 H1，raw 655）起；书尾「缺冒险灵感？」广告 ne 2428（raw 2476）起截断。
    #   标题 styleId 3/4/5（Heading 1/2/3）→ skip_styles 补跳；
    #   subs = 术语归一（探窟者/探窟→探索者/探索、功绩→功业、sw/thr 汉化）；
    #   exempt = byline 改造（作者行加「原载…」）、三条页底广告、1×2 引文框转块引用后
    #   首行「>」与合并段造成的预期 4-gram 断裂。
    {"file": "文本/GURPS地城奇幻/Pyramid Special Edition - Dungeon Fantasy Collected.docx",
     "book": "地城奇幻/金字塔特辑：地城奇幻合集（未人工校对）",
     "start_seq": 653, "end_seq": 2428, "skip_headings": True,
     "skip_styles": ["3", "4", "5"],
     "subs": [["探窟者", "探索者"], ["探窟", "探索"], ["功绩", "功业"],
              [r"(?<![A-Za-z])sw(?=\+)", "挥舞"], [r"(?<![A-Za-z])thr(?=\+)", "戳击"],
              [r"(?<![A-Za-z])sw(?= )", "挥舞"], [r"(?<![A-Za-z])thr(?= )", "戳击"]],
     "exempt_re": [r"^作者：", r"^《GURPS射程尺》", r"^《GURPS能力强化2：Perks》",
                   r"^想了解 17 世纪", r"^• 按自控数乘算", r"^† 为寻找匪徒",
                   # 第一抵抗六级法术表：源 docx 一行多个 \u3000 分隔的法术，入库拆成三列项目符号
                   r"\u3000"]},
    # DF7：校对稿已回写源 docx（第六十三轮），封面/版权/校对说明/静态目录不入 audit，
    #   正文从 ne 107（引言 H1，raw 123）起
    {"file": "文本/GURPS地城奇幻/GURPS地城奇幻 7 - Clerics.docx", "book": "地城奇幻/7 牧师（未人工校对）",
     "start_seq": 107, "skip_headings": True},
    # DF18（第八十五轮）：Word 目录/书首署名 ne 0-26 不入 audit，正文从 ne 27（引言 H1）起；
    #   书末无索引区（原书索引 p14 未译入 docx）→ 不设 end_seq；subs = delver 定名（§3.1.4a）。
    #   两条 Perk 条目已整行加粗、6 页引文转块引用 → 4-gram 断裂按需 exempt（以实跑为准）
    {"file": "文本/GURPS地城奇幻/GURPS地城奇幻 18 - Power Items（精校版）.docx",
     "book": "地城奇幻/18 力量物品（未人工校对）", "start_seq": 27, "skip_headings": True,
     "subs": [["探窟者", "探索者"]]},
    # DF22（第八十五轮）：Word 目录/书首署名 ne 0-53 不入 audit，正文从 ne 54（引言 H1）起；
    #   书末 Warehouse 23 广告 ne 192 起截断（排他，§3.8）；subs = delver 定名（§3.1.4a）。
    #   诗引转块引用（DF2201/DF2232）→ 4-gram 断裂按需 exempt（以实跑为准）
    {"file": "文本/GURPS地城奇幻/GURPS地城奇幻 22 - Gates（精校版）.docx",
     "book": "地城奇幻/22 传送门（未人工校对）", "start_seq": 54, "end_seq": 192,
     "skip_headings": True, "subs": [["探窟者", "探索者"]]},
    # DF23 扭转（第八十六轮）：封面版权表/目录/目录行 ne 0-33 不入 audit，正文从
    #   ne 34（引言横幅，raw 38）起；书末 Warehouse 23 广告表 ne 193（raw 226）起截断。
    #   标题样式是中文 Word 模板数字 styleId 171/3/5/6（skip_headings 只认 Heading1-9
    #   接不住）→ skip_styles；4 个印书框的框题单元格（中文（English）形态，content 侧
    #   gbox-title 已剥括注）与「辫子中的股线」横幅表单元格按 exempt_re 显式登记。
    {"file": "文本/GURPS地城奇幻/GURPS_Dungeon_Fantasy_23_Twists.docx",
     "book": "地城奇幻/23 扭转（未人工校对）", "start_seq": 34, "end_seq": 193,
     "skip_styles": ["171", "3", "5", "6"],
     "subs": [["探窟者", "探索者"],
              ["《GURPS 地城奇幻 2：地下城》", "《GURPS 地城奇幻 2：地城》"],
              ["《地城奇幻 ?2：地下城》", "《地城奇幻 2：地城》"],
              ["《地下城》", "《地城》"]],
     "exempt_re": [r"^辫子中的股线\n",
                   r"^关于 GURPS（About GURPS）$",
                   r"^其他技能加值（Other Skill Bonuses）$",
                   r"^炼金师与火绳枪（Alchemists & Arquebuses）$",
                   r"^扮演无知（Roleplaying Ignorance）$"]},
    # DFA4 两页地城（第八十六轮）：封面/目录/目录行 ne 0-31 不入 audit，正文从
    #   ne 32（关于 GURPS H2，raw 34）起；书末广告 ne 138（raw 147「还愁没冒险可跑」）起截断；
    #   5 张地图页 docx 侧只有图片段落（无文字行），不产生缺行
    {"file": "文本/GURPS地城奇幻/GURPS_DF_Adventure_4_Two-Page_Dungeons.docx",
     "book": "地城奇幻/冒险4 两页地城（未人工校对）", "start_seq": 32, "end_seq": 138,
     "skip_headings": True,
     "subs": [["探窟者", "探索者"],
              ["《地城奇幻 ?2：地下城》", "《地城奇幻2：地城》"],
              ["《地下城》", "《地城》"]]},
    # 2026-10-29 第六十四轮 +2：
    # ARK 明日方舟（民间扩展组，物理目录在 content/民间扩展/ 下）：书名页 ne 0-5 不入 audit
    #   （版权/作者信息已并入封面页）；标题样式是 '3/4/5' 不是 Heading*，用 skip_styles 跳过
    {"file": "文本/泛统：明日方舟.docx", "book": "民间扩展/明日方舟（未人工校对）",
     "start_seq": 6, "skip_styles": ["3", "4", "5"]},
    # LOOT 时空之外的陆地：书名页+版权页+标题页+目录 ne 0-84 不入 audit
    #   （版权/版本信息已并入封面页，目次区按 §5.17 剔除）；正文从 ne 85（关于《泛统》H2，raw 90）起。
    #   第八十七轮换精校版源件：前页段数与旧版逐段对齐（关于《泛统》均在 ne 86），start_seq 不漂移
    {"file": "文本/Lands Out Of Time_双语对照_精校版.docx", "book": "时空之外的陆地（未人工校对）",
     "start_seq": 85, "skip_headings": True},
    # SPACE 太空（部分人工翻译）（第八十七轮入库、第八十八轮合并改口径）：书名页+版权页+目录
    #   （TOC1-3 共 304 行）ne 1-316 与新译第一·二章（ne 317-963，已被 ACID67 人工翻译取代并
    #   下架，存档 work/backups/space-r88-新译第一二章/）均不入 audit；正文从第三章 科技 H1
    #   （ne 993，**raw 994**）的下一行（ne 994）起——引言/出版史（ne 317-327）随窗外不审，
    #   短篇已对读；书末封底广告+版权行 ne 4017（seq 4291）起截断
    #   （⚠️ start_seq 是 ne 序号口径——r88 注释曾误写成「绝对 seq 994」，第九十轮纠正：
    #    ne[993]=raw 994 恰是第三章 H1，登记 994 = 从 H1 后一行入语料，H1 是标题不进语料）
    {"file": "文本/泛统：太空 GURPS Space（第四版）.docx", "book": "太空（部分人工翻译）",
     "start_seq": 994, "end_seq": 4291, "skip_headings": True},
    # SOCENG 社会工程（第九十轮换库：精校全本重灌）：书名页+版权与鸣谢+目录 ne 0-332 不入
    #   audit（书前辅文不入库、目录 312 条随 magtoc 首标题前整块丢弃）；正文从 ne 333
    #   （引言 H1，raw 342）起；书尾无索引区（译注「原书第85–88页为索引」已在入库时剔除、
    #   说明句移封面页）。零样式 docx（标题=粗体字号 20/14/12/11.5pt、无 Heading 样式）
    #   → 标题行靠 _is_title_line 兜底（剥英文尾/见基本集尾后比对页题），
    #   「扔掉这本书！」框题、「附录A/Perk/假货！（IQ）」等 title_fixes 改名同样被兜底覆盖。
    {"file": "文本/泛统 社会工程_译文.docx", "book": "社会工程",
     "start_seq": 333, "skip_headings": True},
    # 2026-10-29 第六十五轮 +2（2026-10-30 第六十六轮换算为 ne 序号；锚点经探针核对）：
    # FH 未来历史：封面信息+目录 ne 0-169 不入 audit（信息并入封面页、目次区 §5.17 剔除）；
    #   正文从 ne 170（引言 H1）起，索引 ne 1133 起截断（§3.8 不入库）
    {"file": "文本/GURPS 4th - 未来历史.docx", "book": "未来历史（未人工校对）",
     "start_seq": 170, "end_seq": 1133, "skip_headings": True},
    # FUR 福瑞：书名页+目录（含 147 段点线行）ne 0-175 不入 audit；正文从 ne 176（引言）起，
    #   书末 Warehouse 23 广告 ne 1320 起截断；标题样式是数字 '3'-'6' 不是 Heading* → skip_styles；
    #   FUR179「惊恐检定（Fright Check）」已按第六十七轮反馈拍板改「恐惧检定」（全库唯一一处，
    #   自检-第六十七轮.md 反馈 #5）→ exempt_re 登记为预期转换，缺行回归不再误报
    {"file": "文本/GURPS 4e - 福瑞.docx", "book": "福瑞（未人工校对）",
     "start_seq": 176, "end_seq": 1320, "skip_styles": ["3", "4", "5", "6"],
     "exempt_re": [r"惊恐检定（Fright Check）"]},
    # 2026-10-30 第六十六轮 +2（ne 序号口径；标题样式 '3'/'4'/'5' → skip_styles）：
    # B6 不列颠-6（无限世界/不列颠-6（未人工校对）二级分类）：封面/版权与致谢/目录 ne 0-173
    #   不入 audit；正文从 ne 174（引言 L1）起，书末 e23 广告 ne 1028 起截断（本译本无索引区）
    {"file": "文本/无限世界/GURPS 4th - Infinite Worlds - Britannica-6（中文版）.docx",
     "book": "无限世界/不列颠-6（未人工校对）",
     "start_seq": 174, "end_seq": 1028, "skip_styles": ["3", "4", "5"]},
    # MF 熔毁与落尘：封面/版权与制作人员/目录 ne 0-101 不入 audit；正文从 ne 102（关于泛统）起，
    #   书末「索引」ne 590 起截断（§3.8）；keep_en 书，标题「中文  English」空格形态
    {"file": "文本/GURPS 4e 熔毁与落尘(中文版).docx", "book": "熔毁与落尘（未人工校对）",
     "start_seq": 102, "end_seq": 590, "skip_styles": ["3", "4", "5"],
     # 章名英文行已并进 title（fix_b6_mf.py，第六十六轮）——源行原文不再出现属预期
     "exempt_re": [r"^Chapter [A-Za-z]+:"]},
    # 2026-10-31 第六十七轮 +2（ne 序号口径 = 非空段+非空表的 0 基序号；锚点经
    # work/r67_入库/probe_cj_aa.py 探针核对）：
    # CJ 雅努斯学院（无限世界/雅努斯学院（未人工校对）二级分类）：封面/目录/关于 GURPS/
    #   制作团队/版权 ne 0-71 不入 audit；正文从 ne 72（引言 H1）起，书末 e23 广告
    #   ne 299 起截断（「卡在冒险点子上了？没问题。」；本译本无索引区，精校已删）；
    #   真实 Heading 样式 → skip_headings
    {"file": "文本/无限世界/GURPS 无限世界：雅努斯学院（Collegio Januari）中文译本.docx",
     "book": "无限世界/雅努斯学院（未人工校对）",
     "start_seq": 72, "end_seq": 299, "skip_headings": True},
    # AA 秘法字母表：失落的衬线：封面/目录/关于泛统框 ne 0-27 不入 audit；正文从 ne 28
    #   （引言 L1）起，书末「附录：e23 广告」ne 126 起截断（FUR/B6/MF 广告先例）；
    #   标题样式是数字 '3'/'4'/'5' → skip_styles；作者栏 tbl（斯特凡·琼斯）已由
    #   fix_aa.py 转正文段落，表原文仍在语料、content 侧可命中
    {"file": "文本/泛统秘法字母表-失落的衬线（中文版）.docx",
     "book": "秘法字母表：失落的衬线（未人工校对）",
     "start_seq": 28, "end_seq": 126, "skip_styles": ["3", "4", "5"]},
    # 2026-10-31 第六十八轮 +2（ne 序号口径 = 非空段+非空表的 0 基序号；锚点经
    # work/r68_入库/probe_psis_ist.py 探针核对）：
    # PSIS 灵能者（4E扩展组尾独立顶层）：扉页/版权/制作人员/译者凡例 ne 0-22 不入 audit
    #   （信息并入封面页）；正文从 ne 23（「关于泛统 About GURPS」伪标题，raw 27）起；
    #   书尾即「体型补偿」技法边栏正文，无索引/广告区 → 不设 end_seq；
    #   真实 Heading1-4 → skip_headings；Word 目录域占位行写盘后剔除 → exempt_re
    {"file": "文本/GURPS Psis 中文翻译.docx", "book": "灵能者（未人工校对）",
     "start_seq": 23, "skip_headings": True, "exempt_re": [r"在 Word/WPS"]},
    # IST 国际超级战队（无限世界/国际超级战队（未人工校对）二级分类）：Title/版权与
    #   制作人员 ne 0-13 不入 audit（信息并入封面页）；正文从 ne 14（「引言」补插标题后
    #   的首段世界线导语，raw 14）起；封底制作人员重复块与 e23 广告 ne 45 起截断
    #   （扉页制作人员已并入封面页、广告按 §3.8 先例不入库）；真实 Heading1/2 → skip_headings
    {"file": "文本/GURPS 无限世界：国际超级战队（I.S.T.）中文翻译.docx",
     "book": "无限世界/国际超级战队（未人工校对）",
     "start_seq": 14, "end_seq": 45, "skip_headings": True},
    # 2026-10-31 第六十九轮 +2（ne 序号口径 = 非空段+非空表的 0 基序号；锚点经
    # work/r69_入库/probe_lw_icff.py 探针核对）：
    # LW 失落世界（无限世界/失落世界（未人工校对）二级分类）：封面/版权/目录 ne 0-46
    #   不入 audit（信息并入封面页、目次区 §5.17 剔除）；正文从 ne 47（「引言」L1，
    #   raw 50）起；书末「e23 广告」ne 195 起（raw 220）截断（§3.8 先例）；
    #   标题样式是数字 '3'/'4' → skip_styles；本译本无索引区
    {"file": "文本/无限世界/GURPS无限世界-失落世界（中文翻译）.docx",
     "book": "无限世界/失落世界（未人工校对）",
     "start_seq": 47, "end_seq": 195, "skip_styles": ["3", "4"]},
    # ICFF 来自论坛的怪物图鉴（民间扩展组，物理目录 content/民间扩展/ 下）：书名页/
    #   作者名单表/译者凡例/目录 ne 0-183 不入 audit（信息并入封面页、目次区 §5.17
    #   剔除；条目作者逐条署名保留在正文）；正文从 ne 184（「怪物图鉴概述」L1，
    #   raw 192）起；书尾即条目 170，无索引/广告区 → 不设 end_seq；
    #   标题样式是数字 '3'（概述+170 条目）→ skip_styles
    {"file": "文本/GURPS 4e 来自论坛的怪物图鉴（It Came from the Forums Bestiary）中文翻译.docx",
     "book": "民间扩展/来自论坛的怪物图鉴（未人工校对）",
     "start_seq": 184, "skip_styles": ["3"]},
    # 2026-10-31 第七十一轮 +2（ne 序号口径 = 非空段+非空表的 0 基序号；锚点经
    # work/r71_入库/probe_r71.py 探针核对）：
    # WOH 恐怖世界（无限世界/恐怖世界（未人工校对）二级分类）：扉页/目录 ne 0-51
    #   不入 audit（信息并入封面页、目次区 §5.17 剔除）；正文从 ne 52（「关于 GURPS」
    #   style'3' L1，raw 60）起；书末「附录：e23 广告」ne 382 起（raw 410）截断
    #   （§3.8 先例，连带「原书版权信息」节与书末广告图；扉页信息已并入封面页）；
    #   标题样式是数字 '3'/'4'/'5' → skip_styles。
    #   ⚠️ 已知预期缺行：raw80 的 12x1 制作人员表（docx 错位进「地狱领主」节，
    #   原书为 p2 页脚框）由 fix_woh.py 整块剔除、信息并入封面页——12 行缺行属有意处理。
    {"file": "文本/无限世界/GURPS 4th - Infinite Worlds - Worlds of Horror（中文译本）.docx",
     "book": "无限世界/恐怖世界（未人工校对）",
     "start_seq": 52, "end_seq": 382, "skip_styles": ["3", "4", "5"]},
    # NE 自然百科全书（民间扩展组，物理目录 content/民间扩展/ 下）：扉页/目录 ne 0-35
    #   不入 audit（信息并入封面页、目次区 §5.17 剔除）；正文从 ne 36（「百科全书概述」
    #   style'3' L1，raw 39）起；书尾即最后条目「兽化生物：三态型」，无索引/广告区
    #   → 不设 end_seq（英文 PDF p88 起的索引在译稿 docx 中本就不存在）；
    #   标题样式是数字 '3'/'4'/'5' → skip_styles
    {"file": "文本/Natural Encyclopedia/GURPS 4th - Natural Encyclopedia 中文翻译.docx",
     "book": "民间扩展/自然百科全书（未人工校对）",
     "start_seq": 36, "skip_styles": ["3", "4", "5"]},
    # ST 蒸汽科技（3E扩展组尾独立顶层）：扉页/目录域/版权信息 ne 0-284 不入 audit
    #   （版权信息 skip 并封面、书首题词写盘后补进「导言」→ 从 ne 285（题词引文
    #   raw293）起语料；书末「关于 e23」广告 ne 1880（raw1898）起排除——
    #   ⚠️ 本表 ne 口径含表格记录，与 magtoc BOOKS 的 raw end_seq 不同）
    {"file": "文本/《泛统·蒸汽科技》（GURPS Steam-Tech）中文译本.docx",
     "book": "蒸汽科技（未人工校对）",
     "start_seq": 285, "end_seq": 1880, "skip_styles": ["3", "4", "5", "6"]},
    # LT 低科技（4E扩展组尾独立顶层）：扉页/目录占位 ne 0-8 不入 audit（含扉页
    #   页界标记 ne0、目录域占位行 ne7-8——「（请在 Word 中按 Ctrl+A 再按 F9 更新
    #   目录）」magtoc 首标题前整块丢弃），正文从 ne 9（导言首段 raw11）起；
    #   书末参考文献（90 条西文书目）为正文性内容保留 → 无 end_seq
    #   （⚠️ 本表 ne 口径含表格记录，与 magtoc BOOKS 的 raw end_seq 不同）；
    #   Heading '3'-'6' → skip_styles；fix_lt.py 的预期转换 → exempt_re 防假缺行：
    #   ① 20 个 style'1' 12.5pt 插入标题（串珠…炮手（火箭）——标题进了条目页，
    #     正文里没有原文）；② 5 个英文副题（CHAPTER ×4 + BIBLIOGRAPHY，写盘后删）；
    #   ③ 3 个与紧邻样式标题全同的表题（人员规模表/三脚架支架表/盾牌表，写盘后删）
    {"file": "文本/GURPS 4e 低科技(中文版).docx",
     "book": "低科技（未人工校对）",
     "start_seq": 9, "skip_styles": ["3", "4", "5", "6"],
     "exempt_re": [
        r"^(串珠|染色|刺绣|图案绘画|流苏、羽毛或毛皮镶边|嵌花|浮雕|挂毯编织|鎏金|"
        r"金银线织物|珐琅|蚀刻|气压计|温度计|可燃混合物|投放系统)（",
        r"^火炮（弹射器）（智力-5）$", r"^炮手（弹射器）（敏捷-4",
        r"^弩（CROSSBOW）（敏捷-4）$", r"^炮手（火箭）（DX-4",
        r"^CHAPTER [A-Z]+", r"^BIBLIOGRAPHY$",
        r"^人员规模表\s+Crew Size Table$", r"^三脚架支架表\s+Tripod Mount Table$",
        r"^盾牌表\s+SHIELD TABLE$",
     ]},
    # 第八十三轮：生物科技（4E 扩展组尾）。docx Heading1-4 与 PDF 字号/书签层级
    #   不一致（逐条层级由 magtoc BOOKS 的 level_by_raw 定），标题不进正文
    #   （skip_headings）；索引从 ne 5308 起整段剔除（§3.8.1），索引后的
    #   版权/书号/版次页也一并排除。正文 ne 0-5307。
    {"file": "文本/GURPS 4E - Bio-Tech 中文翻译.docx",
     "book": "生物科技（部分校对）",
     "end_seq": 5308, "skip_headings": True,
     # 对读修订的两处源文错句（已按 PDF 改写，旧串不再出现在 content）
     "exempt_re": [
        r"^一些生物飞船内部有建筑甚至城市大小的空间。生物载具的内部空间将为每吨",
        r"^这种太阳能供能的活体帽子能为头部保暖。它催情般的呼噜声让喜欢猫之人",
        r"^属性数据： 可变；通常是外貌等级\[可变\]和/或易混身份\[-5\]的变化。TL9\+时",
        r"^使用TL7-8冷冻保存技术冰封的尸体（corpsicle），可借助先进的纳米科技起死回生",
        r"^医院可以成为绝佳的冒险地点。受伤的英雄很可能最终被送进医院，敌人与眼线优势持有者同样可能",
     ]},
    # 第八十一轮：二战两书（docx 标题层级直接建树；正文按模板/章节拆页）
    # 第八十二轮：用户反馈「译者注删了这一页」→ WWT002 整页删除；译注 1-7 条
    #   不再入库，登记为预期缺失（exempt_re），不当作丢行。
    {"file": "文本/二战/泛统·二战模板（GURPS 4e WWII Templates）中文翻译.docx",
     "book": "二战模板（未人工校对）", "start_seq": 67, "skip_headings": True,
     "exempt_re": [r"^\d\. (术语译名依据|属性缩写|技能难度|原文将技能名|原文个别笔误|各模板中的|原书共)"]},
    {"file": "文本/二战/WWII - 世界战火（A World Ablaze - Its Destiny In The Balance）中文翻译.docx",
     "book": "二战：世界战火-危在旦夕（未人工校对）", "start_seq": 419, "skip_styles": ["3", "4", "5", "6"],
     # 横向对半拆开的续表在 builder 里已按「（续）」标签合并回一张真表（T14+T15 等），
     # docx 的续表标题行在 content 不再单独出现 → 预期转换登记为 exempt。
     # (4151,4279)=GURPS Lite 第一份 Quirks/技能重复稿；(3879,3888)=WA162 末尾
     # 「胖/瘦削/惹人厌/迷人声线」旧稿（胖=+30% 与前文 +50% 矛盾，已丢弃）。
     "skip_ranges": [(4151, 4279), (3879, 3888)],
     "exempt_re": [r"（续）"]},
    # 第八十四轮：超级英雄（4E 扩展组）。docx 样式 Heading1-4 建树，Heading5
    #   走 inline_bold 留在页内；封面/目录/页标记〔原书第N页〕不属正文。
    #   正文 raw 349-3094 = ne 347-2983（最后一条是参考书目 Rovin 条），
    #   书末无索引/广告，故 end_seq 取 ne 总数 2984（排他）。
    {"file": "文本/超英/《GURPS 超级英雄》中文翻译.docx",
     "book": "超级英雄", "start_seq": 347, "end_seq": 2984, "skip_headings": True,
     # 「前12排名」原表在 docx 是 1×1 框内三张并排嵌套表，正文由 BOOKS.raw_blocks
     #   按 PDF p.132 重建为 6 列 Markdown（源框内的排版碎片不再逐字出现）→ 预期转换。
     "exempt_re": [r"^前12排名 Top 12 Rankings"]},
]

MIN_LINE = 14          # 参与缺行判定的最小源行字数
LINE_TOL = 0.90        # 行匹配阈值：行内 ≥90% 的 4-gram 能在 content 找到即视为存在
MIN_TABLE = (3, 2)     # 真表格的最小行/列（低于此的不算表）


def norm(s: str) -> str:
    # content 侧用 Markdown 粗体/引用/复选框标记，比对时忽略这些排版符号；
    # 引号样式不敏感（入库规范把 ASCII 引号归一为中文弯引号，第七十五轮）
    # 第七十八轮：content 侧还有 HTML 行内标签（r77 起的 <strong>/<em> lead 与
    # gbox 正文），不剥会把属性卡等标签密集行打成假缺行——标签不是内容，安全
    s = re.sub(r"</?(?:strong|em|b|i)>", "", str(s or ""))
    s = s.translate(str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'"}))
    return re.sub(r"[\s\u3000*>]+", "", s)


def gram_set(s: str, n: int = 4) -> set[str]:
    t = norm(s)
    if len(t) <= n:
        return {t} if t else set()
    return {t[i:i + n] for i in range(len(t) - n + 1)}


def _has_content(it) -> bool:
    """ne（非空段）判定：p 有非空文本，或 t 有任一非空格。"""
    kind, obj = it[0], it[1]
    if kind == "p":
        return bool(norm(str(obj or "")))
    if kind == "t":
        return any(norm(str(c or "")) for r in obj for c in r)
    return False


def load_docx(path: Path, end_seq: int | None, start_seq: int | None) -> list:
    """按**非空段（ne）序号**截取语料（第六十六轮起，替代旧的 raw 绝对下标语义）。

    ne = 有实际内容的记录（非空段落 / 有非空格的表），空段落不占序号——源 docx
    回写校对稿时增删空行不会让登记值漂移。旧语义下福瑞 ne177 的引言 raw=178，
    差一格就会把目录尾行「参考书目……35」放进语料造成假缺行（第六十五轮遗留）。
    ⚠️ 语义与 `magtoc_docx.BOOKS` 的 end_seq（**raw 绝对下标**，含空段/表格）
    不同，两处登记值不可互相抄写。
    start_seq：首条入语料的 ne 序号；end_seq：首条**排除**的 ne 序号（排他）。
    """
    from magtoc_docx import read_docx
    seq = read_docx(path)
    ne = [i for i, it in enumerate(seq) if _has_content(it)]
    if start_seq is not None and start_seq >= len(ne):
        raise ValueError(f"{path.name}: start_seq={start_seq} ≥ 非空段总数 {len(ne)}（登记值漂移？）")
    lo = ne[start_seq] if start_seq else 0
    if end_seq and end_seq < len(ne):
        hi = ne[end_seq - 1] + 1
    else:
        hi = len(seq)  # 无 end_seq / 登记值越过书尾 = 不截
    return seq[lo:hi]


def docx_lines(seq, skip_styles: set[str] | None = None) -> list[str]:
    out = []
    for kind, obj, _sz, _b, _st in seq:
        if kind == "p":
            if skip_styles and str(_st or "") in skip_styles:
                continue
            t = str(obj or "").strip()
            if len(norm(t)) >= MIN_LINE:
                out.append(t)
        elif kind == "t":
            for r in obj:
                for cell in r:
                    t = str(cell or "").strip()
                    if len(norm(t)) >= MIN_LINE:
                        out.append(t)
    return out


def docx_tables(seq) -> list[list[list[str]]]:
    out = []
    for kind, obj, *_ in seq:
        if kind != "t":
            continue
        rows = [[str(c or "").strip() for c in r] for r in obj]
        rows = [r for r in rows if any(c for c in r)]
        if len(rows) >= MIN_TABLE[0] and max(len(r) for r in rows) >= MIN_TABLE[1]:
            out.append(rows)
    return out


def audit_one(cfg: dict) -> dict:
    from magtoc_docx import read_docx, strip_en
    src = C.ROOT / cfg["file"]
    book = cfg["book"]
    seq = load_docx(src, cfg.get("end_seq"), cfg.get("start_seq"))
    # skip_ranges：按**切片后的非空段序号**（ne）排除整段重复稿。
    # 第八十一轮：世界战火 GURPS Lite 有两份 Quirks/技能 稿，入库只保留完整第二稿；
    # 这里把第一稿整段排除，避免把“有意丢弃的重复稿”误报成缺行。
    ranges = cfg.get("skip_ranges") or []
    if ranges:
        ne_all = [i for i, it in enumerate(seq) if _has_content(it)]
        raw_ranges = []
        for lo, hi in ranges:
            if lo >= len(ne_all):
                continue
            raw_ranges.append((ne_all[lo], ne_all[min(hi, len(ne_all)) - 1] + 1))
        seq = [it for i, it in enumerate(seq)
               if not any(lo <= i < hi for lo, hi in raw_ranges)]
    # 《阴谋论》译者在专名处留了「（占位符N）」，2026-10-04 已按用户拍板替换成「光照会」
    # （只影响比对，不碰源文件——同 magtoc_docx.build_outline 的既定做法）
    _PH = re.compile(r"[（(]占位符\d*[）)]")
    # skip_headings=True → 跳过 Word Heading* 样式；skip_styles=[...] → 跳过指定 styleId
    # （《明日方舟》的标题样式是 '3'/'4'/'5'，第六十四轮加）
    skip = set(cfg.get("skip_styles") or ())
    if cfg.get("skip_headings"):
        skip = {s for s in skip if not s.startswith("Heading")} | {
            "Heading1", "Heading2", "Heading3", "Heading4", "Heading5",
            "Heading6", "Heading7", "Heading8", "Heading9"}
    lines = [_PH.sub("光照会", x) for x in docx_lines(seq, skip or None)]
    # 每书 subs：入库时的**预期术语归一**（如《功绩》→《功业》），docx 侧先替换再比对，
    # 免去逐行 exempt_re 登记（第七十六轮加；不配 subs 行为不变）
    for pat, repl in cfg.get("subs") or []:
        lines = [re.sub(pat, repl, x) for x in lines]
    # 第 2 章装备包的滤镜行：content 侧按规范去掉英文括注，只比中文名/数值
    lines = [re.sub(r"^☐ (.+?)（[^（）]*）", r"☐ \1", x) if x.startswith("☐ ") else x
             for x in lines]
    # 每书豁免（exempt_re）：登记过的**预期转换**不算缺行——如 MF 章名英文行
    # 「Chapter One: …」已按 §3.1.1 并进 title（结构前缀剥掉，实质英文名进标题），
    # 源行在 content 里再也找不到原文属设计如此（第六十六轮）。
    exempt = [re.compile(rx) for rx in (cfg.get("exempt_re") or [])]
    lines = [x for x in lines if not any(rx.search(x) for rx in exempt)]
    tables = docx_tables(seq)

    # content 侧语料：整本书的正文（含表格内容）
    bodies: dict[str, str] = {}
    title_norms: list[str] = []
    base = C.CONTENT_DIR / book
    if not base.is_dir():
        # 民间扩展组的书物理放在 content/民间扩展/<书名>/ 下（第六十四轮）
        hits = [p for p in C.CONTENT_DIR.rglob(book) if p.is_dir()]
        assert len(hits) == 1, f"content 下找不到（或找到多个）书籍目录：{book}"
        base = hits[0]
    for f in base.rglob("*.md"):
        meta, body = C.parse_front_matter(C.read_text(f))
        # 语料包含 title：源 docx 的标题行在 front matter 的 title 里，不在正文
        t = str(meta.get('title') or '')
        title_norms.append(norm(t))
        bodies[str(f.relative_to(base))] = t + chr(10) + body
    corpus = "\n".join(bodies.values())
    corpus_grams = gram_set(corpus, 4)
    corpus_norm = norm(corpus)

    # 标题行兜底（第九十轮加）：零样式 docx（标题=粗体字号、无 Heading 样式）的标题行
    # 会被 skip_styles/skip_headings 接不住，且入库时英文名按 §3.1.4 剥掉、页码引用尾
    # 按 §3.1.5 挪进正文——源行原样比对必误报「缺行」。缺行判定前把源行剥成候选形态
    # （剥「（见基本集…）」尾 → strip_en → 再宽剥串尾拉丁尾），命中任一页 title
    # （全等或 title 以候选开头，候选 ≥2 字）即视为存在。只对 4-gram 失配的行兜底，
    # 正文行原样命中不受影响。
    def _title_candidates(ln: str) -> list[str]:
        cands = [ln.strip()]
        s = re.sub(r"（见[^（）]*）\s*$", "", ln).strip()
        cands.append(s)
        cands.append(strip_en(s))
        cands.append(re.sub(r"[\s\u3000]+[A-Za-z0-9（(].*$", "", s).strip())
        return [c for c in cands if len(norm(c)) >= 2]

    def _is_title_line(ln: str) -> bool:
        for cand in _title_candidates(ln):
            cn = norm(cand)
            for tn in title_norms:
                if tn == cn or tn.startswith(cn):
                    return True
        return False

    # 1) 缺行
    # 豁免：含 B 页码引用的行（text_fix R9 会把 B360-361 汉化成「基本集第360-361页」，
    # 4-gram 必然失配——这是既定转换不是丢内容，第二十九轮已全库汉化 1580 处）。
    B_PAGE_RE = re.compile(r"B\s?\d{1,3}")
    # 伤害缩写（sw/thr/cut/imp/cr/pi）在 content 侧按规范汉化，不能当丢内容
    DMG_RE = re.compile(r"(?<![A-Za-z])(?:sw|thr|cut|imp|cr|pi)(?![A-Za-z])")
    missing = []
    for ln in lines:
        if B_PAGE_RE.search(ln) or DMG_RE.search(ln):
            continue
        g = gram_set(ln, 4)
        if not g:
            continue
        hit = sum(1 for x in g if x in corpus_grams) / len(g)
        if hit < LINE_TOL and not _is_title_line(ln):
            missing.append((hit, ln))
    # 2) 空条目（node_page 的正文为空是设计如此——构建时自动列下级页面，不算）
    empties = []
    for k in bodies:
        if "封面" in k:
            continue
        t = norm(bodies[k])
        title_txt = norm(bodies[k].split(chr(10))[0])
        if len(t) <= len(title_txt):
            fp = base / k
            try:
                meta, _ = C.parse_front_matter(C.read_text(fp))
            except Exception:
                meta = {}
            if not meta.get("node_page"):
                empties.append(k)
    # 3) 孤儿表：单元格 ≥6 字者在 corpus_norm 里找不到
    orphan_tables = []
    for ti, rows in enumerate(tables):
        cells = [c for r in rows for c in r if len(norm(c)) >= 6]
        if not cells:
            continue
        miss = [c for c in cells if norm(c)[:24] not in corpus_norm
                and not DMG_RE.search(c)
                and gram_set(c, 4) and
                sum(1 for x in gram_set(c, 4) if x in corpus_grams) / len(gram_set(c, 4)) < 0.9]
        if len(miss) >= 3:
            orphan_tables.append((ti, len(miss), len(cells), miss[:4]))
    # 4) 劈字：1~2 字孤立段连片
    chopped = []
    for k, b in bodies.items():
        blocks = [x.strip() for x in (b or "").split("\n\n") if x.strip()]
        run = 0
        for x in blocks:
            if 0 < len(norm(x)) <= 2 and not x.startswith(("#", "|", "<", "[")):
                run += 1
            else:
                if run >= 8:
                    chopped.append((k, run))
                run = 0
        if run >= 8:
            chopped.append((k, run))

    return {"book": book, "src": cfg["file"], "lines": len(lines),
            "tables": len(tables), "missing": missing, "empties": empties,
            "orphan_tables": orphan_tables, "chopped": chopped,
            "bodies": bodies}


def report(res: dict) -> str:
    out = [f"# docx 对源审计 · {res['book']}",
           "",
           f"- 源：`{res['src']}`（{res['lines']} 个源行 / {res['tables']} 张真表格）",
           f"- 缺行：**{len(res['missing'])}** ｜ 空条目：**{len(res['empties'])}** ｜ "
           f"孤儿表：**{len(res['orphan_tables'])}** ｜ 劈字连片：**{len(res['chopped'])}**",
           ""]
    if res["missing"]:
        out.append("## 缺行（源 docx 有、content 找不到）")
        out.append("")
        for hit, ln in sorted(res["missing"])[:80]:
            out.append(f"- [{hit:.0%}] {ln[:100]}")
        out.append("")
    if res["empties"]:
        out.append("## 空条目")
        out.append("")
        out += [f"- {k}" for k in res["empties"]]
        out.append("")
    if res["orphan_tables"]:
        out.append("## 孤儿表（表格没做/压扁的信号）")
        out.append("")
        for ti, miss, total, sample in res["orphan_tables"]:
            out.append(f"- 表#{ti}：缺 {miss}/{total} 格；样例：{sample}")
        out.append("")
    if res["chopped"]:
        out.append("## 劈字连片（≥8 个 1~2 字孤立段）")
        out.append("")
        out += [f"- {k}：{n} 连片" for k, n in res["chopped"]]
        out.append("")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description="docx 源 ↔ content 对源审计")
    ap.add_argument("--file", help="只审计一本（源 docx 路径）")
    ap.add_argument("--book", help="配套的 content 顶层分类名")
    ap.add_argument("--end-seq", type=int, default=None,
                    help="首条排除的非空段（ne）序号——非 raw 下标，见 load_docx")
    ap.add_argument("--start-seq", type=int, default=None,
                    help="首条纳入的非空段（ne）序号——非 raw 下标，见 load_docx")
    ap.add_argument("--skip-headings", action="store_true",
                    help="跳过 Heading 段落（content 的页标题在 front matter，不在正文）")
    ap.add_argument("--skip-styles", default="",
                    help="跳过指定 styleId 的段落（逗号分隔，如 3,4,5——非 Heading 样式的标题）")
    ap.add_argument("--all", action="store_true", help="跑 BOOKS 全部")
    args = ap.parse_args()
    if args.all:
        cfgs = BOOKS
    elif args.file and args.book:
        # 第六十五轮修（曾在本轮造成 233 条假缺行误判）：--file/--book 直调时
        # **自动并合 BOOKS 里同名书的登记参数**（start_seq/end_seq/skip_headings/
        # skip_styles）——此前直调完全不读 BOOKS，登记过的截断参数全部失效，
        # 目录/索引/广告全进语料，报告出一片假缺行。显式 CLI 参数优先。
        reg = next((b for b in BOOKS if b["book"] == args.book
                    and (not args.file or b["file"] == args.file)), None)
        if reg:
            cfgs = [{"file": args.file or reg["file"], "book": args.book,
                     "end_seq": args.end_seq if args.end_seq is not None else reg.get("end_seq"),
                     "start_seq": args.start_seq if args.start_seq is not None else reg.get("start_seq"),
                     "skip_headings": args.skip_headings or bool(reg.get("skip_headings")),
                     "skip_styles": ([s.strip() for s in args.skip_styles.split(",") if s.strip()]
                                     or list(reg.get("skip_styles") or ())),
                     "skip_ranges": list(reg.get("skip_ranges") or ()),
                     "exempt_re": list(reg.get("exempt_re") or ()),
                     # 第七十六轮修：并合漏了 subs（每书术语归一），直调时替换失效 → 假缺行
                     "subs": list(reg.get("subs") or ())}]
            print(f"[提示] 已并合 BOOKS 里「{args.book}」的登记参数"
                  f"（start_seq={cfgs[0]['start_seq']} end_seq={cfgs[0]['end_seq']}）；显式 CLI 参数优先。")
        else:
            cfgs = [{"file": args.file, "book": args.book, "end_seq": args.end_seq,
                     "start_seq": args.start_seq, "skip_headings": args.skip_headings,
                     "skip_styles": [s.strip() for s in args.skip_styles.split(",") if s.strip()]}]
    else:
        ap.error("给 --file + --book，或 --all")
    C.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    for cfg in cfgs:
        if not (C.ROOT / cfg["file"]).exists():
            print(f"[跳过] 源不存在：{cfg['file']}")
            continue
        res = audit_one(cfg)
        rep = C.REPORT_DIR / f"audit-docx-{cfg['book']}.md"
        C.write_text(rep, report(res))
        flag = " ✅" if not (res["missing"] or res["orphan_tables"] or res["chopped"]) else " ⚠️"
        print(f"{cfg['book']}{flag} 缺行 {len(res['missing'])} / 空条目 {len(res['empties'])} / "
              f"孤儿表 {len(res['orphan_tables'])} / 劈字 {len(res['chopped'])}"
              f" → {C.rel(rep)}")


if __name__ == "__main__":
    main()
