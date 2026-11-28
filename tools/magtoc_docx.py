#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""《4 版杂志》2 篇 **docx** 短篇 → 站点条目

这两篇（3-01 死灵工具、3-78 解放汝魂 第一章 愿蒙神恩）没有 PDF，
`dftoc.py` 的 PDF 通路用不上；恶魔那本走的是 `process_demon`（人工段号骨架），
但那是因为它 672 段**全是 Normal 样式**、没有任何可用信号。
这两篇不一样，信号挺干净，实测：

  1. **全粗体段 = 标题骨架**（死灵工具 21 条 / 解放汝魂 31 条）——
     正文段落一个都不是全粗体，区分度是 100%。
  2. **字号给层级**：36pt = 篇名（= 分类名，不成条）/ 22pt = 部分 /
     16pt = 节 / 10.5pt = 小节。
  3. ⚠️ **粗体 + 制表符 = 表头，不是标题**。例如
     `亡灵手臂 Undead Arm⇥价格可变`、`天使血脉 Angel-Blooded⇥15点` ——
     右边那个制表符后面是价格/点数，它们是**表格的列名行**。
     不排除的话会多出一堆假条目。
  4. ⚠️ 这两篇 **0 个 Word 表** —— 表格是用**制表符分隔的段落**写的。
     所以「连续若干行都含制表符且列数一致」就渲染成 Markdown 表。

用法：
  $PY tools\\magtoc_docx.py            # 预演
  $PY tools\\magtoc_docx.py --write    # 写盘
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

# Windows 控制台默认 GBK，打印「⚠️」之类的符号会 UnicodeEncodeError；
# 工具输出不需要严格编码，直接换成 UTF-8 + replace，避免构建成功却崩在收尾打印。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SRC_DIR = C.ROOT / "文本" / "杂志"

# 字号 → 层级。36pt 是篇名（= 分类名），不成条，所以不在表里。
# 2026-09-28 起每本书可用 "size_level" 覆盖（docx4: 24pt 篇名/22 章/16 节类/14 船名；
# 0 号字号进 map = 全粗体但无字号的段也算标题 —— 但要过 "bold0" 过滤器，见下）。
SIZE_LEVEL = {36.0: 0, 22.0: 1, 16.0: 2, 10.5: 3}

BOOKS = [
    {"key": "ZDSG", "prefix": "ZDSG",
     "root": "杂志3-01 死灵工具",
     "file": "GURPS杂志3-01 死灵工具.docx",
     # 「第三部分」是分部标记：22pt 粗体、无正文、和下面的真标题同级。
     # 留着会变成目录里一个点不动的空节点 → 丢掉。
     "skip": {"第三部分"},
     # ⚠️ 杂志轮把这篇的 L1（死灵术工具）删了：正文 17 条按「秽恶亡灵手臂/颅骨杖/僵尸集群
     #    三个组 + 其余小节」分组平铺。2026-09-28 重跑时 L1 被重建，17 条子条目跟着进了
     #    死灵术工具/ 子目录，与真数据形成整份重复 —— 已删。drop_l1 + level_overrides
     #    让骨架与盘上现实一致（是否真对齐由护栏的孤儿检查兜底）。
     "drop_l1": True,
     "level_overrides": {
         "告别旧肢……": 3, "……接续新肢 . . .": 3, "赋予亡骸生机": 3,
         "边栏：亡灵手臂Perks": 3, "亡灵手臂": 3,
         "颅骨仗表格": 3, "损毁魔杖": 3, "夺取魔杖": 3,
         "边栏：法杖协调": 3, "魔杖能力": 3,
         "强化僵尸": 3, "作为盟友的僵尸": 3, "招募与更换": 3, "边栏：集群表": 3,
     }},
    {"key": "ZJH", "prefix": "ZJH",
     "root": "杂志3-78 解放汝魂 第一章 愿蒙神恩",
     "file": "GURPS杂志3-78 解放汝魂 第一章 愿蒙神恩.docx",
     "skip": {"第一部分"}},
    # ---------------- 2026-09-28 《太空船》3 篇 docx（文本/太空船/）----------------
    {"key": "S4", "prefix": "S4",
     "dir": "文本/太空船",
     "root": "太空船/4 战斗机、母舰与机甲",
     "file": "GURPS太空船4尝鲜版（船还有没翻的）.docx",
     "strip_glued_en": True,
     "size_level": {24.0: 0, 22.0: 1, 16.0: 2, 14.0: 3},
     # 0 号字号（Word 默认、未显式设字号）的粗体段 = 统计块标签（舰首/系统/[1-4]…）
     # 与正文强调，全是噪声 → 不进 size_level，天然被排除。
     "skip": set()},
    {"key": "S34", "prefix": "S34",
     "dir": "文本/太空船",
     "root": "太空船/替代太空船（金字塔3-34）",
     "file": "【金字塔3-34】替代太空船.docx",
     "strip_glued_en": True,
     # 全粗体段只有 8 个，全是真标题；3 个 0 号字号的（按朝向分布的装甲等）是 L3 小节
     "size_level": {16.0: 1, 14.0: 2, 0.0: 3},
     "skip": set()},
    {"key": "S71", "prefix": "S71",
     "dir": "文本/太空船",
     "root": "太空船/载具灌注（金字塔3-71）",
     "file": "金字塔3-71太空船2-载具灌注.docx",
     "strip_glued_en": True,
     # 0 号粗体段混着技能的统计行（通用；/默认值：/先决条件：… 也是全粗体！），
     # "bold0" 过滤器负责剔除；纯中文短行只有白名单里的 4 个节名算标题，
     # 其余（「这些新优势可以帮助载具」这类粗体正文句）一律排除。
     "size_level": {16.0: 1, 14.0: 2, 0.0: 4},
     "bold0": {"allow": ["防御选项", "持续时间", "例子", "新的增强因子"]},
     "skip": set()},
    # ---------------- 2026-09-29 用户新给的《克苏鲁朋克》（3 版扩展，单本 docx）----------------
    {"key": "CTP", "prefix": "CTP",
     "dir": "文本",
     "root": "克苏鲁朋克",
     "file": "GURPS 克苏鲁朋克（中文译本）.docx",
     # 实测结构（2749 段 / 77 个真 Word 表 / 280 个全粗体段）：
     #   46pt 粗体 = 书名（不成条）；26pt = 章（引言 + 第一~四章，外加一个「目录」要跳）；
     #   18pt = 节（77 个）；15pt = 小节（162 个）；
     #   ⚠️ 14pt 那 26 个全是**表头**（`#`/`A`/`B`/`C`…）→ 不进 size_level，天然被排除。
     "size_level": {26.0: 1, 18.0: 2, 15.0: 3},
     "skip": {"目录"},
     # ⚠️ **不要给 CTP 开 strip_chapter_dir**（曾经加过一天，已撤销）：
     #    章号属于中文的一部分，`项目规范.md` §3.1.6 明确「中文一个字都不许改」——
     #    目录分组名要带章号（`第一章 克苏鲁神话`），条目 title 也带章号。
     #    开了这个开关，重跑会把盘上目录重新去章号（2026-09-30 误改过一次，用户当场指出）。
     # docx 里有 77 个真 Word 表（`<w:tbl>`），read_docx 会按文档流保序渲染成 Markdown 表；
     # 另有 251 段「制表符分隔」的伪表行，render() 会合成表。
     "tables": True},
    # ---------------- 2026-10-02 用户新给的《阴谋论》（3 版书 3e Illuminati，3 个 docx）----------------
    # ⚠️ 三个 docx 零粗体/零样式/零字号，信号全无 → mode:"outline" 人工段号骨架，
    #    段号 = 非空段落序号（work/_src_dump/ymq_*.txt 的导出口径），逐段前缀校验兜底。
    # 原书章序（Nigel D. Findley 著）：引言(内含 And So It Came to Pass / The Campaign /
    #   50 Awful Things) → 1. Characters → 2. The Illuminated Campaign →
    #   3. Illuminated Groups → 4. Why Does Mr. Beamish Have Tinfoil in His Hat?
    # 「前两章」docx 实含 引言 + 第一章(角色) + 第二章(战役)。
    {"key": "YMQ12", "prefix": "YMQ12",
     "mode": "outline", "dir": "文本/阴谋论",
     "root": "阴谋论",
     "file": "GURPS阴谋论（前两章）.docx",
     "tables": True,
          # 用户 2026-10-03：「这本书的结构何意味，引言，然后第三章，第四章？我的第一章和第二章呢？」
     # 四份 docx 各出 L1，`_fix_top_order` 只能算本文件内的次序 → 跨文件用 order_hint 显式给。
     "order_hint": {"引言": 100, "第一章 角色 Characters": 200,
                    "第二章 战役 The Illuminated Campaign": 300,
                    "第三章 阴谋组织 ILLUMINATED GROUPS": 400,
                    "第四章：为什么比米什先生戴着锡纸帽？": 500},
"outline": [
        (2, 1, "引言"),
        (10, 2, "事情就这样发生了…… And So It Came to Pass ..."),
        (28, 3, "边栏：统治世界 RULING THE WORLD"),
        (32, 3, "入会程序 ORDERS OF INITIATION"),
        (36, 3, "光照会的宣传 ILLUMINATI PROPAGANDA"),
        (42, 3, "其他历史光照会"),
        (47, 3, "外国光照会 The Illuminati Abroad"),
        (51, 3, "今时光照会 The Illuminati Today"),
        (56, 3, "边栏：强控组织 JONTROLLED ORGANIZATIONS"),
        (60, 3, "阴谋哪都有！ CONSPIRACIES EVERYWHERE!"),
        (71, 2, "战役 The Campaign"),
        (78, 3, "边栏：每个阴谋都有个反阴谋 FOR EVERY CONSPIRACY THERE Is AN EQUAL AND OPPOSITE CONSPIRACY"),
        (85, 3, "爱好阴谋 THE PARANOID'S DELIGHT"),
        (89, 3, "扮演光照会"),
        (96, 3, "边栏：我觉得我们吧 I THINK WE'RE \""),
        (100, 3, "对卫星疑神疑鬼 BE PARANOID ABOUT SATELLITES"),
        (106, 3, "还有七件事让你疑神疑鬼 SEVEN MORE THINGS To BE PARANOID ABOUT"),
        (114, 3, "连接 Connections"),
        (116, 3, "秘密机关 Secret Clockwork"),
        (123, 3, "事情都很怪 General Weirdness"),
        (131, 3, "关于本书 About This Book"),
        (135, 3, "在阴谋论战役中取胜 VICTORY IN AN ILLUMINATED CAMPAIGN"),
        (138, 3, "阴谋论小词典 AN ILLUMINATED GLOSSARY"),
        (153, 2, "50件关于光照会的糟糕事情 50 Awful Things About The Illuminati"),
        # ⚠️ 2026-10-03（用户反馈「我的第一章和第二章呢？」）：
        #    这两条的段号原来是 **206 / 350 —— 那是注释里的估计值，不是真实段号**。
        #    实测：段 206 是正文（「他们鼓励年轻人和持不同政见的人抵制权威…」）、
        #    段 350 也是正文；`角色` 真正在**段 230**、`战役` 在**段 397**。
        #    骨架校验是「前 8 字符前缀比对」，估计值恰好也能过（正文与标题都含「角色/战役」），
        #    于是**目录里这两章标题没带章号**（`角色` / `战役`），夹在「第三章/第四章」后面
        #    看着就像丢了。
        #    修法：段号改实测值，标题按原书章序加章号（对齐其他书的做法：
        #    目录里带章号、正文标题也带）。**英文原文不臆造** —— 中文优先，
        #    英文只在书里出现过的才附（`Characters` / `The Illuminated Campaign` 是原书章名）。
        (206, 1, "第一章 角色 Characters"),
        (212, 2, "角色类型 Character Types"),
        (213, 3, "安那其主义者 Anarchists"),
        (219, 3, "阴谋论者 Conspiracy Theorists"),
        (225, 3, "阴谋“崇拜者” Conspirator \"Wannabes\""),
        (231, 3, "阴谋家 Conspirator"),
        (240, 3, "反洗脑者 Deprogrammer"),
        (247, 3, "边缘教徒 Fringe Cultist"),
        (252, 3, "传统史学家 Historians, Traditional"),
        (257, 3, "阴谋史学家 Historians, Conspiracy"),
        (266, 3, "政府调查员 Government Investigator"),
        (272, 3, "记者（大报记者或小报记者） Journalist (Respectable or Tabloid)"),
        (278, 3, "执法人员 Law Enforcement Officer"),
        (283, 3, "律师 Lawyer"),
        (289, 3, "黑衣人 Men In Black (MIBs)"),
        (295, 3, "军官 Military Officer"),
        (300, 3, "妄想症 Paranoid"),
        (306, 3, "卒子 Pawn"),
        (313, 3, "专业怀疑论者 Professional Skeptic"),
        (319, 3, "公关人员 PR Flack"),
        (325, 3, "精神病医生 Psychiatrist"),
        (330, 3, "边缘研究者 Researcher, Fringe"),
        (335, 3, "痴迷研究者 Researcher, Obsessed"),
        (339, 3, "工具人 Tool"),
        (346, 3, "作家 Writer"),
        (350, 1, "第二章 战役 The Illuminated Campaign"),
        (357, 2, "无内鬼 THERE ARE NO BAD GUYS"),
        (362, 2, "同情阴谋者 SYMPATHY FOR THE CONSPIRACY"),
        (365, 2, "辉煌光照 ILLUSTRIOUS ILLUMINATI"),
        (368, 2, "建立权力结构 Developing a Power Structure"),
        (372, 3, "网心 The Center of the Web"),
        (375, 3, "光照会的目的 The Illuminati’s Purpose"),
        (387, 3, "边栏：光照会军阀 ILLUMINATI WARLORDS"),
        (390, 3, "金本位制 THE GOLD STANDARD"),
        (392, 3, "规模 Size"),
        (396, 3, "权力结构 POWER STRUCTURES"),
        (404, 3, "成员 Members"),
        (414, 3, "边栏：控制下属组织 CONTROLLING SUBORDINATE GROUPS"),
        (419, 3, "资源 Resources"),
        (427, 3, "掌控政府 TAKING OVER A GOVERNMENT"),
        (433, 3, "光照会之间的关系 Relationships Between Illuminati Groups"),
        (439, 3, "独立代理 INDIVIDUAL AGENTS"),
        (442, 3, "赛博门事件 THE CYBERGATE CAPER"),
        (449, 3, "建立权力结构 Building the Power Structure"),
        (452, 3, "下属组织的目的 Goals of Subordinate Groups"),
        (456, 3, "下属组织之间的关系 Relationships Between Subordinate Groups"),
        (460, 3, "互相竞争的权力结构中的下属组织 Subgroups in Rival Power Structures"),
        (463, 3, "与整个世界的关系 Relationship with the World at Large"),
        (470, 3, "绘制阴谋图纸 Mapping the Conspiracy"),
        (473, 3, "就因为你有妄想症 JUST BECAUSE YOU’RE PARANOID"),
        (479, 2, "“摇摆起来”“Winging It”"),
        (487, 2, "魔法阴谋 THE CONSPIRACY OF MAGIC"),
        (493, 2, "科技阴谋 THE CONSPIRACY OF TECHNOLOGY"),
        (501, 2, "把角色都卷进去 Getting the Characters Involved"),
        (504, 2, "跨界战役 Campaign Crossovers"),
        (505, 3, "“当一天和尚，撞一天钟……”“Keep Your Day Job . . .”"),
        (509, 3, "间谍行动 Espionage"),
        (513, 3, "警察 Cops"),
        (517, 3, "恐怖 Horror"),
        (523, 3, "边栏：时间穿梭 TIME TRAVEL"),
        (529, 3, "边栏：乐子光照会 HUMOROUS ILLUMINATI"),
        (536, 3, "边栏：阴谋会 THE CABAL"),
        (541, 2, "其他时空 Other Times and Places"),
        (543, 3, "历史阴谋论战役 Historical Illuminati Campaigns"),
        (550, 3, "未来 The Future"),
        (553, 2, "冒险种子 Adventure Seeds"),
        (557, 3, "敬畏之地 Terribilis Est(阴谋论/恐怖)"),
        (564, 3, "如出一辙 Spitting Image"),
        (571, 3, "寻宝游戏 Scavenger Hunt"),
        (574, 4, "此物为真 The Item is Real"),
        (577, 4, "此物为假 The Item is Fake . . ."),
        (584, 3, "邮件投递 Mail Call"),
        (591, 3, "电话标签(阴谋论/间谍行动) Telephone Tag (Illuminati/Espionage)"),
        (596, 3, "失落遗产 Lost Legacy"),
     ]},
    {"key": "YMQ3", "prefix": "YMQ3",
     "mode": "outline", "dir": "文本/阴谋论",
     "root": "阴谋论",
     "file": "GURPS阴谋论 第三章 阴谋组织ILLUMINATED GROUPS.docx",
     "tables": True,
          # 用户 2026-10-03：「这本书的结构何意味，引言，然后第三章，第四章？我的第一章和第二章呢？」
     # 四份 docx 各出 L1，`_fix_top_order` 只能算本文件内的次序 → 跨文件用 order_hint 显式给。
     "order_hint": {"引言": 100, "第一章 角色 Characters": 200,
                    "第二章 战役 The Illuminated Campaign": 300,
                    "第三章 阴谋组织 ILLUMINATED GROUPS": 400,
                    "第四章：为什么比米什先生戴着锡纸帽？": 500},
"outline": [
        (1, 1, "第三章 阴谋组织 ILLUMINATED GROUPS"),
        (7, 2, "光照会们 The Illuminati"),
        (8, 3, "“圆桌”阴谋集团 The “Round Table” Conspiracy"),
        (18, 4, "边栏：墨洛温王朝 THE MEROVINGIAN DYNASTY"),
        (28, 3, "清洁派 The Cathars"),
        (37, 4, "边栏：用卡牌来整战役 BASING THE CAMPAIGN ON THE CARD GAME"),
        (42, 3, "郇山隐修会 The Prieuré de Sion"),
        (57, 4, "阿尔法人 ALPHANS"),
        (67, 3, "阿尔法人 The Alphans"),
        (75, 4, "边栏：阿尔法人角色 ALPHAN CHARACTERS"),
        (80, 3, "“时间干涉者” The “Time Meddlers”"),
        (88, 4, "百慕大三角 THE BERMUDA TRIANGLE"),
        (91, 4, "边栏：混沌秘社 THE DISCORDIAN SOCIETY"),
        (94, 3, "网络 The Network"),
        (99, 3, "刺客秘社 Society of Assassins"),
        (106, 4, "边栏：圣殿骑士团 THE ILLUMINATED TEMPLARS"),
        (109, 4, "边栏：巴伐利亚光照会 THE BAVARIAN ILLUMINATI"),
        (113, 3, "苏黎世地精 “THE GNOMES OF ZURICH”"),
        (119, 4, "边栏：光之秘社 THE SOCIETY OF LIGHT"),
        (124, 2, "其他组织 Other Organizations"),
        (126, 3, "银行 Banks"),
        (137, 3, "共济会/自由石匠盟会 Freemasons"),
        (141, 3, "黑手党 THE MAFIA"),
        (147, 4, "禁酒令与黑手党 PROHIBITION AND THE MAFIA"),
        (152, 3, "情报机构 Intelligence Agencies"),
        (156, 3, "圣殿骑士团 Knights Templar"),
        (160, 3, "大型企业 Major Corporations"),
        (165, 4, "利用舆论 USING PUBLIC OPINION"),
        (174, 3, "犯罪组织 Organized Crime"),
        (177, 3, "宗教组织 Organized Religion"),
        (180, 3, "电信公司 Phone Companies"),
        (183, 3, "工会 The Unions"),
        (186, 3, "撼动大山 MOVING THE MOUNTAIN"),
     ]},
    {"key": "YMQ4", "prefix": "YMQ4",
     "mode": "outline", "dir": "文本/阴谋论",
     "root": "阴谋论",
     "file": "GURPS阴谋论第四章.docx",
     "tables": True,
     # 段1 把章名与副题黏在同一段（第四章：……锡纸帽？WHY DOES…（占位符3）的卒子们Pawns…），
     # 拆不开：L1 标题取中文章名，英文与「卒子们」副题留在章首页正文里（自检报告如实记录）。
          # 用户 2026-10-03：「这本书的结构何意味，引言，然后第三章，第四章？我的第一章和第二章呢？」
     # 四份 docx 各出 L1，`_fix_top_order` 只能算本文件内的次序 → 跨文件用 order_hint 显式给。
     "order_hint": {"引言": 100, "第一章 角色 Characters": 200,
                    "第二章 战役 The Illuminated Campaign": 300,
                    "第三章 阴谋组织 ILLUMINATED GROUPS": 400,
                    "第四章：为什么比米什先生戴着锡纸帽？": 500},
"outline": [
        (1, 1, "第四章：为什么比米什先生戴着锡纸帽？"),
        (5, 2, "渐进型阴谋论 Gradual Illumination"),
        (11, 3, "毫无意义的任务 Meaningless Tasks"),
        (16, 3, "他们知道你在哪里…… THEY KNOW WHERE YOU ARE . . ."),
        (23, 3, "M.A.P."),
        (27, 2, "神秘事件 Mysterious Events"),
        (33, 3, "“1-800-网络”“Call 1-800-NET-WORK”"),
        (38, 3, "小报阴谋 THE CONSPIRACY OF THE TABLOIDS"),
        (41, 2, "怪人 Strange People"),
        (45, 2, "警告 Warnings"),
        (49, 3, "造谣者 RUMORMONGER"),
        (54, 2, "事故 Accidents"),
        (58, 2, "原因和解释 Reasons and Explanations"),
        (62, 3, "“小道具”“Gizmos”"),
        (65, 3, "半理性 Semi-Rational"),
        (68, 3, "极端分子 Lunatic Fringe"),
        (73, 2, "他们都藏在哪？ WHERE ARE THEY HIDING?"),
        (79, 2, "那么他们为什么就这么神秘呢? SO WHY ARE THEY SO SECRETIVE?"),
        (86, 2, "考验再考验 Testing, Testing"),
        (88, 2, "光照会的其他敌人 Other Opponents of the Illuminati"),
     ]},
    # ---------------- 2026-10-02 用户新给的《阈值限制魔法》（单 docx）----------------
    # 有干净 Word 样式（a3=篇名/1=节/2=小节），但另有 21 个无样式的数据块标题
    # （新优势/限制因子小节）纯样式骨架会漏 → 也走 outline（段号+标记见 yzzz.txt 导出）。
    {"key": "YZ", "prefix": "YZ",
     "mode": "outline", "dir": "文本",
     "root": "阈值限制魔法",
     "file": "GURPS阈值限制魔法.docx",
     "tables": True,
          # 用户 2026-10-03：「只有一个子分级就不要分了，直接把下面的内容分给父分级」。
     # 盘上已收平（`work/fix_single_child.py`），这里让生成器同口径，别再套回来。
     "flatten_single_child": True,
"outline": [
        (1, 1, "阈值限制魔法"),
        (5, 2, "能量计数"),
        (8, 3, "可选规则：灵光"),
        (10, 3, "可选规则：自动维持"),
        (12, 3, "计数恢复"),
        (14, 2, "阈值与灾祸"),
        (16, 3, "可选规则：有限计数增加"),
        (18, 3, "灾祸检定"),
        (21, 3, "可选规则：灾祸会减少计数"),
        (23, 3, "灾祸表"),
        (50, 2, "调整数字"),
        (54, 2, "新优势"),
        (56, 3, "增加阈值 Increased Threshold"),
        (60, 3, "快速魔法恢复 Rapid Magical Recovery"),
        (64, 3, "安全魔法过载 Safer Magical Excess"),
        (68, 3, "可变能量通道 Variable Energy Access"),
        (74, 2, "边栏：阈值与“能量法术”"),
        (79, 2, "新魔法天赋限制因子"),
        (81, 3, "降低阈值 Reduced Threshold"),
        (85, 3, "严重灾祸发生 Seriously Calamity-Prone"),
        (89, 3, "更慢魔法恢复 Slower Magical Recovery"),
        (93, 2, "魔法物品"),
        (98, 3, "缓冲对象"),
        (100, 2, "可选与注意事项"),
        (102, 3, "不同的能力"),
        (104, 3, "仪式施法"),
        (106, 3, "阈值施法的紧急使用"),
        (109, 3, "“能量”的其他用途"),
        (111, 3, "用FP换取力量"),
        (113, 3, "一些FP花费"),
        (115, 3, "可变阈值"),
        (118, 3, "可变恢复速率"),
        (120, 3, "非法师和低级玛那区域"),
        (122, 3, "恢复仪式"),
        (125, 3, "使魔作为缓冲"),
        (128, 2, "同标准施法使用"),
        (130, 3, "阈值限制法术与标准法术"),
        (133, 3, "玛那等级和类型"),
        (136, 2, "牧师与基于阈值的魔法"),
        (139, 2, "同仪式魔法使用"),
        (141, 3, "意外后果"),
     ]},
    # ============ 2026-10-04 第二十一轮：4 篇新杂志（都是 docx，源文件名带【】）============
    # 命名口径见 content/_meta/categories.yml 里那段注释：只取「期号 + 中文篇名」，
    # 不照抄源文件名里的「金字塔 / 杂志」（用户给的文件名自身不一致）。
    # 四本都开 `pre_heading`（导语在第一个标题之前，不处理会整段丢，见 `_assemble`）。
    {"key": "ZP344", "prefix": "ZP344",
     "root": "杂志3-44 战术大规模战斗",
     "file": "GURPS【金字塔3-44】战术大规模战斗.docx",
     # 实测信号：只有 14pt / 12pt 两档粗体，**没有 22pt 篇名**。
     # → 14pt 当 L1（正文里就是「战斗之前 / 战场要素设置 / 进行会战 / 胜败」四个大节），
     #   12pt 当 L2。篇名由分类名承担（同 `杂志3-44 技能转优势` 的口径）。
     "pre_heading": True,
     "size_level": {14.0: 1, 12.0: 2},
     "tables": True,          # 3 张真 <w:tbl>（5x5 / 12x12 / 12x13），render() 会转成 Markdown
     },
    # ⚠️ 这一篇**零字号零样式**（全篇 `pStyle=1`，粗体也不带 size），跟《阴谋论》三份一样
    #    只能人工段号骨架。段号口径 = `read_docx()` 序列里**非空段落**的序号（1 基），
    #    用 `work/probe_ymq_skeleton.py` 那套办法实测填，**不要照抄别的书**。
    {"key": "ZP358", "prefix": "ZP358",
     "mode": "outline",
     "root": "杂志3-58 未知节日",
     "file": "GURPS【金字塔3-58】未知节日.docx",
     "pre_heading": True,
     "tables": True,
     # ⚠️ 源文档**第一段是导语**（「为自己的世界创造出实际而有趣的背景的一个方法是利用其文化中的节日…」），
     #    不是标题；篇名只在文件名里。所以：
     #      · L1 用 `title_override` 造（正文 = 导语，由 `pre_heading` 接上）；
     #      · 骨架**从段 2 起**（段 2 就是第一个粗体标题「意义PURPOSE」），
     #        层级从 2 开始 —— 因为 L1 已经被 title_override 占了。
     "title_override": "未知节日",
     "outline": [
        (2, 2, "意义 PURPOSE"),
        (24, 2, "传统 TRADITIONS"),
        (62, 2, "长度 LENGTH"),
        (71, 2, "周期 FREQUENCY OF OCCURRENCE"),
        (79, 2, "举行时间 TIME HELD"),
        (93, 2, "重要程度 IMPORTANCE"),
        (101, 2, "参与者 PARTICIPANTS"),
        (107, 2, "地点 LOCATION"),
        (115, 2, "大众情绪 GENERAL MOOD"),
        (123, 2, "节日范例 SAMPLE HOLIDAYS"),
        (138, 2, "关于作者 ABOUT THE AUTHOR"),
     ]},
    {"key": "ZP364", "prefix": "ZP364",
     "root": "杂志3-64 扬帆苍穹",
     "file": "GURPS【杂志3-64】扬帆苍穹.docx",
     # 实测信号：16pt 两个（设计笔记 / 范例飞行船）、14pt、12pt，**没有 22pt 篇名**。
     # → 16pt=L1、14pt=L2、12pt=L3；篇名「扬帆苍穹」由分类名承担。
     "pre_heading": True,
     "size_level": {16.0: 1, 14.0: 2, 12.0: 3},
     "tables": True,          # 1 张真 <w:tbl>（12x4，恒星飞船岗位/法师数/价格）
     },
    {"key": "ZP377", "prefix": "ZP377",
     "root": "杂志3-77 战斗效力等级（CER）",
     "file": "GURPS【金字塔3-77】战斗效力等级（CER）.docx",
     # 实测信号：22pt 一个（**「危险来了，冒险者！」**）+ 16/14/12pt。
     # ⚠️ 那个 22pt 就是**本篇的篇名**（分类名里的「战斗效力等级（CER）」是**主题**，
     #    不是文档里的标题 —— 文档里没有这四个字）。所以 22pt 直接当 L1，
     #    与《杂志3-01 死灵工具》《杂志3-78 解放汝愿》的做法一致（那两篇的 22pt 也是篇名）。
     #    **不要**给它配 `title_override`：那会造出
     #    `杂志3-77 …/战斗效力等级（CER）/…` 这种「分类名套分类名」的一层空壳（实测踩过）。
     "pre_heading": True,
     "size_level": {22.0: 1, 16.0: 2, 14.0: 3, 12.0: 4},
     "tables": True,
     },
    # ---------------- 2026-10-04 第二十二轮《丧尸》两本（用户给的中文译文 docx）----------------
    # 命名按规范 §1.9：源文件「泛统丧尸(中文版).docx」「泛统丧尸：第一天（中文翻译）.docx」
    # 剥掉「泛统」「（中文版）（中文翻译）」修饰 → 分类「丧尸」「丧尸：第一天」。
    # 两本都走 mode:"outline"：正册 18/15pt 标题**非粗体**，size_level 的粗体闸门会全丢；
    # style_level 虽能接住，但 build() 的 strip_en 会把「出版史 PUBLICATION HISTORY」这类
    # 以英文结尾的标题剥成纯中文、以数字/标点结尾的又保留 —— 剥留不一。
    # outline 模式 title 原样保留「中文 英文」同行（规范 §3.1）。骨架由
    # work/gen_zombie_outline.py 从 work/_src_dump/sz*.txt 自动生成，段号 =
    # read_docx 非空段落序号（1 基，表格不占号），逐段前缀校验兜底。
    # L1 章标题只写中文 —— 英文原名（INTRODUCTION / CHAPTER ONE …）是紧随其后的
    # 11pt 段，留在正文首块，由 text_fix R3 并进 title（§3.4 坑 2 的既定流水线）。
    {"key": "SZ", "prefix": "SZ",
     "mode": "outline", "dir": "文本",
     "root": "丧尸",
     "file": "泛统丧尸(中文版).docx",
     "tables": True,
     # 样式口径：'3'=章(26pt 粗体) 8 个、'4'=节(18pt) 21 个、'5'=小节(15pt) 77 个；
     # 13pt('6'，285 个子小标题) 与 12.5pt 不进骨架、留作条目内小标题（分条粒度待用户拍板）
     "outline": [
    (15, 1, "引言"),
    (27, 2, "丧尸入门 ZOMBIES 101"),
    (35, 2, "出版史 PUBLICATION HISTORY"),
    (37, 2, "关于作者 ABOUT THE AUTHOR"),
    (39, 1, "第 1 章 认识你的丧尸"),
    (52, 2, "丧尸为何存在？ WHY ZOMBIES?"),
    (57, 3, "丧尸作为恐惧 ZOMBIES AS FEARS"),
    (96, 3, "丧尸作为社会批判 ZOMBIES AS SOCIAL CRITICISM"),
    (110, 3, "丧尸作为靶子 ZOMBIES AS TARGETS"),
    (129, 2, "丧尸的起源 THE ORIGIN OF THE ZOMBIE"),
    (131, 3, "历史中的丧尸 HISTORICAL ZOMBIES"),
    (166, 3, "虚构中的丧尸 FICTIONAL ZOMBIES"),
    (200, 2, "丧尸原型 ZOMBIE ARCHETYPES"),
    (202, 3, "血肉之躯 THE MEAT"),
    (219, 3, "动机 THE MOTIVATION"),
    (264, 2, "丧尸末日 ZOMBIE APOCALYPSE"),
    (272, 3, "死者起身 THE DEAD RISE"),
    (277, 3, "丧尸瘟疫 THE ZOMBIE PLAGUE"),
    (292, 1, "第 2 章 受害者与杀手"),
    (297, 2, "准备战斗 GET READY TO FIGHT"),
    (301, 3, "优势 ADVANTAGES"),
    (363, 3, "Perk PERKS"),
    (396, 3, "劣势 DISADVANTAGES"),
    (443, 3, "技能 SKILLS"),
    (497, 3, "技法 TECHNIQUES"),
    (515, 3, "法术 SPELLS"),
    (524, 2, "可弃英雄 DISPOSABLE HEROES"),
    (526, 3, "尖叫受害者 SCREAMING VICTIM"),
    (544, 3, "硬汉幸存者 HARDENED SURVIVOR"),
    (605, 3, "丧尸大师 ZOMBIE-MASTER"),
    (624, 2, "猎尸装备 ZOMBIE-FIGHTING GEAR"),
    (626, 3, "武器 WEAPONS"),
    (652, 3, "个人防护 PERSONAL PROTECTION"),
    (693, 3, "生存装备 SURVIVAL GEAR"),
    (732, 1, "第 3 章 丧尸"),
    (738, 2, "丧尸特质 ZOMBIE TRAITS"),
    (740, 3, "丧尸属性 ZOMBIE ATTRIBUTES"),
    (751, 3, "丧尸优势 ZOMBIE ADVANTAGES"),
    (908, 3, "丧尸 Perk ZOMBIE PERKS"),
    (937, 3, "丧尸劣势 ZOMBIE DISADVANTAGES"),
    (1134, 3, "丧尸 Quirk ZOMBIE QUIRKS"),
    (1146, 3, "丧尸特性 ZOMBIE FEATURES"),
    (1180, 3, "丧尸元特质 ZOMBIE META-TRAITS"),
    (1236, 2, "丧尸构造器 ZOMBIE-MAKER"),
    (1238, 3, "1. 生命体征 1. VITAL SIGNS"),
    (1255, 3, "2. 脑 2. BRAINS"),
    (1281, 3, "3. 肌肉 3. BRAWN"),
    (1348, 3, "4. 补给 4. SUSTENANCE"),
    (1380, 3, "5. 致命缺陷 5. FATAL FLAWS"),
    (1430, 3, "6. 传染 6. CONTAGION"),
    (1449, 3, "7. 变异处理 7. MUTATIS MUTANDIS"),
    (1505, 2, "成品丧尸 INSTANT ZOMBIES"),
    (1508, 3, "B 级片食尸鬼 B-MOVIE GHOULS"),
    (1544, 3, "构装体 CONSTRUCTS"),
    (1570, 3, "受诅咒者 THE CURSED"),
    (1601, 3, "奇幻怪物 FANTASY MONSTERS"),
    (1635, 3, "感染者 THE INFECTED"),
    (1667, 3, "被寄生者 THE INFESTED"),
    (1689, 3, "死灵复生 NECROMANTIC REANIMATES"),
    (1717, 3, "破碎的心智 SHATTERED MINDS"),
    (1750, 3, "科技丧尸 TECHNO-ZOMBIES"),
    (1777, 3, "丧尸首领 ZOMBIE BOSSES"),
    (1819, 1, "第 4 章 实战中的丧尸"),
    (1824, 2, "丧尸在战斗中 ZOMBIES IN COMBAT"),
    (1826, 3, "啃咬入门 BITING 101"),
    (1858, 3, "致伤修正因子与丧尸 WOUNDING MODIFIERS AND ZOMBIES"),
    (1863, 3, "更快的战斗 FASTER FIGHTS"),
    (1939, 3, "尸群行动 HORDE ACTION"),
    (1986, 3, "扭转局势 TURNING THE TIDE"),
    (2008, 2, "在大灾变中求生 SURVIVING THE APOCALYPSE"),
    (2010, 3, "知识与装备 KNOWLEDGE AND EQUIPMENT"),
    (2018, 3, "生物危害！ BIOHAZARD!"),
    (2044, 3, "保持距离 STAYING OUT OF REACH"),
    (2080, 3, "藏身处与载具 HIDEOUTS AND VEHICLES"),
    (2104, 2, "散播乐趣 SPREADING THE FUN"),
    (2106, 3, "是死是活？ DEAD OR ALIVE?"),
    (2121, 3, "曝光和抵抗 EXPOSURE AND RESISTANCE"),
    (2168, 3, "触发条件与时间线 TRIGGERS AND TIMELINES"),
    (2192, 3, "症状 SYMPTOMS"),
    (2197, 3, "丧尸传染 ZOMBIE CONTAGION"),
    (2212, 2, "更好的明天 A BETTER TOMORROW"),
    (2215, 3, "通过化学更好的死亡 BETTER DYING THROUGH CHEMISTRY"),
    (2243, 3, "疾病即解药 THE DISEASE IS THE CURE"),
    (2247, 3, "逆转诅咒 REVERSE THE CURSE"),
    (2258, 3, "大重启 THE BIG REBOOT"),
    (2271, 2, "丧尸化 ZOMBIFICATION"),
    (2273, 3, "超自然丧尸化 SUPERNATURAL ZOMBIFICATION"),
    (2314, 3, "科技丧尸化 TECHNOLOGICAL ZOMBIFICATION"),
    (2349, 1, "第 5 章 丧尸化战役"),
    (2354, 2, "丧尸，到处都是丧尸 ZOMBIES, ZOMBIES EVERYWHERE"),
    (2356, 3, "多少丧尸？ HOW MANY ZOMBIES?"),
    (2396, 3, "多少种类？ HOW MANY TYPES?"),
    (2422, 2, "丧尸化的题材类型 ZOMBIFIED GENRES"),
    (2424, 3, "奇幻 FANTASY"),
    (2428, 3, "恐怖 HORROR"),
    (2449, 3, "阴谋 CONSPIRACY"),
    (2455, 3, "动作 ACTION"),
    (2464, 3, "未来科幻 FUTURISTIC SCI-FI"),
    (2477, 3, "超能者 SUPERS"),
    (2488, 2, "英雄还是受害者？ HEROES OR VICTIMS?"),
    (2490, 3, "战力等级 POWER LEVEL"),
    (2497, 3, "替补 REPLACEMENTS"),
    (2505, 3, "易感性 SUSCEPTIBILITY"),
    (2517, 3, "装备问题 THE QUESTION OF GEAR"),
    (2527, 1, "丧尸志"),
    (2615, 1, "索引"),
     ]},
    {"key": "SZDY1", "prefix": "SZDY1",
     "mode": "outline", "dir": "文本",
     "root": "丧尸：第一天",
     "file": "泛统丧尸：第一天（中文翻译）.docx",
     "tables": True,
     # 样式口径：Heading1=章(20pt 粗体) 10 个、Heading2=节(15pt) 162 个、Heading3=小节(12.5pt) 101 个；
     # 「封面信息」「目录」两段是 Heading2 但属封面/目录区 → skip（其内容在首条前自动丢弃）
     "outline": [
    (219, 1, "引言"),
    (224, 2, "推荐书目"),
    (226, 2, "出版历史"),
    (228, 2, "关于作者"),
    (230, 2, "关于泛统"),
    (239, 1, "第一章 死灵法师之王的帝国"),
    (244, 2, "第一天"),
    (247, 2, "一个腐朽的世界"),
    (258, 2, "光辉王国"),
    (262, 3, "光之城"),
    (264, 3, "光辉军团"),
    (266, 2, "邪恶帝国"),
    (270, 3, "黑暗之心"),
    (276, 2, "据点"),
    (280, 2, "黑暗军团"),
    (283, 2, "堕落者"),
    (285, 2, "血腥细节"),
    (287, 3, "躯体"),
    (289, 3, "动机"),
    (291, 3, "转化节点"),
    (293, 2, "数值设定"),
    (303, 2, "对抗死灵法师之王的战役"),
    (305, 2, "开场设定"),
    (307, 3, "起始条件"),
    (309, 3, "准备工作"),
    (312, 2, "规则"),
    (315, 2, "氛围与节奏"),
    (317, 2, "应避免的规则"),
    (324, 2, "棘手抉择"),
    (329, 2, "神佑勇士"),
    (331, 2, "角色创建"),
    (333, 3, "强度"),
    (335, 3, "角色类型"),
    (339, 3, "装备核查"),
    (349, 3, "必备特征"),
    (351, 3, "适用特征"),
    (353, 2, "入戏"),
    (357, 2, "补充神佑勇士"),
    (359, 2, "不适合当神佑勇士"),
    (361, 1, "第二章 恐惧之地"),
    (366, 2, "第一天"),
    (369, 2, "城镇与乡野"),
    (382, 2, "城镇"),
    (385, 2, "种植园"),
    (388, 3, "大宅"),
    (390, 3, "附属建筑"),
    (393, 2, "双雄反派"),
    (395, 3, "老爷"),
    (398, 3, "巫毒女王"),
    (405, 2, "真相"),
    (409, 2, "劳动力"),
    (411, 2, "血腥细节"),
    (413, 3, "躯体"),
    (415, 3, "动机"),
    (417, 3, "转化节点"),
    (420, 2, "数值设定"),
    (425, 2, "犁遍恐惧之地"),
    (427, 2, "开场设定"),
    (429, 3, "起始条件"),
    (432, 3, "准备工作"),
    (434, 2, "规则"),
    (438, 2, "氛围与节奏"),
    (443, 2, "应避免的规则"),
    (450, 2, "棘手抉择"),
    (455, 2, "侦探与纨绔"),
    (457, 2, "角色创建"),
    (459, 3, "强度"),
    (461, 3, "惊人发现"),
    (463, 3, "装备核查"),
    (466, 3, "角色类型"),
    (474, 3, "必备特征"),
    (476, 3, "适用特征"),
    (478, 2, "认清自己的位置"),
    (483, 2, "普通人"),
    (485, 2, "增援"),
    (487, 1, "第三章 野蛮街头"),
    (493, 2, "第一天"),
    (496, 2, "燃烧之城"),
    (498, 2, "战区"),
    (501, 2, "毒药"),
    (514, 3, "秘密实验室"),
    (520, 2, "直捣源头"),
    (524, 2, "坏街区"),
    (531, 2, "红眼磨牙"),
    (533, 2, "血腥细节"),
    (535, 3, "躯体"),
    (537, 3, "动机"),
    (539, 3, "转化节点"),
    (542, 2, "数值设定"),
    (548, 2, "让街头重归安宁"),
    (553, 2, "开场设定"),
    (555, 3, "起始条件"),
    (557, 3, "准备工作"),
    (559, 2, "规则"),
    (563, 2, "氛围与节奏"),
    (567, 2, "应避免的规则"),
    (574, 2, "棘手抉择"),
    (577, 2, "苦差事"),
    (579, 2, "角色创建"),
    (581, 3, "强度"),
    (583, 3, "角色类型"),
    (585, 2, "街区新丁"),
    (587, 2, "硬核写实？"),
    (594, 3, "必备特征"),
    (596, 3, "适用特征"),
    (599, 2, "清理城市"),
    (603, 2, "装备核查"),
    (605, 1, "第四章 泽塔部队"),
    (611, 2, "第一天"),
    (614, 2, "未经删改的世界"),
    (616, 2, "组织"),
    (631, 2, "工作内容"),
    (633, 3, "自然之谜"),
    (635, 3, "被遗忘的计划"),
    (637, 3, "阴谋渣滓"),
    (639, 2, "敌人"),
    (643, 2, "全世界的丧尸"),
    (645, 2, "血腥细节"),
    (647, 3, "躯体"),
    (650, 3, "动机"),
    (653, 3, "转化节点"),
    (656, 2, "数值设定"),
    (672, 2, "任务概况"),
    (674, 2, "开场设定"),
    (676, 3, "起始条件"),
    (680, 3, "准备工作"),
    (683, 2, "规则"),
    (687, 2, "氛围与节奏"),
    (689, 2, "应避免的规则"),
    (696, 2, "棘手抉择"),
    (702, 2, "特勤干员"),
    (704, 2, "角色创建"),
    (706, 3, "强度"),
    (711, 3, "角色类型"),
    (719, 2, "特工史密斯真可惜"),
    (721, 2, "你的神救不了你"),
    (726, 3, "必备特征"),
    (728, 3, "适用特征"),
    (732, 2, "团队合作"),
    (737, 2, "装备核查"),
    (739, 1, "第五章 终极丧尸斗士"),
    (752, 2, "第一天"),
    (755, 2, "世界末日"),
    (764, 2, "喘息之地"),
    (766, 3, "安全屋"),
    (770, 3, "营地"),
    (780, 3, "据点"),
    (782, 2, "传闻"),
    (784, 3, "实验室"),
    (788, 3, "零号地点"),
    (790, 3, "庇护所"),
    (793, 2, "尸仔"),
    (795, 2, "谎言、该死的谎言与统计数字"),
    (798, 2, "血腥细节"),
    (800, 3, "躯体"),
    (802, 3, "动机"),
    (804, 3, "转化节点"),
    (806, 2, "数值设定"),
    (815, 2, "战斗丧尸，夺回世界"),
    (817, 2, "开场设定"),
    (819, 3, "起始条件"),
    (823, 3, "准备工作"),
    (829, 2, "规则"),
    (835, 2, "应避免的规则"),
    (837, 2, "氛围与节奏"),
    (843, 2, "棘手抉择"),
    (847, 2, "丧尸斗士"),
    (849, 2, "角色创建"),
    (852, 3, "强度"),
    (854, 3, "角色类型"),
    (859, 3, "必备特征"),
    (861, 3, "适用特征"),
    (863, 2, "让我们联手！"),
    (865, 2, "粗暴的非现实"),
    (867, 2, "装备核查"),
    (869, 2, "超乎常人——乃至超乎生死！"),
    (873, 1, "第六章 阿尔法与欧米伽"),
    (890, 2, "第一天"),
    (895, 2, "一个亟待拯救的世界"),
    (899, 2, "受困社区"),
    (902, 2, "危险区域"),
    (907, 2, "灾难区"),
    (911, 2, "新聚落"),
    (914, 2, "行尸"),
    (916, 2, "血腥细节"),
    (918, 3, "躯体"),
    (920, 3, "动机"),
    (922, 3, "转化节点"),
    (924, 2, "数值设定"),
    (934, 2, "拯救世界"),
    (936, 2, "开场设定"),
    (938, 3, "起始条件"),
    (940, 3, "准备工作"),
    (942, 2, "规则"),
    (945, 2, "氛围与节奏"),
    (949, 2, "应避免的规则"),
    (953, 2, "棘手抉择"),
    (958, 2, "欧米伽小队"),
    (960, 2, "角色创建"),
    (962, 3, "强度"),
    (964, 3, "角色类型"),
    (966, 3, "必备特征"),
    (970, 3, "适用特征"),
    (972, 2, "还有像我这样的人吗？"),
    (988, 2, "做个英雄"),
    (993, 2, "装备核查"),
    (995, 2, "科学未知之物"),
    (1003, 1, "第七章 丧尸时代"),
    (1010, 2, "第一天"),
    (1021, 2, "珍宝与恐怖"),
    (1023, 3, "废墟"),
    (1032, 3, "荒野财富"),
    (1037, 3, "疯狂小镇"),
    (1040, 3, "宝库"),
    (1044, 3, "禁区"),
    (1046, 3, "感染者"),
    (1050, 2, "血腥细节"),
    (1052, 3, "躯体"),
    (1054, 3, "动机"),
    (1056, 3, "转化节点"),
    (1058, 2, "数值设定"),
    (1069, 2, "其他一切"),
    (1071, 3, "食人者"),
    (1073, 3, "变异动物"),
    (1076, 3, "变异体"),
    (1079, 2, "废墟中的传说"),
    (1081, 2, "开场设定"),
    (1083, 3, "起始条件"),
    (1087, 3, "准备工作"),
    (1090, 2, "规则"),
    (1095, 2, "氛围与节奏"),
    (1097, 2, "应避免的规则"),
    (1104, 2, "棘手抉择"),
    (1109, 2, "搜寻者"),
    (1111, 2, "角色创建"),
    (1113, 3, "强度"),
    (1115, 3, "角色类型"),
    (1118, 2, "补充损失"),
    (1124, 3, "必备特征"),
    (1126, 3, "适用特征"),
    (1129, 2, "尽自己的一份力"),
    (1133, 2, "不同的世界，同样的现实"),
    (1135, 2, "装备核查"),
    (1137, 1, "第八章 堕落之井"),
    (1149, 2, "第一天"),
    (1163, 2, "炎热、沉重、朦胧的地狱"),
    (1170, 2, "植物群、动物群与其余一切"),
    (1178, 2, "聚落"),
    (1182, 2, "认识本地人"),
    (1184, 2, "血腥细节"),
    (1186, 3, "躯体"),
    (1188, 3, "动机"),
    (1190, 3, "转化节点"),
    (1193, 2, "数值设定"),
    (1199, 2, "这里发生了什么？"),
    (1202, 2, "地狱人"),
    (1211, 2, "探索地狱"),
    (1213, 2, "开场设定"),
    (1215, 3, "起始条件"),
    (1219, 3, "准备工作"),
    (1224, 2, "规则"),
    (1227, 2, "氛围与节奏"),
    (1232, 2, "应避免的规则"),
    (1239, 2, "棘手抉择"),
    (1246, 2, "我们坚韧的船员"),
    (1248, 2, "角色创建"),
    (1250, 3, "强度"),
    (1252, 3, "角色类型"),
    (1259, 3, "必备特征"),
    (1261, 3, "适用特征"),
    (1264, 2, "精英中的精英"),
    (1269, 2, "装备核查"),
    (1271, 1, "索引"),
     ]},
    # ---------------- 2026-10-05 第二十三轮《飓风》（用户给的中文译文 docx，仅第一章）----------------
    # 命名按规范 §1.9：源文件「GURPS飓风 第一章：风暴前夕.docx」剥「GURPS」→ 分类「飓风」。
    # 信号：15pt B=章（1）、14pt B=节（4）、12pt B=小节（15）——粗体 20 段全是标题、
    # 无 0.0pt 粗体段 → 默认 size_level 分支即可（粗体闸门 + 字号映射双保险）。
    # 篇名「飓风」只在文件名里，文档无篇名页 → 章「第一章：风暴前夕」作唯一 L1（同 SZDY1 章=L1）；
    # 第一段就是章标题、无导语 → 不用 pre_heading。10.5pt 边栏正文非粗体、不成条。
    {"key": "HF", "prefix": "HF",
     "root": "飓风",
     "dir": "文本",
     "file": "GURPS飓风 第一章：风暴前夕.docx",
     "size_level": {15.0: 1, 14.0: 2, 12.0: 3},
     "tables": True},
    # ---------------- 2026-10-08 第二十八轮《另类仪式路径魔法》（用户拍板独立顶层）----------------
    # 命名按规范 §1.9：源文件「另类仪式路径魔法.docx」无可剥修饰。
    # 信号实测（probe：python-docx 逐段）：全粗体段恰好 16 个 = 16pt 篇名 1 +
    # 14pt 章 10 + 12pt 边栏 1 + 10.5pt 小节 4（书魔法 / 神眷 / 指绘符文系内嵌…），
    # 其余「子标题」是 10.5pt 非粗体普通段、无任何版式信号。
    # → 16pt=L1（篇名，同 root 名，会被自动并进封面节点）、14pt=L2（章）、
    #   12pt=L3（边栏：啊，硬拷备！）、10.5pt 粗体=L3（书魔法/神眷两个真小节；
    #   章内其余粗体伪信号（「30分」「普通」「法术效果：…」等特质条目行）靠
    #   skip 黑名单剔除。10.5pt 非粗体的子标题（召唤程序猿/工作示例/大祝福…）
    #   不成条，留作条目内小标题（分条粒度与《飓风》同口径）。
    # ---------------- 2026-10-09 第二十九轮《魔法分册》docx 2 本（各章另译，零信号 → outline）----------------
    {"key": "WTS", "prefix": "WTS",
     "mode": "outline", "dir": "文本",
     "root": "魔法分册",
     "folder": "水系法术",
     "file": "水系法术.docx",
     "title_override": "水系法术 Water Spells",
     "pre_heading": True,
     "outline": [
(6, 2, "搜寻水体 Seek Water"),
        (13, 2, "搜寻海岸线 Seek Coastline"),
        (20, 2, "净化水体 Purify Water"),
        (30, 2, "创造水体 Create Water"),
        (40, 2, "摧毁水体 Destroy Water"),
        (49, 2, "寒冰武器 Icy Weapon"),
        (59, 2, "水体塑形 Shape Water"),
        (71, 2, "寒霜 Frost"),
        (75, 2, "雨伞 Umbrella"),
        (85, 2, "身化流水 Body of Water"),
        (95, 2, "污染水质 Foul Water"),
        (103, 2, "冻结 Freeze"),
        (112, 2, "迷雾术 Fog"),
        (119, 2, "冰面 Ice Slick"),
        (130, 2, "寒冰球 Ice Sphere"),
        (138, 2, "寒冰射击 Icy Missiles"),
        (147, 2, "融化寒冰 Melt Ice"),
        (156, 2, "防潮 Resist Water"),
        (164, 2, "雪地靴 Snow Shoes"),
        (173, 2, "水上行走 Walk on Water"),
        (182, 2, "波浪 Waves"),
        (186, 2, "水流 Water Jet"),
        (194, 2, "水体视觉 Water Vision"),
        (203, 2, "漩涡 Whirlpool"),
        (215, 2, "凉爽 Coolness"),
        (225, 2, "创造冰雪 Create Ice"),
        (233, 2, "脱水 Dehydrate"),
        (242, 2, "冰刃 Ice Dagger"),
        (251, 2, "水遁术 Walk Through Water"),
        (261, 2, "干涸泉水 Dry Spring"),
        (270, 2, "化土为水 Earth to Water"),
        (274, 2, "水之源质 Essential Water"),
        (283, 2, "雪花射流 Snow Jet"),
        (292, 2, "水中呼吸 Breathe Water"),
        (300, 2, "陆上呼吸 Breathe Air"),
        (307, 2, "身化寒冰 Body of Ice"),
        (314, 2, "沸腾 Boil Water"),
        (323, 2, "冷凝 Condense Steam"),
        (332, 2, "创造强酸 Create Acid"),
        (341, 2, "创造泉水 Create Spring"),
        (350, 2, "暗流 Current"),
        (354, 2, "潮汐 Tide"),
        (359, 2, "创造蒸汽 Create Steam"),
        (367, 2, "蒸馏 Distill"),
        (371, 2, "抵抗强酸 Resist Acid"),
        (381, 2, "雨水 Rain"),
        (385, 2, "雪花 Snow"),
        (389, 2, "冰雹 Hail"),
        (393, 2, "泥浆射流 Mud Jet"),
        (397, 2, "喷泉 Geyser"),
        (409, 2, "酸雨 Rain of Acid"),
        (419, 2, "蒸汽射流 Steam Jet"),
        (428, 2, "强酸球 Acid Ball"),
        (436, 2, "强酸射流 Acid Jet"),
        (444, 2, "冰刃雨 Rain of Ice Daggers"),
        (454, 2, "风暴 Storm"),
        (458, 2, "寒冰吐息 Icy Breath"),
        (467, 2, "蒸汽吐息 Breathe Steam"),
        (476, 2, "强酸吐息 Spit Acid"),
        (485, 2, "强酸源质 Essential Acid"),

     ]},
    {"key": "ETS", "prefix": "ETS",
     "mode": "outline", "dir": "文本",
     "root": "魔法分册",
     "folder": "土系魔法",
     "file": "土系魔法.docx",
     "title_override": "土系魔法 Earth Spells",
     "pre_heading": True,
     "outline": [
(15, 2, "搜寻土石 Seek Earth"),
        (22, 2, "土石塑形 Shape Earth"),
        (32, 2, "搜寻道路 Seek Pass"),
        (39, 2, "大地视觉 Earth Vision"),
        (48, 2, "化土为石 Earth to Stone"),
        (56, 2, "化土为气 Earth to Air"),
        (60, 2, "创造土石 Create Earth"),
        (69, 2, "血肉石化 Flesh to Stone"),
        (78, 2, "化石为土 Stone to Earth"),
        (86, 2, "预测大地运动 Predict Earth Movement"),
        (93, 2, "飞沙射流 Sand Jet"),
        (102, 2, "泥浆射流 Mud Jet"),
        (112, 2, "岩石飞弹 Stone Missile"),
        (120, 2, "遁地术 Walk Through Earth"),
        (129, 2, "化土为水 Earth to Water"),
        (138, 2, "部分石化（VH) Partial Petrifaction"),
        (150, 2, "石雨 Rain of Stones"),
        (160, 2, "解除石化 Stone to Flesh"),
        (169, 2, "禁锢术 Entombment"),
        (179, 2, "土之源质 Essential Earth"),
        (189, 2, "身化坚石 Body of Stone"),
        (198, 2, "钢铁幽灵 Steelwraith"),
        (207, 2, "净化大地 Purify Earth"),
        (217, 2, "沙尘暴 Sandstorm"),
        (221, 2, "地震 Earthquake"),
        (233, 2, "火山 Volcano"),
        (241, 2, "改变地形 Alter Terrain"),
        (253, 2, "移动地形 Move Terrain"),

     ]},
    {"key": "ALRPM", "prefix": "ALRPM",
     "root": "另类仪式路径魔法",
     "dir": "文本",
     "file": "另类仪式路径魔法.docx",
     "size_level": {16.0: 1, 14.0: 2, 12.0: 3, 10.5: 3},
     "skip": {
         # 10.5pt 全粗体里的噪声：特质条目的「数据行」（30分/普通/法术效果：…等）
         "30分", "普通", "缺省：前置条件路径技能。", "法术效果：高级破坏肉体。",
         "高级效果：1(×3)。", "法术效果：如上所述。", "内在修正：如上所述。",
         "技能减值：肉体之径-11。", "施法时间：10分钟。", "典型施法：如上所述。",
         "固有修正：没有。", "高级效果：0(×1)。",
         "一旦激活，被灌注的符文标记有以下好处：",
         " energy消耗   修正*   前置路径技能†",
         "能量消耗   修正*   前置路径技能†",
         "9或更少   魔法(-10%)   10",
         # 工作示例/工作范例是通用的节名，在《效果塑造》《高级工艺》《仪式异能》
         # 里各出现一次，留作条目内小标题更合适
     },
     "tables": True},
    # ---------------- 2026-10-10 第三十轮《战术射击》（用户给的中文译文 docx）----------------
    # 命名按规范 §1.9：源文件「GURPS战术射击.docx」剥「GURPS」→ 分类「战术射击」。
    # 信号极干净：Word Heading1/2/3/4 = 26/18/15/13pt 全粗体（7 章/70 节/174 小节/127 子条），
    # 正文全 Normal → style_level 直接按样式映射（阈值限制魔法先例）。
    # 噪声与处理：
    # · 23 个 Normal 13pt 全粗体段里只有 3 个是真标题（绕掩护射击/调整瞄具/未受训的射手，
    #   后跟单列边栏框），其余全是武器表表头行 → insert_headings 补进骨架，不入 style_level；
    # · 武器表前置的「GUNS（手枪）（DX-4 …）」技能熟悉度行是 Heading4 但不是标题 → skip_re 剔；
    # · 「关于 GURPS」版权边栏（引言后的 9 行单列框）→ skip；
    # · 文末索引页（段 1118 起，40+ 段「术语，页码」）与 e23 广告交错、无标题可切 → end_seq 截断
    #   （与丧尸两册「索引保留」先例不同：那两册索引有独立标题能成条，这本的索引进正文区只有噪声）；
    # · 章首 11pt 英文章名行（INTRODUCTION / CHAPTER ONE …）留正文首块，text_fix R3 并进 title。
    {"key": "ZSS", "prefix": "ZSS",
     "mode": "style", "dir": "文本",
     "root": "战术射击",
     "file": "GURPS战术射击.docx",
     "tables": True,
     "style_level": {"Heading1": 1, "Heading2": 2, "Heading3": 3, "Heading4": 4},
     # 规范 §3.1：title 保留「中文 英文」同行（丧尸/魔法分册 outline 通路的既定形态）；
     # style 通路默认 strip_en 会把英文剥掉、且对「Appendix:」「.50-Caliber」这类
     # 含标点英文会剥一半 → 本书 keep_en 关闭剥英文。
     "keep_en": True,
     "skip_re": [re.compile(r"^GUNS?（")],
     "skip": {"关于 GURPS"},
     "insert_headings": [(327, 4, "绕掩护射击"), (525, 4, "调整瞄具"), (616, 4, "未受训的射手")],
     # docx 排版员把两节的正文段放在标题之前（归进上一条目）→ pull 回来
     "pull_paras": {"备战状态 Conditions of Readiness": [98],
                    "切换到随身手枪 Transitioning to a Handgun": [174]},
     "end_seq": 1118},
    # ---------------- 2026-10-13 第三十四轮《悬疑》（4 版 GURPS Mysteries，单 docx）----------------
    # 源件=论坛译文 4 篇拼接（###ARTICLEBREAK| 分隔 + [读者回复]），无 Word 表、无样式；
    # 20pt 粗体只有 5 个（= 4 篇篇名 + 头部书名区），15pt 粗体 89 个里真节标题与
    # 引文出处行（「——作者《书名》」）混排；12.5pt 粗体 60 个里只有 18 个带英文的真小节，
    # 其余是修正表行/引文/清单行（噪声）→ 全部人工 outline，噪声天然不进骨架。
    # 头部目次区（seq 7-159 的 11/12.5pt 粗体目录行）在 outline 首条（段 154）之前，
    # 走 pre_heading 进首条正文开头 —— 不行，pre_heading 是把导语并进首条正文，
    # 目录行会整段混进正文 → 靠 outline 校验失败来防：目次区标题与正文标题段号不同、
    # 不会命中骨架；但 pre_heading 会把目次区塞进首条正文，**不能开**。
    # （头部 6-10 段是篇名/来源/译者/原帖元信息，目次 11-159，正文从 161 起。）
    # 文末「剩余章节」（段 1138 起，只有网盘链接 + [读者回复]）不入库：骨架止于段 1116，
    # 其后内容按 _assemble 归给最后一个条目……不对，末条终点=文档流末尾 → 用「剩余章节」
    # 20pt 标题段 1138 做一个 L2 末条再由 end 裁不掉 —— 保留为一条「剩余章节（待补）」条目，
    # 如实呈现「后续章节未译，源件附网盘链接」的事实。
    {"key": "XUAN", "prefix": "XUAN",
     "mode": "outline", "dir": "文本",
     "root": "悬疑",
     "file": "泛统悬疑_泛统推理（GURPS Mysteries）.docx",
     "keep_en": True,
     "src_title_strip": re.compile(r"^泛统悬疑[/／]泛统推理\s*gurps\s*mysteries\s*", re.I),
     "order_hint": {"引言+第一章": 100, "第二章 犯罪现场": 200,
                    "第三章 最致命的揭示者": 300,
                    "第四章 誓言和考验——低科技悬疑": 400,
                    "剩余章节（待补）": 500},
     "outline": [
        (154, 1, "引言+第一章"),
        (157, 2, "床下有物垂涎欲滴 Something Under the Bed is Drooling"),
        (161, 2, "作者介绍 ABOUT THE AUTHOR"),
        (169, 2, "悬疑与现实生活不同 MYSTERIES ARE NOT LIKE REAL LIFE"),
        (178, 2, "悬疑RPG和悬疑小说不同 RPG MYSTERIES ARE NOT LIKE BOOKS"),
        (207, 2, "简洁为美！ KEEP IT SIMPLE!"),
        (213, 2, "信息管理 INFORMATION MANAGEMENT"),
        (219, 2, "信息管理示例 Information Management: An Example"),
        (229, 2, "最小阻力路径 THE PATH OF LEAST RESISTANCE"),
        (233, 2, "笔者的建议 WRITERS' ADVICE"),
        (250, 2, "类型 FORMAT"),
        (254, 3, "舒适推理 The Cozy"),
        (260, 3, "冷硬派故事 The Hard-Boiled Story"),
        (266, 3, "刑侦故事 The Procedural Story"),
        (272, 3, "惊悚故事 The Thriller"),
        (286, 2, "边栏：谋杀还是不谋杀？ To Murder, or Not to Murder?"),
        (297, 2, "怪才 The Eccentric Genius"),
        (305, 2, "私家侦探 The Private Eye"),
        (311, 2, "警察 The Cop"),
        (316, 2, "专家 The Specialist"),
        (321, 2, "单次悬疑冒险以及战役 Single Adventures and Campaigns"),
        (330, 2, "拼图谜题 Jigsaw Puzzles"),
        (350, 2, "线团谜题 Balls of Twine"),
        (357, 2, "类型混搭 Mixed Format"),
        (359, 2, "失败也算是个选项吗？ Is Failure an Option?"),
        (367, 2, "对手 THE ADVERSARY"),
        (372, 2, "该隐的印记 The Mark of Cain"),
        (379, 2, "动机 Motive"),
        (387, 2, "手段 Means"),
        (393, 2, "机会 Opportunity"),
        (403, 2, "杀死受害者 Killing Victims"),
        (407, 2, "配角 THE SUPPORTING CAST"),
        (435, 2, "从难入手 In at the Deep End"),
        (440, 2, "循序渐进 The Slow Buildup"),
        (447, 2, "悬疑著作 The Great Mysteries"),
        (462, 2, "布局舒适推理 Plotting the Cozy"),
        (481, 2, "布局冷硬派故事 Plotting the Hard-Boiled Story"),
        (497, 2, "布局刑侦故事 Plotting the Procedural"),
        (511, 2, "布局惊悚故事 Plotting the Thriller"),
        (642, 1, "第二章 犯罪现场"),
        (651, 2, "描述场景 DESCRIBING THE SCENE"),
        (668, 2, "犯罪现场和罪犯 Crime Scenes and Criminals"),
        (670, 2, "死亡的原因、机制和方式 CAUSE, MECHANISM, AND MANNER OF DEATH"),
        (674, 2, "死亡时间 TIME OF DEATH"),
        (676, 2, "戏剧性VS现实 Dramatic vs. Realistic"),
        (678, 2, "死亡原因"),
        (680, 3, "窒息 Asphyxiation"),
        (682, 3, "烧死 Burns"),
        (689, 3, "电击 Electrocution"),
        (693, 3, "毒杀 Poisoning"),
        (695, 3, "常见毒药 Common Poisons"),
        (699, 3, "伤口 Wounds"),
        (705, 3, "血液溅射 Blood Spatters"),
        (707, 3, "子弹和弹壳 Bullets and Casings"),
        (709, 3, "DNA"),
        (711, 3, "指纹 Fingerprints"),
        (715, 3, "笔迹和文档 Handwriting and Documents"),
        (717, 3, "工具痕迹 Toolmarks"),
        (719, 3, "其他实物证据 Other Physical Evidence"),
        (721, 3, "GM注意:游戏机制 GM Note: Game Mechanics"),
        (723, 3, "辨认尸体 Identifying a Body"),
        (726, 2, "纵火 ARSON"),
        (732, 2, "入室盗窃 BURGLARY"),
        (734, 2, "绑架勒索 KIDNAPPING AND BLACKMAIL"),
        (737, 1, "第三章 最致命的揭示者"),
        (742, 2, "边栏：解开谜团 Solving Mysteries"),
        (755, 2, "处理谈话场景 HANDLING THE TALKING SCENE"),
        (767, 2, "听着有罪 Sounding Guilty"),
        (781, 2, "证人是谁？ WHO IS A WITNESS?"),
        (784, 2, "Finding Witnesses by Skip"),
        (789, 2, "侦察：证人都知道什么？ PERCEPTION: WHAT DOES A WITNESS KNOW?"),
        (802, 2, "感知检定修正"),
        (856, 2, "假定 Assumptions"),
        (870, 2, "边栏：NPC的可信度 How Reliable is the NPC?"),
        (878, 2, "暗示 Suggestion"),
        (884, 2, "让人说话 GETTING PEOPLE TO TALK"),
        (895, 2, "公开接近证人 Openly Approaching a Witness"),
        (905, 2, "同伙 Accomplices"),
        (912, 2, "利用骗术和计谋 Using Trickery and Ruses"),
        (918, 2, "恐吓证人 Intimidating a Witness"),
        (924, 2, "与官僚打交道 Dealing With Bureaucrats"),
        (931, 2, "骇入 Hacking"),
        (941, 2, "扩展影响与反应检定 EXPANDED INFLUENCE AND REACTION RULES"),
        (989, 2, "与警察合作 WORKING WITH POLICE"),
        (995, 2, "侦测谎言 DETECTING LIES"),
        (1001, 2, "后续互动 SUBSEQUENT INTERACTIONS"),
        (1004, 2, "在PC身上使用社交技能 Using Social Skills on PCs"),
        (1012, 1, "第四章 誓言和考验——低科技悬疑"),
        (1021, 2, "低科技调查员 THE LOW-TECH INVESTIGATOR"),
        (1026, 2, "地位 Status"),
        (1032, 2, "管辖权 Jurisdiction"),
        (1036, 2, "适用情节 Adapting Plots"),
        (1041, 2, "低科技犯罪场景 THE LOW-TECH CRIME SCENE"),
        (1053, 2, "其他时空 Other Times and Places"),
        (1055, 2, "我为什么不能发明指纹技术？ Why Can't I Invent Fingerprints?"),
        (1062, 2, "低科技调查 THE LOW-TECH INVESTIGATION"),
        (1068, 2, "夜的面纱 The Veil of Night"),
        (1074, 2, "询问证人 Questioning Witnesses"),
        (1081, 2, "动作场面 Action Scenes"),
        (1083, 2, "流言蜚语 Gossip"),
        (1087, 2, "对抗 THE CONFRONTATION"),
        (1094, 2, "审判 Trial"),
        (1099, 2, "卧底调查 Undercover Investigations"),
        (1104, 2, "考验和誓言 Ordeals and Oaths"),
        (1109, 2, "惩罚 PUNISHMENT"),
        (1116, 2, "组织范例：宗教法庭 SAMPLE ORGANIZATION: THE INQUISITION"),
        (1138, 2, "剩余章节（待补）"),
     ]},
    # ---------------- 2026-10-13 第三十四轮《奇物大收集》（论坛同人构筑收集帖，单 docx）----------------
    # 非官方书：纯美苹果园帖子的 docx 排版稿，粗体信号噪声极大（12.5pt 粗体里混着载具统计行、
    # 表格行、闲聊句），15pt「常规」是法术块标签不是标题 → 全部人工 outline，条目边界按
    # 各构筑的自然分隔（作者每条以「这是来自…」「这是…」导语开头）。
    # seq 445/447 两个 9.5pt「原文（原帖折叠）」段是新月玫瑰帖正文全文的折叠存档副本
    # （与 426-444 重复）→ 归入「新月玫瑰」条目尾部原样保留（骨架 418 起、下条 439 止，自然覆盖）。
    {"key": "QWDJ", "prefix": "QWDJ",
     "mode": "outline", "dir": "文本",
     "root": "奇物大收集",
     "file": "GURPS奇物大收集.docx",
     "keep_en": True,
     "outline": [
        (43, 1, "奇物大收集"),
        (53, 2, "【沙化射线枪】自捏"),
        (59, 3, "光束武器"),
        (62, 2, "摸了MHPU的翻译，闲来无事车了一张PU战士"),
        (75, 3, "俯卧撑让你防弹 Push-Ups Make You Bulletproof"),
        (80, 3, "硬汉 Tough Guy"),
        (85, 3, "模糊攻击 Blurred Attack"),
        (92, 3, "身化武器 One With Your Weapon"),
        (98, 3, "利刃击剑客 Blade Fencer"),
        (101, 3, "武器专家 Weapon Specialist"),
        (105, 2, "最近突然沉迷投掷，看着武术摸了把投掷大师，顺带把整个流派给搓出来了（啥啊"),
        (106, 3, "投掷大师（短刀）"),
        (109, 2, "天蝎坦克（TL9/TL10）"),
        (127, 3, "迷幻手雷（TL9^）"),
        (133, 3, "Nod导弹（TL9）"),
        (140, 3, "步枪"),
        (144, 2, "铁蛛 Metal Spider（TL8）"),
        (162, 3, "镰刀机甲（TL8）"),
        (181, 3, "流程"),
        (287, 2, "天使恶魔[920]（电锯人）"),
        (296, 2, "适合用在技术恐惧题材里的生化怪物"),
        (310, 2, "马保国（133点）"),
        (335, 2, "海啸长生诀-11点"),
        (359, 3, "人剑合一（VH）"),
        (366, 3, "浪涌式（VH）"),
        (372, 3, "冲虚剑气（VH）"),
        (380, 3, "高等舞空武器（VH）"),
        (388, 2, "魔人[415]（电锯人）"),
        (402, 2, "泰伦虫族共生武器（战锤40K）"),  # 2026-10-13 用户定名
        (418, 2, "新月玫瑰（RWBY）"),  # 2026-10-13 用户定名
        (439, 2, "次級屬性【0】"),  # 源 439 段 25pt 原文；对应折叠楼里的「水銀元素 220點」怪物卡
        (459, 3, "超特質"),
        (463, 2, "黑暗剑 22[89]"),
        (471, 2, "魔法少女的灵魂宝石[-4]"),
        (478, 3, "傀儡（自己的灵魂宝石）[5]"),
        (481, 2, "赛马娘（CP180）"),
        (493, 3, "正确的格式"),
        (503, 3, "示例角色（？）"),
     ]},
    # ---------------- 2026-10-13 第三十五轮《奇幻》（4e GURPS Fantasy 第五章「地点」，单 docx）----------------
    # 版本判 4e：术语（魔法天赋[点数]/IQ11-12）与章节结构（定居点/作为基础设施的魔法）与 4e Fantasy 第五章吻合（规范 §1.11）。
    # 仅第五章已译（用户明示「先建立扩展，只填充第五章」）；无 Word 表、无样式 → outline 人工骨架。
    # 头部元信息（seq 0-9）与目次区（10-35）不入库。
    {"key": "QIHUAN", "prefix": "QH",
     "mode": "outline", "dir": "文本",
     "root": "奇幻",
     "file": "【GURPS奇幻】第五章_地点.docx",
     "keep_en": True,
     "title_inline": True,
     "outline": [
        (30, 1, "第五章：地点"),  # 2026-10-13 用户反馈：章标题剥书名（规范 §3.8）
        (36, 2, "定居点"),
        (39, 3, "孤立定居点"),
        (42, 3, "村庄"),
        (47, 4, "庄园制度"),
        (50, 3, "集市村庄"),
        (53, 3, "城镇"),
        (66, 3, "城市"),
        (76, 3, "帝都"),
        (84, 4, "服务"),
        (93, 4, "武器和盔甲"),
        (104, 4, "医疗护理"),
        (109, 3, "运输"),
        (113, 3, "旅馆和小酒馆"),
        (119, 4, "信息来源"),
        (122, 4, "民间知识"),
        (126, 3, "传唱学识"),
        (129, 3, "抄写记录"),
        (133, 3, "学术图书馆"),
        (137, 3, "印刷机"),
        (141, 3, "宫廷和城堡"),
        (149, 4, "地牢"),
        (153, 3, "圣地"),
        (177, 4, "魔法能力"),
        (183, 3, "作为基础设施的魔法"),
     ]},
    # ---------------- 2026-10-13 第三十五轮《文艺复兴》（4e Hot Spots: Renaissance Florence，单 docx）----------------
    # 版本判 4e：原书 2017（Matt Riggsby 著）。中英标题**两段分离**（中文 12.5/15 段 + 紧随的英文 12.5 段）
    # → 骨架只收中文段，英文段落进条目正文首行（站内既有英文副题形态）。
    # ⚠️ 「——————————」边栏框线段（12.5/15pt 粗体）不是标题 → 不进 outline；
    #    「关于GURPS/略」（91/92）是出版社模板文 → 不入。
    {"key": "WYS", "prefix": "WYS",
     "mode": "outline", "dir": "文本",
     "root": "文艺复兴",
     "file": "【GURPS热点_文艺复兴佛罗伦萨】.docx",
     "keep_en": True,
     "outline": [
        (53, 1, "【GURPS热点：文艺复兴佛罗伦萨】"),
        (54, 2, "简介"),
        (58, 3, "佛罗伦萨，欧洲和文艺复兴"),
        (66, 3, "边栏：术语表"),
        (81, 3, "关于作者"),
        (86, 2, "第一章 地理位置"),
        (89, 3, "意大利与托斯卡纳"),
        (102, 3, "城市及其周边地区"),
        (113, 3, "边栏：冒险种子：失去你的大理石"),
        (117, 3, "气候"),
        (120, 2, "历史"),
        (123, 3, "早期历史"),
        (128, 3, "美第奇的黄金时代"),
        (142, 3, "边栏：冒险种子：把它带到街上"),
        (146, 3, "动荡，反叛和占领"),
        (157, 3, "边栏：冒险种子:精神崩溃边缘的城市"),
        (162, 3, "美第奇的最终胜利"),
        (171, 3, "边栏：时间线"),
        (205, 3, "法律与政治"),
        (207, 2, "理论上的政府"),
        (215, 2, "其他官员"),
        (221, 2, "财政支持"),
        (223, 2, "实际上的政府"),
        (225, 2, "派系"),
        (231, 3, "权力的滥用"),
     ]},
    # ---------------- 2026-10-13 第三十五轮《蒸汽朋克》（4e Steampunk 1: Steam-Tech，单 docx）----------------
    # 版本判 4e：译文自述「不是简单地将三版书籍的数据更新到四版，而是新系列」（seq 168）+
    # 引用基本集 B433-513（3e 基本集无此范围）。**小节号标题（1./2.x/3.x.x）全是 11pt 非粗体正文行**
    # → 全部人工 outline 收进来；15pt「角色扮演（的）选项」×6 是书内小节（每节末的跑团建议）；
    # 「序言/出版历史」是书前辅文。[读者回复]（seq 163/306）与 [402]「）」断行残片不入骨架
    #（残片会落条目正文，入库后修）；「这是当今流行的时尚——」（150，12.5）是边栏引言不是标题。
    {"key": "ZPK", "prefix": "ZPK",
     "mode": "outline", "dir": "文本",
     "root": "蒸汽朋克",
     "file": "GURPS蒸汽朋克1（Steam-Tech）.docx",
     "keep_en": True,
     "src_title_strip": re.compile(r"^GURPS蒸汽朋克1\s*", re.I),
     "title_inline": True,
     "root_pages": {"序言", "出版历史"},
     # 反馈 5 迁移时的正文搬运：ZPK40「普鲁士」末尾误接「3.4 爱德华黄昏」整段，
     #   把生成器也登记成同一搬运，避免将来 --write 把段落反向搬回。
     # 论坛回复与分篇标记不是书稿正文（源件残留），生成器与盘上人工清理对齐。
     "drop_para_re": r"^(###ARTICLEBREAK\||\[读者回复\])",
     "append_tail_to": [("普鲁士", "3.4 爱德华黄昏", "维多利亚时代后期与爱德华时代", True, "prepend")],
     "order_hint": {"序言": 1, "出版历史": 2, "第一章：蒸汽之梦": 3, "第二章：灵感时代": 4, "第三章：蒸汽朋克与游戏世界": 5},
     "outline": [
        (39, 1, "第一章：蒸汽之梦"),  # 2026-10-13 用户反馈：章标题剥书名（规范 §3.8）
        (46, 2, "1.蒸汽朋克是什么?"),
        (51, 2, "2.源头"),
        (53, 3, "2.1.时代小说"),
        (57, 4, "2.1.1.第一部科幻小说?"),
        (65, 4, "角色扮演的选项"),
        (74, 4, "2.1.2.狄更斯到柯南道尔"),
        (79, 4, "2.1.3科学浪漫小说和廉价小说"),
        (88, 4, "角色扮演选项"),
        (94, 3, "2.2.原型蒸汽朋克"),
        (97, 4, "2.2.1电影和电视"),
        (101, 4, "2.2.2.书面科幻作品"),
        (107, 4, "角色扮演选项"),
        (114, 3, "2.3.蒸汽朋克的头几年"),
        (116, 4, "2.3.1. 80年代——一个词的诞生"),
        (123, 4, "角色扮演选项"),
        (126, 4, "2.3.2 90年代休耕"),
        (143, 4, "2.3.3 21世纪:哥特人发现了布朗"),
        (149, 4, "角色扮演选项"),
        (154, 1, "序言"),
        (161, 1, "出版历史"),
        (166, 1, "第二章：灵感时代"),  # 2026-10-13 用户反馈：章标题剥书名（规范 §2.6）
        (171, 2, "1.1革命，政治革命与其他"),
        (173, 3, "1.1.1工业革命"),
        (179, 3, "1.1.2科学革命"),
        (185, 2, "1.2拿破仑战争"),
        (192, 3, "1.2.1结果与后果"),
        (200, 2, "1.3乔治时代后期"),
        (204, 3, "1.3.1全球纵览"),
        (214, 2, "2.1新品种的世界"),
        (217, 3, "2.1.1 1848"),
        (220, 3, "2.1.2 爱尔兰大饥荒"),
        (223, 3, "2.1.3 大博览会"),
        (226, 3, "2.1.4 克里米亚战争"),
        (229, 2, "2.2 到西部去！"),
        (232, 2, "2.3 帝国扩张"),
        (235, 3, "2.3.1贩毒"),
        (238, 3, "2.3.2 兵变！"),
        (242, 4, "卢里塔尼亚"),
        (245, 4, "普鲁士"),
        (251, 2, "3.1 新科技"),
        (256, 3, "3.1.1蒸汽朋克科技水平"),
        (258, 2, "3.2 蒸汽在西部"),
        (267, 2, "3.3 瓜分非洲"),
        (271, 3, "3.3.1 比属刚果"),
        (277, 3, "宣传战"),
        (280, 2, "3.4 爱德华黄昏"),
        (290, 1, "第三章：蒸汽朋克与游戏世界"),  # 2026-10-13 用户反馈：章标题剥书名（规范 §2.6）
        (300, 2, "3.1子类型"),
        (302, 3, "3.1.1模式"),
        (304, 4, "3.1.1.1复古科幻"),
        (307, 4, "3.1.1.2架空历史"),
        (310, 4, "3.1.1.3煤气灯罗曼史"),
        (314, 4, "边栏：一个重大差异"),
        (317, 4, "3.1.1.4秘密历史"),
        (320, 4, "3.1.1.5蒸汽朋克化的高奇幻"),
        (324, 3, "3.1.2情绪"),
        (327, 4, "3.1.2.1探索架空历史"),
        (330, 4, "3.1.2.2社会冒险(\"礼仪朋克\"/\"Mannerspunk\")"),
        (333, 4, "3.1.2.3恐怖(\"尖叫朋克\"/\"Screampunk\")"),
        (336, 4, "3.1.2.4时代惊奇感"),
        (341, 4, "3.1.2.5高度怪异(没有为什么)"),
        (344, 3, "3.1.3科技基础"),
        (350, 4, "3.1.3.1简单的技术加速"),
        (353, 4, "边栏：飞艇有什么问题吗？"),
        (355, 4, "3.1.3.2发条朋克"),
        (359, 4, "3.1.3.3高级蒸汽"),
        (362, 4, "3.1.3.4疯狂的生物学"),
        (367, 4, "3.1.3.5射线枪哥特/柴油朋克"),
        (370, 4, "3.1.3.6超自然现象的科技"),
        (373, 4, "边栏：新蒸汽朋克未来"),
        (375, 2, "3.1.2快而脏的蒸汽技术"),
        (377, 3, "货币单位"),
        (383, 3, "3.1.2.1描述性方法"),
        (396, 4, "巨大炼狱兵器"),
        (402, 3, "3.1.2.2复古科技方法"),
        (411, 4, "载具"),
        (414, 3, "武器"),
        (419, 2, "3.1.3蒸汽朋克发明"),
        (424, 3, "限制发明"),
        (428, 4, "边栏：狂野技术故障表"),
        (437, 3, "免费发明"),
        (440, 2, "3.2魔法和心灵力量"),
        (442, 3, "3.2.1发条朋克炼金术"),
        (448, 3, "3.2.2维多利亚时代的魔法实践"),
        (450, 4, "3.2.2.1招魂"),
        (453, 4, "边栏：维多利亚时代的超自然现象"),
        (457, 4, "灵媒"),
        (461, 5, "外质"),
        (464, 4, "星光体旅行"),
        (466, 4, "3.2.2.2仪式魔法"),
        (472, 2, "3.3组装元素"),
        (474, 3, "3.3.1时代与朋克"),
        (478, 3, "3.3.2组合和排列"),
     ]},
    # ---------------- 2026-10-13 第三十六轮《恐怖：疯狂档案》（4e Horror: The Madness Dossier，单 docx）----------------
    # 版本判 4e（§1.11）：p. B346 页码引用、"配件Perk(基本集第100页)"、4e 属性点数写法
    # （ST 10 [0]；DX 11 [20]）、意志/感知派生属性、Perk 术语；无 3e 特征。
    # 源件为论坛 5 篇译文（序言 / 第一章 / 第二章：睡魔特工 / 第三章：历史之敌 / 第五章——源件从
    # 第三章直接跳至第五章，第四章不在本译件中），其中「序言+第一章」在 docx 里合排于一节（节标题即
    # 「序言+第一章」）→ 骨架按 5 篇拆为 5 个 L1：序言锚 133、第一章锚 155（现实震与震后）。
    # 层级：20pt=L1 篇 / 15pt=L2 节 / 12.5pt=L3 小节；11pt 无样式条目（模板名/Kapadol/怪物名）
    # 人工收进骨架；边栏（10.5pt 黏段）用 title_inline 拆标题+首段 → 10 处独立边栏条目。
    # yield_paras：边栏插页打断了正文流 —— 苏美尔生词边栏后的胡迪尼故事续（145-154 归序言）、
    # 现实震边栏后的正文续（160-162 归第一章），由 yield_paras 迁回上一条目。
    # 噪声不入库：头部元信息与目次区（seq 0-132）、###ARTICLEBREAK| 标记（写盘后清理）。
    # 假标题剔除：「困难」×3（技法难度行）；「不定」（[320]）归入洛阿条目正文。
    {"key": "KXDA", "prefix": "KXDA",
     "mode": "outline", "dir": "文本",
     "root": "恐怖：疯狂档案",
     "file": "GURPS恐怖_疯狂档案（Horror_ The Madness Dossier）.docx",
     "keep_en": True,
     "title_inline": True,
     "src_title_strip": re.compile(r"^GURPS恐怖[:：]疯狂档案", re.I),
     "yield_paras": {"边栏：苏美尔生词": [145, 146, 147, 148, 149, 150, 151, 152, 153, 154],
                     "边栏：现实震": [160, 161, 162]},
     "outline": [
        (126, 1, "序言"),
        (136, 2, "边栏：苏美尔生词"),
        (147, 1, "第一章 现实震与震后"),
        (150, 3, "边栏：现实震"),
        (154, 2, "邓科恩基金会"),
        (159, 3, "边栏：现实俯冲带"),
        (160, 2, "睡魔计划"),
        (162, 3, "历史"),
        (164, 2, "战争背后的战争"),
        (168, 2, "基尔罗伊（已）在此"),
        (172, 2, "睡魔登场"),
        (177, 2, "水瓶座时代"),
        (181, 2, "进入新纪元"),
        (184, 3, "使命和管辖"),
        (186, 3, "次要任务"),
        (192, 2, "法律地位"),
        (195, 3, "结构和资源"),
        (197, 2, "组织结构图不是我们的领域"),
        (201, 2, "花岗岩峰及其他地方"),
        (205, 2, "英国隐身"),
        (208, 2, "一盘散沙"),
        (211, 2, "华丽玩具"),
        (213, 3, "边栏：其他行动者，其他目的"),
        (219, 1, "第二章：睡魔特工"),
        (229, 2, "特质"),
        (232, 2, "优势"),
        (234, 3, "替代身份"),
        (237, 3, "侦测"),
        (241, 3, "清晰记忆"),
        (244, 3, "开悟"),
        (249, 3, "不可动摇"),
        (253, 3, "语言"),
        (263, 3, "心灵控制"),
        (266, 3, "心灵护盾"),
        (269, 3, "模块化能力"),
        (273, 3, "昭示"),
        (276, 3, "级别"),
        (282, 3, "唇枪舌剑"),
        (287, 3, "抵抗力"),
        (292, 3, "安全许可"),
        (298, 3, "机缘巧合"),
        (301, 3, "变身"),
        (304, 3, "洛阿"),
        (315, 3, "专用修正因子"),
        (319, 3, "天赋"),
        (329, 3, "世线道标"),
        (332, 3, "大师传承"),
        (336, 3, "超常背景"),
        (339, 3, "模拟训练"),
        (342, 3, "神秘身份"),
        (347, 3, "尖端训练"),
        (349, 3, "完美面部识别"),
        (351, 3, "完美音调"),
        (354, 2, "劣势"),
        (356, 3, "上瘾"),
        (363, 3, "无法交谈"),
        (366, 3, "耳聋"),
        (370, 3, "禁用劣势"),
        (374, 3, "戒律"),
        (377, 3, "职责"),
        (380, 3, "记忆闪回"),
        (386, 3, "低共情"),
        (389, 3, "恐惧症"),
        (395, 3, "秘密"),
        (399, 3, "异事磁铁"),
        (402, 2, "技能"),
        (404, 3, "地域知识"),
        (409, 3, "脑部侵入"),
        (412, 3, "洗脑"),
        (416, 3, "惑控"),
        (423, 3, "专家技能"),
        (427, 3, "手势"),
        (430, 3, "隐秘学识"),
        (435, 3, "历史"),
        (439, 3, "催眠术"),
        (445, 3, "精神力量"),
        (448, 3, "生理学"),
        (451, 3, "宣传"),
        (454, 3, "心理学"),
        (458, 3, "符文绘制(阿努恩纳库)"),
        (462, 2, "新技能"),
        (464, 3, "人群学"),
        (470, 2, "新技法"),
        (473, 3, "头撞"),
        (480, 3, "催眠冻结*"),
        (487, 3, "Kapadol *"),
        (492, 2, "模板"),
        (494, 3, "应用人类学家（APPLIED ANTHROPOLOGIST ）"),
        (511, 3, "灵基（CHEVAL）"),
        (522, 2, "洛阿天赋"),
        (539, 2, "洛阿"),
        (546, 2, "示例洛阿"),
        (560, 2, "突击队员（COMMANDO）"),
        (563, 2, "金童（GOLDEN CHILD）"),
        (571, 2, "神经语言学家（NEUROLINGUIST）"),
        (574, 2, "现实考古学家（REALITY ARCHAEOLOGIST）"),
        (578, 2, "泰施者（TAISHER）"),
        (582, 2, "湿件黑客（WETWARE HACKER）"),
        (586, 1, "第三章：历史之敌"),
        (596, 2, "叛徒"),
        (598, 3, "蜂群王/Tighearnamach"),
        (601, 3, "施身躯/chödpa"),
        (614, 2, "豺狼"),
        (616, 3, "鬼祟者/Sneaker"),
        (619, 3, "阿拉丁僵尸、奴隶僵尸/Araddin Zombie"),
        (621, 2, "邪教徒"),
        (623, 3, "邪教头目"),
        (625, 3, "邪教打手"),
        (627, 2, "闯入者"),
        (629, 3, "闯入者超特质"),
        (633, 3, "巴修姆/BAŠMU"),
        (636, 3, "恩基姆/ÊKIMMU"),
        (639, 3, "吉塔布利鲁/GIRTABLULLÛ"),
        (642, 3, "库鲁鲁/KULULLÛ"),
        (647, 3, "库萨里库/KUSARIKKU"),
        (649, 3, "边栏：杀死红王"),
        (652, 3, "ŠEDU"),
        (654, 3, "乌伽鲁/UGALLU"),
        (657, 1, "第五章"),
        (682, 2, "变体"),
        (687, 2, "狩猎\"闯入者\""),
        (693, 2, "控制现实碎片"),
        (696, 2, "破坏邪教"),
        (700, 2, "反制模因"),
        (704, 3, "边栏：战役乱入"),
        (714, 2, "破坏调查"),
        (718, 2, "侦察俯冲带"),
        (722, 2, "遏制震颤"),
        (726, 2, "稳定现实俯冲带"),
        (732, 2, "现实俯冲带是什么样子"),
        (736, 2, "现实震颤什么样"),
        (739, 2, "闯入者入侵是什么样"),
        (742, 3, "边栏：现实震表格"),
        (757, 2, "油滴法"),
        (763, 2, "百分比法"),
        (769, 3, "末日之后"),
        (773, 2, "破灭破围（逃亡）"),
        (775, 2, "地震不论（考验）"),
        (778, 2, "无畏无情之骑士（死敌）"),
        (780, 2, "舒尔吉预言（流浪）"),
        (782, 2, "红王黑箱狩（任务）"),
        (784, 3, "边栏：其他的现在"),
        (790, 2, "其他战役"),
        (792, 3, "梦游黑镜"),
        (795, 3, "律师、枪支和记忆"),
        (797, 3, "宇宙恐怖"),
        (800, 3, "心理恐怖"),
     ]},
    # ---------------- 2026-10-13 第三十七轮《奇幻科技》（GURPS Fantasy-Tech 2: Weapons of Fantasy）----------------
    # 仅「第二部分 奇幻武器」已译。源件=论坛单篇全文译文 docx（303 非空段，0 个真 Word 表）
    # + 8 篇分篇 txt（规范化后确认为 docx 同一译文的子集，仅引号全/半角与个别字符差异、
    #   无更优内容 → 以 docx 为唯一底本；txt 唯一实质差异是「特大剑表」两行戳击伤害写
    #   `sw+11 imp`（docx 为 `thr+11 imp`），按 GURPS 武器表惯例（「或」行=thrust，
    #   巨大剑/泰坦剑两版均为 thr）采 docx 版本）。
    # 版本判 4e（§1.11）：页码引用为 4e 基本集格式（第B270页、第B405页、第B483页）、
    # Perk/技法（缺省值：前置技能-4）术语、TL3^ 超科学记号；无 3e 特征。
    # 段号口径 = read_docx() 非空段 1 基（work/_src_dump/qhwq_dump.txt）。
    # 噪声不入库：头部元信息+目次区（段 1-50）、文末「译文全部发完…」（段 303）。
    # 假标题剔除：正文区「——————————」分隔线（103/113/156/183/188/251）是边栏框线；
    #   「困难」（109）是技法难度行；「刃数 价格 重量」（239）是小表表头；
    #   「注释」（153）并入双头武器表条目正文（单独成条只会造空壳）。
    # 表格：0 个真 Word 表；武器表全部是「空格分隔的伪表行」→ render() 只认制表符，
    #   不会自动成表 → 写盘后由 work/_fix_qhwq_tables.py 重建为 Markdown 表（逐张核对行数）。
    # Action2：docx 论坛版是 6 篇合集（目录/第五章/难度系统/追逐/行动开始/战斗），
    # 与 20230417 排版版 PDF（50页 163 书签）内容对齐；以 docx 为正文通路（无 PDF 换行劈字），
    # PDF 书签仅作比对基准（§5.17 多版本取舍）。docx 内「action2:基本抽象难度系统」是
    # 论坛帖标题（对应原书第1章 BAD），「行动开始」「战斗」对应第2/4章片段。
    # 噪声：目次区 5-113（含「后面翻不动拿原始机翻凑了一段」+网盘链接 110-112）、各 ARTICLEBREAK。
    {"key": "ACTION2", "prefix": "ADP2",
     "mode": "outline", "dir": "文本/动作",
     "root": "动作片/动作片 2 战功",
     "file": "GURPS Action 2_应用（Action 2_ Exploits）.docx",
     "keep_en": True,
     "src_title_strip": re.compile(r"^GURPS ?Action ?2[：:]?\s*(?:应用|EXPLOITS)?\s*(?=目录|第五章)|^action2[:：]|^GURPS Action 2[：:]?\s*EXPLOITS\s*目录\s*", re.I),
     "outline": [
        (114, 1, "第五章：情况不妙"),
        (117, 2, "医疗兵！"),
        (144, 2, "维修"),
        (154, 2, "幸运优势"),
        (159, 3, "购买幸运机会"),
        (165, 2, "挣脱"),
        (175, 2, "越狱"),
        (181, 1, "基本抽象难度系统"),
        (186, 2, "多少糟（B.A.D）？"),
        (191, 2, "从糟（BAD）到更糟"),
        (195, 2, "坏（BAD）蛋"),
        (198, 2, "坏（BAD）主意"),
        (201, 1, "追逐"),
        (206, 2, "轮"),
        (210, 2, "距离带表"),
        (219, 2, "追逐流程"),
        (227, 2, "追逐检定"),
        (245, 2, "三方追逐"),
        (251, 2, "静态策略"),
        (367, 1, "行动开始"),
        (420, 1, "战斗"),
        (423, 2, "简单易行的枪战"),
        (442, 2, "碎颅"),
        (448, 2, "华丽战斗"),
        (455, 2, "隐匿战斗"),
        (466, 2, "额外努力规则"),
     ]},
    # A5：单篇译文；危险条目按 A-Z 排列（原书噱头），30pt=条目名；25pt=武器表行/注释/引文（噪声）。
    # 段 102 40pt 书名重出 + 103-111 说明（含「第一章：危险！」22pt 行）在首条「取货」之前被丢弃——
    # 说明段（107-110）是正文导语，为免丢失并入首条：用 pre_heading 不可行（会把目次区 5-101 一起并进来），
    # 改为首条正文开头手动补（写盘后核）。
    {"key": "ACTION5", "prefix": "ADP5",
     "mode": "outline", "dir": "文本/动作",
     "root": "动作片/动作片 5 危险词典",
     "file": "GURPS Action 5_危险词典（Danger Dictionary）.docx",
     "keep_en": True,
     "outline": [
        (113, 1, "取货"),
        (119, 1, "送达"),
        (127, 1, "拖人"),
        (132, 2, "柔道摔"),
        (134, 2, "过犹不及"),
        (136, 2, "欺骗"),
        (155, 1, "高度"),
        (173, 1, "豆腐渣工程"),
        (189, 1, "挂上了"),
        (203, 1, "闻一闻"),
        (207, 1, "识别"),
        (230, 1, "请勿在家中尝试"),
        (232, 1, "自找麻烦"),
        (272, 1, "连接不良"),
        (277, 1, "裸露电线"),
        (283, 1, "浴缸事故"),
        (288, 1, "老办法"),
        (356, 1, "热的东西"),
        (378, 1, "反向制造"),
        (406, 1, "危险垃圾箱"),
        (429, 1, "落入垃圾想法"),
        (434, 1, "致命的吸引力"),
        (487, 1, "硬核裂开"),
        (499, 1, "破碎的玻璃上闪烁的光"),
        (505, 1, "开瓶服务"),
        (535, 1, "痛饮"),
        (583, 1, "大大大爆炸"),
        (639, 1, "半硬科学"),
        (690, 1, "钻井"),
        (774, 1, "手工制作"),
        (818, 1, "原材料"),
        (827, 1, "依照规章"),
        (880, 1, "机械"),
        (902, 1, "我诚挚地邀请你去死"),
        (906, 1, "故意不小心"),
        (920, 1, "大张旗鼓"),
        (925, 1, "发动陷阱"),
        (992, 1, "看到红布"),
        (998, 1, "像蛇一样疯狂"),
     ]},
    # A9：单篇译文；结构=序言/第一章 城市，数据！（环境条目）+ 第二章（6 个示例城市各含
    # 物理与魔法环境/文化与经济/政治环境/注解/动作项目/开始行动小节）；25pt=环境子项。
    {"key": "ACTION9", "prefix": "ADP9",
     "mode": "outline", "dir": "文本/动作",
     "root": "动作片/动作片 9 城市",
     "file": "GURPS ACTION9_城市.docx",
     "keep_en": True,
     "outline": [
        (83, 1, "序言"),
        (87, 2, "需要的书"),
        (89, 1, "第一章 城市，数据！"),
        (91, 2, "边栏：信息爆炸！"),
        (93, 2, "人口"),
        (97, 2, "搜索修正"),
        (115, 2, "物理环境"),
        (131, 2, "市容"),
        (138, 2, "魔法环境"),
        (148, 2, "语言"),
        (159, 2, "读写能力"),
        (164, 2, "科技水平"),
        (184, 2, "政治环境"),
        (186, 3, "政府"),
        (188, 3, "社会类型"),
        (194, 3, "特殊情况"),
        (201, 3, "与其他政治实体的关系"),
        (206, 3, "控制等级"),
        (210, 3, "腐败"),
        (213, 3, "军事能力"),
        (287, 1, "莫兹利"),
        (289, 2, "动作项目"),
        (310, 2, "注解"),
        (314, 2, "开始行动"),
        (318, 1, "塔之城"),
        (337, 2, "动作项目"),
        (333, 2, "注解"),
        (345, 2, "开始行动"),
        (349, 1, "明日城"),
        (351, 2, "动作项目"),
        (372, 2, "注解"),
        (376, 2, "开始行动"),
        (380, 1, "阿邦波利斯"),
        (382, 2, "行动项目"),
        (402, 2, "注解"),
        (407, 2, "开始行动"),
        (411, 1, "维斯"),
        (413, 2, "动作项目"),
        (435, 2, "注解"),
        (439, 2, "开始行动"),
     ]},
    # 3e 海战系统：单篇译文；目次区 5-54 不入库；正文 55 起。
    # 30pt=节标题；大量 25pt 行是拍平的表格（实心弹/链弹损伤表、生存检定表等）→ 不进骨架，
    # 写盘后按 §3.7 做表格还原。文末 280-292 是 3e/4e 船与火炮价格换算（译者附），归入「葡萄弹」末尾。
    {"key": "SEAWAR", "prefix": "HZZ",
     "mode": "outline", "dir": "文本",
     "root": "海战系统",
     "file": "GURPS 3E_海战系统.docx",
     "keep_en": False,
     "src_title_strip": re.compile(r"^GURPS ?3E[：:]?\s*", re.I),
     "outline": [
        (55, 1, "海战系统"),
        (57, 2, "舰船"),
        (74, 2, "战斗"),
        (82, 2, "侦测与交战"),
        (88, 2, "影响战斗的因素"),
        (117, 2, "玩家角色之荣耀"),
        (131, 2, "作战计划"),
        (135, 2, "战斗烈度"),
        (139, 2, "计算伤害"),
        (141, 2, "船只损伤"),
        (154, 3, "舰队伤亡表"),
        (162, 3, "实心弹损伤表"),
        (203, 3, "链弹损伤表"),
        (243, 2, "结束一轮与脱离交战"),
        (247, 2, "玩家角色生存"),
        (273, 2, "葡萄弹"),
     ]},
    # ---------------- 2026-10-14 第四十二轮：社会工程/动作片7/奇幻第四章/太空一二章 ----------------
    # 动作片7：单篇译文；目次 4-25；正文 26 起（40pt 书名重出并入简介前导）。
    {"key": "ACTION7", "prefix": "ADP7",
     "mode": "outline", "dir": "文本/动作片",
     "root": "动作片/动作片 7 雇佣兵",
     "file": "泛统动作片7_雇佣兵.docx",
     "keep_en": False,
     "src_title_strip": re.compile(r"^泛统动作片7[：:]?\s*", re.I),
     "outline": [
        (27, 1, "简介"),
        (104, 1, "地面单位"),
        (153, 1, "挑战"),
        (173, 1, "伤亡"),
        (179, 1, "我活到了发薪日"),
     ]},
    # 奇幻第四章：挂现有「奇幻」顶层（同第五章模式）；目次 4-87；正文 88 起。
    {"key": "QIHUAN4", "prefix": "QH4",
     "mode": "outline", "dir": "文本",
     "root": "奇幻",
     "file": "泛统奇幻 第四章_历史.docx",
     "keep_en": False,
     "src_title_strip": re.compile(r"^泛统奇幻\s*", re.I),
     "outline": [
        (88, 1, "第四章：历史"),
        (101, 2, "历史时间"),
        (114, 2, "神话时间"),
        (119, 3, "神话时间和宇宙变迁"),
        (123, 3, "众神的诞生"),
        (125, 3, "世界的创造"),
        (127, 3, "天堂之战"),
        (131, 3, "人的创造"),
        (133, 3, "英雄时代"),
        (135, 3, "世界末日"),
        (148, 2, "全新的历史"),
        (154, 2, "历史时期"),
        (158, 2, "黎明时代"),
        (163, 3, "设定"),
        (166, 3, "角色"),
        (168, 3, "城邦"),
        (176, 3, "角色"),
        (180, 3, "帝国"),
        (184, 3, "设定"),
        (189, 3, "角色"),
        (193, 3, "腐朽"),
        (196, 3, "设定"),
        (200, 3, "角色"),
        (205, 3, "枯竭"),
        (214, 3, "角色"),
        (216, 3, "灾难"),
        (219, 3, "设定"),
        (223, 3, "角色"),
        (225, 2, "黑暗时代"),
        (229, 3, "设定"),
        (233, 3, "角色"),
        (245, 3, "设定"),
        (248, 3, "人物"),
        (253, 3, "动乱"),
        (364, 3, "战争"),
        (370, 3, "魔法灾难"),
        (394, 2, "过去的阴影"),
        (402, 3, "废墟"),
        (408, 3, "遗物"),
     ]},
    # 太空一二章：新顶层「太空」（GURPS Space 4e，非 Spaceships 太空船系列）；
    # 头部元信息 1-6；目次 7-40（含两章原帖行 39/97——噪声，原帖链接进封面页）；
    # 正文 41 起；34pt=章内节。两章边界：41 第一章 / 97-99 第二章。
    {"key": "SPACE12", "prefix": "TK12",
     "mode": "outline", "dir": "文本",
     "root": "太空/第一·二章",
     "file": "泛统太空（GURPS太空 第一·二章）.docx",
     "keep_en": False,
     "outline": [
        (41, 1, "太空与太空小说"),
        (45, 2, "为什么是太空旅行？"),
        (49, 2, "设计太空战役"),
        (72, 2, "战役类型"),
        (74, 2, "奇异新世界"),
        (99, 1, "奇迹的解剖学"),
        (102, 2, "太空飞行与故事需求"),
        (104, 2, "机动推进器"),
        (127, 2, "星际驱动器"),
     ]},
    # ---------------- 2026-11-28 第八十七轮《太空》全本（4E扩展，Heading 骨架）----------------
    # 源件 文本/泛统：太空 GURPS Space（第四版）.docx（1.68MB，非空段 4033 + 170 表 + 2 图，
    # 库内最大 docx）。真 Heading1/2/3 → L1/L2/L3（引言+9章+参考书目，与原书 240 页章树一致）；
    # Heading4 ×467（11.5pt 页内小节）→ 0（页内 ####，BT 先例）。标题「中文 English」尾巴 →
    # strip_en_re 超集（同 LOOT 精校版形态）。前页（书名/版权/目录 304 行 TOC1-3）在首标题
    # 「引言」之前整体自动丢弃；书末封底广告+版权行 ne 4017 起 → end_seq=4291（绝对 seq 下标）。
    # 85 张 2x1 表 = 边栏框（题行+体行）——render() 会拆成两个独立 gbox，写盘后由
    # work/r87_入库/fix_space_r87.py 合并回单框；2 张插图（第五章 Step22/24）同脚本回插。
    # 旧「太空」顶层的 TK1201-1209（ACID67 第一·二章人工翻译）与 PDS 行星数据记录表：
    # 第八十八轮（2026-11-28 用户拍板）合并为单一顶层《太空（部分人工翻译）》——TK 两章顶入
    # 取代本全本的第一·二章 AI 译（被取代的 57 页存档 work/backups/space-r88-新译第一二章/）。
    # ⚠️ 重跑本条 --write 会把第一·二章 AI 译重出新目录（第一章 太空/、第二章 太空旅行/），
    #     必须随即删除或另行对照，不得直接与 ACID67 译并存。
    {"key": "SPACE", "prefix": "SPC",
     "dir": "文本",
     "root": "太空（部分人工翻译）",
     "file": "泛统：太空 GURPS Space（第四版）.docx",
     "style_level": {"Heading1": 1, "Heading2": 2, "Heading3": 3, "Heading4": 0},
     "strip_en_re": re.compile(r"[\s\u3000]+(?=[A-Za-z])[A-Za-z0-9 \u3000(（）)）\"'‘’“”&,:;!?\.\-–—…·*/%+]*$"),
     # 「外星创造 V-X」中文部分自带罗马数字尾巴，与英文尾巴只隔一个空格——
     # strip_en_re 会连罗马数字一起剥掉（六条全成「外星创造」）→ 显式 title_fixes 钉死；
     # 「外星创造 X（续）」后英文黏连（无空格）且带括号尾巴，两个正则都接不住，一并显式映射
     "title_fixes": {
        "外星创造 V Alien Creation V": "外星创造 V",
        "外星创造 VI Alien Creation VI": "外星创造 VI",
        "外星创造 VII Alien Creation VII": "外星创造 VII",
        "外星创造 VIII Alien Creation VIII": "外星创造 VIII",
        "外星创造 IX Alien Creation IX": "外星创造 IX",
        "外星创造 X Alien Creation X": "外星创造 X",
        "外星创造 X（续）Alien Creation X (Continued)": "外星创造 X（续）",
     },
     "end_seq": 4291},
    # 社会工程：新顶层「社会工程」。第九十轮（2026-11-28）换库——ACID67 旧论坛译
    # （第四十二轮 outline 入库）整册下线，改用精校全本《泛统 社会工程_译文.docx》
    # （含第三章/附录B/参考书目，旧译缺）。零样式 docx：标题=粗体字号
    # （20pt 章 / 14pt 节 / 12pt 小节 / 11.5pt 子小节）→ size_level 自动模式。
    # 书首=书名页+版权与鸣谢+目录（312 条目，全在首标题前）自动丢弃；
    # 正文页码是 8pt 纯数字段 → drop_para_re 剔；书尾「原书第85–88页为索引…」
    # 译注剔（§3.8 索引不入库，说明句移封面页）。
    # 「扔掉这本书！」被排版员装进 1×1 框表（seq 2034）：insert_headings 在框处补章标题、
    # raw_blocks 把框内 1194 字合并段按原书 p73 段界拆 7 段+结尾题词（对照 PDF 逐段核过）。
    # 萧伯纳题词对（seq 446-447）原书在「异域」节内，docx 排在上一页尾 → pull_paras 拉回。
    {"key": "SOCENG", "prefix": "GC",
     "mode": "default", "dir": "文本",
     "root": "社会工程",
     "file": "泛统 社会工程_译文.docx",
     "size_level": {20.0: 1, 14.0: 2, 12.0: 3, 11.5: 4},
     # 「版权与鸣谢」是 14pt 粗体（与节标题同款），不 skip 会成页并吞掉整个书前辅文+目录
     "skip": {"版权与鸣谢"},
     "drop_para_re": r"^\d{1,3}$|^原书第85–88页为索引，本译本未收录。$",
     "pull_paras": {"异域": [446, 447]},
     "insert_headings": [(2034, 1, "扔掉这本书！")],
     "raw_blocks": {2036: (
         "所有这些游戏机制都是必要的吗？社交互动主要是人们相互交谈。但每个玩GURPS的人都可以与其他人交谈；游戏就是这么玩的。"
         "为什么要让游戏机制代表人们本来就会去做的事情？\n\n"
         "要回答这个问题，可以考虑一个类似的问题：为什么要有战斗游戏机制？《基本集》有超过 60 页的战斗规则，《武术》则更多。"
         "但每个人都看过打斗场面，很多GURPS的玩家都学过一门武术。为什么不直接用慢动作表演一场打斗戏呢？\n\n"
         "有些玩家没有学习过任何格斗技巧。很少有人（如果有的话）研究了历史上全部的搏击技巧。"
         "没有哪个GURPS玩家能像Cyrano de Bergerac或黄飞鸿那样出色——而且他们，或者他们的同类，可以是PC。"
         "任何GURPS玩家都可能想要扮演比自己重量级高的角色，而真正掌握最好武术技术的玩家并不一定想要扮演最熟练的角色。"
         "这没什么！叫角色扮演是有原因的。\n\n"
         "同样的道理也适用于社交技能。角色扮演游戏是一种社交媒介——玩它们主要是对话。但它是宽容的媒介。"
         "害羞或局促的玩家可以有额外的时间来想要说的话。或者他可以选择一种概略的方式——“我贿赂他”，“我给人群讲笑话，直到他们平静下来”"
         "——然后掷骰子看看他做得如何，就像一个从未使用过剑的玩家会说，“我佯攻，然后刺向他的持剑臂。”"
         "GURPS玩家可能不像埃及艳后那样迷人，不像圣弗朗西斯那样鼓舞人心，也不像奥斯卡·王尔德那样机智"
         "——但只要有适当的优势和技能，再加上掷骰子掷得好，他们就能扮演这样的角色。\n\n"
         "当然了，如果玩家能够想到一些好的内容，游戏便会更加有趣。GM应该给予奖励，如果建议的一般方法是有意义的，就给予小的奖励，"
         "如果玩家的实际台词真的很好，就给予大的奖励——甚至放弃掷骰子，只是简单地判定反应是有利的。"
         "如果 GM 有幸拥有擅长即兴发挥的玩家，就可以让他们想出台词并决定NPC的反应，而不必再掷骰子了。\n\n"
         "然而，即兴演技的最高境界，是扮演低于玩家本人“重量级”的角色。如果玩家的对话令人印象深刻地结结巴巴、毫无头绪或者带有攻击性，"
         "那么他就会得到相应的不良反应，同时还会因为出色的角色扮演获得大量奖励点数。\n\n"
         "那些经常让擅长社交的角色说坏话的玩家呢？常识优势不仅适用于物理错误，也适用于社交错误；"
         "GM可以允许甚至要求玩家选取它（可能是指向的，第77页）。另一方面，拥有出色技能或修正的“脸面人”可能足以吸收不恰当的角色扮演的大量减值；"
         "有些玩家甚至为了娱乐而故意这么做。这在电影化战役中效果最好（第6页），尤其是喜剧战役。"
         "GM应该在一开始就明确这是否是那种类型的战役（《社会契约》，第5–6页）。\n\n"
         "骰子的存在是为了帮助那些无法想出好台词的玩家，并约束那些无法克制自己的机智的玩家。根据需要，或多或少，酌情使用它们。"
         "在此之外，将《社会工程》视为提供给任何战役的社会情境和挑战的概览。\n\n"
         "> Acta est fabula, plaudite!（剧终，鼓掌！）\n>\n> ——奥古斯都大帝，据传统记载为其遗言"
     )},
     "title_fixes": {
        # strip_en 的字符类接不住「, 」「: 」「/」「%」「!」尾 → 显式映射
        "级别、地位和财富 Rank, Status, and Wealth": "级别、地位和财富",
        "幕后：把地位当作级别 Behind the Curtain: Status as Rank": "幕后：把地位当作级别",
        "机智、嘲弄与侮辱 Wit, Mockery, and Insults": "机智、嘲弄与侮辱",
        "附录A 扩展反应表 Appendix A: Expanded Reaction Tables": "附录A 扩展反应表",
        "地位、级别与社会/政府类型 Status, Rank, and Society/Government Type": "地位、级别与社会/政府类型",
        # Perk 是站内保留术语（力量提升书系「特性（Perks）」先例），剥英文会连它一起剥掉
        "其他社会地位优势与 Perk Other Social Position Advantages and Perks": "其他社会地位优势与 Perk",
        "印象 Perk Impression Perks": "印象 Perk",
        "外貌类 Perk Appearance Perks": "外貌类 Perk",
        "职位类 Perk Position Perks": "职位类 Perk",
        "社交类 Perk Social Perks": "社交类 Perk",
        # 附录B 特质标题的「（见基本集第N页）」页码尾按 §3.1.5 挪进正文首行（fix 脚本回填）
        "眼线 Contacts（见基本集第44页）": "眼线",
        "时尚感 Fashion Sense（见基本集第21页）": "时尚感",
        "抗性 Resistant（见基本集第80–81页）": "抗性",
        "社会认同 Social Regard（见基本集第86–87页）": "社会认同",
        "天赋 Talents（见基本集第89–91页）": "天赋",
        "方向性 Aspected -20%": "方向性（-20%）",
        "荣誉准则 Code of Honor（见基本集第127页）": "荣誉准则",
        "家属 Dependents（见基本集第131页）": "家属",
        "恶劣个人习惯 Odious Personal Habit（见基本集第22页）": "恶劣个人习惯",
        "鉴赏家 Connoisseur（见基本集第185页）": "鉴赏家",
        "专家技能 Expert Skill（见基本集第193–194页）": "专家技能",
        "纹章学 Heraldry（见基本集第199页）": "纹章学",
        "隐秘学识 Hidden Lore（见基本集第199–200页）": "隐秘学识",
        "心理学 Psychology（见基本集第216页）": "心理学",
        # 通配技能：难度按低科技/斗篷（DX-5）先例保留括注
        "假货！ Fake! IQ": "假货！（IQ）",
        "谈判师！ Negotiator! IQ": "谈判师！（IQ）",
        "心理学家！ Psychologist! IQ": "心理学家！（IQ）",
        "切出 Cutting Out（困难）": "切出（困难）",
        "病毒式传播 Going Viral（困难）": "病毒式传播（困难）",
        "暗示 Hinting（困难）": "暗示（困难）",
        "反讽 Irony（困难）": "反讽（困难）",
        "社会测量学 Sociometry（平均）": "社会测量学（平均）",
        "图书（小说） Books (Fiction)": "图书（小说）",
        "图书（非虚构） Books (Nonfiction)": "图书（非虚构）",
        "图书（其他） Books (Other)": "图书（其他）",
     }},
    # ---------------- 2026-10-13 第四十一轮：动作片 Action 系列 4 册 + 3e 海战系统 ----------------
    # 系列名按用户拍板译「动作片」（2023 新译排版版用法）；多册共用顶层「动作片 Action」（同太空船模式）。
    # docx 是论坛分篇合集（头部「共N篇译文」标记 + 目次区 + 各篇 40pt 篇名），字号信号噪声大
    # （模板名/表格行/引文都加粗）→ 全部人工 outline 段号骨架；头部目次区不入库。
    # ⚠️ Action1 的 25pt 段三种身份：滤镜/模板名（紧跟「N点」段）、†‡修正注记（噪声）、引文行。
    {"key": "ACTION1", "prefix": "ADP1",
     "mode": "outline", "dir": "文本/动作",
     "root": "动作片/动作片 1 英雄",
     "file": "GURPS Action 1_英雄（Action 1_ Heroes）.docx",
     "keep_en": True,
     "outline": [
        (87, 1, "第一章 动作模板"),
        (92, 2, "滤镜"),
        (97, 3, "犯罪"),
        (102, 3, "情报"),
        (107, 3, "执法"),
        (112, 3, "军队"),
        (117, 3, "安保"),
        (130, 2, "战役类型"),
        (170, 3, "定制笔记（杀手）"),
        (196, 3, "定制笔记（爆破者）"),
        (233, 2, "公关"),
        (255, 3, "定制笔记（公关）"),
        (291, 2, "渗透者"),
        (310, 3, "定制笔记（渗透者）"),
        (317, 2, "调查员"),
        (342, 3, "定制笔记（调查员）"),
        (350, 2, "医疗"),
        (376, 3, "定制的笔记"),
        (384, 2, "射手"),
        (406, 3, "定制笔记（射手）"),
        (447, 2, "电战"),
        (472, 3, "定制笔记（电战）"),
        (482, 1, "第四章 装备"),
        (487, 2, "预算"),
        (494, 2, "标志性装备"),
        (498, 2, "个人财富"),
        (505, 2, "工具与道具"),
        (514, 3, "纵火与爆破工具"),
        (527, 3, "盗贼工具"),
        (538, 3, "战斗配件"),
        (556, 3, "通讯器"),
        (570, 3, "计算机"),
        (574, 3, "犯罪道具"),
        (580, 3, "进入/撤离协助装备"),
        (591, 3, "实验室与科学装备"),
        (596, 3, "光源"),
        (602, 3, "行李"),
        (606, 3, "医学装备"),
        (613, 3, "光学设备"),
        (619, 3, "个人物品"),
        (628, 3, "间谍及监视装置"),
        (643, 3, "工具"),
        (658, 3, "护甲与服饰"),
        (678, 3, "武器"),
        (704, 3, "手雷"),
        (717, 3, "载具"),
        (736, 1, "支援检定"),
        (742, 2, "支援表"),
        (747, 2, "MODIFIERS"),
        (757, 2, "范例支援"),
        (784, 3, "成功"),
     ]},
    {"key": "QHWQ", "prefix": "QHWQ",
     "mode": "outline", "dir": "文本/奇幻科技",
     "root": "奇幻科技",
     "file": "GURPS奇幻科技2_奇幻武器 全文翻译.docx",
     "keep_en": True,
     "outline": [
        (52, 1, "介绍 Introduction"),
        (57, 2, "比奇幻更奇幻 There's Fantasy and then there's Fantasy"),
        (61, 2, "出版历史 Publication History"),
        (63, 2, "关于作者 About the Author"),
        (65, 2, "军械库 The Armory"),
        (67, 2, "成本因素 Cost Factor"),
        (69, 1, "全金属武器 Full-Metal Weapons"),
        (83, 2, "附魔全金属武器"),
        (85, 2, "什么金属?"),
        (89, 1, "双头武器 Double-Ended Weapons"),
        (100, 2, "附魔双头武器"),
        (104, 2, "边栏：双头武器战斗 Double-Ended Weapon Fighting"),
        (114, 2, "双头武器表"),
        (157, 2, "边栏：其他双头武器？ Other Double-Ended Weapons?"),
        (168, 1, "特大剑 Giant Swords"),
        (175, 2, "附魔特大剑"),
        (177, 2, "较轻的特大剑"),
        (184, 2, "边栏：Perk：特大剑"),
        (189, 2, "特大剑表"),
        (204, 1, "荒谬迅捷剑 Absurd Rapiers"),
        (209, 2, "荒谬迅捷剑表"),
        (219, 1, "蛇牙 Serpent's Fangs"),
        (229, 2, "附魔蛇牙"),
        (231, 2, "药剂和蛇牙"),
        (233, 1, "多刃武器 Multi-Blades"),
        (247, 2, "附魔多刃武器"),
        (249, 2, "涂毒多刃武器"),
        (252, 2, "边栏：其他多重武器？ Other Multiple Weapons?"),
        (258, 1, "水银剑 Quicksilver Swords"),
        (265, 2, "附魔水银剑"),
        (267, 2, "破损水银剑"),
        (269, 1, "恶魔鞭 Diabolical Whips"),
        (291, 2, "附魔恶魔鞭"),
        (293, 2, "地狱鞭表"),
     ]},
    # ---------------- 2026-10-13 第三十七轮《高科技》（GURPS High-Tech 4e）----------------
    # 源件=论坛 **5 篇译文** 拼接的 docx（967 非空段，0 个真 Word 表）：
    #   序章&第一章：装备纪元（段 70-264）/ 第二章：核心技术（267-514）/
    #   护甲部分的部分翻译（518-894）/ 【高科技】T-72A（899-945）/ 四号坦克（949-965）。
    #   5 个 H1（20pt）= 5 篇 → 5 个 L1（篇名剥「GURPS高科技」前缀，src_title_strip）。
    # 版本判 4e（§1.11）：4e 基本集页码（基本集p345/p472/p483-485）、复杂度/TL8 计算机术语、
    #   SM/LC 数据格式；书内自述「第四版，替代第三版（1998）」。
    # 段号口径 = read_docx() 非空段 1 基（work/_src_dump/gkj_dump.txt）。
    # 噪声不入库：头部元信息+目次区（段 1-69）、3 条 [读者回复]（943-946/966-967）、
    #   ###ARTICLEBREAK| 标记（265/516/896/947）。
    # 层级：20pt=L1 篇；15pt=节；12.5pt=小节；11pt 非粗体的小节标题（装备名/护甲名/伪标题）
    # 全部人工收进骨架（装备条目 L3-L7；护甲篇按 节=L2 小节=L3 装备名=L4/L5 收）。
    {"key": "GKJ", "prefix": "GKJ",
     "mode": "outline", "dir": "文本",
     "root": "高科技",
     "file": "GURPS高科技（High-Tech）.docx",
     "keep_en": True,
     "title_inline": True,
     "src_title_strip": re.compile(r"^GURPS高科技"),
     "outline": [
        (71, 2, '导语'),
        (77, 2, '出版历史'),
        (80, 2, '关于作者'),
        (84, 1, '第一章 装备纪元'),
        (99, 2, '时间线'),
        (101, 3, 'TL5：工业革命'),
        (110, 3, 'TL6：机械化时代'),
        (120, 3, 'TL7：核子时代'),
        (130, 3, 'TL8：数码时代'),
        (140, 3, '"脏"技术'),
        (142, 2, '购买装备'),
        (144, 3, '你付出什么，就得到什么'),
        (150, 3, '新Perk：装备羁绊(Equipment Bond)'),
        (154, 3, '黑市'),
        (156, 4, '可用性'),
        (160, 4, '市场'),
        (165, 4, '价格'),
        (167, 4, '"灰市"'),
        (170, 4, '被取缔的物品'),
        (172, 4, '合法性和古董'),
        (177, 2, '磨损和保养'),
        (179, 3, '保养装备'),
        (183, 3, '修理装备'),
        (186, 3, '给装备供电'),
        (188, 3, '整合与调整装备'),
        (190, 4, '伪装 (Disguised)'),
        (192, 4, '时尚款式 (Styling)'),
        (197, 4, '加固的 (Rugged)'),
        (199, 4, '廉价/昂贵的装备 (Cheap and Expensive Gadgets)'),
        (203, 3, '组合装备'),
        (212, 3, '为SM（体型）调整装备数据'),
        (229, 3, '装备数据'),
        (231, 4, 'TL(科技等级）'),
        (233, 4, '花费，重量，电力，LC'),
        (235, 5, '花费'),
        (237, 5, '重量'),
        (239, 4, '电力'),
        (243, 4, 'LC（合法等级）'),
        (245, 4, '其他数据'),
        (247, 4, '特殊装备'),
        (253, 3, '装备加值'),
        (257, 4, 'HP，HT，DR'),
        (261, 3, '技术等级专业化'),
        (267, 1, '第二章 核心技术'),
        (276, 2, '能源'),
        (281, 3, '电池'),
        (284, 4, '电池尺寸'),
        (293, 4, '逆变器和适配器'),
        (298, 3, '发电机'),
        (302, 3, '蒸汽动力'),
        (307, 4, '内燃机（TL6）'),
        (311, 4, '机械人力发电机（TL6）'),
        (316, 4, '燃料电池（TL8）'),
        (321, 3, '能量收集器（可再生能源发电机）'),
        (323, 4, '风车（TL5）'),
        (325, 4, '水电（TL6）'),
        (327, 4, '太阳能板（TL7）'),
        (333, 3, '燃料'),
        (335, 4, '木头（TL0）'),
        (339, 4, '酒精（TL5）'),
        (344, 4, '碳氢燃料 （TL5)'),
        (357, 2, '信息技术'),
        (359, 3, '印刷纪元'),
        (361, 4, '印刷科技（TL4）'),
        (368, 4, '书本（TL5)'),
        (376, 4, '图书馆（TL5）'),
        (387, 3, '办公用科技'),
        (389, 4, '名片（TL5）'),
        (391, 4, '计算器（TL5）'),
        (397, 4, '信函复印机（TL5）'),
        (401, 4, '书写用品（TL5）'),
        (410, 4, '复写器（TL6）'),
        (412, 4, '打字机（TL6）'),
        (421, 4, '复印机（TL7）'),
        (426, 3, '计算机'),
        (432, 4, '计算机类型'),
        (441, 4, '互联网（TL8）'),
        (443, 4, '加密网络（TL8）'),
        (445, 4, '定制硬件'),
        (452, 5, '替代技术'),
        (457, 5, '终端'),
        (463, 5, '外围设备'),
        (465, 6, '计算机打印机（TL7）'),
        (470, 6, '文件扫描仪（TL8）'),
        (474, 6, '抬头显示器（HUD）（TL8）'),
        (479, 6, '数据存储'),
        (481, 7, '原始存储（TL6）'),
        (483, 7, '磁带（TL7）'),
        (488, 7, '光盘（TL8）'),
        (490, 7, '数字存储设备（TL8）'),
        (492, 4, '软件'),
        (496, 4, '软件工具'),
        (502, 5, '数据库 (TL6)'),
        (505, 5, '程序价格表'),
        (518, 1, '第四章 防御衣服'),
        (520, 2, '衣服类型 Clothing Types'),
        (522, 3, '夏装 Summer Clothes'),
        (524, 3, '普通的衣服 Ordinary Clothes'),
        (527, 3, '冬装 Winter Clothes'),
        (529, 3, '极地衣 Arctic Clothes'),
        (535, 3, '正装 Formal Wear'),
        (537, 3, '高级时装 High-Fashion Attire'),
        (539, 3, '衣服配件 Clothing Accessories'),
        (544, 3, '特殊服装 Special Clothing'),
        (546, 4, '帽子 Hat（TL5）'),
        (548, 4, '长外套 Long Coat（TL5）'),
        (550, 4, '秘密服装 Undercover Clothing（TL5）'),
        (552, 4, '潮湿天气装备 Wet-Weather Gear（TL5）'),
        (554, 4, '毛细作用内衣 Wicking Undergarment（TL8）'),
        (556, 2, '衣服材料与类型'),
        (571, 3, '服装技术表 Clothing Technology Table'),
        (576, 2, '护甲和防护装备'),
        (577, 3, '身体护甲 Body Armor'),
        (579, 4, '躯干护甲 Torso Armor'),
        (580, 5, '钢背心 Steel Vest（TL5）'),
        (582, 5, '钢铁盔甲 Steel Corselet（TL5）'),
        (584, 5, '丝制背心 Silk Vest(TL6)'),
        (586, 5, '高科技和低科技'),
        (587, 6, '钢 Steel(TL5)'),
        (589, 6, '智能泡沫 Smart Foam（TL8）'),
        (591, 6, '钛 Titanium（TL8）'),
        (593, 5, '复合防弹衣 Composite Body Armor（TL6）'),
        (595, 5, '哨兵盔甲 Sentry Armor（TL6）'),
        (601, 5, 'TL 护甲 部位 DR 花费 重量 LC 注释'),
        (629, 5, '轻型防弹衣 Light Body Armor（TL6）'),
        (632, 5, '防弹背心 Bulletproof Vest(TL6)'),
        (634, 5, 'Flak背心 Flak Vest（TL7）'),
        (636, 5, '破片背心 Fragmentation Vest(TL7)'),
        (638, 5, '改进破片背心 Improved Fragmentation Vest(TL7)'),
        (640, 5, '机组盔甲 Aircrew Armor（TL7）'),
        (642, 5, '垫肩 Shoulder Pads（TL7）'),
        (644, 5, '破片背心 Fragmentation Vest（TL8）'),
        (646, 5, '早期可隐藏背心 Early Concealable Vest（TL8）'),
        (648, 5, '隐藏背心 Concealable Vest（TL8）'),
        (650, 5, '突击背心 Assault Vest（TL8）'),
        (652, 5, '防刺背心 Anti-Stab Vest（TL8）'),
        (654, 5, '高级防弹衣 Advanced Body Armor（TL8）'),
        (656, 5, '创伤板 Trauma Plates（TL8）'),
        (657, 6, '防刺板 Anti-Stab Plate(TL8)'),
        (659, 6, '小创伤板 Small Trauma Plate(TL8)'),
        (661, 6, '创伤板 Trauma Plate(TL8)'),
        (663, 4, '肢体护甲 Limb Armor'),
        (665, 5, '皮套裤 Chaps（TL5）'),
        (667, 5, '护胫 Shin Guards（TL5）'),
        (669, 5, '轻型防弹衣 Light Body Armor（TL6）'),
        (671, 5, '机组腿部护甲 Aircrew Leg Armor（TL7）'),
        (673, 5, '防暴装备 Riot Gear（TL7）'),
        (675, 5, '弹道护腿 Ballistic Leggings（TL8）'),
        (677, 5, '防刺服 Sharp-Protective Armor（TL8）'),
        (679, 5, 'DAP Deltoid and Axillary Protectors（TL8）'),
        (681, 5, 'TL 护甲 部位 DR 花费 重量 LC 注释'),
        (696, 4, '鞋子 Footwear'),
        (699, 5, '靴子 Boats（TL5）'),
        (701, 5, '极地靴 Boats，Arctic（TL5）'),
        (703, 5, '长筒靴 Boats，High（TL5）'),
        (705, 5, '鹿皮鞋 Moccasins（TL5）'),
        (707, 5, 'TL 护甲 部位 DR 花费 重量 LC 注释'),
        (724, 5, '球鞋 Cleats（TL6）'),
        (726, 5, '胶底运动鞋 Sneakers（TL6）'),
        (728, 5, '钢头靴 Boats，Steel-Toed（TL6）'),
        (730, 5, '丛林靴 Boats，Jungle（TL7）'),
        (732, 5, '防爆靴 Boats，Blast（TL7）'),
        (734, 5, '消防靴 Boats，Firefighter（TL8）'),
        (736, 5, '攀爬靴 Boats，Climbing（TL8）'),
        (738, 5, "击中痛处 Hitting 'Em Where It Hurts"),
        (740, 4, '手套 Gloves'),
        (741, 5, '冰球手套 Hockey Glove（TL7）'),
        (743, 5, '搜身手套 Frisk Glove（TL8）'),
        (745, 5, '防刺手套 Sharp-Protective Gloves（TL8）'),
        (747, 4, '头盔 Headgear'),
        (748, 5, '无边便帽 Skullcap（TL5）'),
        (750, 5, '护颈（TL5）'),
        (752, 5, '骑兵头盔（TL6)'),
        (754, 5, "早期消防员头盔 Early Firefighter's Helmet（TL6）"),
        (756, 5, '重型钢盔 Heavy Helmet（TL6）'),
        (758, 5, '皮革头盔 Leather Helmet（TL6）'),
        (766, 5, '轻型头盔 Light Helmet（TL6）'),
        (768, 5, '中型头盔 Medium Helmet（TL6）'),
        (770, 5, '破片头盔 Frag Helmet（TL7）'),
        (772, 5, '安全帽 Hard Hat（TL7）'),
        (774, 5, "现代消防员头盔 Modern Firefighter's Helmet（TL7）"),
        (776, 5, '摩托头盔 Motorcycle Helmet（TL7）'),
        (778, 5, '防弹头盔 Ballistic Helmet（TL8）'),
        (780, 5, '橄榄球头盔 Football Helmet（TL8）'),
        (782, 5, '冰球头盔 Hockey Helmet（TL8）'),
        (784, 5, '防暴头盔 Riot Helmet（TL8）'),
        (786, 5, 'TL 护甲 部位 DR 花费 重量 LC 注释'),
        (810, 4, '护耳 Ear Protection'),
        (812, 5, '耳罩 Earmuffs（TL6）'),
        (814, 5, '耳塞 Earplugs（TL7）'),
        (816, 5, '电子耳罩 Electronic Earmuffs（TL8）'),
        (818, 5, '电子耳塞 Electronic Earplugs（TL8）'),
        (820, 4, '护目用具 Eye Protection'),
        (822, 5, '护目镜 Goggles'),
        (824, 6, '潜水镜 Dive Mask（TL6）'),
        (826, 6, '护目镜 Goggles（TL6）'),
        (828, 6, '激光护目镜 Anti-Laser Goggles（TL8）'),
        (830, 6, '战术护目镜 Tactical Goggles（TL8）'),
        (832, 5, '眼镜 Glasses'),
        (834, 6, '太阳镜 Sunglasses（TL5）'),
        (836, 6, '太阳镜 Sunglasses（TL6）'),
        (838, 6, '弹道太阳镜 Ballistic Sunglasses（TL8）'),
        (840, 5, '肮脏技术： Dirty Tech：'),
        (842, 4, '杂项 Miscellaneous Bits and Pieces'),
        (844, 5, '护档 Cup（TL7）'),
        (846, 5, '防护牙托 Mouthguard（TL7）'),
        (848, 5, '护肘或护膝 Knee or Elbow Pads（TL8）'),
        (850, 4, '盾牌 Shields'),
        (852, 5, '防弹盾牌 Bulletproof Shield（TL6）'),
        (854, 5, '防暴盾牌 Riot Shield（TL7）'),
        (856, 5, '攻坚盾 Entry Shield（TL8）'),
        (858, 5, 'TL 盾牌 DB 花费 重量 DR/HP LC'),
        
        (864, 5, '防爆毯 Explosives Blanket（TL7）'),
        (866, 5, '防辐射毯 Radiation Blanket（TL8）'),
        (868, 4, '环境保护 Environmental Protection'),
        (870, 5, '空气面具 Air Masks（TL5）'),
        (872, 5, '防毒面具 Gas Masks（TL5）'),
        (874, 6, '防毒面具（TL5)'),
        (876, 6, '防毒面具（TL6）'),
        (878, 6, '防毒面具（TL7）'),
        (880, 6, '防毒面具（TL8）'),
        (882, 5, '自给式呼吸器 SCBA Masks（TL7）'),
        (884, 6, '自给式呼吸器（TL7）'),
        (886, 6, '自给式呼吸器（TL8）'),
        (888, 5, '防毒面具表'),
        (897, 1, '【高科技】T-72A'),
        (898, 2, '现代 主战坦克'),
        (903, 3, '乌拉尔车辆制造厂 T-72A（俄罗斯，1977-1985）'),
        (911, 3, 'TL 载具 ST/HP 操控/稳定 HT 移动力 全重 载重 SM 载员 DR 最大行程 价格 部位 注释'),
        (916, 3, '附录：武器与其他系统'),
        (921, 3, '武器表'),
        (931, 4, '莫托维利哈兵工厂 D-81TM "Rapira"，125×408mmR （俄罗斯，1977-）'),
        (934, 4, 'KMZ PK 7.62×54mmR 莫辛-纳甘（俄罗斯，1961-1969）'),
        (939, 4, '莫洛特工厂 NSV-12.7 Utes，12.7×108mm（俄罗斯，1972-2001）'),
        (948, 1, '四号坦克'),
        (955, 2, '莱茵金属7.5cm KwK40, 75*495mmR（德国，1942-1945）'),
        (959, 2, '莱茵金属MG34, 7.92*57mm毛瑟（德国，1936-1945）'),

     ]},
    # ---------------- 2026-10-29 第六十四轮《明日方舟》（民间扩展，docx 样式 3/4/5 骨架）----------------
    # 源件 文本/泛统：明日方舟.docx（Lapplanca 同人改编 v1.0，155 图 + 6 表）。
    # 样式即标题信号：'3'=章 L1（20pt）/ '4'=节 L2 / '5'=小节 L3（载具名是 13pt 的样式 5）。
    # ⚠️ 标题丢样式的 6 段用 insert_headings 补（下标 = read_docx 序列绝对下标，含表格元素）：
    #    萨卡兹(437,L2)/一期(554)/二期(561)/三期(568)（15pt 全粗体但样式是 '1'）、
    #    矿石病药物(773)/后记(916)（零样式零粗体）。写盘后处理见 work/r64_入库/。
    # ⚠️ 正文里有 5 个 1×1 表 = 边栏框（render 自动出 gbox）+ 1 张 24×14 载具统计表。
    #    155 张图 magtoc 不处理，由 work/r64_入库/fill_ark_images.py 按文档流原位回插。
    {"key": "ARK", "prefix": "ARK",
     "dir": "文本",
     "root": "明日方舟（未人工校对）",
     "file": "泛统：明日方舟.docx",
     "style_level": {"3": 1, "4": 2, "5": 3},
     "insert_headings": [
        (437, 2, "萨卡兹"),
        (554, 3, "一期（早期）"),
        (561, 3, "二期（中期）"),
        (568, 3, "三期（晚期）"),
        (773, 2, "矿石病药物"),
        (916, 2, "后记"),
     ],
     "skip": set()},
    # ---------------- 2026-10-29 第六十四轮《时空之外的陆地》（4E扩展组尾，Heading 骨架）----------------
    # 2026-11-28 第八十七轮：译者重存精校版（旧 docx 已改名 Lands Out Of Time_双语对照_精校版.docx，
    # 全书重译修订——非空段 1289→1338、标题统一加英文括注、部落人等 4 条 H3→H2、
    # 「过渡到第2/5章」两条删除、怪物绰号引号直→弯）。整册重灌，r64 后处理按新源复核重放
    # （work/r87_入库/）。
    # 源件 文本/Lands Out Of Time_双语对照_精校版.docx（社群精校版中文译本，python-docx 生成，
    # 标题「中文 English」空格形态——默认 strip_en 即剥净；正文术语括注与弯引号如实保留，
    # 弯引号与全库现行口径一致（二战/仪式路径/地城奇幻 id 皆弯引号）。
    # 真实 Heading1/2/3 → L1/L2/L3。
    # skip：版权页/标题页（信息搬到封面页）与目录（目次区，规范 §5.17 剔除）——
    # ⚠️ skip 只删标题、正文会流入上一条目，所以「前页」node 的正文写盘后要整段替换成
    #    §1.10 form③ 说明（work/r87_入库/fix_loot_r87.py）。
    {"key": "LOOT", "prefix": "LOOT",
     "dir": "文本",
     "root": "时空之外的陆地（未人工校对）",
     "file": "Lands Out Of Time_双语对照_精校版.docx",
     "style_level": {"Heading1": 1, "Heading2": 2, "Heading3": 3},
     # 精校版标题「中文 English」尾巴带数字/括号/标点（健康 Fit、早期TL0 Early TL0、
     # 药剂学（草药） Pharmacy (Herbal)、斧/锤…） Axe/Mace (DX-5, …)）——
     # 默认 _TRAILING_EN_RE 接不住，书级超集：尾段只含拉丁/数字/括号/引号/标点且以字母开头。
     "strip_en_re": re.compile(r"[\s\u3000]+(?=[A-Za-z])[A-Za-z0-9 \u3000(（）)）\"'‘’“”&,:;!?\.\-–—…·*/%+]*$"),
     "skip": {"版权页", "标题页", "目录"}},
    # ---------------- 2026-10-29 第六十五轮《未来历史》（4E扩展组尾，Heading 骨架）----------------
    # 源件 文本/GURPS 4th - 未来历史.docx（GURPS Future History，#37-0376 v1.0 2021-08，
    # William H. Stoddard 著；0 图 3 表）。真实 Heading1/2/3/4 → L1/L2/L3/L4。
    # 标题几乎全部「中文（English）」括注形态 → strip_paren_en（剥完不再过 strip_en）。
    # skip：封面信息/目录——版权页信息并入封面页、目次区按 §5.17 剔除；两块都在第一个
    #   保留标题「引言」之前，首标题前的内容整体丢弃，无正文流入，无需写盘后修复。
    # end_seq=1137：「索引（Index）」H1 的 read_docx 绝对下标——书末索引按 §3.8 整体剔除
    #   （不能用 skip：skip 只删标题，索引正文会全部流入「参考书目」）。
    {"key": "FH", "prefix": "FH",
     "dir": "文本",
     "root": "未来历史（未人工校对）",
     "file": "GURPS 4th - 未来历史.docx",
     "style_level": {"Heading1": 1, "Heading2": 2, "Heading3": 3, "Heading4": 4},
     "strip_paren_en": True,
     "skip": {"封面信息", "目录"},
     "end_seq": 1137},
    # ---------------- 2026-10-29 第六十五轮《福瑞》（4E扩展组尾，数字样式 heading 骨架）----------------
    # 源件 文本/GURPS 4e - 福瑞.docx（GURPS Furries，#37-0365 v1.0 2021-01，William H.
    # Stoddard 著；7 图 3 表）。真实 heading 样式但 styleId 是数字：
    # '3'=heading 1 … '6'=heading 4（styles.xml outlineLvl 0-3，run 直排 18/15/13pt）。
    # 标题同样全「中文（English）」括注 → strip_paren_en（保住「关于 GURPS」这类术语尾）。
    # skip：书名页（版权信息并入封面页）与目录（目次区 §5.17 剔除；目录点线行是样式 '16'
    #   共 147 段，都在「引言」之前，随首标题前内容整体丢弃）。
    # end_seq=1331：书末 Warehouse 23 广告块（ne1318 起）按规范不入库。
    # level_overrides：源 docx 把动物园章的 3 个章级小节标成了 heading 3（13pt），按层级堆叠
    #   「众兽之列」会被错挂到「科技鼠」模板下（「来源说明」L3 之后）——提回 L2 与同类
    #   章级小节对齐；物种模板本体（heading 2）保持 L2 平级，阅读序不变。
    # ⚠️ 写盘后处理见 work/r65_入库/（fix_fox.py：正文 style'16' 列表段→"- "、
    #   Quote'148' 题词→§3.5 块引用；fill_fox_images.py：7 图按文档流回插）。
    {"key": "FUR", "prefix": "FUR",
     "dir": "文本",
     "root": "福瑞（未人工校对）",
     "file": "GURPS 4e - 福瑞.docx",
     "style_level": {"3": 1, "4": 2, "5": 3, "6": 4},
     "strip_paren_en": True,
     "skip": {"《GURPS 福瑞（GURPS Furries）》", "目录"},
     "level_overrides": {"多元文化的福瑞：超越种族模板": 2, "人类之客": 2, "众兽之列": 2},
     "end_seq": 1331},
    # ---------------- 2026-10-30 第六十六轮《不列颠-6》（无限世界组，Heading 数字样式骨架）----------------
    # 源件 文本/无限世界/GURPS 4th - Infinite Worlds - Britannica-6（中文版）.docx
    #   （GURPS Infinite Worlds: Britannica-6，#37-0605 v1.0 2008-03，Phil Masters 著；
    #   31 图 7 表）。首次挂在**二级分类**下（无限世界/不列颠-6（未人工校对）——用户拍板
    #   「无限世界」顶层系列，同地城奇幻模式），root 用斜杠嵌套（太空船/动作片先例）。
    # 标题信号 = 样式 styleId：'3'=章 L1（20pt 全粗体，含 封面/版权与致谢/目录 三个前置节）、
    #   '4'=节 L2（15pt 全粗体）、'5'=小节 L3（12.5pt 全粗体；两个文本框边栏标题
    #   「电气恐怖」「不列颠-6 战列舰」也是 style '5' 但字号 0.0——样式通路不看字号，自动接住）。
    # 标题全「中文（English）」括注形态 → strip_paren_en（剥完不再过 strip_en）。
    #   章首 11.5pt 题词（引文+署名 5 对）与 12.0pt 章首小说引文是 style '1' 正文，
    #   前者写盘后转 §3.5 块引用（work/r66_入库/fix_b6.py）。
    # skip：封面/版权与致谢/目录——三个 style'3' 前置节（版权信息并入封面页、目次区 §5.17
    #   剔除）；首个保留标题「引言」之前的内容整体丢弃，无正文流入。
    # end_seq=1066（read_docx **raw 绝对下标**，⚠️ 与 audit_docx 的 ne 序号不同口径）：
    #   书末 Warehouse 23 / e23 广告块（ne1029「STEVE JACKSON GAMES」raw1066 起）按规范
    #   不入库；本译本无索引区。
    {"key": "B6", "prefix": "B6",
     "dir": "文本/无限世界",
     "root": "无限世界/不列颠-6（未人工校对）",
     "file": "GURPS 4th - Infinite Worlds - Britannica-6（中文版）.docx",
     "style_level": {"3": 1, "4": 2, "5": 3},
     "strip_paren_en": True,
     "skip": {"封面", "版权与致谢", "目录"},
     "tables": True,
     "end_seq": 1066},
    # ---------------- 2026-10-30 第六十六轮《熔毁与落尘》（4E扩展组尾，Heading 数字样式骨架）----------------
    # 源件 文本/GURPS 4e 熔毁与落尘(中文版).docx（GURPS Disasters: Meltdown and Fallout，
    #   #37-1710 v1.0 2016-05，Roger Burton West 著；0 图 12 表：九个 1×1 边栏框
    #   render 自动出 gbox（明日方舟先例）+ 21x3 / 22x4 / 2x1 三张真表）。
    # 标题信号 = 样式 styleId：'3'=L1（26pt 全粗体）、'4'=L2（18pt）、'5'=L3（15pt）。
    # 标题是「中文  English」**空格**形态（不是括注）→ keep_en 保留（丧尸/战术射击先例，
    #   规范 §3.1.1 同行空格分隔、§3.1.7 只剥括注形态）。目录行是 style '27'/'30'/'24'、
    #   「目　录」头是 style '1'——都不在 style_level 里，进不了骨架；首标题前的
    #   封面/版权与制作人员/目录整体丢弃（版权信息并入封面页）。
    # end_seq=613（raw 绝对下标）：书末「索引」L1（ne591 raw613）按 §3.8 整体剔除——
    #   索引进不了条目只能整截（FH 先例）；译者的封底广告说明段（ne745）随索引一起排除，
    #   说明文字搬进封面页。
    {"key": "MF", "prefix": "MF",
     "dir": "文本",
     "root": "熔毁与落尘（未人工校对）",
     "file": "GURPS 4e 熔毁与落尘(中文版).docx",
     "style_level": {"3": 1, "4": 2, "5": 3},
     "keep_en": True,
     "skip": {"版权与制作人员", "Steve Jackson Games 制作团队 Staff", "版权声明 Legal Text"},
     "tables": True,
     "end_seq": 613},
    # ---------------- 2026-10-31 第六十七轮《雅努斯学院》（无限世界组，真实 Heading 样式骨架）----------------
    # 源件 文本/无限世界/GURPS 无限世界：雅努斯学院（Collegio Januari）中文译本.docx
    #   （GURPS Infinite Worlds: Collegio Januari，#37-0606 v1.0 2008-06，Kenneth Hite 著；
    #   0 图 2 表，社群精校稿已回写：术语统一/技能难度缩写/页码汉化/索引已删/「拯救世界」
    #   已移「雅努斯法术」节首）。挂二级分类 无限世界/雅努斯学院（未人工校对）（B6 先例）。
    # 真实 Heading1/2/3 → L1-L3（Title 样式是封面/目录，不在 map 里进不了骨架；首个保留
    #   标题「引言」之前的封面/目录/关于 GURPS/制作团队/版权整体丢弃，无正文流入）。
    # 标题全「中文（English）」括注 → strip_paren_en。
    # ⚠️ 8 个法术 H3 与 3 个模板 H3 的标题是「信标（Beacon）—— 区域（Area）」/「学院法师
    #   （…）· 118 点」形态——strip_paren_en 只剥**尾部连续**括注，尾部是「—— 区域」/「· 118 点」
    #   时接不住 → skip 掉剥后形态 + insert_headings 按同 raw 下标补干净标题（锚点经
    #   work/r67_入库/probe_cj_aa.py 逐条核对）；剥掉的学派/点数尾巴由写盘后 fix_cj.py 按
    #   魔法书「拦阻」/明日方舟点数先例补回正文首行（VH 难度按术语表规则 3 缩写，站内有
    #   「（VH）」标题先例）。
    # end_seq=307（raw 绝对下标，⚠️ 与 audit_docx 的 ne 序号不同口径）：书末 e23 广告块
    #   （「卡在冒险点子上了？没问题。」raw307 起）按规范不入库；本译本无索引区（精校已删）。
    {"key": "CJ", "prefix": "CJ",
     "dir": "文本/无限世界",
     "root": "无限世界/雅努斯学院（未人工校对）",
     "file": "GURPS 无限世界：雅努斯学院（Collegio Januari）中文译本.docx",
     "style_level": {"Heading1": 1, "Heading2": 2, "Heading3": 3},
     "strip_paren_en": True,
     "skip": {"学院法师（COLLEGIO MAGUS）· 118 点", "圣尤斯塔修斯骑士（KNIGHT OF ST. EUSTATHIUS）· 110 点",
              "赫莱希内马（HERLECHINE HORSE）· 130 点",
              "信标（Beacon）—— 区域", "位面拜访（Planar Visit，极难）—— 特殊",
              "他人位面传送", "寻找门扉（Seek Gate）—— 情报", "窥视门扉（Scry Gate）—— 常规",
              "控制门扉（Control Gate）—— 常规；由门扉抵抗", "创造门扉（Create Gate，极难）—— 常规",
              "琼巴尔仪式（Jonbar Ritual，极难）—— 常规"},
     "insert_headings": [(138, 3, "学院法师"), (163, 3, "信标"), (170, 3, "位面拜访（VH）"),
                         (177, 3, "他人位面传送（VH）"), (183, 3, "寻找门扉"), (189, 3, "窥视门扉"),
                         (195, 3, "控制门扉"), (203, 3, "创造门扉（VH）"), (212, 3, "琼巴尔仪式（VH）"),
                         (252, 3, "圣尤斯塔修斯骑士"), (269, 3, "赫莱希内马")],
     "tables": True,
     "end_seq": 307},
    # ---------------- 2026-10-31 第六十七轮《秘法字母表：失落的衬线》（4E扩展组尾，数字样式骨架）----------------
    # 源件 文本/泛统秘法字母表-失落的衬线（中文版）.docx（GURPS Alphabet Arcane: Lost Serifs，
    #   #37-1122 v1.0 2010-04，Stefan Jones 著；正文 0 图 3 表——tbl1「关于泛统」框随前置节
    #   丢弃、tbl2 作者栏 1×2（右列装饰插图未入库，见 fix_aa.py）、tbl3 广告栏随附录剔除；
    #   media 里 image3 为无引用孤儿）。独立顶层（4E扩展组尾、熔毁与落尘之后；Alphabet
    #   Arcane 非无限世界品牌——用户口径仅雅努斯学院挂无限世界）。
    # 标题信号 = 数字 styleId：'3'=L1（26pt 全粗体）、'4'=L2（18pt）、'5'=L3（15pt）——MF 同款。
    # 标题是「中文　English」**全角空格**形态 → keep_en（MF 先例）。目录行样式 '27'/'30'/'24'
    #   不在 map 里进不了骨架；首标题「引言」之前的封面/目录/关于泛统框整体丢弃。
    # end_seq=129（raw 绝对下标）：书末「附录：e23 广告」L1（raw129）整节剔除（FUR/B6/MF 先例）。
    {"key": "AA", "prefix": "AA",
     "dir": "文本",
     "root": "秘法字母表：失落的衬线（未人工校对）",
     "file": "泛统秘法字母表-失落的衬线（中文版）.docx",
     "style_level": {"3": 1, "4": 2, "5": 3},
     "keep_en": True,
     "tables": True,
     "end_seq": 129},
    # ---------------- 2026-10-31 第六十八轮《灵能者》（4E扩展组尾，真实 Heading 四级骨架）----------------
    # 源件 文本/GURPS Psis 中文翻译.docx（GURPS Psis，《泛统灵能者》，#37-0137 v1.0
    #   2010-05，Jason "PK" Levine 著；0 图 2 表——念动力速查表两联 6x3）。
    # 独立顶层（4E扩展组尾、秘法字母表之后）。真实 Heading1~4 → L1~L4（ZSS 先例；
    #   L1=关于泛统(补插)+引言+三章，H2=节，H3=小节/模板/异能包，H4=条目）。
    # 标题是「中文 ENGLISH」**空格**形态 → keep_en（MF/AA/丧尸先例；规范 §3.1.1 同行
    #   空格分隔、§3.1.7 只剥括注形态）。
    # 「关于泛统 About GURPS」是 16pt 粗体 **Normal** 段（伪标题）→ insert_headings 按
    #   同 raw 下标补插 L1；标题取「关于泛统」（英文尾已翻译，§3.1.7+2026-10-28 口径剥；
    #   B6/MF 同节标题先例，也避开目录标签吞 GURPS 术语的 titles 校验）；首个保留标题
    #   之前的扉页/版权/制作人员/译者凡例整体丢弃（信息并入封面页）。
    # skip：「心灵异能包名称 Package Name」是第三章导语里的**格式示例头**（「每个心灵异能包
    #   均按以下格式编写」），其下 花费/描述/特质 三段随导语并章首页；「意外觉醒的灵能者
    #   UNEXPECTED PSI（100点）」标题带点数尾巴（§3.1.5）→ skip + insert 同 raw 补干净
    #   标题，尾巴「（100点）」由写盘后 fix_psis.py 补回正文首行（CJ 点数先例）。
    # pull_paras：引言章首题词（巴比伦五号引文+署名，raw37-38）落在「关于泛统」span 尾 →
    #   pull 回「引言」页首，写盘后转 §3.5 块引用（CJ 题词先例）。
    # 「目录」16pt 粗体 Normal 伪标题 + Word 目录域占位行落在「关于泛统」span 尾，
    #   无骨架信号可剔 → 写盘后 fix_psis.py 删除（§5.17 目次区剔除）。
    # 书尾即「体型补偿」技法边栏正文，无索引/广告区 → 不设 end_seq。
    {"key": "PSIS", "prefix": "PS",
     "dir": "文本",
     "root": "灵能者（未人工校对）",
     "file": "GURPS Psis 中文翻译.docx",
     "style_level": {"Heading1": 1, "Heading2": 2, "Heading3": 3, "Heading4": 4},
     "keep_en": True,
     "skip": {"心灵异能包名称 Package Name", "意外觉醒的灵能者 UNEXPECTED PSI（100点）"},
     "insert_headings": [(27, 1, "关于泛统"),
                         (449, 3, "意外觉醒的灵能者 UNEXPECTED PSI")],
     "pull_paras": {"引言 INTRODUCTION": [37, 38]},
     "tables": True},
    # ---------------- 2026-10-31 第六十八轮《国际超级战队》（无限世界组二级，真实 Heading 骨架）----------------
    # 源件 文本/GURPS 无限世界：国际超级战队（I.S.T.）中文翻译.docx（GURPS Infinite
    #   Worlds: International Super Teams，#30-1672 v1.0 2009-11，Kenneth Hite 与
    #   Stephen Kenson 著；0 图 1 表——6x2 世界线档案表）。
    # 挂二级分类 无限世界/国际超级战队（未人工校对）（B6/CJ 先例，用户本轮指定扔进
    #   无限世界层级之下）。真实 Heading1/2 → L1/L2。
    # 标题全「中文（English）」括注形态 → strip_paren_en（CJ/B6 先例；「关于 GURPS
    #   （About GURPS）」剥后剩术语尾，括注通路不误剥）。
    # 「版权与创作信息（Copyright and Credits）」H1（扉页版权+制作人员）→ skip，信息并入
    #   封面页；首个保留标题前的 Title/Subtitle 区随前置节丢弃。源件**无引言标题**——
    #   版权区后两段世界线导语（raw14-15）→ insert_headings 在 raw13（前置节末行，本就
    #   丢弃）补插「引言」L1，span 正文从 raw14 起恰好收全两段导语（内容零丢失；⚠️ 不能
    #   插在 raw14——insert_headings 的语义是「该下标就是标题段」、正文从 i+1 起，
    #   插在导语段上会把第一段当标题吃掉，第六十八轮 dry-run 后的 audit 缺行实测）。
    # end_seq=45（read_docx **raw 绝对下标**，⚠️ 与 audit_docx 的 ne 序号不同口径）：
    #   封底「制作人员（Credits）：」重复块（raw45 起）与 e23 广告（raw57 起）一并截断——
    #   封底制作人员与扉页相同、已并入封面页，e23 广告按 §3.8/广告先例不入库。
    {"key": "IST", "prefix": "IST",
     "dir": "文本",
     "root": "无限世界/国际超级战队（未人工校对）",
     "file": "GURPS 无限世界：国际超级战队（I.S.T.）中文翻译.docx",
     "style_level": {"Heading1": 1, "Heading2": 2},
     "strip_paren_en": True,
     "skip": {"版权与创作信息"},
     "insert_headings": [(13, 1, "引言")],
     "tables": True,
     "end_seq": 45},
    # ---------------- 2026-10-31 第六十九轮《失落世界》（无限世界组二级，样式 3/4 骨架）----------------
    # 源件 文本/无限世界/GURPS无限世界-失落世界（中文翻译）.docx（GURPS Infinite
    #   Worlds: Lost Worlds，#37-1671 v1.0 2008-08，Kenneth Hite 著；社群精校版，
    #   0 图 13 表——5 张世界数据表 5x2 + 1 张 19x4 区域表 + 7 个 1x1 边栏框）。
    # 挂二级分类 无限世界/失落世界（未人工校对）（工单 d + B6/CJ/IST 先例）。
    # 样式即标题信号：'3'=章 L1（引言/第一~六章）/ '4'=节 L2；正文书名 30pt、目录条目
    #   '26'/'29'（8+25 行）全在首保留标题「引言」(raw50) 之前 → 随封面区/版权段
    #   （raw0-49）整体自动丢弃，无需 skip、无需 insert_headings。
    # 标题全「中文（English）」括注形态 → strip_paren_en（嵌套括号安全实测：
    #   「恩斯特伦（中庭）（Engstrom (Midgard)）」→「恩斯特伦（中庭）」，探针核对）。
    # level_overrides（ZDSG 先例）：「关于作者/关于泛统/制作人员」是样式 '4'（L2）但与
    #   「引言」同为书前置节——不覆写会错挂到「引言」子级（分级错误）。
    # end_seq=220（read_docx **raw 绝对下标**，⚠️ 与 audit_docx 的 ne 序号不同口径）：
    #   书末「e23 广告（e23 Advertisement）」L1（raw220，ne195）起整块截断（§3.8 先例）。
    {"key": "LW", "prefix": "LW",
     "dir": "文本/无限世界",
     "root": "无限世界/失落世界（未人工校对）",
     "file": "GURPS无限世界-失落世界（中文翻译）.docx",
     "style_level": {"3": 1, "4": 2},
     "strip_paren_en": True,
     "level_overrides": {"关于作者": 1, "关于泛统": 1, "制作人员": 1},
     "skip": set(),
     "tables": True,
     "end_seq": 220},
    # ---------------- 2026-10-31 第六十九轮《来自论坛的怪物图鉴》（民间扩展组尾，样式 3 骨架）----------------
    # 源件 文本/GURPS 4e 来自论坛的怪物图鉴（It Came from the Forums Bestiary）中文翻译.docx
    #   （SJG 论坛社区怪物图鉴 It Came from the Forums: A Community Bestiary，beta-13
    #   2009-08-03，编译与编辑 KMunoz；非官方同人汇编——§1.12 归民间扩展；0 图 1 表=作者
    #   名单表，随前置节剔除、信息并入封面页；条目作者逐条署名「作者：网名」保留在正文）。
    # 样式即标题信号：'3' 全部为标题（概述 / 怪物图鉴节头 / 170 个条目「N. 中文（English）」）。
    #   条目编号 1-170 连续无断档（源 PDF 封面自称 160 条、精校计划记 169 条，以 docx 实测
    #   170 为准忠实入库，不代原文订正——编号同时保证标题唯一）。
    # 「怪物图鉴（The Bestiary）」节头下无正文、紧跟条目 1，且与书名套娃（§2.5）→ skip。
    # 标题「中文（English）」括注形态 → strip_paren_en（嵌套括号安全：探针核对
    #   「2. 中型气元素（Air Elemental, Medium (Template)）」→「2. 中型气元素」）。
    # 物理目录按 ARK/QWDJ 先例：magtoc root 单段（front matter category 亦单段顶层名），
    #   写盘后整目录挪入 content/民间扩展/（work/r69_入库/）。
    {"key": "ICFF", "prefix": "ICFF",
     "dir": "文本",
     "root": "来自论坛的怪物图鉴（未人工校对）",
     "file": "GURPS 4e 来自论坛的怪物图鉴（It Came from the Forums Bestiary）中文翻译.docx",
     "style_level": {"3": 1},
     "strip_paren_en": True,
     "skip": {"怪物图鉴"},
     "tables": True},
    # ---------------- 2026-10-31 第七十轮《低科技：即时护甲》（4E扩展组尾，真实样式 3/4/5 骨架）----------------
    # 源件 文本/低科技/GURPS 4th - Low-Tech - Instant Armor（中文翻译）.docx
    #   （GURPS Low-Tech: Instant Armor，#37-1666 v1.0 2011-12，Dan Howard 著；
    #   1 图 27 表——25 张多列真表 + 护甲部位表 20x4 + 掷骰部位表 5x3；书是护甲表本体）。
    # 独立顶层（4E扩展组尾、灵能者之后）。真实 Heading 样式 styleId '3'=章 L1
    #   （关于 GURPS/引言/第一章/第二章，共 4 条——附录 e23 被 end_seq 截掉）、
    #   '4'=节 L2（14 条）、'5'=小节 L3（29 条）（AA 同款数字样式）。
    # 扉页（style 34/28/1，raw0-16）与 Word 目录域（目录 style'1'16pt + 条目
    #   style '27'/'30'/'24' 共 48 行，与 3/4/5 一一同构，全在 raw18-44）都落在
    #   首保留标题「关于 GURPS」(raw67) 之前 → 随前置区整体自动丢弃，无需 skip。
    # 英文 PDF 21 页有书签，已与 docx 骨架逐节对（PDF 的 Arm/Leg Armor 在 docx 里
    #   并作「四肢护甲」H2 下两个 H3、Helmet Padding 并作「头盔内衬」——层级深一层，
    #   内容无缺；PDF 的 Contents/Index 不入库）。命名按 §1.9 剥「GURPS」。
    # keep_en：标题本全中文，只为保住「关于 GURPS」不被 strip_en 剥成「关于」
    #   （§3.1.7 反例，PSIS 注释同款坑）。end_seq=340（raw 绝对下标）：
    #   「附录　e23：冒险素材库」L1（raw340）起整块截断（§3.8 广告先例）。
    # 插图 raw102（word/media/image1.png，573KB 部件示意图）+ 图题 raw103
    #   （style'15'「图 1　护甲部件示意图（原书第 3 页）」）落在「视觉词汇表」span 内
    #   → 写盘后由 work/r70_入库/fix_ia.py 回插 assets/ 并接图题。
    {"key": "IA", "prefix": "IA",
     "dir": "文本/低科技",
     "root": "低科技：即时护甲（未人工校对）",
     "file": "GURPS 4th - Low-Tech - Instant Armor（中文翻译）.docx",
     "style_level": {"3": 1, "4": 2, "5": 3},
     "keep_en": True,
     "tables": True,
     "end_seq": 340},
    # ---------------- 2026-10-31 第七十轮《猎魔人：力量提升 1》（猎魔人组第 6 册，人工 outline 骨架）----------------
    # 源件 文本/GURPS猎魔人/泛统：猎魔人——力量提升 1.docx（GURPS Monster Hunters:
    #   Power-Ups 1，#37-0352 v1.0 2019-07，Christopher R. Rice 著；0 图 17 表——
    #   8 张 1x1 深度解析边栏框 + BCV/BDC 等附录表；书=猎魔人系列第 6 册）。
    # 挂二级分类 猎魔人/6 力量提升 1（未人工校对）（用户本轮指定放进猎魔人最后；
    #   与顶层《力量提升》PU 系列是两回事——地城奇幻 11 册同名先例）。
    # ⚠️ 零样式零粗体骨架：正文标题全是 style'1' **非粗体**，纯字号信号
    #   （26pt=章 L1、18pt=节 L2、15pt=小节 L3），且 13pt 一层混着三类东西
    #   （力量提升条目 / 表题「设备尺寸成本表」/ 范例外壳「EV 脉冲步枪」），
    #   size_level 分支的粗体闸门过不去、也没法只靠字号区分 → 走 **mode:outline**
    #   人工段号骨架（阴谋论/悬疑先例），条目级 13pt 挑真的（63 条）进 L4、
    #   12 个表题/小节头留正文。源 docx 自带 Word 目录域（style '27'/'30'/'24'，
    #   raw23-69）与正文标题一一对应，骨架照它编目并逐条过 build_outline 前缀校验。
    #   ⚠️ 13pt 非空段共 76 = outline 63 + 表题/小节头 12 + 例外 1（fix 脚本断言）。
    # 「真巧在这儿遇见你！」13pt 但**加粗**（源件孤立加粗，同 15pt 小节级、TOC 未收）
    #   → 按 L4 条目入库（原书 p27 印刷字号 13.3pt 与其他条目同级，PDF 实测）。
    # 「患难见真情 A Friend Indeed」TOC 里是 H3 但正文是 1x1 边栏框（raw371，印刷
    #   p27 深度解析框）→ 不进骨架，随「我有个朋友」span 渲染成 gbox。
    # 标题「中文　English」全角空格形态 → outline 里写成半角空格（§3.1.1，
    #   校验归一后比对）；†/‡ 特化记号保留在条目标题（增强暴击† 等）。
    # pull_paras：书首尼采题词（raw71，12pt）落在 TOC 区尾、引言标题之前 → pull 回
    #   「引言 INTRODUCTION」页首转块引用（PSIS 题词先例）。
    # end_seq=617（read_docx raw 绝对下标）：书尾「缺冒险点子？没问题。」
    #   Warehouse 23 广告（raw617-626）截断——outline 模式原本没有 end_seq，
    #   本轮已给 build_outline 补上（截断在校验后，只影响组装）。
    # 修正节尾的 钢铁侠 片场对白两段（raw614-615）→ 写盘后 fix 脚本转 §3.5 块引用。
    # ⚠️ 书首尼采题词（raw71）在**第一个标题之前**——pull_paras 只从既有条目里搬、
    #   pre_heading 会把扉页+目录域一起带进来，两者都接不住 → 写盘后由
    #   work/r70_入库/fix_mhpu1.py 把题词按 §3.5 块引用补进「引言 INTRODUCTION」页首。
    {"key": "MHPU1", "prefix": "猎6",
     "dir": "文本/GURPS猎魔人",
     "root": "猎魔人/6 力量提升 1（未人工校对）",
     "file": "泛统：猎魔人——力量提升 1.docx",
     "mode": "outline",
     "tables": True,
     "end_seq": 617,
     "outline": [
        (67, 1, "引言 INTRODUCTION"),
        (72, 2, "推荐书目 Recommended Books"),
        (75, 2, "出版史 Publication History"),
        (77, 2, "关于作者 About the Author"),
        (81, 1, "第一章 获取力量提升 CHAPTER ONE ACQUIRING POWER-UPS"),
        (86, 2, "带着力量提升开局 Starting With Power-Ups"),
        (89, 2, "购买力量提升 Buying Power-Ups"),
        (91, 2, "特殊要求 Special Requirements"),
        (93, 3, "天选者 Being Chosen"),
        (95, 3, "药物或药剂 Medication or Drugs"),
        (97, 3, "天赋能力 Innate Ability"),
        (100, 3, "专门训练 Specialized Training"),
        (102, 3, "就是这么厉害 Just That Good"),
        (104, 2, "设计新力量提升 Designing New Power-Ups"),
        (112, 3, "真正的野路子 A Real Wild One"),
        (116, 1, "第二章 力量提升 CHAPTER TWO THE POWER-UPS"),
        (124, 3, "力量提升能“叠加”吗？ Do Power-Ups “Stack”?"),
        (126, 3, "敌情知识 Enemy Knowledge"),
        (128, 3, "它们如何排序？ How Are They Sorted?"),
        (130, 2, "通用力量提升 General Power-Ups"),
        (132, 3, "战斗力量提升 Combat Power-Ups"),
        (134, 4, "双武器格斗 Dual-Weapon Fighting"),
        (140, 4, "双武器掌握 Dual-Weapon Mastery"),
        (147, 4, "卧倒掩蔽！ Duck and Cover!"),
        (152, 4, "高级武器羁绊 Greater Weapon Bond"),
        (158, 4, "猎人训练 Hunter Training"),
        (166, 4, "怪物专家 Monster Expert"),
        (173, 3, "新百搭技能 New Wildcard Skills"),
        (175, 4, "射术！ Archery!"),
        (182, 4, "拳法！ Fist!"),
        (190, 4, "俯卧撑让你刀枪不入 Push-Ups Make You Bulletproof"),
        (194, 4, "快速射击 Quick-Shooting"),
        (198, 4, "边走边射 Run and Gun"),
        (205, 4, "屠戮者打击 Slayer’s Strike"),
        (215, 4, "硬汉 Tough Guy"),
        (220, 3, "功能力量提升 Utility Power-Ups"),
        (222, 4, "原型（滤镜） Archetype (Lens)"),
        (228, 4, "死马也能吐真言 Dead Horses Do Tell Tales"),
        (233, 4, "胶带绷带 Duct-Tape Bandage"),
        (240, 4, "我有办法！ I Got That!"),
        (244, 3, "新的实用 Perk New Utility Perk"),
        (246, 4, "增强暴击 Enhanced Critical†"),
        (257, 4, "只是点擦伤 It’s Just a Scratch"),
        (262, 4, "逆风而行 Walking Against the Wind"),
        (266, 2, "职业力量提升 Professional Power-Ups"),
        (268, 3, "突击队员力量提升 Commando Power-Ups"),
        (275, 4, "突击队员 Perk Commando Perks"),
        (277, 4, "刻着你名字的子弹‡ Bullet With Your Name On It‡"),
        (280, 4, "半自动魔法弹‡ Semiautomagic Bullet‡"),
        (282, 4, "枪功掌握 Gun Fu Mastery"),
        (287, 4, "随时就绪 Ready Steady"),
        (291, 3, "给我个能打的靶子！ Somebody Gimme Something to Shoot!"),
        (295, 4, "神射无双 Sharpshooter"),
        (299, 3, "贤者力量提升 Sage Power-Ups"),
        (304, 4, "魔法专家 Magical Expert"),
        (309, 4, "语言大师 Master Linguist"),
        (314, 4, "贤者 Perk Sage Perks"),
        (316, 4, "斗智不斗力 Fight Smarter, Not Harder"),
        (319, 4, "知识是最好的防御 Knowledge Is The Best Defense"),
        (322, 4, "精准打击 Precision Strike"),
        (326, 4, "贤者忠告 Sage Advice"),
        (329, 4, "极速研究员 Speed Researcher"),
        (333, 4, "贤者变体 Sage Variants"),
        (335, 3, "侦探力量提升 Sleuth Power-Ups"),
        (341, 4, "演绎掌握 Deductive Mastery"),
        (346, 4, "我有个朋友 I Have a Friend"),
        (354, 4, "搞定人 Fixer"),
        (361, 4, "毫不起眼 Remarkably Unremarkable"),
        (372, 4, "侦探 Perk Sleuth Perks"),
        (374, 4, "真巧在这儿遇见你！ Fancy Meeting You Here!"),
        (377, 3, "技师力量提升 Techie Power-Ups"),
        (384, 4, "乱子稳定器 Bogon Stabilizer"),
        (391, 4, "刚刚好装备 Goldilocks Gear"),
        (397, 4, "我不需要说明书 I Don’t Need a Manual"),
        (405, 4, "即兴发挥者 Improviser"),
        (408, 4, "机器直觉 Machine Intuition"),
        (413, 4, "疯狂天才 Mad Genius"),
        (417, 4, "极速发明家 Speed Inventor"),
        (421, 3, "搭档的强化 Powering Up Sidekicks"),
        (429, 4, "技师 Perk Techie Perks"),
        (431, 4, "内行一瞥 Insider Glance"),
        (433, 4, "心灵科技炮手 Psychotronic Gunner"),
        (435, 4, "接口在哪 The Hook Up"),
        (439, 3, "战士力量提升 Warrior Power-Ups"),
        (445, 3, "铁拳与长弓 Fist and Bow"),
        (447, 4, "射术战士 Archery Warrior"),
        (451, 4, "拳脚战士 Fist and Foot Warrior"),
        (454, 4, "模糊攻击 Blurred Attack"),
        (461, 4, "人剑合一 One With Your Weapon"),
        (466, 4, "水银打击 Quicksilver Strike"),
        (471, 4, "战士 Perk Warrior Perks"),
        (473, 4, "兵刃剑客 Blade Fencer"),
        (477, 4, "平衡大师 Equilibrist"),
        (480, 4, "秘传物质羁绊 Esoteric Material Bond"),
        (492, 4, "照样能用 Make It Work"),
        (496, 4, "武器专家 Weapon Specialist"),
        (500, 1, "附录 技师发明 APPENDIX TECHIE INVENTIONS"),
        (504, 3, "套件改造 Kit-Bashing"),
        (506, 3, "回收组件 Salvaging Components"),
        (515, 3, "设计与修理设备 Designing and Repairing Devices"),
        (517, 3, "创造设备 Creating Devices"),
        (529, 3, "耐久 Durability"),
        (534, 3, "所需套件改造时间 Required Kit-Bashing Time"),
        (537, 3, "范例：隔离舱 Example: Isolation Tank"),
        (540, 2, "新设计 New Designs"),
        (543, 3, "效果 Effects"),
        (546, 3, "尺寸与其他特性 Size and Other Traits"),
        (568, 3, "技师命名 Tech Names"),
        (573, 3, "修正 Modifiers"),
     ]},
    # ---------------- 2026-10-31 第七十一轮《恐怖世界》（无限世界组二级，真实样式 3/4/5 骨架）----------------
    # 源件 文本/无限世界/GURPS 4th - Infinite Worlds - Worlds of Horror（中文译本）.docx
    #   （GURPS Infinite Worlds: Worlds of Horror，#37-1673 v1.0 2011-09，Kenneth Hite 著；
    #   0 图入流 19 表——6 张 6x1 世界档案面板 + 5 组怪物属性块 1x1 + 2 张 2x14 武器表
    #   + 1 张 12x1 制作人员表；书=无限世界系列第 5 分册）。
    # 挂二级分类 无限世界/恐怖世界（未人工校对）（B6/CJ/IST/LW 先例）。扉页（raw0-13，
    #   含书名「无限世界：恐怖世界」36pt）与 Word 目录域（style '26'/'29'，raw15-57，
    #   与正文 3/4/5 一一同构）全在首保留标题「关于 GURPS」(raw60) 之前 → 随前置区自动丢弃。
    # 标题「中文（English）」括注形态 → strip_paren_en（LW/IST 同款）。
    # ⚠️ 22 个战役条目标题是「出埃及记（Out of Egypt；逃脱）」形态——括注里
    #   **英文原文与中文结构标签混在同一组括号**（tag 译自原书标题尾注 (Escape) 等，
    #   《恐怖》p100-101 的叙事结构），strip_paren_en 整组剥掉会把「逃脱」一起删——
    #   用 title_fixes 逐条显式改成「出埃及记（逃脱）」（含「催眠科技（Mesmeric
    #   Technology，技术等级 5^）」→「催眠科技（技术等级 5^）」共 23 条，第七十一轮
    #   新增生成器选项：键=源 docx 段落原文，命中即覆盖剥英文结果）。
    # 表格：12x1 制作人员表（raw80）被 docx 排版员错位放进「地狱领主」节内（原书是
    #   p2 页脚制作人员框）→ 写盘后 fix 脚本整块剔除、信息并入封面页（IST 先例）；
    #   6x1 世界档案面板 render() 会拆成 6 个独立 gbox → fix 合并为单框
    #   （首行=gbox-title，如「杜扎赫，公元前 304 年」）；怪物属性块连续 1x1
    #   （ST 表+攻击表+特质表 3 张）→ fix 合并为单框无标题（原书是一个怪物框）；
    #   2x14 武器表 render() 直接成 md 表（列数 14，§3.1.9 分组行已在表上方）。
    # 7 对「引文+——出处」→ §3.5 块引用（fix 脚本；含《大都会》/《叶甫盖尼·奥涅金》
    #   两处段内换行诗行按源还原——MHPU1 先例）。
    # 5 张插图全在文档流外（image1=扉页封面画 raw0-4 区，image2-5=书末 e23 广告区
    #   raw425 之后）→ 0 图入库（IST/LW 同款；原书章首地图未在译稿文档流中）。
    # end_seq=410（read_docx **raw 绝对下标**，⚠️ 与 audit_docx 的 ne 序号不同口径）：
    #   「附录：e23 广告（e23 Advertisement）」L1（raw410）起整块截断（§3.8 广告先例），
    #   连带「原书版权信息」节（raw423，扉页信息已并入封面页）与书末 4 张广告图。
    {"key": "WOH", "prefix": "WOH",
     "dir": "文本/无限世界",
     "root": "无限世界/恐怖世界（未人工校对）",
     "file": "GURPS 4th - Infinite Worlds - Worlds of Horror（中文译本）.docx",
     "style_level": {"3": 1, "4": 2, "5": 3},
     "strip_paren_en": True,
     "skip": set(),
     "tables": True,
     "end_seq": 410,
     # 23 条显式标题映射：战役条目的「英文原文；中文结构标签」混组括注剥英文保中文、
     # 「催眠科技」的 TL 注记保留中文译法（键=源 docx 原文全串，title_fixes 语义见 build()）
     "title_fixes": {
        "出埃及记（Out of Egypt；逃脱）": "出埃及记（逃脱）",
        "杜勒卡尔奈恩已从坟墓中崛起（Dulkharnein Has Risen From His Grave；宿敌）": "杜勒卡尔奈恩已从坟墓中崛起（宿敌）",
        "血暗之海（The Blood-Dark Sea；流浪冒险）": "血暗之海（流浪冒险）",
        "神之战车（Chariot of the God；追寻）": "神之战车（追寻）",
        "黑水（Dark Water；逃脱）": "黑水（逃脱）",
        "哥达玛丽（Gotha Mary；宿敌/流浪冒险）": "哥达玛丽（宿敌/流浪冒险）",
        "尚未死亡（Not Dead Yet；流浪冒险）": "尚未死亡（流浪冒险）",
        "卡塔利娜之梦（Catalina Dreaming；考验/追寻）": "卡塔利娜之梦（考验/追寻）",
        "催眠科技（Mesmeric Technology，技术等级 5^）": "催眠科技（技术等级 5^）",
        "为奔跑而生（Reborn to Run；逃脱/宿敌）": "为奔跑而生（逃脱/宿敌）",
        "金字塔中的黄眼（The Yellow Eye in the Pyramid；宿敌）": "金字塔中的黄眼（宿敌）",
        "黄蜂杰克（Yellowjack；宿敌/追寻）": "黄蜂杰克（宿敌/追寻）",
        "机械羊会梦见电子人吗？（Do Sheep Dream of Electric Androids?；考验）": "机械羊会梦见电子人吗？（考验）",
        "杰森至上（The JASON Supremacy；宿敌）": "杰森至上（宿敌）",
        "施普雷河上的幽灵（Ghosts on the Spree；流浪冒险）": "施普雷河上的幽灵（流浪冒险）",
        "他们先来抓迪特里希·朋霍费尔（First They Came for Dietrich Bonhoeffer；追寻/逃脱）": "他们先来抓迪特里希·朋霍费尔（追寻/逃脱）",
        "时空的低语（The Whispers Out of Time；宿敌）": "时空的低语（宿敌）",
        "降临印斯茅斯的厄运（The Doom That Came to Innsmouth；宿敌或追寻）": "降临印斯茅斯的厄运（宿敌或追寻）",
        "疯狂宣礼塔（At the Minarets of Madness；流浪冒险/追寻）": "疯狂宣礼塔（流浪冒险/追寻）",
        "喀尔巴阡之鹰（Carpathian Eagle；逃脱）": "喀尔巴阡之鹰（逃脱）",
        "深红之教团（The Crimson Cult；考验/宿敌）": "深红之教团（考验/宿敌）",
        "德古拉的撒旦仪式（Satanic Rites of Dracula；宿敌）": "德古拉的撒旦仪式（宿敌）",
        "史前星球之旅（Voyage to the Prehistoric Planet；追寻）": "史前星球之旅（追寻）",
     }},
    # ---------------- 2026-10-31 第七十一轮《自然百科全书》（民间扩展组尾，真实样式 3/4/5 骨架）----------------
    # 源件 文本/Natural Encyclopedia/GURPS 4th - Natural Encyclopedia 中文翻译.docx
    #   （The Natural Encyclopedia，Kevin A. Muñoz 著，高奇幻项目（High Fantasy Project）
    #   第二册世界书，v1.6 2009-07-27，非官方同人——§1.12 归民间扩展；660 条目
    #   （3E 转换 437 / 4E 引用 247 / 其他 21 / 原创 55，扉页自述）；0 图 0 表——
    #   全书为文本条目，属性/模板行都是正文段）。
    # 民间扩展组尾独立顶层（来自论坛的怪物图鉴之后）：magtoc root 单段、写盘后整目录
    #   挪 content/民间扩展/（ARK/ICFF 先例；front matter category 亦单段顶层名）。
    # 样式即标题信号：'3'=章 L1 共 10（百科全书概述/动物/异界者…/不死生物/智慧种族/
    #   植物/无定形生物…/疾病与寄生虫/构装体/条件模板）、'4'=节 L2 共 13（概述 8 节 +
    #   无定形基础模板与 4 滤镜）、'5'=条目 L3 共 672（660 条目 + 毒剂模板 Type A-S
    #   11 条 + 1 魔法恶臭（滤镜））——数字样式（AA/IA/FUR 同款）。
    # 扉页（26pt 书名+13pt 说明块，raw0-11）与 Word 目录域（style '26'/'29' 23 行，
    #   raw14-36，只列到 L2）全在首保留标题「百科全书概述」(raw39) 之前 → 随前置区
    #   自动丢弃；信息（版本 1.6、条目总数）并入封面页。书末无索引/广告区（docx 止于
    #   最后一条「兽化生物：三态型」；英文 PDF 90 页无书签，p88 起是原书索引已不入库）。
    # 标题「中文（English）」括注形态 → strip_paren_en（嵌套括号安全：探针核对
    #   「哥布林（模板）（Goblin (Template)）」→「哥布林（模板）」）。
    # ⚠️ 3 处标题用 title_fixes 显式修正：两个章标题的中段括注 strip_paren_en
    #   接不住（不在尾部）——「异界者（Outsiders）：…」「无定形生物（Amorphous
    #   Creatures）：…」剥中段英文；「魔法恶臭（滤镜）（Reek, Magical (Lens)）*」
    #   尾缀原书星号挡住剥括注——改「魔法恶臭（滤镜）*」（星号为原书标记，
    #   MHPU1 †/‡ 先例保留）。
    # ⚠️ 另有 3 对同章节重复标题**不能**用 title_fixes（两处源文本完全相同、映射
    #   区分不了首条）：智慧种族章 哥布林/大地精（模板）×2 与动物章鼠海豚（及海豚）
    #   （模板）×2，实为原书两条（怪物版+模板版，英文原书 p38/p52/p65/p68 实测），
    #   译稿把首条也误标成「（模板）」——写盘后由 fix_ne.py 按内容断言只改首条
    #   （哥布林/大地精/鼠海豚（及海豚），r62 改名模式：id/文件名/标题同步）。
    #   毒剂 Type A~S 标题为英文本体（原书即 Type A 命名，无中文）——§3.3 原样保留。
    {"key": "NE", "prefix": "NE",
     "dir": "文本/Natural Encyclopedia",
     "root": "自然百科全书（未人工校对）",
     "file": "GURPS 4th - Natural Encyclopedia 中文翻译.docx",
     "style_level": {"3": 1, "4": 2, "5": 3},
     "strip_paren_en": True,
     "skip": set(),
     "tables": True,
     "title_fixes": {
        "异界者（Outsiders）：精魄、恶魔、元素与异界生物": "异界者：精魄、恶魔、元素与异界生物",
        "无定形生物（Amorphous Creatures）：软泥、冻浆、黏液、真菌与霉菌": "无定形生物：软泥、冻浆、黏液、真菌与霉菌",
        "魔法恶臭（滤镜）（Reek, Magical (Lens)）*": "魔法恶臭（滤镜）*",
     }},
    # ---------------- 2026-11-03 第七十二轮《蒸汽科技》（3E扩展组尾，真实样式 3/4/5/6 骨架）----------------
    # 源件 文本/《泛统·蒸汽科技》（GURPS Steam-Tech）中文译本.docx（GURPS Classic:
    #   Steam-Tech，Steve Jackson Games 2001，William H. Stoddard 著——3 版底本，
    #   与 4e《蒸汽朋克 1：Steam-Tech》(ZPK，第三十五轮已入库) 完全不是一本书）；
    #   0 图 33 表（1 张 1x1「冒险种子」框 + 32 张数据表），正文约 16 万字。
    # 样式即标题信号：'3'=章 L1 共 12（出版与版权信息/导言/第一~九章/关于 e23）、
    #   '4'=节 L2 共 63、'5'=条目 L3 共 185（发明/装置本体——树叶子）、
    #   '6'=小节共 83（标准型号/特种手杖/机车……**不入树**，写盘后 fix_st.py 转页内
    #   #### —— 都是条目内部的小节，成页只会造出一堆短子页 §3.11.6）。
    # ⚠️ 源 docx 一处真错位（写盘后 fix_st.py 搬移）：H4「标准型号 Standard
    #   Models」「特种手杖 Specialty Sticks」（罗斯莱尔手杖型号）被排进 H2
    #   「武器重量与最低力量」span（raw381-398）——原书它们是「机关手杖与长杖」
    #   条目的内部小节（p25-27，Min ST 一节 p26 插在中间把条目劈开）；docx 自带
    #   目录域页码（手杖 25 / Min ST 26 / 标准配件 28）与内容（容量 N 舱位的
    #   型号表）双证。fix 按「标准型号……」行起整块搬到「机关手杖与长杖」尾部。
    # skip「出版与版权信息」（L1，raw278）：扉页版权/制作人员信息并入封面页
    #   （IST/PSIS 先例），其 span（含书首题词 raw293-294 马克思引文）随前置区
    #   丢弃 → 题词由 fix_st.py 按源文补进「导言」页首转 §3.5 块引用（PSIS 先例：
    #   题词落在被 skip 的 span 里，pull_paras 接不住——r70 已知坑）。
    # end_seq=1898（read_docx **raw 绝对下标**，⚠️ 与 audit_docx 的 ne 序号不同口径）：
    #   「关于 e23 About e23 (Original Back Cover)」L1（raw1898）起整块截断
    #   （§3.8 广告先例；skip 会让其内容并进「终点站」条目，必须用 end_seq）。
    # 标题「中文  TLx 英文名」形态 → tl_title（本轮新增书级选项）：173 条
    #   「防身伞  TL5 Defensible Brolly」→「防身伞（TL5）」，TL 规格照抄源文
    #   （TL5/TL(5+1)/TL(5+N)），英文名按 §3.1.7 丢弃；章标题「第一章　个人武器
    #   1. Personal Weapons」剥不干净（数字开头尾巴 strip_en 接不住）→ title_fixes
    #   显式改「第一章 个人武器」等 10 条；「摘自《年入千镑亦难置装》 From "…"」
    #   （引号+£ 挡住正则）与「如何用 64K 思考 How to Think With 64K」（数字挡住）
    #   同走 title_fixes。
    # 9 对「引文+——署名」（章首题词/条目内引语/皮克万教授语录/广告语）→ fix_st.py
    #   转 §3.5 块引用；载具章 15 个加粗「护甲」统计块标签与 2 个说明块标题
    #   （装置数值项说明/武器数值字段说明）、4 张表题 → fix_st.py 转加粗段落
    #   （§3.11.7 口径）。
    {"key": "ST", "prefix": "ST",
     "dir": "文本",
     "root": "蒸汽科技（未人工校对）",
     "file": "《泛统·蒸汽科技》（GURPS Steam-Tech）中文译本.docx",
     "style_level": {"3": 1, "4": 2, "5": 3},
     "skip": {"出版与版权信息"},
     "tl_title": True,
     "tables": True,
     "end_seq": 1898,
     "title_fixes": {
        "第一章　个人武器 1. Personal Weapons": "第一章 个人武器",
        "第二章　衣物与护甲 2. Clothing and Armor": "第二章 衣物与护甲",
        "第三章　装备 3. Equipment": "第三章 装备",
        "第四章　器械 4. Apparatus": "第四章 器械",
        "第五章　分析机与自动机 5. Analytical Engines and Automata": "第五章 分析机与自动机",
        "第六章　载具 6. Vehicles": "第六章 载具",
        "第七章　重型武器 7. Heavy Weapons": "第七章 重型武器",
        "第八章　药物与化学品 8. Drugs and Chemicals": "第八章 药物与化学品",
        "第九章　生物 9. Living Creatures": "第九章 生物",
        "摘自《年入千镑亦难置装》 From “On the Impossibility of Dressing on £1,000 a Year”": "摘自《年入千镑亦难置装》",
        "如何用 64K 思考 How to Think With 64K": "如何用 64K 思考",
        # 冒险种子条目（5 条）尾巴带冒号/问号/撇号，strip_en 接不住
        "冒险种子：密电  Adventure Seed: Secret Messages": "冒险种子：密电",
        "冒险种子：恐怖秀  Adventure Seed: Horror Show": "冒险种子：恐怖秀",
        "冒险种子：死者复活  Adventure Seed: The Resurrection of the Dead": "冒险种子：死者复活",
        "冒险种子：凋零的玫瑰  Adventure Seed: A Fading Rose": "冒险种子：凋零的玫瑰",
        "冒险种子：把它们带到密苏里去！  Adventure Seed: Take ’Em to Missouri!": "冒险种子：把它们带到密苏里去！",
        "可它们怎么看见？ But How Do They See?": "可它们怎么看见？",
        # 英文名以 É 开头（非 ASCII 字母），_TL_TITLE_RE 尾部组接不住
        "生命冲力蓄能器（EVA）  TL(5+N) Élan Vital Accumulator (EVA)": "生命冲力蓄能器（EVA）（TL(5+N)）",
     }},
    # ---- 2026-11-04 第七十三轮：低科技（4E扩展组尾，杂志组之前）----
    # GURPS Low-Tech（第二版，William H. Stoddard 著）中文译本 docx。
    # · 真实 Heading '3'-'6' 四级骨架（3=章 10 / 4=节 49 / 5=小节 158 / 6=子小节 645），
    #   4 级映射先例 FUR；「导言」样式是 '4' 但须作 L1 → level_overrides 提回。
    # · tl_paren（本轮新选项）：「羊皮纸 (TL2)  Parchment (TL2)」→「羊皮纸（TL2）」、
    #   「沙漏（Sandglass，TL3）」→「沙漏（TL3）」，见 lt_title_norm 注释。
    # · 译者在段间放了 121 个「【原书第N页】」页界标记（PDF 书签骨架书那种）：
    #   19 个带了标题样式 → skip_re 剔；其余 102 个是普通段 → fix_lt.py 删行。
    #   docx 骨架书不写 pages（IA/ST 先例），页界标记一律不入正文。
    # · 20 个 12.5pt 粗体装备小节（串珠/气压计/火炮（弹射器）…）未套样式 →
    #   insert_headings 补进 L4；「可燃混合物」后无正文 → 不成条，fix_lt.py 转加粗段。
    # · 24 个 13pt 粗体表题（盔甲表 ARMOR TABLE 等）不是标题：3 个与紧邻样式标题
    #   全同（人员规模表/三脚架支架表/盾牌表）→ fix_lt.py 删行；21 个 → fix_lt.py
    #   转加粗段（§3.11.7，ST 4 张表题先例）；15 个 11pt「注释」表注标签同转加粗。
    # · 212 条 12pt 粗体武器词条行（「名字（英文）　文化　—　描述」）→ fix_lt.py
    #   名称段转加粗（ST/PW 加粗段先例）。
    # · 章首题词（拉金/琼森/韦斯特…8+ 对「引文+——署名」）→ fix_lt.py 转 §3.5 块引用。
    # · 123 张表：~60 张 1x1/多行单列「边栏」框 → render() 原生 gbox；真数据表 →
    #   管道表（近战 9 列/弓弩 12 列/火炮 13 列/盔甲 7 列/盾 8 列/载具 8-9 列）。
    # · 参考文献（'3' 级，90 条 style'16' 西文书目 + 译者说明）为正文性内容，保留到
    #   文档末尾 → 不设 end_seq；书首扉页/目录占位在首标题前自动丢弃。
    {"key": "LT", "prefix": "LT",
     "dir": "文本",
     "root": "低科技（未人工校对）",
     "file": "GURPS 4e 低科技(中文版).docx",
     "style_level": {"3": 1, "4": 2, "5": 3, "6": 4},
     "tl_paren": True,
     "tables": True,
     "skip_re": [re.compile(r"^【原书第")],
     "level_overrides": {"导言": 1},
     "insert_headings": [
        # 12.5pt 装饰/仪器小节（747-770、954-956）：括注内「英文，TLx」→「（TLx）」
        (747, 4, "串珠（TL0）"), (750, 4, "染色（TL0）"), (752, 4, "刺绣（TL0）"),
        (754, 4, "图案绘画（TL0）"), (756, 4, "流苏、羽毛或毛皮镶边（TL0）"),
        (758, 4, "嵌花（TL0）"), (760, 4, "浮雕（TL0）"), (762, 4, "挂毯编织（TL0）"),
        (764, 4, "鎏金（TL1）"), (766, 4, "金银线织物（TL2）"), (768, 4, "珐琅（TL2）"),
        (770, 4, "蚀刻（TL2）"),
        (954, 4, "气压计（TL4）"), (956, 4, "温度计（TL4）"),
        # 火炮技能熟悉度小节（表段之间，各带一张表）；「弩（CROSSBOW）（敏捷-4）」
        # 括注纯英文 → 剥
        (1621, 4, "火炮（弹射器）（智力-5）"),
        (1623, 4, "炮手（弹射器）（敏捷-4 或其他炮手-4）"),
        (1646, 4, "弩（敏捷-4）"),
        (1673, 4, "投放系统"),
        (1717, 4, "炮手（火箭）（DX-4 或其他炮手-4）"),
     ],
     "end_seq": None,
    },
    # -------------------------------------------------- 2026-11-23 第八十三轮新增
    # 《生物科技》(GURPS Bio-Tech, 4e, 240 页)。docx 的 Heading1-4 与 PDF 字号/书签
    # 层级不一致（同一 Heading3 既可能是节也可能是页内小标题；如「基因工程流程」被
    # 提成 H2、「干细胞」被塞进「生长舱」下）。逐条最终层级由
    # work/r83_入库/level_map.json 覆盖：1-4=成页，0=页内 ####。
    # 页内 #### 是本轮 magtoc_docx 新增的 level_by_raw 通路。
    {
     "key": "BT",
     "prefix": "BT",
     "dir": "文本",
     "root": "生物科技（部分校对）",
     "file": "GURPS 4E - Bio-Tech 中文翻译.docx",
     "style_level": {"Heading1": 1, "Heading2": 2, "Heading3": 3, "Heading4": 4},
     "level_by_raw_file": "work/r83_入库/level_map.json",
     "tl_paren": True,
     # 索引整段不入库（规范 §3.8.1）；原始 seq 下标 = 5318（索引标题）
     "end_seq": 5318,
     "title_fixes": {
        # 章级 H1：源文英文前缀/括注去掉，中文章号原样保留（规范 §3.1.2/§3.1.7）
        "CHAPTER ONE: BIOTECHNOLOGY — 第1章：生物技术（Biotechnology）": "第一章：生物技术",
        "第二章 人类基因工程（CHAPTER TWO: HUMAN GENETIC ENGINEERING）": "第二章 人类基因工程",
        "第三章 人类最好的朋友（Man's Best Friends）": "第三章 人类最好的朋友",
        "第四章 微生物（CHAPTER FOUR: MICROORGANISMS）": "第四章 微生物",
        "第五章 医疗技术（Medical Technology）": "第五章 医疗技术",
        "第六章 药物与纳米（CHAPTER SIX: DRUGS AND NANO）": "第六章 药物与纳米",
        "第七章 生物改造（CHAPTER SEVEN: BIOMODS）": "第七章 生物改造",
        "第八章 角色与社会（CHAPTER EIGHT: CHARACTERS AND SOCIETY）": "第八章 角色与社会",
        "第九章 生物科技设定（CHAPTER NINE: BIOTECH SETTINGS）": "第九章 生物科技设定",
        "引言（Introduction）": "引言",
        "术语表（Glossary）": "术语表",
        "参考书目（Bibliography）": "参考书目",
        # 用户 2026-11-23：原《生物载具》顶层是「大佬」译本（已校对），
        # 全本并入第三章后，在这部分最顶层标题加标记。
        "生物载具（BIOVEHICLES）": "生物载具（已校对）",
        # 中段英文括注（tl_paren 只剥尾部整组）与含 VH/引号/问号的尾部括注
        "创造嵌合体（Create Chimera，VH）": "创造嵌合体（VH）",
        "操纵DNA（Manipulate DNA，VH）": "操纵DNA（VH）",
        "测序DNA（Sequence DNA，VH）": "测序DNA（VH）",
        "法术嫁接（Spellgraft，VH）": "法术嫁接（VH）",
        '"杰基尔/海德"药物（"Jekyll/Hyde" drugs）': '"杰基尔/海德"药物',
        "为何制造超人（Why Make Übermenschen?）": "为何制造超人",
        "巨型黏团！（Giant Blobs!）": "巨型黏团！",
        "兔热病（Rabbit Fever，Tularemia）": "兔热病",
        "E. coli（大肠杆菌，TL7）": "大肠杆菌（TL7）",
        "急救/TL？（First Aid/TL?）": "急救/TL？",
        "你有保险吗？（Do You Have Insurance?）": "你有保险吗？",
        '"吐真剂"（"Truth Serum"，TL6）': '"吐真剂"（TL6）',
        "给药物命名！（Name That Drug!）": "给药物命名！",
        "口服（Oral，药丸）": "口服（药丸）",
        '精神外科（Psychosurgery，"纳米疗法"，TL10）': "精神外科（纳米疗法，TL10）",
        "外科医生（Surgeon）（+55 点）": "外科医生（+55 点）",
        "军医（Military Doctor）（+5 点）": "军医（+5 点）",
        "船医（Ship's Doctor）（+5 点）": "船医（+5 点）",
        "星舰医师（Spaceship's Doctor）（+5 点）": "星舰医师（+5 点）",
        "专科医师（Specialist）（+5 点）": "专科医师（+5 点）",
        "非法身份（Illegal）（+10 点）": "非法身份（+10 点）",
        "医学！（Medicine!）（智力）": "医学！（智力）",
        "马吉德·阿萨德（Majid Asad）中尉": "马吉德·阿萨德中尉",
        "达娜·马特洛（Dana Martello）上尉": "达娜·马特洛上尉",
        "泽克·莫里根（Zeke Morrigan）上尉": "泽克·莫里根上尉",
        "玛拉·奥莫卡格（Mara Omokage）博士": "玛拉·奥莫卡格博士",
        "袁春（Chun Yuan）少尉": "袁春少尉",
        "K-10 (TL10)": "K-10（TL10）",
        # 带引号/问号/冒号或 [P, X] 尾缀的英文括注（tl_paren 接不住）
        '查理·"大C"·马加迪诺（Charlie "Big C" Magaddino）': '查理·"大C"·马加迪诺',
        "还有什么是自然的吗？（Is Anything Natural Any More?）": "还有什么是自然的吗？",
        '移除"不良"特质（Removal of "Undesirable" Traits）': '移除"不良"特质',
        "增强型元特质（Enhancement Meta-Traits）[P, X]": "增强型元特质[P, X]",
        "生物科技元特质（Biotech Meta-Traits）[P, X]": "生物科技元特质[P, X]",
        "尸体腐烂有多快？（How Fast Does a Body Decay?）": "尸体腐烂有多快？",
        "盖亚：行星尺寸的生物（Gaia: Planet-Sized Organisms）": "盖亚：行星尺寸的生物",
     },
    },
    # -------------------------------------------------- 2026-11-24 第八十四轮新增
    # 《超级英雄》(GURPS Supers, 4e, 152 页)。全本 348 条骨架（H1-H4；
    # H5 是页内小标题「特殊增强因子/身为超能力者/注释」等，不成页，由
    # inline_styles 渲染成加粗段）。源件正文每页夹一段「〔原书第N页〕」，
    # drop_para_re 整段丢弃。4 个 1×1 边栏内嵌表（1712/2299/2819/2851）
    # 由 html_tables 保留；2819 的「前12排名」是三张并排 2 列表，整块用
    # raw_blocks 输出 6 列表（通用 gbox 渲会拆成三张竖排表）。
    {
     "key": "CYS",
     "prefix": "CYS",
     "dir": "文本/超英",
     "root": "超级英雄",
     "file": "《GURPS 超级英雄》中文翻译.docx",
     "style_level": {"Heading1": 1, "Heading2": 2, "Heading3": 3, "Heading4": 4},
     "inline_styles": {"Heading5"},
     "html_tables": True,
     # 书级剥英文尾巴：书名/节名多为「中文 English Name」，英文里带逗号、
     # 括号、数字（Advantages, Disadvantages, and Skills / Top 12 Rankings），
     # 通用 strip_en 的字符类接不住，会残留成目录噪声。
     "strip_en_re": r"\s+[A-Za-z][A-Za-z0-9'’\-. ,;:()/&+!?\[\]]{3,}\s*$",
     # 源件把「消耗角色点」做成无正文的 H2（正文全在下一节「在壮举上消耗角色点」），
     # 把后者降为 L3 即可收成节点页；「詹姆斯·H·施米茨，《暗流》」是引文署名，
     # 降为 0 并加粗并入上一页，避免 0 字空页。
     "level_by_raw": {2216: 0, 2518: 3},
     "inline_bold_raw": {2216},
     # 源件把若干 H3 摆到了上一小节之前（第八章「简氏全世界超级人类」在
     # H2「一个或更多假设？」之前、「第一人称超级英雄」在 H2「数量」之前；
     # 第一/二/四/六章另有同类错位）。按 PDF 书签的阅读顺序把整棵子树移到
     # 目标页之后，id 不变；搬完重算 category/node_page 并全表重排 order。
     "relocate_pages": [
         ("阿喀琉斯之踵", "更黑暗的英雄"),
         ("异能修正因子", "怪诞科学"),
         ("通配异能", "模板"),
         ("黑箱之下：多重出场检定", "受信赖的助手"),
         ("配角的通配技能", "导师"),
         ("监视者与对手", "纠缠的关系"),
         ("机械层级", "你看到了吗？"),
         ("简氏全世界超级人类", "一个起源，多个地方"),
         ("第一人称超级英雄", "总人数"),
     ],
     "recompute_categories": True,
     # 边栏表插在上一节正文中间时，表后的段落被收进了边栏页；
     # 按标题把这段「续文」送回它真正所属的主页。
     "append_tail_to": [
         ("阿喀琉斯之踵", "起源"),
         ("盾牌", "外骨骼"),
         # 表后那段仍是「区域分布」正文（PDF p.133）；标记串留在表页，只搬其后文字。
         ("前12排名", "区域分布", "*欧盟的国土面积占世界的3%，人口占世界的7%。"),
     ],
     "split_footnote_paras": True,
     "drop_para_re": r"^〔原书第\d+页〕$",
     # 参考书目最后一页（原书第152页）之后是书末索引/广告，整段不入库。
     "end_seq": 3095,
     "raw_blocks": {
        2819: """为了方便GM，这里列出了基于面积、人口和经济产出的超级英雄百分比。

| 面积 | % | 人口 | % | 经济产出 | % |
| --- | --- | --- | --- | --- | --- |
| 俄罗斯 | 11% | 中国 | 20% | 美国 | 29% |
| 加拿大 | 7% | 印度 | 17% | 日本 | 11% |
| 美国 | 6% | 美国 | 5% | 德国 | 7% |
| 中国 | 6% | 印度尼西亚 | 4% | 英国 | 5% |
| 巴西 | 6% | 巴西 | 3% | 法国 | 5% |
| 澳大利亚 | 5% | 巴基斯坦 | 3% | 中国 | 4% |
| 印度 | 2% | 孟加拉国 | 2% | 意大利 | 4% |
| 阿根廷 | 2% | 俄罗斯 | 2% | 西班牙 | 2% |
| 哈萨克斯坦 | 2% | 尼日利亚 | 2% | 加拿大 | 2% |
| 苏丹 | 2% | 日本 | 2% | 韩国 | 2% |
| 阿尔及利亚 | 2% | 墨西哥 | 2% | 墨西哥 | 2% |
| 刚果 | 2% | 菲律宾 | 1% | 印度 | 2% |
| 其他* | 47% | 其他* | 37% | 其他 | 25% |

*欧盟的国土面积占世界的3%，人口占世界的7%。""",
    },
    },
    # -------------------------------------------------- 2026-11-26 第八十五轮新增
    # 《地城奇幻 18：力量物品》(Dungeon Fantasy 18: Power Items, 4e, 14 页)。
    # 源件标题是「中文（English）」→ tl_paren 剥括注；书首作者/插图/出版社
    # 与「目录」及其两行目录项用 skip/skip_re 剔除。力量物品表是 1 张
    # 21×4 的 Word 表（表头 + 20 数据行，PDF 原书是并排两张 4 列子表、
    # 译者合并为一张），render() 按 4 列原样输出。两条 Perk 条目
    # 「更佳力量物品†⇥1 点」「被动可充施法者物品†⇥1 点」是 Normal 段，
    # bold_para_re 整行加粗，避免被制表符兜底压成普通段。
    {
     "key": "DF18",
     "prefix": "DF18",
     "dir": "文本/GURPS地城奇幻",
     "root": "地城奇幻/18 力量物品（未人工校对）",
     "file": "GURPS地城奇幻 18 - Power Items（精校版）.docx",
     "style_level": {"Heading1": 1, "Heading2": 2, "Heading3": 3},
     "tl_paren": True,
     "skip": {"目录"},
     "skip_re": [re.compile(r"……\s*\d+$"), re.compile(r"^(作者|插图.*|STEVE.*)$")],
     "title_fixes": {
         "给你更多力量！（More Power to You!）": "给你更多力量！",
         "可选规则：详尽成本（Optional Rule: Detailed Costs）": "可选规则：详尽成本",
         "超充？（Supercharging?）": "超充？",
         "只能有一个！（There Can Be Only One!）": "只能有一个！",
         "至死不渝（’Til Death Do Us Part）": "至死不渝",
     },
     "bold_para_re": r"^[^。\s]+†\t\d+ 点$",
    },
    # 《地城奇幻 22：传送门》(Dungeon Fantasy 22: Gates, 4e, 11 页)。
    # 标题「中文 English」同行，默认 strip_en 剥英文；带问号句末的标题
    # 与「关于 GURPS」会被剥残，用 title_fixes 兜住。书末 Warehouse 23
    # 广告从 H2「没冒险可跑？没问题。」起整段不入库（end_seq，raw 下标）。
    {
     "key": "DF22",
     "prefix": "DF22",
     "dir": "文本/GURPS地城奇幻",
     "root": "地城奇幻/22 传送门（未人工校对）",
     "file": "GURPS地城奇幻 22 - Gates（精校版）.docx",
     "style_level": {"Heading1": 1, "Heading2": 2, "Heading3": 3},
     "skip": {"目录"},
     "skip_re": [re.compile(r"^STEVE")],
     "end_seq": 192,
     "title_fixes": {
         "关于 GURPS About GURPS": "关于 GURPS",
         "传送门的“物理” Gate “Physics”": "传送门的“物理”",
         "什么是传送门？ What Are Gates?": "什么是传送门？",
         "为何进去？ Why Go In?": "为何进去？",
     },
    },
    # -------------------------------------------------- 2026-11-28 第八十六轮新增
    # 《地城奇幻 23：扭转》(Dungeon Fantasy 23: Twists, 4e, 11 页)。
    # 源 docx 是按原书版面重建的精校件（双栏/绿框盒/横幅/页眉复刻），样式是
    # 中文 Word 模板的数字 styleId：171=引言横幅(26pt)、3=三篇文章横幅(24pt)、
    # 5=节(13.5pt)、6=小节(11pt)；「辫子中的股线」横幅是 1×1 表不成标题，
    # 用 insert_headings 在其 seq 下标补成 L1（表本身落在前后条目间隙，自动丢弃）。
    # 版权表/目录/目录行都在第一个 span 之前且不映射样式 → 整体自然不入库；
    # 书末 Warehouse 23 广告表 raw 下标 226 → end_seq。
    # 4 个印书框（关于 GURPS 2×2、其他技能加值/炼金师与火绳枪/扮演无知 均 2×1）
    # docx 是「框题行+内容行」的两行表，render 的单列分支会把两行拆成两个框 ——
    # 本轮用 raw_blocks 手写 gbox 直通（r84《超级英雄》先例），不改 render 语义。
    # 引言收尾引文「遇见意外…」错挂在「关于作者」条目尾（原书在引言左栏底），
    # yield_paras 送回引言条目末；5 处引文条转块引用由 r86 脚本后处理。
    {
     "key": "DF23",
     "prefix": "DF23",
     "dir": "文本/GURPS地城奇幻",
     "root": "地城奇幻/23 扭转（未人工校对）",
     "file": "GURPS_Dungeon_Fantasy_23_Twists.docx",
     "style_level": {"171": 1, "3": 1, "5": 2, "6": 3},
     "tl_paren": True,
     "title_fixes": {
         # 「财富相匹配！（Wealth to Match!）」前缀以全角「！」结尾，
         # lt_title_norm 的名字段字符类不含标点 → 接不住，显式改名。
         "财富相匹配！（Wealth to Match!）": "财富相匹配！",
     },
     "insert_headings": [(51, 1, "辫子中的股线")],
     "yield_paras": {"关于作者": [48]},
     "end_seq": 226,
     "raw_blocks": {
         62: "\n".join([
             '<div class="gbox gbox-plain">',
             '<p class="gbox-title">关于 GURPS</p>',
             '<p>Steve Jackson Games 致力于全面支持 GURPS 玩家。可通过电子邮件联系我们：'
             'info@sjgames.com。地址：SJ Games, P.O. Box 18957, Austin, TX 78760。资源包括：</p>',
             '<p>新补充书与冒险。GURPS 持续成长——到 gurps.sjgames.com 看看有什么新东西。</p>',
             '<p>Warehouse 23。我们的在线商店提供 GURPS 印刷品，以及我们的书籍、补充书、冒险、'
             '游玩辅助与支援材料的 PDF……包括仅在 Warehouse 23 独家提供的内容！直接前往 warehouse23.com。</p>',
             '<p>《金字塔》（pyramid.sjgames.com）。十年来，我们的 PDF 杂志《金字塔》收录 GURPS '
             '的新规则与文章，外加无系统地点、冒险等。整套 122 期文库在 Warehouse 23 有售！</p>',
             '<p>互联网。要与我们的员工及同好玩家讨论 GURPS，请访问我们的论坛 forums.sjgames.com。'
             '你也可以在 facebook.com/sjgames 或 twitter.com/sjgames 找到我们。在 Twitter 上带 '
             '#GURPShook 标签分享你简短的战役预告。或浏览该标签，为你的游戏找些点子加进去！'
             '《地城奇幻 23：扭转》的网页是 gurps.sjgames.com/dungeonfantasy23。</p>',
             '<p>商店查找（storefinder.sjgames.com）：发现附近可以购买 GURPS 物品与其他 '
             'Steve Jackson Games 产品的地方。本地商店是玩我们的游戏、结识同好玩家的好地方！</p>',
             '<p>参考书目。参考书目是发掘更多你所爱之物的绝佳资源！我们已将它们加到许多 GURPS '
             '书籍的网页上，并附上链接，帮你为游戏找到下一件完美元素。</p>',
             '<p>勘误。人人都会犯错，包括我们——但我们尽力修正。GURPS 出版物的勘误页见 '
             'sjgames.com/errata/gurps。</p>',
             '<p>本书的规则与数值专为《GURPS 基本集》第四版而设。以 B 开头的页码引用指该书，而非本书。</p>',
             '</div>',
         ]),
         71: "\n".join([
             '<div class="gbox gbox-plain">',
             '<p class="gbox-title">其他技能加值</p>',
             '<p>为了让级别与社会地位在镇外也物有所值，主持人可以在角色以官方身份行事时，把其等级加到'
             '“社交”技能的检定上——以及加到抵抗这类检定的检定上。主持人应当慷慨；最低限度是：'
             '代表英雄所属组织或国度进行谈判的外交，指挥级别低于自己者的领导力，以及动员支持的演讲。'
             '在对抗中，双方都可享受加值：说话时加在技能上，抵抗影响检定时加在意志上。</p>',
             '</div>',
         ]),
         188: "\n".join([
             '<div class="gbox gbox-plain">',
             '<p class="gbox-title">炼金师与火绳枪</p>',
             '<p>认为 TL3-4 的枪械适合“TL 古代”的主持人——或许挥挥手说“炼金炸药”“魔法工程”或'
             '“很酷的种族武器”（传统上是矮人或侏儒的）——可以通过宣布这些只对拥有特定职业或种族模板的'
             '冒险者可用，而非高技术等级优势，来控制获取。这正是拆除者（《金字塔》#3/36: 地城奇幻，'
             '第 4–7 页）与火枪手（《金字塔》#3/36，第 17–21 页）的处理方式。枪本身若为 TL4 及以上'
             '仍更贵，而 TL5 及以上则获取应当需要高技术等级。</p>',
             '</div>',
         ]),
         211: "\n".join([
             '<div class="gbox gbox-plain">',
             '<p class="gbox-title">扮演无知</p>',
             '<p>如果《PC 知识》（基本集第495页）中的建议有哪里适用，那就是奇幻英雄遭遇科技的时候。'
             '玩家最终会推断出，他们的分身面对的是科技而非魔法——这没问题！不可接受的是滥用他们对现代世界、'
             '科幻套路或《高科技》《超科技》中数值的知识。主持人可以用大棒强制执行——给“作弊者”更少的'
             '角色点——但用胡萝卜更有趣：给那些让角色用自己能理解的方式解读一切的玩家更多点数，'
             '即便这让他们处于痛苦的劣势。</p>',
             '</div>',
         ]),
     },
    },
    # 《地城奇幻冒险 4：两页地城》(Dungeon Fantasy Adventure 4: Two-Page Dungeons,
    # 4e, 13 页, Stock #37-0372)。层级要靠 level_by_raw 修：docx 只有 Heading1-3
    # 三个样式，实际逻辑深度 4 层（章 → 冒险 → 节 → 页内小节）；章横幅「第一章
    # (Chapter One)」与冒险标题同为 Heading1，五篇冒险标题用 level_by_raw 降为
    # L2，前置的「关于 GURPS/推荐书目/关于作者」升为 L2 挂根，二章的「安息吧」
    # (Heading3) 是「神庙」唯一子节 → 降为 0（页内 ####），避免单子节套娃
    # （2026-10-03 用户口径）。封面/目录/目录行在首个 span 前自然不入库；
    # [17]「STEVE JACKSON GAMES」是 Heading2 → skip_re；书末广告从 raw 下标
    # 147 起 end_seq。5 张整页地图与 2 幅插图的 docx 图片段落 read_docx 不收，
    # 入库后由 r86 脚本抽 word/media 注入（空叶子警示即地图页，注入后消除）。
    {
     "key": "DFA4",
     "prefix": "DFA4",
     "dir": "文本/GURPS地城奇幻",
     "root": "地城奇幻/冒险4 两页地城（未人工校对）",
     "file": "GURPS_DF_Adventure_4_Two-Page_Dungeons.docx",
     "style_level": {"Heading1": 1, "Heading2": 3, "Heading3": 4},
     "level_by_raw": {34: 2, 47: 2, 50: 2, 53: 2, 73: 2, 89: 2, 105: 2, 123: 2, 80: 0},
     "tl_paren": True,
     "skip_re": [re.compile(r"^STEVE")],
     "end_seq": 147,
    },
]


def para_info(p) -> tuple[bool, float, str]:
    """返回 (是否全粗体, 最大字号, 文本)。"""
    t = p.text.strip()
    runs = [r for r in p.runs if r.text.strip()]
    bold = bool(runs) and all(r.bold for r in runs)
    size = 0.0
    for r in runs:
        if r.font.size:
            size = max(size, float(r.font.size.pt))
    return bold, size, t


def split_title(t: str) -> tuple[str, str]:
    """粗体段落 → (标题, 注记)。

    ⚠️ **不能因为含制表符就当表头排掉**。实测这一类是「条目名⇥点数」：
         `天使血脉 Angel-Blooded⇥15点`、`光明十字军 Crusader of Light⇥10点/级`、
         `亡灵手臂 Undead Arm⇥价格可变`、`强化僵尸 Improved Zombie⇥0点`
       它们**是**标题（各带自己的数据块），一刀切会丢掉 12 条。
       制表符**后面**那截是点数/价格 → 当注记放在正文首行（同 sptoc.py 的做法）。
    """
    parts = t.split("\t")
    title = re.sub(r"[\s\u3000]+", " ", parts[0]).strip()
    note = " ".join(p.strip() for p in parts[1:] if p.strip()).strip()
    return title, note


# ⚠️ 这里曾经有一个 `strip_chapter_dir`（把目录分组名的 `第N章` 去掉）。
#    2026-09-30 加过一天就被用户否掉：「中文不改 …… 怎么把目录的第X章也删了，给我加上」。
#    章号属于中文，`项目规范.md` §3.1.6 写死「中文一个字都不许改」。
#    **不要再加回来。** 目录树里只显示中文短标签是**前端显示**的事
#    （build_site.nav_label，规范 §3.3），与目录名本身无关。


# 标题里要剥掉的「英文原名」。⚠️ 用**要求英文前面有空白**的规则，
# 不要用 `hunternet_toc.strip_english` —— 后者会把紧贴中文的英文也削掉：
#   `超元Perks`   → `超元`（丢了 Perks）
#   `边栏：亡灵手臂Perks Undead Arm Perks` → `边栏：亡灵手臂`（丢了 Perks）
# 这两处 Perks 是 GURPS 术语，得留着。有空格隔开的才确实是原名。
_TRAILING_EN_RE = re.compile(r"\s+[A-Za-z][A-Za-z'’\-. ]{3,}\s*$")


def strip_en(t: str) -> str:
    s = _TRAILING_EN_RE.sub("", t).strip()
    return s or t


# 2026-09-28：剥**紧贴中文**的长英文尾巴（太空机甲SPACE MECHA / 空中驾驶Aerial Operation）。
# ⚠️ 最短 8 个字符：`边栏-新PERK` 的 PERK 是 GURPS 术语（4 字符），不能剥 ——
#    与 magtoc_docx 老注释里「超元Perks」是同一个坑。允许 ： 与空格混在中间
#    （关闭策略：逆转CLOSING STRATEGY： REVERSAL）。
_GLUED_EN_RE = re.compile(r"(?<=[\u4e00-\u9fff）*])[A-Za-z][A-Za-z' \-：:/]{7,}$")


def strip_glued_en(t: str) -> str:
    s = _GLUED_EN_RE.sub("", t).strip()
    s = s.rstrip("*").strip()  # 长效掌握* 之类的特化记号留在正文里，标题不带
    return s or t


# 「中文（English）」括注标题剥尾。第六十五轮《未来历史》《福瑞》的源件标题几乎全是
# 「定义体裁（Defining the Genre）」形态，_TRAILING_EN_RE 只认「空格+英文」尾巴接不住。
# 实现：从尾部逐个剥「平衡括号组（全半角各自配对、允许嵌套）」，组内含拉丁字母才剥、
# 否则停——「扭折（肢体）（齿）（Wrench (Limb) (Teeth)）」剥到「扭折（肢体）（齿）」
# （（齿）是变体名不是注音）；「（译注：…）」「（p. 26）」这类括注不受影响；
# 全剥光（纯英文括注标题）则原样返回。
# ⚠️ 用本选项的书**剥完不要再过 strip_en**：「关于 GURPS（About GURPS）」剥完是
# 「关于 GURPS」，GURPS 是术语（§3.1.4）必须保留；再跑 strip_en 会剥成「关于」，
# 正撞规范 §3.1.7 的反例。这两本书的标题英文全部在括注里，dry-run 已确认无残留。
_PAREN_LATIN_RE = re.compile(r"[A-Za-z]")


def strip_paren_en(t: str) -> str:
    s = t.strip()
    while True:
        i = len(s) - 1
        while i >= 0 and s[i] in " \t\u3000":
            i -= 1
        if i < 0 or s[i] not in "）)":
            break
        open_c = "（" if s[i] == "）" else "("
        depth = 0
        j = i
        while j >= 0:
            if s[j] == s[i]:
                depth += 1
            elif s[j] == open_c:
                depth -= 1
                if depth == 0:
                    break
            j -= 1
        if j < 0:
            break  # 括号不平衡，放弃剥除
        if not _PAREN_LATIN_RE.search(s[j:i + 1]):
            break  # 尾组无英文（如「（齿）」）→ 停
        s = s[:j].rstrip()
        if not s:
            return t
    return s or t


# 「低科技」标题形态专用（2026-11-04 第七十三轮，LT 首用；先例同 tl_title 是书级
# 选项、既有书零漂移）。该书 852 个样式标题里约六成是两种形态：
#   ① 「羊皮纸 (TL2)  Parchment (TL2)」「腹撑器 （TL2）  Belly Brace (TL2)」——
#      半/全角 TL 括注 +「空白+英文尾巴」（尾巴常含括号/逗号/数字，_TRAILING_EN_RE
#      的字符类接不住）
#   ② 「沙漏（Sandglass，TL3）」「帐篷（Tents）」「家用家具（Household Furniture）」——
#      全角括注内为纯英文（可带「，TLx」规格）
# 目标（对齐低科技系列先例「萨珊胡德盔（TL2）」，IA35）：①→「羊皮纸（TL2）」，
# ②→「沙漏（TL3）」/「帐篷」。TL 规格照抄源文不归一；（公元前3,500年起）（一）
# （敏捷-4）这类含中文的括注不动；剥完为空则原样返回。
_LT_TL_PAREN_RE = re.compile(r"[\s\u3000]*[（(](TL[0-9][A-Za-z]?(?:\+[0-9]+)?)[)）]\s*$")
_LT_ASCII_TAIL_RE = re.compile(r"[\s\u3000]{1,}[A-Za-z][A-Za-z0-9 ,.'\u2019\-/()+&;:!?\"*]*$")
# TL 尾规格放开到「TL 起头的任意尾巴」，接住「TL3+1」「TL1 晚期／TL2」「TL2 晚期」
# 这类规格（太阳石/卷轴/册子本/页码/瞄准仪）；名字段仍是纯 ASCII 类字符，
# 「（克苏鲁，TL2）」这种含中文名的括注接不住也不该接。
_LT_EN_TL_INNER_RE = re.compile(
    r"^([A-Za-z0-9][A-Za-z0-9 ,.'\u2019\-/()+&;]*?)[，,;；]\s*(TL.*)$")
_LT_EN_INNER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ,.'\u2019\-/()+&;]*$")


def lt_title_norm(t: str) -> str:
    s = t.strip()
    # 1) 剥「空白 + 纯 ASCII 英文尾巴」（允许括号/逗号/数字/撇号）
    while True:
        m = _LT_ASCII_TAIL_RE.search(s)
        if not m:
            break
        s = s[:m.start()].rstrip()
    # 2) 尾部全角括注：「英文，TLx」→「（TLx）」；纯 TL 括注保留；纯英文剥掉；
    #    含中文（（一）（公元前3,500年起））不动
    m = re.search(r"（([^（）]*)）\s*$", s)
    if m:
        inner = m.group(1)
        mt = _LT_EN_TL_INNER_RE.match(inner)
        if mt:
            s = s[:m.start()].rstrip() + f"（{mt.group(2)}）"
        elif re.fullmatch(r"\s*TL[0-9][A-Za-z]?(?:\+[0-9]+)?[^（）]*\s*", inner):
            pass
        elif _LT_EN_INNER_RE.match(inner):
            s = s[:m.start()].rstrip()
    # 3) 尾部 TL 括注归一（半角→全角、吞前导空白）
    m = _LT_TL_PAREN_RE.search(s)
    if m:
        s = s[:m.start()].rstrip() + f"（{m.group(1)}）"
    return s or t


# 0 号字号粗体段的统计行过滤器（载具灌注专用）：技能的「分类；/默认值：/先决条件：」
# 行也是全粗体，不滤会出一堆假标题。
_B0_STAT_RE = re.compile(r"^(默认值|先决条件|修正：|见)")


def bold0_ok(t: str, cfg: dict) -> bool:
    if "；" in t or t.endswith("。"):
        return False
    if _B0_STAT_RE.match(t):
        return False
    if len(t) > 40:
        return False
    if re.search(r"[A-Za-z]", t):
        return True
    return t in (cfg.get("allow") or ())


def _cell_text(cell) -> str:
    """单元格纯文本：段落按文档序用换行拼接（不碰嵌套表，嵌套表由 recursive 处理）。"""
    from docx.text.paragraph import Paragraph
    parts = []
    for ch in cell._tc.iterchildren():
        if ch.tag.split("}")[-1] == "p":
            parts.append(Paragraph(ch, cell).text.strip())
    return "\n".join(p for p in parts if p)


def _table_rows(tb) -> list[list[str]]:
    return [[_cell_text(c) for c in r.cells] for r in tb.rows]


def _nested_table_count(tb) -> int:
    n = 0
    for row in tb.rows:
        for cell in row.cells:
            for ch in cell._tc.iterchildren():
                if ch.tag.split("}")[-1] == "tbl":
                    n += 1
    return n


def _html_table(rows: list[list[str]]) -> str:
    import html as _html
    rows = [[_html.escape(str(c or "").strip()) for c in r] for r in rows]
    if not rows:
        return ""
    s = ["<table>"]
    for ri, r in enumerate(rows):
        tag = "th" if ri == 0 else "td"
        s.append("<tr>" + "".join(f"<{tag}>{c}</{tag}>" for c in r) + "</tr>")
    s.append("</table>")
    return "\n".join(s)


def _box_obj(tb) -> dict:
    """1×1 边栏框 → {'kind':'box','title':…,'parts':[...]}，保留嵌套表位置。

    第八十四轮《超级英雄》首用：全书 4 个 1×1 框内嵌了表（1712/2299/2819/2851），
    旧 read_docx 用 c.text 取到的只有框内段落，内嵌表整张消失。
    """
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    cell = tb.rows[0].cells[0]
    parts = []
    title = ""
    for ch in cell._tc.iterchildren():
        tag = ch.tag.split("}")[-1]
        if tag == "p":
            p = Paragraph(ch, cell)
            t = p.text.strip()
            if not t:
                continue
            if not title:
                title = t
            else:
                parts.append(("p", t))
        elif tag == "tbl":
            parts.append(("t", _table_rows(Table(ch, cell))))
    return {"kind": "box", "title": title, "parts": parts}


def read_docx(path: Path, html_tables: bool = False) -> list[tuple[str, object, float, bool, str]]:
    """返回 [(kind, obj, size, bold, style)]，kind ∈ {'p','t'}；表格按文档流保序。

    style = Word 段落样式的 styleId（如 '1'/'2'/'a3'）；2026-10-02 起
    《阈值限制魔法》用 pStyle 当标题信号，所以 seq 里必须带上它。

    html_tables=True 时，**含嵌套表的 1×1 边栏框**返回结构化 dict
    （kind 仍为 't'），由 render 输出 gbox + 内嵌 HTML 表；普通表仍返回 rows。
    """
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    d = docx.Document(str(path))
    out = []
    for child in d.element.body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            p = Paragraph(child, d)
            bold, size, t = para_info(p)
            style = p.style.style_id if p.style is not None else ""
            out.append(("p", t, size, bold, style))
        elif tag == "tbl":
            tb = Table(child, d)
            if html_tables and len(tb.rows) == 1 and len(tb.columns) == 1 \
                    and _nested_table_count(tb):
                out.append(("t", _box_obj(tb), 0.0, False, ""))
            else:
                out.append(("t", _table_rows(tb), 0.0, False, ""))
    return out


# 骨架标题里的章号前缀（`第一章 ` / `第 1 章：`）。校验时先剥掉再与源文比 ——
# 源文那段通常只有纯章名（`角色`），而骨架按 `项目规范.md` §3.1 写成了
# `第一章 角色 Characters`（目录里要带章号）。
_CHAP_PREFIX = re.compile(r"^第\s*[一二三四五六七八九十百零\d]{1,3}\s*章[\s：:]*")

# 《阴谋论》源 docx 的译者占位标记（`（占位符3）` / `(占位符3）` 两种括号写法）。
# 2026-10-04 已按用户拍板替换为「光照会」；这里只在**校验时**把源文那一截也换掉，
# 让骨架标题（写的是替换后的词）能对上前缀。见 build_outline 的注释。
_PLACEHOLDER = re.compile(r"[（(]占位符\d*[）)]")

# 《悬疑》源 docx 的译者把译注插在标题中间（「该隐的印记（译注：…）The Mark of Cain」）。
# 只在**校验时**剥掉，不碰源文件。
_TRANSL_NOTE = re.compile(r"[(（]译注[:：][^)）]*[)）]")

# `tl_title` 书级选项用的装备条目标题形态：「中文  TLx 英文名」（蒸汽科技 3e，
# 173/185 条标题都是这个形态）→「中文（TLx）」。TL 规格照抄源文不归一
# （TL5 / TL(5+1) / TL(5+N)），英文名按 §3.1.7 丢弃；未命中该形态的标题
# 照走既有剥英文通路。2026-11-03 第七十二轮加（ST 首用；TL 括注形态先例
# 见低科技「萨珊胡德盔（TL2）」）。
_TL_TITLE_RE = re.compile(
    r"^(.*?)[\s\u3000]+(TL(?:\([0-9A-Za-z+ ]+\)|[0-9]+))(?:[\s\u3000]+[A-Za-z(（].*)?$")


def _norm_title(s: str) -> str:
    """标题校验用的归一：去空白 + 全角标点转半角（同 magtoc 的 _norm）。"""
    s = re.sub(r"[\s\u3000]+", "", s)
    for a, b in (("（", "("), ("）", ")"), ("：", ":"), ("，", ","),
                 ("“", '"'), ("”", '"'), ("！", "!"), ("？", "?"),
                 ("、", ","), ("—", "-"), ("－", "-"), ("‘", "'"), ("’", "'")):
        s = s.replace(a, b)
    return s


def build_outline(book: dict) -> list[dict]:
    """mode:"outline"：人工段号骨架（阴谋论 3 个 docx 专用——它们零粗体/零样式/零字号，
    信号全无，只能像 magtoc.py 那样人工定骨架）。

    outline 每项 = (段号, 层级, 标题)；段号是**非空段落序号（1 基）**——
    与 work/_probe_new4.py / _probe_skel.py 的输出口径一致。
    校验：每段的原文前缀必须与标题吻合（归一后比对前 8 字符），对不上即 die。
    标题按 `项目规范.md` §3.1 写「中文 英文」同行（目录树由 nav_label 只显中文）。
    """
    src = C.ROOT / book.get("dir", "文本/杂志") / book["file"]
    if not src.exists():
        C.die(f"找不到源文件：{src}")
    seq = read_docx(src)
    ne = [i for i, (kind, obj, _sz, _b, _st) in enumerate(seq)
          if kind == "p" and str(obj or "").strip()]

    outline = book.get("outline") or []
    if not outline:
        C.die(f"{book['key']}：mode=outline 但没有 outline 表")
    for n, _lv, title in outline:
        if not (1 <= n <= len(ne)):
            C.die(f"{book['file']}：段号 {n} 越界（非空段共 {len(ne)}）")
        actual = str(seq[ne[n - 1]][1] or "").strip()
        key, want = _norm_title(actual), _norm_title(title)
        # ⚠️ 骨架标题可能**带章号**（`第一章 角色 Characters`），而源文那一段只有
        #    `角色` —— 直接 `want.startswith(key[:8])` 会因为前 8 字里混进「第一章」而失配
        #    （实测报「段 206 对不上」）。所以把章号前缀剥掉再比。
        want2 = _CHAP_PREFIX.sub("", want)
        # ⚠️ 《阴谋论》源 docx 的译者在专名处留了**占位标记**「（占位符3）」，
        #    2026-10-04 已按用户拍板全部替换成「光照会」（见 work/fix_ymq_placeholder.py）。
        #    骨架标题写的是替换后的「光照会」，而**源文件仍是占位符** → 前缀比对必然失配。
        #    这里把源文里的占位符也换掉再比 —— 只影响比对，**不碰源文件**。
        key2 = _PLACEHOLDER.sub("光照会", key)
        # `src_title_strip`：源 docx 的 L1 篇名带**书名前缀**（《悬疑》4 篇篇名都是
        # 「泛统悬疑/泛统推理 gurps mysteries 引言+第一章」式）而骨架想写干净的
        # 中文短章名时，校验前把源文那截前缀剥掉再比（正则在 book 里给）。
        # 只影响比对，条目 title 仍用骨架里写的短名（同 _CHAP_PREFIX 的思路）。
        if book.get("src_title_strip"):
            key3 = book["src_title_strip"].sub("", key)
        else:
            key3 = key
        # 《悬疑》源文标题里译者把「（译注：…）」插在标题中间
        # （「该隐的印记（译注：…）The Mark of Cain」），骨架写的是不带译注的干净标题
        # → 比对前把译注括注也剥掉（只影响比对，**不碰源文件**；与 _PLACEHOLDER 同思路）。
        key4 = _TRANSL_NOTE.sub("", key)

        def _match(k: str, w: str) -> bool:
            return k.startswith(w[:8]) or w.startswith(k[:8])

        if _match(key, want) or _match(key, want2) or _match(key2, want) or _match(key2, want2) \
                or _match(key3, want) or _match(key4, want):
            continue
        # ⚠️ 2026-10-03 试过一版「宽松模式」（`ymq_lenient`：±6 格窗口内找得到就放行）。
        #    实测三个 YMQ outline **全部 98 条都在原位** —— 那个窗口没有任何实际作用，
        #    只会把真错位也悄悄放过，所以**删掉了**，回到严格校验。
        #    当时之所以觉得「整本偏移」，是我拿 `docx.Document.paragraphs` 的序列去比，
        #    而骨架的口径是 `read_docx()` 序列里的非空段落序号 —— 两个序列不同源。
        #    要核对骨架就用 `work/probe_ymq_skeleton.py`（它复用 `read_docx`）。
        C.die(f"{book['file']} 段 {n} 对不上：\n"
              f"    期望标题 {title!r}\n    实际内容 {actual[:60]!r}\n"
                  f"  （源文件改过就把 outline 的段号一起改掉）")

    spans = []
    for idx, (n, lv, title) in enumerate(outline):
        i = ne[n - 1]
        end = ne[outline[idx + 1][0] - 1] if idx + 1 < len(outline) else len(seq)
        spans.append((i, lv, title, "", end))
    # `end_seq`：与 build() 同语义——文档流在此截断（不含）。outline 模式原本
    # 没有这个开关，最后一根 span 的正文会一直吞到文档末尾（第七十轮 MHPU1：
    # 书尾 Warehouse 23 广告会并进「修正」条目）。截断放在校验之后，只影响组装。
    if book.get("end_seq") is not None:
        seq = seq[: book["end_seq"]]
    return _assemble(spans, seq, book)


def _book_level_map(book: dict) -> dict[int, int]:
    """书级 `level_by_raw` / `level_by_raw_file`：按 read_docx 序列下标逐条定级。

    第八十三轮《生物科技》首用：docx 的 Heading1-4 与 PDF 字号/书签层级不一致
    （同一个 Heading3 既可能是节也可能是页内小标题），不能靠样式树直接定级。
    值为 1-4 = 成页层级；0 = 页内 `####`（合并进上一条目正文，不建页）。
    """
    m = book.get("level_by_raw") or {}
    path = book.get("level_by_raw_file")
    if path:
        p = C.ROOT / path
        if not p.exists():
            C.die(f"找不到 level_by_raw_file：{p}")
        m = {int(k): int(v) for k, v in json.loads(p.read_text(encoding="utf-8")).items()}
    return m


def build(book: dict) -> list[dict]:
    if book.get("mode") == "outline":
        return build_outline(book)
    src = C.ROOT / book.get("dir", "文本/杂志") / book["file"]
    if not src.exists():
        C.die(f"找不到源文件：{src}")
    seq = read_docx(src, html_tables=bool(book.get("html_tables")))
    # 绝对 seq 下标 → 原始 Markdown/HTML（第八十四轮《超级英雄》首用：源件把
    # 「前12排名」做成 3 张并排的 2 列表，通用渲染会拆成 3 张竖排表；这里整块直通）。
    for _raw_i, _raw_text in (book.get("raw_blocks") or {}).items():
        seq[int(_raw_i)] = ("raw", _raw_text, 0.0, False, "")

    size_level = book.get("size_level") or SIZE_LEVEL
    bold0 = book.get("bold0")
    style_level = book.get("style_level")
    level_by_raw = _book_level_map(book)
    # 书级「剥英文尾巴」正则（见 CYS 配置）。只剥尾部「空白 + 英文」，前面必须有中文；
    # 剥空则回退原文，避免整条标题被吃掉。
    title_strip_re = re.compile(book["strip_en_re"]) if book.get("strip_en_re") else None

    spans = []
    for i, (kind, obj, size, bold, style) in enumerate(seq):
        if kind != "p":
            continue
        t = str(obj or "").strip()
        if not t:
            continue
        if style_level is not None:
            # Word 样式就是标题信号（阈值限制魔法：a3=篇名挂 L1、1=节、2=小节），
            # 不再看粗体/字号；不在 map 里的样式不成条。
            lv = style_level.get(style)
            if lv is None:
                continue
        else:
            if not bold:
                continue
            lv = size_level.get(round(size, 1))
            if lv is None:
                continue
            if bold0 is not None and round(size, 1) == 0.0 and not bold0_ok(t, bold0):
                continue
        # 逐条定级覆盖（0 = 页内 ####，交给 _assemble 并入上一条目）
        if i in level_by_raw:
            lv = level_by_raw[i]
        if lv < 0:
            continue
        raw, note = split_title(t)
        # ⚠️ 先剥黏连长英文尾巴、再剥「 空格+英文」尾巴：反过来的话
        #    `空中驾驶Aerial Operation` 会先被剥成 `空中驾驶Aerial`，剩下 6 个字符
        #    不足黏连规则的最短 8 字符，尾巴就永远剥不掉了。
        if book.get("strip_glued_en"):
            raw = strip_glued_en(raw)
        if book.get("strip_paren_en"):
            # 「中文（English）」括注形态专用：剥尾后**不再过 strip_en**（见
            # strip_paren_en 注释——「关于 GURPS」会被它误剥成「关于」）。
            title = strip_paren_en(raw)
        elif book.get("tl_paren"):
            # 「低科技」形态：TL 括注归一 + 纯英文括注/长英文尾巴剥离（含 strip_en
            # 接不住的带括号尾巴），见 lt_title_norm 注释。
            title = lt_title_norm(raw)
        elif title_strip_re is not None:
            _stripped = title_strip_re.sub("", raw).strip()
            title = _stripped or raw
        else:
            title = strip_en(raw) if not book.get("keep_en") else raw
        # `title_fixes`：个别标题在采集时显式改名（键=源 docx 段落**原文全串**，
        # 命中后覆盖一切剥英文结果，值=最终干净标题）。strip_paren_en 接不住的
        # 形态专用：① 括注里英文与中文混在同一组「出埃及记（Out of Egypt；逃脱）」——
        # 整组剥会连中文结构标签一起丢；② 中段括注「异界者（Outsiders）：…」不在尾部；
        # ③ 源文误标（NE 智慧种族章怪物版/模板版两条同名，按英文原书 p68 改回首条）。
        # 第七十一轮加（WOH/NE 首用）。
        # `tl_title`：把「中文  TLx 英文名」改写成「中文（TLx）」；再被下面的
        # title_fixes 覆盖（显式映射 > 形态规则 > 通用剥英文）。
        if book.get("tl_title"):
            _m = _TL_TITLE_RE.match(raw)
            if _m:
                title = f"{_m.group(1).rstrip(' \u3000\t')}（{_m.group(2)}）"
        title = (book.get("title_fixes") or {}).get(t, title)
        if title in (book.get("skip") or set()):
            continue
        # `skip_re`：正则黑名单（skip 只认全等）。给《战术射击》剔
        # 「GUNS（手枪）（DX-4 …）」这类武器表的技能熟悉度行 —— 它们是表的前置说明
        # 不是标题，成条只会产出目录噪声（2026-10-10 第三十轮）。
        if any(rx.search(title) for rx in (book.get("skip_re") or [])):
            continue
        # 按标题覆写层级（ZDSG 用：三个组名 L2、其余 L3，与盘上旧布局一致；
        # 是否真对齐由 guard_batch_targets 的孤儿检查兜底）
        ov = book.get("level_overrides") or {}
        if title in ov:
            lv = ov[title]
        spans.append((i, lv, title, note, None))

    # `insert_headings`：源文档里**该成条却没套样式**的段落（Normal 13pt 全粗体的
    # 「绕掩护射击/调整瞄具/未受训的射手」）在这里按 seq 下标手工补进骨架。
    # 项 = (seq 下标, 层级, 标题)；按下标升序插进 spans（stable 归并，同级位置正确）。
    # ⚠️ 只影响骨架与 span 边界，不碰源文件；下标是 `read_docx()` 序列的绝对下标
    #    （含表格元素），与 outline 模式的「非空段序号」**不是**一个口径。
    for (ins_i, ins_lv, ins_title) in sorted(book.get("insert_headings") or []):
        spans.append((ins_i, ins_lv, ins_title, "", None))
    spans.sort(key=lambda s: s[0])

    # `end_seq`：文档流在这里截断（不含）。给《战术射击》剔文末索引页 +
    # e23 广告（索引正文 40+ 段「术语，页码」式条目，与广告段在源 docx 里交错，
    # 无法用标题干净切出 —— 与丧尸两册「索引保留」先例不同，那两册索引有标题）。
    if book.get("end_seq") is not None:
        spans = [s for s in spans if s[0] < book["end_seq"]]
        seq = seq[:book["end_seq"]]

    # `title_override` 的插入放在 `_assemble` 里做（不在这里）——
    # 因为 outline 模式走的是 `build_outline()`，根本不经过这个函数。
    return _assemble(spans, seq, book)


def _assemble(spans: list[tuple[int, int, str, str, int | None]], seq: list,
              book: dict) -> list[dict]:
    """把 (seq下标, 层级, 标题, 注记, 显式终点) 骨架组装成条目；三个通路共用。

    注记 = split_title 拆出的「标题⇥点数」后半截（死灵工具/解放汝魂用），加粗置顶；
    显式终点 = outline 模式给的下一条目起始 seq 下标（bold 模式传 None 按下一条推）。

    `book["pre_heading"]`：**第一个标题之前的段落**（文章导语）归到第一个 L1 条目的正文开头。
    2026-10-04 加，给第二十一轮那 4 篇新杂志用 —— 实测它们的开头都是
    「导语 → 第一个标题」（`3-77` 是 2 段导语后才出现 22pt 的「危险来了，冒险者！」；
    `3-44`/`3-64` 首段就是导语），而 `body = render(seq[i+1:end])` 只取**标题之后**的内容，
    **不处理的话导语会整段丢掉**。
    """
    items: list[dict] = []
    stack: list[tuple[int, str]] = []
    # `title_override`：源文档里**没有篇名**（篇名只在文件名里）时，在骨架最前面插一条 L1。
    # 用它的是《杂志3-77》（22pt「危险来了，冒险者！」是正文小标题，真篇名在文件名里）
    # 与《杂志3-58》（第一段是导语、不是标题）。
    # ⚠️ 放在 `_assemble` 里而不是 `build()` 里：outline 模式走 `build_outline()`，
    #    不经过 `build()` 的粗体分支 —— 放错地方 ZP358 就一条 L1 都出不来（实测踩过）。
    # ⚠️ 构造 span 时 `i` 用 -1、`explicit_end` 用 0：
    #    `render(seq[i+1:0])` = `render(seq[0:0])` = 空 → 这条 L1 的正文开头
    #    正好留给下面 `pre_heading` 接上导语。**不要**用 `i = 0`（会把导语算两遍）。
    if spans and book.get("title_override") and spans[0][1] > 1:
        # 2026-10-09 修：插 5 元组（-1, 1, title, "", 0）——此前插 3 元组会让
        # _assemble 解包炸（ZP358 先例同样受影响，只是当年 outline 首条恰为 L1 走了另一分支）
        spans = [(-1, 1, book["title_override"], "", 0)] + list(spans)
    _drop_re = re.compile(book["drop_para_re"]) if book.get("drop_para_re") else None
    _bold_para_re = (re.compile(book["bold_para_re"])
                     if book.get("bold_para_re") else None)
    _inline_styles = set(book.get("inline_styles") or ())
    # `inline_bold_raw`：少数标题样式是 H4/H5，但语义是正文里的**加粗引文/署名**
    # （《超级英雄》「詹姆斯·H·施米茨，《暗流》」），成页会产出 0 字空页；
    # 与 level_by_raw=0 配合，渲染成 **标题** 而不是页内 ####。
    _inline_bold_raw = set(book.get("inline_bold_raw") or ())
    lead = (render(seq[:spans[0][0]], drop_re=_drop_re,
                   inline_styles=_inline_styles, bold_para_re=_bold_para_re)
            if (spans and book.get("pre_heading")) else "")
    first_item = True
    for idx, (i, lv, title, note, explicit_end) in enumerate(spans):
        if explicit_end is not None:
            end = explicit_end
        else:
            end = spans[idx + 1][0] if idx + 1 < len(spans) else len(seq)
        body = render(seq[i + 1:end], drop_re=_drop_re, gbox_title=title,
                      inline_styles=_inline_styles, bold_para_re=_bold_para_re)
        if book.get("split_footnote_paras"):
            body = split_footnote_paras(body)
        # `title_inline`：源 docx 把**标题和首段正文黏在同一物理段**里（蒸汽朋克的边栏
        # 全部如此：10.5pt 一段 = 「边栏：××　正文……」，全角空格分隔）。outline 的标题
        # 写的是干净标题，而 span 的 body 从 i+1 起 → 黏在标题段里的首段正文会整段丢。
        # 开启后：若标题段文本归一后以条目标题开头，把剥掉标题（与其后分隔空白）的剩余
        # 文字并入 body 开头。标题段是纯标题时剩余为空、零影响；《悬疑》等既有书不开此开关。
        if book.get("title_inline") and i >= 0:
            src_text = re.sub(r"[\s　]+", " ", str(seq[i][1] or "")).strip()
            t_norm = re.sub(r"[\s　]+", " ", title).strip()
            if src_text.startswith(t_norm):
                rest = src_text[len(t_norm):].lstrip("　 ").strip()
                if rest:
                    body = (rest + "\n\n" + body).strip() if body else rest
        # `pull_paras`：docx 排版员把某节的正文段放在了**标题之前**（归进了上一个
        # 条目）时，把这些段从原条目正文里搬进指定条目的开头。键 = 目标题题（须在骨架里），
        # 值 = seq 段落下标列表。实现：从「上一条目的 body」里按段删除、拼到本条目前。
        # 《战术射击》实测两处：「备战状态」的状态术语段（seq 98）落在「其他武器」尾部、
        # 「切换到随身手枪」的换枪段（seq 174）落在「双手拇指击发」尾部（2026-10-10）。
        pull = (book.get("pull_paras") or {}).get(title)
        if pull:
            pulled = []
            for j in pull:
                # 只从**本条目之前**的条目里找（正文按 span 顺序组装，目标段在前面
                # 条目的 body 文本里），按整段匹配后删除。
                mark = re.sub(r"[\s\u3000]+", " ", str(seq[j][1] or "")).strip()
                for prev in items:
                    blocks = prev["body"].split("\n\n")
                    kept = [b for b in blocks if re.sub(r"[\s\u3000]+", " ", b).strip() != mark]
                    if len(kept) < len(blocks):
                        prev["body"] = "\n\n".join(kept)
                        pulled.append(mark)
                        break
            if pulled:
                body = ("\n\n".join(pulled) + "\n\n" + body).strip()
        # `yield_paras`：pull_paras 的反向 —— 源 docx 里**边栏插页打断了节的正文流**。
        # 边栏条目之后继续的正文段（下一个标题之前）会被 span 全部归进边栏条目，而它们
        # 实际属于**上一条目**（节的正文页）。键 = 边栏条目标题，值 = seq 段落下标列表；
        # 实现：从本条目 body 里按段删除，追加到 items[-1]（上一条目）尾部。
        # 《疯狂档案》实测两处：序言「边栏：苏美尔生词」后的胡迪尼故事续（145-154）、
        # 第一章「边栏：现实震」后的正文续（160-162）（2026-10-13 第三十六轮）。
        yield_ = (book.get("yield_paras") or {}).get(title)
        if yield_:
            given = []
            for j in yield_:
                mark = re.sub(r"[\s\u3000]+", " ", str(seq[j][1] or "")).strip()
                blocks = body.split("\n\n")
                kept = [b for b in blocks if re.sub(r"[\s\u3000]+", " ", b).strip() != mark]
                if len(kept) < len(blocks):
                    body = "\n\n".join(kept)
                    given.append(mark)
            if given and items:
                tail = "\n\n".join(given)
                prev_body = items[-1]["body"]
                items[-1]["body"] = (prev_body + "\n\n" + tail).strip() if prev_body else tail
        if note:
            body = f"**{note}**\n\n{body}" if body else f"**{note}**"
        # 页内标题（level_by_raw = 0）：不建条目，把「#### 标题 + 正文」并入上一条目。
        # 第八十三轮《生物科技》首用：PDF 里 10.4pt 的小标题是页内小标题，不是节。
        if lv == 0:
            block = f"**{title}**" if i in _inline_bold_raw else f"#### {title}"
            if body.strip():
                block += "\n\n" + body.strip()
            if items:
                prev = items[-1]["body"].rstrip()
                items[-1]["body"] = (prev + "\n\n" + block).strip() if prev else block
            else:
                lead = (lead.rstrip() + "\n\n" + block).strip() if lead else block
            first_item = False
            continue
        if first_item and lead:
            body = f"{lead}\n\n{body}" if body else lead
        first_item = False
        # ⚠️ 第八十三轮修：`level_by_raw=0` 的页内 #### 不建页，判断「有没有子页」
        #    时必须跳过它们看下一个**成页**层级；否则「DNA测序」(L2) 后面紧跟
        #    页内「PCR仪」，会把 DNA测序 误判为叶子页、写到章目录下，后续 L3
        #    「人类基因组计划/DNA检测程序」也跟着挂到章级。
        _next_lv = next((s[1] for s in spans[idx + 1:] if s[1] > 0), 0)
        has_kids = _next_lv > lv
        while stack and stack[-1][0] >= lv:
            stack.pop()
        parent = stack[-1][1] if stack else None
        if lv == 1 and book.get("drop_l1"):
            # 盘上当年删过 L1（见 ZDSG 配置注释）：跳过这条、**不**进 items，
            # 但 idx 编号保留（否则 ZDSG02 会错位成 ZDSG01，与盘上文件对不上），
            # 也不 push stack —— 子条目直接挂 root，与盘上平铺结构一致。
            continue
        if lv == 1 and title in (book.get("root_pages") or ()):
            # 书前辅文（序言/出版历史）在源件里排在第一章之后，但逻辑上属于
            # 顶层 root，不是章文件夹。用 root_pages 声明，order_hint 排到章前。
            own, node = book["root"], False
        elif lv == 1 and title == book["root"]:
            # ⚠️ 篇名与分类名**同名**时不要再套一层：否则会生成
            #    `杂志3-58 未知节日/未知节日/…` 这种「分类名套分类名」的空壳
            #    （同 2026-10-03 用户报的阈值/新优势「意义不明的子分级」）。
            #    实测《杂志3-58 未知节日》的篇名就是分类名。
            #    挂 root 之后 **stack 也压 root**，子条目才落在 root 下而不是多一层。
            own, node = book["root"], True
        elif lv == 1:
            # ⚠️ 同 magtoc.py：篇名挂成封面的子级，别去抢顶层分类那一页。
            # 2026-10-09：有 folder 时 L1（章名/篇名）直接做 folder 节点页
            # （封面在 root 层由 gen_cover_pages.py 管），否则产生套娃目录。
            if book.get("folder"):
                own, node = f"{book['root']}/{book['folder']}", True
            else:
                own, node = f"{book['root']}/{title}", True
        elif has_kids:
            # parent 可能为 None（drop_l1 跳过 L1 时）→ 组节点自成 root 下的文件夹
            _base = f"{book['root']}/{book['folder']}" if book.get("folder") else book["root"]
            own, node = (f"{parent}/{title}" if parent else f"{_base}/{title}"), True
        else:
            _base = f"{book['root']}/{book['folder']}" if book.get("folder") else book["root"]
            own, node = (parent or _base), False
        # `flatten_single_child`：盘上把「只有一个同名子分级」的套娃层收平了
        # （2026-10-03 用户反馈「只有一个子分级就不要分了」「意义不明的子分级」）。
        # 源文档里篇名就是 `<root>`（如《阈值限制魔法》的篇名），于是所有层级天然多套一层
        # `<root>/<root>/…`。这里把它剥掉，让**生成器的口径与收平后的盘上一致** ——
        # 否则下次 `--write` 会把那个套娃层又造回来（见 `tools/README.md` ㉞）。
        if book.get("flatten_single_child"):
            pre = f"{book['root']}/{book['root']}"
            if own == pre:
                own = book["root"]
            elif own.startswith(pre + "/"):
                own = book["root"] + own[len(pre):]
        items.append({
            "id": f"{book['prefix']}{idx + 1:02d}-{C.safe_filename(title, 'x')[:40]}",
            "title": title, "category": own, "order": idx + 1,
            "body": body, "level": lv, "node_page": node,
        })
        stack.append((lv, own))
    # 跨文件显式排序（同一个顶层分类由**多份 docx** 拼成时用）。
    # 例：《阴谋论》四份 docx 各出一章，`order` 都是各自文件里的 idx+1，
    #     不显式给就会落到「标题字典序」的 tie-break，实测成
    #     「引言 → 第三章 → 第四章 → 第一章 → 第二章」（用户 2026-10-03 报的正是这个观感）。
    hint = book.get("order_hint") or {}
    if hint:
        for it in items:
            if it["level"] == 1 and it["title"] in hint:
                it["order"] = hint[it["title"]]
    # 页级搬家（源件排版错位，按书前目录/PDF 书签纠正阅读顺序）。
    # 例：《超级英雄》第八章「简氏全世界超级人类」被源件放在 H2 之前，
    # 「第一人称超级英雄」被放在「数量」之前；不搬则正文顺序与目录相反。
    # 搬的是整棵子树（页 + 其后的所有子页），插到目标页之后、目标页子页之前；
    # id 保持不动，order 全表重排。搬完可重算 category/node_page，避免手工
    # category 在跨层级搬家后失配（如 L3 页插到 L4 页之后）。
    moves = book.get("relocate_pages") or ()
    if moves:
        for title, after in moves:
            pos = next((n for n, it in enumerate(items) if it["title"] == title), None)
            if pos is None:
                raise SystemExit(f"relocate_pages：找不到页「{title}」")
            end = pos + 1
            while end < len(items) and items[end]["level"] > items[pos]["level"]:
                end += 1
            moved = items[pos:end]
            del items[pos:end]
            tpos = next((n for n, it in enumerate(items) if it["title"] == after), None)
            if tpos is None:
                raise SystemExit(f"relocate_pages：找不到目标页「{after}」（或目标在被搬子树内）")
            items[tpos + 1:tpos + 1] = moved
    # 边栏表把上一节正文截成两半时，表后那段仍属于上一节。
    # 源件里 H3 边栏插在「起源」/「外骨骼」正文中间，表格后紧跟的段落
    # 被 _assemble 收进了边栏页；这里按标题把它送回真正的主页末尾。
    # ⚠️ 必须独立于 relocate_pages：ZPK 只登记了 append_tail_to、没有搬家。
    for entry in book.get("append_tail_to") or ():
        src_title, dst_title = entry[0], entry[1]
        marker = entry[2] if len(entry) > 2 else None
        # 第 4 位 True：标记本身也属于要搬的正文（ZPK「普鲁士」的段落起点）；
        # 缺省 False：标记是分隔符（CYS 的 </div> 或表后脚注），只搬标记之后。
        include_marker = bool(entry[3]) if len(entry) > 3 else False
        # 第 5 位 "prepend"：搬到目标页正文之前（ZPK 的段落是 3.4 的开篇）；
        # 缺省追加到目标页末尾（CYS 的边栏表后正文属于主页末尾）。
        prepend = len(entry) > 4 and entry[4] == "prepend"
        spos = next((n for n, it in enumerate(items) if it["title"] == src_title), None)
        dpos = next((n for n, it in enumerate(items) if it["title"] == dst_title), None)
        if spos is None or dpos is None:
            raise SystemExit(f"append_tail_to：找不到「{src_title}」或「{dst_title}」")
        body = items[spos]["body"]
        if marker:
            cut = body.rfind(marker)
            start = (cut if include_marker else cut + len(marker)) if cut >= 0 else -1
        else:
            cut = body.rfind("</div>")
            start = cut + 6 if cut >= 0 else -1
        tail = body[start:].strip() if start >= 0 else ""
        if not tail:
            raise SystemExit(f"append_tail_to：「{src_title}」的标记后没有可搬的正文")
        items[spos]["body"] = body[:start].rstrip()
        if prepend:
            items[dpos]["body"] = tail + "\n\n" + items[dpos]["body"].lstrip()
        else:
            items[dpos]["body"] = items[dpos]["body"].rstrip() + "\n\n" + tail
    if book.get("recompute_categories"):
        root = book["root"]
        for n, it in enumerate(items):
            lv = it["level"]
            if lv == 1:
                it["category"] = root if it["title"] == root else f"{root}/{it['title']}"
                it["node_page"] = True
                continue
            parent = next((p for p in reversed(items[:n]) if p["level"] < lv), None)
            base = parent["category"] if parent else root
            has_kids = n + 1 < len(items) and items[n + 1]["level"] > lv
            it["category"] = f"{base}/{it['title']}" if has_kids else base
            it["node_page"] = has_kids
    # 搬家后重排 order（CYS 的 9 处 relocate 依赖；不搬的书保持原值）
    if moves:
        for n, it in enumerate(items, 1):
            it["order"] = n
    return items


# H5 是页内小标题（「特殊增强因子」「身为超能力者」「注释」等），不成页；
# 但源文标题带着英文原名，渲染成加粗段前先剥掉英文尾巴。这里的正则比
# strip_en 宽：允许英文里带括号/分号/数字（「速度（超能力；异能天赋1 [5]） Speed (Super; Talent 1 [5])」）。
_INLINE_EN_RE = re.compile(r"\s+[A-Za-z][A-Za-z'’\-. ()/;0-9\[\]]{3,}$")


def strip_inline_en(t: str) -> str:
    s = _INLINE_EN_RE.sub("", t).strip()
    return s or t


def split_footnote_paras(t: str) -> str:
    """把同一段里连排的脚注 [1]…[2]… 拆成独立段落（表格注释常见）。

    只处理**以 [数字] 开头**的段落，避免误伤正文里的引用编号。
    """
    out = []
    for para in t.split("\n\n"):
        s = para.strip()
        if re.match(r"^\[\d+\]", s) and len(re.findall(r"\[\d+\]", s)) > 1:
            s = re.sub(r"(?<!^)(?=\[\d+\])", "\n\n", s)
        out.append(s)
    return "\n\n".join(out)


def _same_title(line: str, title: str) -> bool:
    """边栏框首行与所在页标题是否同一标题（只差英文原名/标点）。"""
    def norm(s: str) -> str:
        s = strip_en(re.sub(r"[\s\u3000]+", " ", s).strip())
        return re.sub(r"[\s\u3000]+", "", s)
    return bool(title) and norm(line) == norm(title)


def _render_box(obj: dict, gbox_title: str | None) -> str:
    import html as _html
    title = re.sub(r"[ \t\u3000]+", " ", str(obj.get("title") or "")).strip()
    out = ['<div class="gbox gbox-plain">']
    if title and not (gbox_title and _same_title(title, gbox_title)):
        out.append(f'<p class="gbox-title">{_html.escape(title)}</p>')
    for kind, val in obj.get("parts") or ():
        if kind == "p":
            t = re.sub(r"[\s\u3000]+", " ", str(val or "")).strip()
            if not t:
                continue
            if t[0] in "•·":
                t = "• " + t.lstrip("•· ").strip()
            out.append(f"<p>{_html.escape(t)}</p>")
        elif kind == "t":
            out.append(_html_table(val))
    out.append("</div>")
    return "\n".join(out)


def render(chunk: list, *, drop_re=None, gbox_title: str | None = None,
           inline_styles=None, bold_para_re=None) -> str:
    """把一段文档流渲染成 Markdown：制表符段落合成表，`•` 行合成列表。

    drop_re：整段丢弃（第八十四轮《超级英雄》的「〔原书第N页〕」页标记）。
    gbox_title：当前页标题；边栏框首行与它同名时不重复输出 gbox-title。
    inline_styles：这些 Word 样式的段落渲染成页内加粗小标题（H5 专用）。
    bold_para_re：单行「名称⇥点数」条目（第八十五轮《地城奇幻 18：力量物品》的
    Perk 行），命中即整行加粗成一个段落——否则会被制表符表的兜底逻辑压成普通段、
    丢掉源件里的粗体语义。
    """
    paras: list[str] = []
    buf: list[str] = []
    inline_styles = set(inline_styles or ())

    def flush() -> None:
        if buf:
            paras.append("\n".join(buf))
            buf.clear()

    i = 0
    while i < len(chunk):
        kind, obj, _sz, _b, _st = chunk[i]
        if kind == "raw":
            flush()
            if str(obj or "").strip():
                paras.append(str(obj).strip())
            i += 1
            continue
        if kind == "t":
            flush()
            if isinstance(obj, dict):
                paras.append(_render_box(obj, gbox_title))
                i += 1
                continue
            raw = [[str(c or "") for c in r] for r in obj]
            raw = [r for r in raw if any(c.strip() for c in r)]
            if raw and max(len(r) for r in raw) == 1:
                # ⚠️ **单列表 = 边栏框（callout）**，不是表：每行是一个方框，
                #    格内换行是方框内的段落。渲染成站内既有约定的 gbox
                #    （`<div class="gbox gbox-plain">` + `<p class="gbox-title">`），
                #    别吐成 `| … | | --- |` —— 那样框内段落会被拍平成一行
                #    （2026-10-06 用户报「内容全挤成一坨」的根因；《丧尸》68 处、
                #    《克苏鲁朋克》3 处，全库只有这两本有 1 列表）。
                for r in raw:
                    lines = [ln.strip() for ln in r[0].split("\n") if ln.strip()]
                    if not lines:
                        continue
                    import html as _html
                    s = '<div class="gbox gbox-plain">\n'
                    keep_title = not (gbox_title and _same_title(lines[0], gbox_title))
                    if keep_title:
                        s += (f'<p class="gbox-title">'
                              f'{_html.escape(re.sub(r"[ \t\u3000]+", " ", lines[0]))}</p>\n')
                    # 首行永远是框题：同名时被 page 标题取代，也不能当正文再吐一遍。
                    for ln in lines[1:]:
                        s += "\n" + _html.escape(re.sub(r"[\s\u3000]+", " ", ln)) + "\n"
                    s += "</div>"
                    paras.append(s)
                i += 1
                continue
            rows = [[re.sub(r"\s+", " ", str(c or "")).strip() for c in r] for r in raw]
            if rows:
                w = max(len(r) for r in rows)
                rows = [r + [""] * (w - len(r)) for r in rows]
                paras.append("| " + " | ".join(rows[0]) + " |\n| "
                             + " | ".join(["---"] * w) + " |\n"
                             + "\n".join("| " + " | ".join(r) + " |" for r in rows[1:]))
            i += 1
            continue
        t = str(obj or "").strip()
        if not t:
            flush()
            i += 1
            continue
        if drop_re and drop_re.match(t):
            i += 1
            continue
        if bold_para_re and bold_para_re.match(t):
            flush()
            paras.append("**" + re.sub(r"[\s\u3000]+", " ", t).strip() + "**")
            i += 1
            continue
        if _st in inline_styles:
            flush()
            paras.append(f"**{strip_inline_en(re.sub(r'[\s\u3000]+', ' ', t))}**")
            i += 1
            continue
        # 连续的「含制表符」段落 → 一张表
        if "\t" in t:
            j = i
            rows = []
            while j < len(chunk) and chunk[j][0] == "p" and "\t" in str(chunk[j][1] or ""):
                cells = [c.strip() for c in str(chunk[j][1]).split("\t")]
                if len(cells) >= 2:
                    rows.append(cells)
                j += 1
            if len(rows) >= 2:
                flush()
                w = max(len(r) for r in rows)
                rows = [r + [""] * (w - len(r)) for r in rows]
                paras.append("| " + " | ".join(rows[0]) + " |\n| "
                             + " | ".join(["---"] * w) + " |\n"
                             + "\n".join("| " + " | ".join(r) + " |" for r in rows[1:]))
                i = j
                continue
        if t[0] in "•·":
            buf.append("- " + t.lstrip("•· ").strip())
            i += 1
            continue
        flush()
        paras.append(re.sub(r"[\s\u3000]+", " ", t))
        i += 1
    flush()
    return "\n\n".join(p for p in paras if p).strip()


def main() -> None:
    ap = argparse.ArgumentParser(description="《4 版杂志》docx 短篇 → content/")
    ap.add_argument("--write", action="store_true", help="写盘")
    ap.add_argument("--force", action="store_true", help="覆盖已存在的条目")
    ap.add_argument("--only", default="", help="只处理指定 key 的书（逗号分隔）")
    args = ap.parse_args()
    _only = {k.strip() for k in args.only.split(",") if k.strip()}

    built = [(book, build(book)) for book in ([b for b in BOOKS if not _only or b["key"] in _only])]


    total = 0
    for book, items in built:
        total += len(items)
        print(f"《{book['root']}》骨架 {len(items)} 条"
              f"（文件夹页 {sum(1 for i in items if i['node_page'])}）")
        for it in items:
            print("    L%d %-34s %-46s len=%d" % (
                it["level"], it["title"][:34], it["category"][:46], len(it["body"])))
        empty = [it["title"] for it in items
                 if not it["body"].strip() and not it["node_page"]]
        if empty:
            print("  ⚠️ 正文为空的叶子：" + "、".join(empty))
        print()

    # 2026-09-28 写盘前护栏（dry-run 也查）：分类枚举 + 孤儿路径（ZSH/ZDSG 两起事故后加）
    gen_paths = []
    for _book, items in built:
        for it in items:
            d = C.CONTENT_DIR.joinpath(*[C.safe_dirname(s) for s in it["category"].split("/")])
            gen_paths.append(C.rel(d / f"{it['id']}.md"))
    C.guard_batch_targets("magtoc_docx", [b["root"] for b, _ in built], gen_paths)

    if not args.write:
        print(f"合计 {total} 条。（未写盘。加 --write 执行）")
        return

    src_map = {b["key"]: C.ROOT / b.get("dir", "文本/杂志") / b["file"] for b in BOOKS}
    created = skipped = 0
    for book, items in built:
        for it in items:
            d = C.CONTENT_DIR.joinpath(*[C.safe_dirname(s) for s in it["category"].split("/")])
            target = d / f"{it['id']}.md"
            if target.exists() and not args.force:
                skipped += 1
                continue
            src = src_map[book["key"]]
            meta = {
                "id": it["id"], "title": it["title"], "title_source": "heading",
                "category": it["category"], "order": it["order"], "tags": [],
                "source": {"file": src.name, "key": C.rel(src)},
                "status": "draft",
            }
            if it["node_page"]:
                meta["node_page"] = True
            body_text = it["body"]
            if it["node_page"] and not body_text.strip():
                # 项目规范 §1.10：空正文的文件夹页写占位句，不写空 body。
                body_text = "（此页无正文。）"
            C.write_text(target, C.dump_front_matter(meta, body_text + "\n"))
            created += 1
    C.print_report("4 版杂志（docx）入库完成", [
        ("写入条目", created), ("已存在跳过", skipped),
        ("分类", "、".join(b["root"] for b in BOOKS)),
        ("下一步", "build_site.py"),
    ])


if __name__ == "__main__":
    main()
