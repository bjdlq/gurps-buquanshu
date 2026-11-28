#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
从 PDF 原位填充正文 —— 按"章"整段读取，再按标题切分归位到各条目

为什么按章读、而不是按条目读：
    同一页上常有多个标题（一节结束、下一节开始），按条目逐页读会把同一页的文字
    重复塞进两个条目。正确做法是把整章读成一条**带标题标记的流**，再按标题切开。

这一版针对《泛统》这类排版做了还原：
    · 三栏阅读顺序（按列带切分，列内自上而下）
    · **八角形边栏框**：用路径多边形做点内测试，精确取出框内文字，
      输出成 <div class="gbox">，样式在 topic.css 里还原成八边形描边
    · **无线表格**：按行/列对齐聚合成 Markdown 表格（原书表格没有框线）
    · 字号区分正文/标题
    · 跨页断开的边栏自动接续

用法：
  $PY tools\\fill_from_pdf.py --list                       # 列出所有章
  $PY tools\\fill_from_pdf.py --chapter "第一章 创建角色" --dry-run
  $PY tools\\fill_from_pdf.py --chapter "第一章 创建角色" --write
  $PY tools\\fill_from_pdf.py --items 角色0301,角色0302 --write   # 按条目 id 精确填充
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

CONTENT_TOP = 18          # 正文区上边界：本套书的大节标题会印在顶部红色色带上（y≈31），不能切掉
CONTENT_BOTTOM = 730      # 正文区下边界（页脚色带之上）
BOX_MIN_W, BOX_MAX_W = 150, 440
BOX_MIN_H = 40

HEAD_SIZE = 11.4          # 字号 >= 此值视为子标题

# 「长度闸门」（第六十六轮，工单 8.0b k）：范例卡的属性行（IQ/DX/Per…）与纯页码行
# 字号也 ≥ head_size（PU7 范例卡是 12.3pt vs head_size=12.0），曾被渲染成
# #### IQ / ### 27 假标题（实测 61 处）。这些是数据行不是标题——命中即降为正文段。
_FAKE_HEAD_RE = re.compile(
    r"^(?:[0-9]{1,3}(?:[-–][0-9]{1,3})?|pp?\.\s*[0-9]{1,3}(?:[-–][0-9]{1,3})?|"
    r"(?:IQ|DX|HT|ST|Will|Per|FP|HP|TL|LC|SM|Move|Speed|Basic Speed|Basic Move))\.?$",
    re.IGNORECASE)


def is_fake_head(text) -> bool:
    t = str(text or "").strip()
    return len(t) <= 12 and bool(_FAKE_HEAD_RE.match(t))

BIG_SIZE = 26.0           # 字号 >= 此值视为**跨栏大标题**，会把页面横向切成上下两段
BODY_SIZE = 10.6          # 正文基准字号（本套书正文 10.56pt），用于判断某段是否被放大
BOX_TITLE_SIZE = 15.0     # 框内 >= 此值视为框标题

ROW_TOL = 4               # 同一行的 y 容差
CELL_GAP = 7              # 同行内超过此间距视为不同单元格（中文字宽，阈值要小）
ROW_MIN_CELLS = 3         # 一行至少这么多格才算表格行
ROW_MAX_W = 110           # 少于 3 格时，行宽超过此值就不当表格行（普通正文整行）
COL_TOL = 12              # 列位置对齐容差
ROW_GAP_MAX = 40          # 相邻两行 y 距超过此值就不再算同一张表

# 密集表格兜底：字号 ≤ TINY_FONT 且"一个块里挤着 ≥ TINY_MIN_PIECES 个短片段"的
# 碎片块达到 TINY_MIN_BLOCKS 个时，整块影印成图片（正文 10pt，表格单元格 5-8pt）
TINY_FONT = 8.6
TINY_MIN_PIECES = 3
TINY_PIECE_LEN = 24
TINY_MIN_BLOCKS = 4
TINY_GROUP_GAP = 26       # 相邻两块 y 距超过此值就分成两张图
TITLE_BOTTOM_FACTOR = 1.95   # 标题视觉底边 ≈ y0 + 字号×此系数（中文字体行框虚高）
COL_COVER_GAP = 2.0       # 投影法：格子 x 区间断开超过此值视为列分隔
PROJ_CELL_GAP = 0.8       # 投影法：行内切格的间距阈值（密集表列距只有 1~6pt）
SPLIT_GAP = 18            # 投影法：并排两半表之间的空隙远大于列距，在此切开
GRID_FILL_RATIO = 0.30    # 投影法：非空格子占比低于此值判定重建失败
ILLUSTRATIONS = False     # 原书整页美术插图与正文无关，默认不提取（--illustrations 打开）
# 块内「非前导」的大字号行要不要也算标题。
#   False（默认，= 历史行为）：只有块**前导**的连续大字号行算标题。
#   True ：块内任意位置的大字号行都算标题。
# ⚠️ 只有 Word 导出的纯单栏版面才需要打开：那种 PDF 会把「上一段的正文」和
#    「下一个条目的标题」并进同一个 block（《魔法》p35 的块 = 「参考气象系下的
#    同名法术。」+「控风术Wind」）。不开的话标题被并进上一条正文，切分时每条
#    都拿到**上一条**的内容（实测 1239 条里 75 条空、其余全部串位）。
# ⚠️ 但对 InDesign 出的书（猎魔人）**必须关着**：那里的正文块中间本来就夹着
#    大字号行，打开会把正文绞碎、章节内容大段错位（实测猎魔人 2 使命的
#    第一章从 28703 字被切到 1854 字）。开关写在施工图里，由 plan 带过来。
SPLIT_TAIL_HEADINGS = False
# 段首缩进信号（施工图里写 para_cont_x 才生效）：
# 《火炮法术》是 WPS 导出，**一行一个 block**，正文段落被拆成一行行独立的块。
# 源文件里段首缩进 x≈102.8、续行左缘 x≈70.8 —— 把「x0 贴左缘」的块并回上一段
# 就能还原段落（内容一个不少，只是不再是「一行一段」）。
PARA_CONT_X: float | None = None
PARA_CONT_TOL = 6.0
BAND_MIN_WORD_W = 55      # 只有这么宽的文字才算"整行正文"，用于认栏位
# 强制单栏（施工图里写 "single_column": true 才生效；别的书不设 = 行为与今天完全一致）。
# 为什么需要：栏位探测是「按词左缘聚类（容差 26，≥3 个成员才算一栏）」，而单栏书里
# **居中的大标题 + 紧挨它的英文原名**会自己聚成一个簇，被误认成"第二栏"——
# 《武术》p2 实测 bands=[90.0, 232.5]（232.5 那簇 = 简介 / 出版历史 / INTRODUCTION）。
# 于是 order_page_items 按 (带, 栏, y) 排序时，**栏 1 的标题全被排到栏 0 的正文后面**，
# 每条内容的开头就落进了上一条里（前两条「GURPS武术/简介」整体串位一格）。
SINGLE_COLUMN = False
# 丢掉「同一个标题在同一页被印了两次」的第二份（施工图里写 "dedupe_dup_headings": true 才生效）。
# 为什么需要：**边栏标题在原书里印两遍**——框外一行页面级的居中 16pt 标题，
# 框内又印一行（框内那行常与英文原名粘在同一块里）。两行**用词常常不同**：
# 实测「创造新流派/创建新流派」「非正规攻击/非正统攻击」「其他多重动作/其他多重操作」
# 「“道”VS“术”/“道”与“术”」，所以判据必须是**近似**而不是全等。
# 不丢的后果有两个（《武术》实测）：
#   ① 正文里标题出现两遍；
#   ② assign_by_anchor 的 `stop` 规则把框内那行当成"下一个标题"，
#      边栏条目拿到自己的标题就停住，**箱内正文全被上一条吞掉**
#      （实测 5 条边栏只剩 10~16 字，而前一条多出整箱文字）。
DEDUPE_DUP_HEADINGS = False
DEDUPE_DUP_GAP = 100.0    # 两条重复标题的 y 容差（实测原书两行相距 ≈44.7pt）
# 「整页影印」的判据（施工图里写 "shots_count_headings": true 才生效）。
# 默认只用**正文块**判「这页有没有文字层」；而封面页往往只有几行 16pt 标题
# （「GURPS 武术 / 翻译版 / 翻译：76 号」），短于 30 字 → 被当成"整页表单/图"影印，
# 还会附上一句错的提示「本节在原书中是整页表格／表单」（《武术》p1 实测）。
# 置 true 时把标题块也算作"这页有文字"，于是这类页保留文字、不再影印。
SHOTS_COUNT_HEADINGS = False
# 「章节边界 cap」用哪些层级的封面页（施工图里写 "cap_depths": [1] 才生效；不写 = 现状）。
# 现状：**任何** node_page（文件夹页）都算章节边界 → 一条正文的 ±1 页容忍被卡死。
# 《武术》实测两个后果（都是「内容挂错条目」）：
#   · p211「比赛类型」的续排正文在 p212，而 p212 是文件夹「伤害和恢复」的首页 →
#     cap 把它压回 p211 → p212 上半页的正文没有正文节接得住 → 全被第四章的**章封面**捞走
#     （MA06-第四章 战斗 正文里混进「宗教比武」「司法决斗」等比武竞赛的内容）；
#   · p41「边栏：作为PC开始学习」的箱内正文在 p42，而 p42 是文件夹「角色模板」的首页 →
#     同样被卡死 → 箱内正文落到了章封面（该边栏只剩 43 字）。
# 置 [1] 表示「只有 category 里含 1 个斜杠的封面页（= 顶层分类/章）才算章节边界」，
# 也就是只认真正的章边界，文件夹级封面页不再封顶。
CAP_DEPTHS: set[int] | None = None
# 封面页（node_page）是否与正文节**同池竞争**（施工图里写 "covers_in_pool": true 才生效）。
# 默认（现状）：封面页被降到第 3 层兜底 —— 只有当没有任何正文节能接住这一页时才轮到它。
# 后果（《武术》实测）：文件夹封面页的首页上如果有**上一节的续排正文**，
# 那一页既被上一节 +1 页容忍够到（但被 cap 卡住）、又轮不到封面页 → 内容掉给**章封面**。
# 置 true 后按「切分点最靠后者得」统一竞争：续排正文归上一节、封面页自己的引言归封面页。
COVERS_IN_POOL = False
# 锚点原文匹配是否**优先认标题块**（施工图里写 "anchor_prefer_heading": true 才生效）。
# 书签标题常是短词（「武器」），而**正文段**里可能恰好含这两个字：p338 边栏「文化碰撞」的
# 箱内正文首句是「武器不是在真空中进化的…」→ 子串命中把「武器」的切分点吸到了边栏正文中间
# → 整段边栏正文被「武器」条目吃掉（实测该边栏只剩标题 50 字）。
# 置 true 后：命中集合里若有 head/big 块，就只在这些块里挑最近的一个。
ANCHOR_PREFER_HEADING = False
# 正文内小标题是否剥掉尾部「（见第N页…）」引用（施工图里写 "strip_ref_paren": true 才生效）。
# 《行星数据记录表》全表小标题都带出页引用（「步骤2：世界类型(见第74-77 页)」），
# 正文里它一行行排下来很吵，且与目录标题（已剥）不一致。只剥**尾部整块括号**。
STRIP_REF_PAREN = False
_REF_PAREN_TAIL = re.compile(r"\s*[（(]\s*见[^（()）]*[)）]\s*$")


def strip_ref_paren(t: str) -> str:
    """剥尾部「（见…页）」整块括号（STRIP_REF_PAREN 打开时用）。"""
    s = str(t or "")
    for _ in range(3):
        s2 = _REF_PAREN_TAIL.sub("", s).strip()
        if s2 == s:
            break
        s = s2
    return s


# ================================================================ 基础几何

def norm(s: str) -> str:
    return re.sub(r"[\s\u3000：:·，,。、；;（）()【】\[\]「」『』!！?？…—\-–~·\"'’“”]+", "", str(s or ""))


def is_noise_span(sp) -> bool:
    """原书用自绘图标字体（GURPSICONS）画优势/等级小标，文本层里是数字噪声。"""
    return "GURPSICONS" in (sp.get("font") or "").upper()


# GURPSICONS 图标数字 ↔ 优势/劣势类型。**正文里也夹着这些图标**：
#   「（如 [2]/[3]）标记」= （如 心理/生理）
#   「物理[1]」这类内联标记
# 直接丢掉会让句子变成「（如 /）标记」「标记为。」——实测基本集 14+ 行整行读不通。
# 所以正文里把图标换成类型名，**标题里仍然丢掉**（标题的类型后缀由 #47 那套逻辑补）。
ICON_TYPE = {"1": "异种", "2": "心理", "3": "生理", "4": "社会", "5": "超自然"}


def icon_label(text: str) -> str:
    t = str(text or "").strip()
    return f"〔{ICON_TYPE[t]}〕" if t in ICON_TYPE else ""


# 出现在中文标题**前面**、但属于标题本体的英文（缩写/品牌名），不能当作译名砍掉。
# 例：「GURPS 动作片」「NBC 套装」「TL 等级」「PC 角色」。
LEADING_EN_KEEP = {
    "GURPS", "NBC", "TL", "PC", "NPC", "GM", "FP", "HP", "ST", "DX", "IQ", "HT",
    "WILL", "PER", "BASIC", "ADVANCED", "PERK", "PERKS", "QUIRK", "QUIRKS",
}


def split_heading_translation(t: str) -> tuple[str, str]:
    """把中英混排的小标题拆成 (中文, 英文)。

    猎魔人这套书（尤其第三本《敌人》）的小标题是「中文 + 英文」黏在一起排的，
    而且英文丢空格（「幽灵GHOSTS」「牵绊TheTiesThatBind」）。
    返回 (中文部分, 英文部分)；没有英文副标题时英文部分为空串。

    ⚠️ 判据同 hunternet_toc.strip_english：只看**最后一个中文字符之后**的尾巴，
       尾巴里还有中文说明英文夹在中文中间（「使用 GURPS 动作片」），不是副标题。
    ⚠️ 尾巴要吞掉紧贴的收尾括号，否则「法学(恶魔) Law (Demonic)」会切出半边括号。
    """
    s = re.sub(r"\s+", " ", str(t or "")).strip()
    # ⚠️ 鸣谢页是「中文职位 + ▌ + 英文人名」：「GURPS系统设计 ▌STEVE JACKSON」。
    #    那截英文**不是译名**，是署名，绝不能按「中英混排标题」剥掉
    #    （实测重灌会把 26 行署名剥成「### GURPS系统设计」）。
    if "▌" in s:
        return s, ""
    # 形态一：**英文在前**（「Mysticism神秘系能力」）。这种砍掉开头的英文串即可。
    # ⚠️ 收紧到"单个英文词"：「GURPS 动作片」「NBC 套装」是两个英文词（含缩写），
    #    属于标题本体，绝不能砍；「Mysticism神秘系能力」只有一个词，才是译名副标题。
    # ⚠️ 常见缩写另设白名单，双保险。
    m_en = re.match(r"^([A-Za-z][A-Za-z'’\-]{3,})\s*([\u4e00-\u9fff][\s\S]*)$", s)
    if m_en and m_en.group(1).upper() not in LEADING_EN_KEEP:
        s = m_en.group(2).strip()
    cjk = [i for i, ch in enumerate(s) if "\u4e00" <= ch <= "\u9fff"]
    if not cjk:
        return s, ""
    cut = cjk[-1] + 1
    while cut < len(s) and s[cut] in ")]）】}」』”'’":
        cut += 1
    tail = s[cut:]
    if not re.search(r"[A-Za-z]", tail):
        return s, ""
    if re.search(r"[\u4e00-\u9fff]", tail):
        return s, ""
    if len(re.findall(r"[A-Za-z]", tail)) < 4:
        return s, ""
    return s[:cut].strip(" 　"), tail.strip(" 　")


def is_english_subtitle(t: str) -> bool:
    """纯英文的副标题行（「战役类型」下面单独一行的 CAMPAIGN TYPES）。

    本站是中文站，这种孤立英文行很碍眼，且会被当成"未对应到条目的标题"。
    判据：不含中日韩字符、且不是纯数字/符号（页脚页码之类另有处理）。
    """
    s = str(t or "").strip()
    if not s or re.search(r"[\u4e00-\u9fff\u3040-\u30ff]", s):
        return False
    return bool(re.search(r"[A-Za-z]", s))


def is_pure_translation_of(head_cn: str, cand: str) -> bool:
    """判断 cand 是不是 head_cn 的英文翻译行（中英混排标题下面紧跟的那一行）。

    例如「幽灵GHOSTS」下面跟一行「GHOSTS」——这行是多余的，要丢掉。
    """
    a = re.sub(r"[^A-Za-z]", "", str(head_cn or "")).lower()
    b = re.sub(r"[^A-Za-z]", "", str(cand or "")).lower()
    if not a or not b:
        return False
    return a == b or (len(b) >= 4 and (a.endswith(b) or b.endswith(a)))


def point_in_poly(x: float, y: float, pts: list) -> bool:
    """射线法判断点是否在多边形内。"""
    n, inside, j = len(pts), False, len(pts) - 1
    for i in range(n):
        xi, yi = pts[i].x, pts[i].y
        xj, yj = pts[j].x, pts[j].y
        if (yi > y) != (yj > y):
            if x < (xj - xi) * (y - yi) / (yj - yi + 1e-9) + xi:
                inside = not inside
        j = i
    return inside


def poly_of(drawing) -> list:
    """从绘图对象取多边形顶点。"""
    pts = []
    for it in drawing.get("items") or []:
        if it[0] == "l":
            for q in (it[1], it[2]):
                if q not in pts:
                    pts.append(q)
        elif it[0] == "c":
            for q in (it[1], it[4]):
                if q not in pts:
                    pts.append(q)
        elif it[0] == "re":
            r = it[1]
            for q in (r.tl, r.tr, r.br, r.bl):
                if q not in pts:
                    pts.append(q)
    return pts


def cluster(values: list[float], tol: float) -> list[list[int]]:
    """把排好序的数值聚成一簇簇，返回每簇的下标。"""
    groups: list[list[int]] = []
    cur: list[int] = []
    last = None
    for i, v in enumerate(values):
        if last is None or v - last <= tol:
            cur.append(i)
        else:
            groups.append(cur)
            cur = [i]
        last = v
    if cur:
        groups.append(cur)
    return groups


# ================================================================ 页内解析

def page_bands(words: list) -> list[float]:
    """由正文词的 x 起点聚类出栏位边界。

    只用"够宽的文字"（整行正文）来认栏：表格单元格很窄，
    若把它们也算进来，表格的每一列都会被误认成一个栏位，
    页面就会被切成七八个假栏，正文顺序全乱。
    """
    wide = [w for w in words if (w[2] - w[0]) >= BAND_MIN_WORD_W and w[4].strip()]
    if len(wide) < 4:
        wide = [w for w in words if w[4].strip()]
    xs = sorted(w[0] for w in wide)
    if not xs:
        return [0.0]
    groups = cluster(xs, 26)
    bands = [xs[g[0]] for g in groups if len(g) >= 3]
    return bands or [xs[0]]


def band_of(x: float, bands: list[float]) -> int:
    idx = 0
    for i, b in enumerate(bands):
        if x >= b - 12:
            idx = i
    return idx


def _edit_dist(a: str, b: str) -> int:
    """两个短串的编辑距离（只用于标题近似判重，串都很短）。"""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1,
                           prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _drop_duplicate_headings(items: list[dict]) -> list[dict]:
    """丢掉「同一页紧挨着印了两次的同一个标题」的第二份（见 DEDUPE_DUP_HEADINGS）。

    判据：同页 + 都是 head + y 相距 ≤ DEDUPE_DUP_GAP + 两串近似
    （去空白后相等，或**编辑距离 ≤ 2 且长度差 ≤ 1**）。
    ⚠️ 必须用编辑距离而不是前缀：原书两行常只差一个字
    （创造/创建、正规/正统），而「边栏：兵击大师」与「边栏：兵击手册和旅行大师」
    前缀一样却是两个**不同的**边栏 —— 编辑距离能把后者排除掉。
    """
    out: list[dict] = []
    for b in items:
        if out:
            p = out[-1]
            if (b["kind"] == "head" and p["kind"] == "head"
                    and int(b.get("page") or 0) == int(p.get("page") or 0)
                    and 0 < b["y"] - p["y"] <= DEDUPE_DUP_GAP):
                ta, tb = norm(p.get("text") or ""), norm(b.get("text") or "")
                if ta and tb and abs(len(ta) - len(tb)) <= 1 \
                        and _edit_dist(ta, tb) <= 2:
                    continue
        out.append(b)
    return out


def detect_boxes(page) -> list[dict]:
    """找出八角边栏框（粗描边、约一栏宽）。"""
    out = []
    for x in page.get_drawings():
        r = x["rect"]
        if x.get("type") not in ("s", "fs"):
            continue
        w = x.get("width") or 0
        if w < 4.5:
            continue
        if not (BOX_MIN_W <= r.width <= BOX_MAX_W) or r.height < BOX_MIN_H:
            continue
        if r.y1 < CONTENT_TOP or r.y0 > CONTENT_BOTTOM:
            continue
        pts = poly_of(x)
        if len(pts) < 4:
            continue
        out.append({"rect": r, "poly": pts, "items": x.get("items")})
    # 去掉被更大框包含的重复框（同一框常被拆成多段描边）
    out.sort(key=lambda b: -(b["rect"].width * b["rect"].height))
    kept: list[dict] = []
    for b in out:
        if any(b["rect"].x0 >= k["rect"].x0 - 3 and b["rect"].x1 <= k["rect"].x1 + 3
               and b["rect"].y0 >= k["rect"].y0 - 3 and b["rect"].y1 <= k["rect"].y1 + 3
               for k in kept):
            continue
        kept.append(b)
    return sorted(kept, key=lambda b: b["rect"].y0)


def detect_tables(words: list, band_x: tuple[float, float]) -> list[dict]:
    """在某个栏带内识别"无线表格"：连续多行、格数一致、列位置对齐。

    注意：**不能用"按左缘聚类出列"的做法**。数值列是右对齐的，各位数字宽度不同，
    左缘会散成好多假列，好好的伤害表会被切成几十列。这里坚持"逐行格数一致 +
    左缘对齐"，它对规整表格（伤害表、负重表、技能花费表、攻击部位表）很稳。
    规则里带空格的密集表（载具表、武器表）识别不了，由 merge_tiny_table_runs()
    整块渲染成图片兜底。
    """
    ws = [w for w in words
          if band_x[0] - 10 <= w[0] < band_x[1] and w[4].strip()]
    if len(ws) < 12:
        return []
    ws.sort(key=lambda w: (round(w[1], 1), w[0]))
    rows = []
    for g in cluster([w[1] for w in ws], ROW_TOL):
        cells_words = sorted((ws[i] for i in g), key=lambda w: w[0])
        cells, cur = [], [cells_words[0]]
        for w in cells_words[1:]:
            if w[0] - cur[-1][2] > CELL_GAP:
                cells.append(cur)
                cur = [w]
            else:
                cur.append(w)
        cells.append(cur)
        text = [("".join(c[4] for c in it).strip(), it[0][0], it[-1][2]) for it in cells]
        rows.append({"y": min(w[1] for w in cells_words), "cells": text,
                     "words": cells_words})

    def is_table_row(r) -> bool:
        n = len(r["cells"])
        if n >= ROW_MIN_CELLS:
            return True
        if n == 2:
            width = r["cells"][-1][2] - r["cells"][0][1]
            return width <= ROW_MAX_W
        return False

    found = []
    consumed: set[int] = set()          # 已并入表区的行（防止表头行被用两次）
    i = 0
    while i < len(rows):
        if not is_table_row(rows[i]):
            i += 1
            continue
        n = len(rows[i]["cells"])
        xs0 = [c[1] for c in rows[i]["cells"]]
        j = i + 1
        while j < len(rows) and is_table_row(rows[j]) and len(rows[j]["cells"]) == n \
                and all(abs(rows[j]["cells"][k][1] - xs0[k]) <= COL_TOL for k in range(n)):
            j += 1
        if j - i >= 3:
            # ---- 表头：紧跟表格上方、列位对得上的那一行 ----
            # 表头行常因为词间空隙太窄被并成**一个** cell（「元素总计TS兵科机动性特征」），
            # 于是 is_table_row() 判它不是表格行、整行漏回正文。这里按首行数据行的
            # 列区间把它重新切格，对得上就并进表区。
            head_row = rows[i - 1] if i > 0 and (i - 1) not in consumed else None
            if head_row is not None:
                span0 = rows[i]["cells"][0][1]
                span1 = rows[i]["cells"][-1][2]
                hx0 = min(w[0] for w in head_row["words"])
                hx1 = max(w[2] for w in head_row["words"])
                too_far = abs(span0 - hx0) > COL_TOL or abs(span1 - hx1) > COL_TOL
                if too_far or head_row["y"] < rows[i]["y"] - 3.0 * BODY_SIZE * 1.6:
                    head_row = None
            if head_row is not None:
                buckets: list[list[str]] = [[] for _ in range(n)]
                for w in sorted(head_row["words"], key=lambda w: w[0]):
                    cx = (w[0] + w[2]) / 2
                    pick = n - 1
                    for t in range(n):
                        if cx <= rows[i]["cells"][t][2] + COL_TOL:
                            pick = t
                            break
                    buckets[pick].append(w[4].strip())
                if all(buckets):
                    # 结构要和 rows[k]["cells"] 一致：一行的各个格是 (文本, x0, x1) 三元组
                    head_cells = [("".join(b), 0.0, 0.0) for b in buckets]
                    block_words = ([w for w in head_row["words"]]
                                   + [w for k2 in range(i, j) for w in rows[k2]["words"]])
                    rows_all = [head_cells] + [rows[k2]["cells"] for k2 in range(i, j)]
                    found.append({
                        "y0": head_row["y"], "y1": rows[j - 1]["y"] + 12,
                        "rows": [[c[0] for c in r] for r in rows_all],
                        "words": block_words,
                        "rect": (min(w[0] for w in block_words), head_row["y"],
                                 max(w[2] for w in block_words), rows[j - 1]["y"] + 12)})
                    consumed.add(i - 1)
                    consumed.update(range(i, j))
                    i = j
                    continue

            block_words = [w for k in range(i, j) for w in rows[k]["words"]]
            found.append({
                "y0": rows[i]["y"], "y1": rows[j - 1]["y"] + 12,
                "rows": [[c[0] for c in rows[k]["cells"]] for k in range(i, j)],
                "words": block_words,
                "rect": (min(w[0] for w in block_words), rows[i]["y"],
                         max(w[2] for w in block_words), rows[j - 1]["y"] + 12)})
            consumed.update(range(i, j))
            i = j
        else:
            i += 1
    return found



def md_table(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [[(c or "").replace("|", "\\|") for c in r] + [""] * (width - len(r))
            for r in rows]
    head = "| " + " | ".join(rows[0]) + " |"
    sep = "| " + " | ".join(["---"] * width) + " |"
    body = ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join([head, sep] + body)


def box_kind(title: str) -> str:
    t = title or ""
    if "知识" in t:
        return "know"
    if "范例" in t:
        return "example"
    if "可选规则" in t:
        return "optional"
    return "plain"


def render_box(title: str, paras: list[str], cont: bool = False) -> str:
    if cont:
        return "\n".join(paras)
    head = (f'<p class="gbox-title">{title}</p>\n' if title else "")
    body = "\n\n".join(paras) if paras else ""
    return (f'\n<div class="gbox gbox-{box_kind(title)}">\n{head}\n{body}\n</div>\n')


def collect_spans(page) -> list[dict]:
    """把页面所有文字 span 拍平，带上字号与位置。

    GURPSICONS 是原书用来自绘小图标的字体（优势/等级标记），
    在文本层里只是一串数字，必须丢掉，否则会出现「360 度视野31」这种噪声。
    """
    out = []
    for blk in page.get_text("dict")["blocks"]:
        if blk.get("type") != 0:
            continue
        for line in blk["lines"]:
            for s in line["spans"]:
                if not s["text"].strip():
                    continue
                if is_noise_span(s):
                    continue
                out.append({"text": s["text"], "size": round(s["size"], 1),
                            "x0": s["bbox"][0], "y0": s["bbox"][1],
                            "x1": s["bbox"][2], "y1": s["bbox"][3],
                            "center": ((s["bbox"][0] + s["bbox"][2]) / 2,
                                       (s["bbox"][1] + s["bbox"][3]) / 2)})
    return out


def group_lines(spans: list[dict]) -> list[dict]:
    """把 span 按 y 聚成行。"""
    if not spans:
        return []
    spans = sorted(spans, key=lambda s: (round(s["y0"], 1), s["x0"]))
    lines = []
    for g in cluster([s["y0"] for s in spans], ROW_TOL):
        grp = sorted((spans[i] for i in g), key=lambda s: s["x0"])
        lines.append({"y": min(s["y0"] for s in grp),
                      "x0": min(s["x0"] for s in grp),
                      "size": max(s["size"] for s in grp),
                      "text": "".join(s["text"] for s in grp).strip()})
    return [l for l in lines if l["text"]]


def lines_to_paras(lines: list[dict]) -> list[str]:
    """按"首行缩进"判断段落边界，把若干行并成段落。"""
    if not lines:
        return []
    left = min(l["x0"] for l in lines)
    paras, buf = [], ""
    for l in lines:
        indented = l["x0"] > left + 5
        if indented and buf:
            paras.append(buf)
            buf = l["text"]
        else:
            buf = (buf + l["text"]) if buf else l["text"]
    if buf:
        paras.append(buf)
    return paras


def parse_box(page, box: dict, page_no: int, spans: list[dict] | None = None) -> dict | None:
    """取出边栏框内的文字：首部大字号行 = 标题，其余按段落合并。

    只用**多边形中心点判定**，不用矩形包含：字号大的标题行，其 bbox 上沿会高过
    框顶三五个点（行高含上伸部），用矩形判定会差之毫厘而漏掉标题，
    漏掉的标题就会掉进正文、和框内内容重复一次。
    """
    spans = spans if spans is not None else collect_spans(page)
    r = box["rect"]
    inner = [s for s in spans
             if r.x0 - 20 <= s["center"][0] <= r.x1 + 20
             and r.y0 - 20 <= s["center"][1] <= r.y1 + 20
             and point_in_poly(*s["center"], box["poly"])]
    lines = group_lines(inner)
    if not lines:
        return None
    title_parts, i = [], 0
    while i < len(lines) and lines[i]["size"] >= BOX_TITLE_SIZE:
        title_parts.append(lines[i]["text"])
        i += 1
    title = "".join(title_parts).strip()
    if not title:
        first = lines[0]["text"]
        title = first if (len(first) <= 12 and not re.search(r"[。，！？；：]$", first)) else ""
        i = 1 if title else 0
    rest = lines[i:]

    # 框内**表格**：框里常常整张表（元素表、名册、经济表…）。
    # 以前这里只做「标题 + 段落合并」，表格被压成一整段文字（实测大规模战斗 p42
    # 「约斯武装部队名册」5×5 的表整张消失）。这里把框内文字当**单栏带**交给
    # detect_tables，命中的行从段落里剔除，表格按 y 插回原位置。
    inner_words = [(s["x0"], s["y0"], s["x1"], s["y1"], s["text"])
                   for s in inner
                   if CONTENT_TOP <= s["y0"] <= CONTENT_BOTTOM]
    tables: list[dict] = []
    if inner_words:
        try:
            tables = detect_tables(inner_words, (r.x0 - 4, r.x1 + 4)) or []
        except Exception:                                  # noqa: BLE001  表格识别不能拖垮整箱
            tables = []

    def _in_table(line_y: float) -> bool:
        return any(t["y0"] - 2 <= line_y <= t["y1"] + 2 for t in tables)

    rest = [l for l in rest if not _in_table(l["y"])]

    # 段落与表格按 y 合并成一个有序列表
    merged: list[tuple[float, str]] = []
    if rest:
        left = min(l["x0"] for l in rest)
        buf, buf_y = "", None
        for l in rest:
            if l["x0"] > left + 5 and buf:
                merged.append((buf_y, buf))
                buf, buf_y = l["text"], l["y"]
            else:
                buf, buf_y = ((buf + l["text"]) if buf else l["text"]), (buf_y if buf else l["y"])
        if buf:
            merged.append((buf_y, buf))
    for t in tables:
        md = md_table(t["rows"])
        if md:
            merged.append((t["y0"], md))
    merged.sort(key=lambda x: x[0])

    return {"kind": "box", "band": -1, "y": r.y0, "page": page_no,
            "title": title, "paras": [text for _y, text in merged],
            "tables": len(tables), "rect": r}


def merge_cross_band_tables(tables: list[dict]) -> list[dict]:
    """把"同一张逻辑表被排到相邻两栏"的情况合回一张（如伤害表左右两半）。"""
    if len(tables) < 2:
        return tables
    used = [False] * len(tables)
    out: list[dict] = []
    for i, t in enumerate(tables):
        if used[i]:
            continue
        group = [t]
        merged = group
        for j in range(i + 1, len(tables)):
            if used[j]:
                continue
            u = tables[j]
            # ⚠️ 判据只能是「表头行 + 列数」。以前拿**首列全部取值**当签名，
            #    跨栏**续排**的表（伤害表左半 ST 1-26 / 右半 ST 27-100）首列
            #    天然不同，于是永远合不上，一张表被拆成两半（实测基本集 p16）。
            if u["rows"][0] != t["rows"][0] or len(u["rows"][0]) != len(t["rows"][0]):
                continue
            a, b = t["y0"], t["y1"]
            c, d = u["y0"], u["y1"]
            if min(b, d) - max(a, c) < 0.5 * min(b - a, d - c):
                continue
            group.append(u)
            used[j] = True
        used[i] = True
        merged = group
        if merged and len(merged) > 1:
            rows = list(merged[0]["rows"])
            for g in merged[1:]:
                rows += g["rows"][1:]
            out.append({"kind": "table", "band": merged[0]["band"], "y": merged[0]["y0"],
                        "page": merged[0]["page"], "rows": rows, "merged": len(merged),
                        "rect": merged[0]["rect"],
                        "rects": [g["rect"] for g in merged]})
        else:
            out.append(t)
    return out


def extract_page_images(doc, page, band_x=None, bands=None, pdf_stem: str = "") -> list[dict]:
    """把页面上够大的插图/表格图导出到 assets/，返回可插入正文的图片项。"""
    out: list[dict] = []
    seen: set = set()
    try:
        infos = page.get_image_info(xrefs=True)
    except Exception:
        return out
    for k, info in enumerate(infos):
        bbox = info.get("bbox")
        xref = info.get("xref")
        if not bbox or not xref or xref in seen:
            continue
        w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
        if w * h < 5000 or w < 40 or h < 40:
            continue
        if bbox[3] < CONTENT_TOP or bbox[1] > CONTENT_BOTTOM:
            continue
        seen.add(xref)
        try:
            raw = doc.extract_image(xref)
        except Exception:
            continue
        blob, ext = raw.get("image"), raw.get("ext") or "png"
        if not blob:
            continue
        ext = "jpg" if ext in ("jpeg", "jp2") else ext
        name = f"p{page.number + 1}-img{k + 1}.{ext}"
        target = C.ASSETS_DIR / pdf_stem / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            target.write_bytes(blob)
        bx = bbox[0]
        out.append({"kind": "image", "band": band_of(bx, bands) if bands else 0,
                    "y": bbox[1], "page": page.number + 1,
                    "ref": f"assets/{pdf_stem}/{name}"})
    return out


def render_segments(segs: list[tuple[str, float]]) -> str:
    """把"段"列表渲染成 markdown。

    原书的特质条目（优势/劣势/技能）是：
        名称行(较大字号) / 英文名(小字号) / 点数(较大字号, 右对齐) / 描述(首行缩进)
    这里把它们还原成「#### 名称（点数）+ 斜体英文名 + 描述段落」，
    否则会连成「360 度视野360° Vision25 点你拥有……」，完全没法读。
    """
    if not segs:
        return ""
    if len(segs) >= 2 and segs[0][1] > segs[1][1] + 0.4:
        name = segs[0][0].strip().rstrip("/").strip()
        rest = list(segs[1:])
        # 列表项的"加粗引导词 + 冒号正文"：「歼灭出售」12pt 加粗，紧跟的
        # 「:PC 以照顾怪物为生…」10.56pt 正文。这行在 PDF 里是同一行两个 span，
        # 建段时因为首段字号偏大被整体当成"名称"。合成一行
        # `**歼灭出售**：PC 以照顾怪物为生…`，否则会渲染成 #### 标题，
        # 把正文首句也顶成标题（实测 P7 六条战役类型全中招）。
        m_colon = re.match(r"^(.*?)[:：]\s*(.+)$", name, re.S)
        if m_colon:
            head, first = m_colon.group(1).strip(), m_colon.group(2).strip()
            body_parts = ([first] if first else []) + [t.strip() for t, _ in rest if t.strip()]
            if head and body_parts:
                return f"**{head}**：" + "\n\n".join(body_parts)
        if rest and re.match(r"^[:：]", rest[0][0].strip()):
            first = rest[0][0].strip().lstrip(":：").strip()
            head = re.sub(r"[:：]\s*$", "", name)
            body_parts = ([first] if first else []) + [t.strip() for t, _ in rest[1:] if t.strip()]
            if not body_parts:
                return f"**{head}**"
            return f"**{head}**：" + "\n\n".join(body_parts)
        if is_fake_head(name):
            # 长度闸门：属性标签/页码行不是标题，降为正文段（PU704 的 #### IQ 事故）
            return "\n\n".join([name] + [t.strip() for t, _ in rest if t.strip()])
        # 原书顺序是「名称 / 英文名 / 点数(右对齐)」，点数多半在第二段
        cost = ""
        for k in range(min(2, len(rest))):
            if re.match(r"^[-\d/+]+(\s*或\s*[-\d]+)?(\s*/\s*[-\d]+)?\s*点$",
                        rest[k][0].strip()):
                cost = rest.pop(k)[0].strip()
                break
        parts = [f"#### {name}" + (f"（{cost}）" if cost else "")]
        for text, _size in rest:
            t = text.strip()
            if not t:
                continue
            ascii_ratio = sum(1 for c in t if ord(c) < 128) / max(1, len(t))
            if ascii_ratio > 0.6 and len(t) <= 48:
                parts.append(f"*{t}*")
            else:
                parts.append(t)
        out = "\n\n".join(parts)
    else:
        out = "\n\n".join(t.strip() for t, _ in segs if t.strip())
        # 列表项的加粗引导词：「歼灭出售:PC 以照顾怪物为生…」里的「歼灭出售」
        # 在原书是 12pt 加粗、正文 10.56pt，两者排在同一行所以在建段时被并成
        # 一段。只有当**本段字号确实比全篇正文大**时才补粗体，避免误伤正文里的
        # 普通冒号句（「以下所有的建议都有一个共同点:世界并不知道…」）。
        if len(segs) == 1 and segs[0][1] > BODY_SIZE + 0.8:
            out = re.sub(r"^([^:：\n]{2,8})[:：](?=\S)", r"**\1**：", out)
    # 点数偶尔会自成一个块，别让它变成小标题
    out = re.sub(r"^####\s*([-\d/+]+(?:\s*或\s*[-\d]+)?(?:\s*/\s*[-\d]+)?\s*点)\s*$",
                 r"**\1**", out, flags=re.M)
    return out


def render_missing_pages(doc, pdf_path, bodies: dict, items: list[dict],
                         has_text_pages: set[int] | None = None,
                         dpi: int = 150) -> list[str]:
    """给抽不出文字的整页条目做"整页影印"兜底。

    本书的人物卡／NPC 记录卡／时间使用表是整页表单（矢量绘制，无文字层、
    也没有可单独取出的内嵌图），只能整页渲染成图片。

    ⚠️ 只在**该页确实没有文字层**时才影印。有些条目自己一段引言都没有
       （标题下面直接就是第一个子条目），它的页码区间看着是空的，其实内容
       已经归给了子条目——按老逻辑会把那几页整页影印一遍，与正文**重复**
       （实测《怪诞》的「技能」P4-6、「技法」P7-9 全被重复影印）。
    """
    stem = Path(pdf_path).stem
    outdir = C.ASSETS_DIR / stem
    outdir.mkdir(parents=True, exist_ok=True)
    done: list[str] = []
    skip = has_text_pages if has_text_pages is not None else set()
    for it in items:
        if len(bodies.get(it["id"], "").strip()) >= 30:
            continue
        a, b = it["pages"]
        if b - a > 2:
            continue
        refs = []
        for p in range(a, b + 1):
            if not (1 <= p <= doc.page_count):
                continue
            if p in skip:
                continue          # 有文字层，内容已归给别的条目，别重复影印
            name = f"p{p}-page.png"
            f = outdir / name
            if not f.exists():
                doc[p - 1].get_pixmap(dpi=dpi).save(str(f))
            refs.append(f"assets/{stem}/{name}")
        if refs:
            bodies[it["id"]] = ("\n\n".join(f"![]({r})" for r in refs)
                                + "\n\n> 本节在原书中是整页表格／表单，已整页影印。\n")
            done.append(it["id"])
    return done


def _in_box(r: tuple, box: tuple) -> bool:
    return box[0] <= r[0] and box[1] <= r[1] and r[2] <= box[2] and r[3] <= box[3]


def _is_table_fragment(b: dict) -> bool:
    """是不是"密集表格被拆散"留下的碎片块。

    特征：字号明显小于正文（表格单元格 5-8pt，正文 10pt），而且一个块里塞着
    很多个极短片段（每个片段就是一个单元格）。
    """
    if b["kind"] != "para" or not b.get("rect"):
        return False
    if b.get("size", 99) > TINY_FONT:
        return False
    pieces = [p.strip() for p in (b.get("text") or "").split("\n\n") if p.strip()]
    if len(pieces) < TINY_MIN_PIECES:
        return False
    return max(len(p) for p in pieces) <= TINY_PIECE_LEN


PAGE_NO_RE = re.compile(r"^[\d\s\-–—/]{1,5}$")


def _is_page_noise(b: dict) -> bool:
    """孤立的小数字，基本是原书页脚的页码（正文里的数值都在表格/边栏里）。"""
    if b["kind"] != "para":
        return False
    t = (b.get("text") or "").strip()
    return bool(PAGE_NO_RE.match(t))


def reconstruct_grid(page, rect: tuple) -> list[list[list[str]]] | None:
    """密集表格网格重建：**用表头行做列种子**，数据格按最大重叠归属。

    前两版失败的原因：
    1. "逐行格数一致 + 左缘对齐"——密集表的单元格是独立文本块、一行里到处缺格，
       格数永远对不齐；
    2. "把所有格子左缘聚类成列"——数值列是**右对齐**的，左缘散成几十个假列；
    3. "把所有格子的 x 覆盖投影找空隙"——文字列的长值会一直延伸到顶到下一列，
       覆盖连成一片，列与列分不开（载具表「ST/HPHnd/S」就是这么黏的）。

    本版思路：**表头一行是完整的**（每一列都有、互不重叠），它天然给出列边界；
    之后每行的格子按"与哪一列重叠最多"归属，空格留白。行内切格用很小的间距
    （列距只有 1~6pt），同一格被拆开的片段会落进同一列再拼回来。
    """
    spans = [s for s in collect_spans(page)
             if rect[0] - 2 <= s["x0"] and s["x1"] <= rect[2] + 2
             and rect[1] - 2 <= s["y0"] and s["y1"] <= rect[3] + 2
             and not is_noise_span(s)]
    if len(spans) < 12:
        return None

    rows: list[dict] = []
    for g in cluster([s["y0"] for s in spans], ROW_TOL):
        ss = sorted((spans[i] for i in g), key=lambda s: s["x0"])
        cells, cur = [], [ss[0]]
        for s in ss[1:]:
            if s["x0"] - cur[-1]["x1"] > PROJ_CELL_GAP:
                cells.append(cur)
                cur = [s]
            else:
                cur.append(s)
        cells.append(cur)
        rows.append({
            "y": min(s["y0"] for s in ss),
            "spans": [(s["text"].strip(), s["x0"], s["x1"]) for s in ss],
            "cells": ["".join(c["text"] for c in it).strip() for it in cells],
            "ivs": [(it[0]["x0"], it[-1]["x1"]) for it in cells],
        })
    rows = [r for r in rows if any(c.strip() for c in r["cells"])]
    if len(rows) < 3:
        return None

    # 列种子来自**表头行**——密集表的表头一行是完整的，每列都有、互不重叠，
    # 它天然给出列边界。取区域内第一行"格数 ≥3"的行当表头（表格都以表头开头）。
    header = next((r for r in rows if len(r["cells"]) >= 3), None)
    if header is None:
        return None
    seeds: list[list[float]] = []
    for text, x0, x1 in sorted(header["spans"], key=lambda s: s[1]):
        if not text:
            continue
        if seeds and x0 <= seeds[-1][1]:
            seeds[-1][1] = max(seeds[-1][1], x1)      # 同一格的相邻片段
        else:
            seeds.append([x0, x1])
    if len(seeds) < 2:
        return None

    def best_col(x0: float, x1: float) -> int:
        best, bestov = 0, -1e9
        for k, (mx0, mx1) in enumerate(seeds):
            ov = min(x1, mx1) - max(x0, mx0)
            if ov > bestov:
                best, bestov = k, ov
        return best

    grid: list[list[str]] = []
    for r in rows:
        picked = [(t, iv) for t, iv in zip(r["cells"], r["ivs"]) if t.strip()]
        if not picked:
            continue
        if len(picked) == 1 and grid:
            # 单格行：多半是上一行某格换行后的续文，并进重叠最大的那格
            k = best_col(*picked[0][1])
            grid[-1][k] = (grid[-1][k] + picked[0][0]).strip()
            continue
        row = [""] * len(seeds)
        for text, (x0, x1) in picked:
            k = best_col(x0, x1)
            row[k] = (row[k] + " " + text).strip() if row[k] else text
        if any(c.strip() for c in row):
            grid.append(row)

    keep = [k for k in range(len(seeds)) if any(g[k] for g in grid)]
    grid = [[g[k] for k in keep] for g in grid]
    if not grid or len(grid[0]) < 2 or len(grid) < 3:
        return None
    filled = sum(1 for g in grid for c in g if c.strip())
    if filled / (len(grid) * len(grid[0])) < GRID_FILL_RATIO:
        return None
    return [grid]


def merge_tiny_table_runs(page, items: list[dict], pno: int, bands: list[float],
                          pdf_stem: str, dpi: int = 300) -> list[dict]:
    """把"密集表格碎片"还原成真正的表格；实在还原不了的才整块影印。

    这类表格的单元格是独立的文本块，而且一行里到处是空格（缺列），
    行列对齐法识别不了，抽出来会变成一条条"每行一个词"，完全不可读。
    优先用 reconstruct_grid() 重建成文字表格（可选中、可搜索）；
    按**垂直分组**逐组处理，而不是把整页框成一张图：一页里常有好几张表，
    中间还夹着插画和正文，整页框进去会把插画和正文重复一遍。
    """
    frag = [b for b in items if _is_table_fragment(b)]
    items = [b for b in items if not _is_page_noise(b)]
    if len(frag) < TINY_MIN_BLOCKS:
        return items

    # 收集要处理的矩形：碎片块 + 已经部分识别出来的规则表
    regions: list[tuple] = [b["rect"] for b in frag]
    tab_items: list[dict] = []
    for b in items:
        if b["kind"] != "table":
            continue
        rr = [b["rect"]] if b.get("rect") else list(b.get("rects") or [])
        if rr:
            regions.extend(rr)
            tab_items.append(b)

    # 按 y 分组
    regions.sort(key=lambda r: r[1])
    groups: list[list[tuple]] = []
    for r in regions:
        if groups and r[1] - max(x[3] for x in groups[-1]) <= TINY_GROUP_GAP:
            groups[-1].append(r)
        else:
            groups.append([r])

    try:
        import pymupdf
    except ImportError:
        return items

    outdir = C.ASSETS_DIR / pdf_stem
    outdir.mkdir(parents=True, exist_ok=True)
    heads = [b for b in items if b["kind"] in ("head", "big") and b.get("rect")]
    drop: set[int] = set()
    extra: list[dict] = []
    for gi, grp in enumerate(groups, 1):
        x0 = min(r[0] for r in grp) - 3
        y0 = min(r[1] for r in grp) - 3
        x1 = max(r[2] for r in grp) + 3
        y1 = max(r[3] for r in grp) + 3
        # 别把紧贴上方的标题切一半进去。不能直接用行框底边：中文字体的行框
        # 上下伸部极大（12pt 标题的框能到 74，而基线才 61.6），按框裁会把表头切掉。
        # 用基线估算：基线 ≈ y0 + 字号×1.8，视觉底边再加一点下伸。
        for h in heads:
            hr = h["rect"]
            if hr[1] - 4 <= y0 <= hr[3] + 6:
                visual_bottom = h["y"] + float(h.get("size", 12)) * TITLE_BOTTOM_FACTOR
                if y0 < visual_bottom:
                    y0 = visual_bottom
        if (x1 - x0) < 80 or (y1 - y0) < 50:
            continue

        grid = reconstruct_grid(page, (x0, y0, x1, y1))
        if grid is not None:
            for g in grid:
                extra.append({"kind": "table", "band": band_of(x0, bands), "y": y0,
                              "page": pno, "rows": g,
                              "rect": (x0, y0, x1, y1), "rebuilt": True})
            drop |= {id(b) for b in frag if _in_box(b["rect"], (x0, y0, x1, y1))}
            for b in tab_items:
                rr = [b["rect"]] if b.get("rect") else list(b.get("rects") or [])
                if rr and all(_in_box(r, (x0, y0, x1, y1)) for r in rr):
                    drop.add(id(b))
            continue

        # 重建失败 → 影印兜底
        name = f"p{pno}-tableregion{gi}.png"
        try:
            page.get_pixmap(clip=pymupdf.Rect(x0, y0, x1, y1), dpi=dpi).save(
                str(outdir / name))
        except Exception:
            continue
        extra.append({"kind": "image", "band": band_of(x0, bands), "y": y0,
                      "page": pno, "ref": f"assets/{pdf_stem}/{name}",
                      "note": "密集表格，整块影印"})
        drop |= {id(b) for b in frag if _in_box(b["rect"], (x0, y0, x1, y1))}
        for b in tab_items:
            rr = [b["rect"]] if b.get("rect") else list(b.get("rects") or [])
            if rr and all(_in_box(r, (x0, y0, x1, y1)) for r in rr):
                drop.add(id(b))

    if not extra:
        return items
    return [b for b in items if id(b) not in drop] + extra


def anchor_bounds(anchor_pts: dict | None, pno: int, items: list[dict]) -> list[float]:
    """书签落点 → 页内分带边界（**只在真正需要时才补**）。

    落点本来是为了救「跨栏大标题被 InDesign 并进正文块、没被识别成 big」的情况：
    这种标题横贯整页，缺了边界，它后面（下半页）的正文会排到它前面去。

    判据：锚文本能在这一页的某个**窄块**（宽度 < 半页）里找到 → 说明标题就在某一栏内，
    栏序（先左栏到底、再中栏、再右栏）本来就能排对，**不要**再插边界。
    只有在「找不到」或「只找到跨栏的宽块」时才补边界。

    ⚠️ 两个实测踩过的点：
      · 比对必须去掉数字：书签锚文本带 GURPSICONS 图标留下的数字（「遮蔽3」），
        页面标题块里没有，不去掉就永远匹配不上，边界被加回来 →
        p72 被横切成「三个标题先出、三段正文后出」，优势列表 O 只剩 2 个标题。
      · 匹配对象要包含 para 块：字母列表条目的标题是 `#### 遮蔽〔生理〕…*Obscure*`
        这种由 render_segments 生成的**段落块**，不是 head 块。
      · 以前不加区分地把所有落点 y 都当分带线 → 三栏页被横切成几条，
        p168 块流变成「力量→敏捷→(第2栏)技术等级→(第3栏)体的TL→智力→体质…」，
        「角色0604-技术等级」正文以「体的TL；」开头（用户报告的原话）。
    """
    rects = [it["rect"] for it in items if it.get("rect")]
    page_w = (max(r[2] for r in rects) - min(r[0] for r in rects)) if rects else 0.0

    def txt(it: dict) -> str:
        return re.sub(r"\d+", "", norm(it.get("text") or it.get("title") or ""))

    out: list[float] = []
    for a in (anchor_pts or {}).get(pno) or ():
        if isinstance(a, (int, float)):        # 兼容老脚本传 [y, ...] 的写法
            a = {"y": float(a), "text": ""}
        y = a.get("y")
        if not isinstance(y, (int, float)) or not (-1e8 < y < 1e8):
            continue
        needle = re.sub(r"\d+", "", norm(a.get("text") or ""))
        narrow_hit = False
        if len(needle) >= 2 and page_w > 0:
            for it in items:
                r = it.get("rect")
                if not r or needle not in txt(it):
                    continue
                if it["kind"] in ("box", "table"):
                    narrow_hit = True           # 锚点在边栏框/表上 → 自包含规则接得住
                    break
                if (r[2] - r[0]) < page_w * 0.75:
                    narrow_hit = True           # 标题就在某一栏内 → 不需要边界
                    break
        if narrow_hit:
            continue
        out.append(float(y))
    return out


def read_pages(doc, pages: list[int], page_meta: dict | None = None,
               anchor_pts: dict | None = None) -> list[dict]:
    """把一叠页读成有序的块流（带内先左栏到底、再中栏、再右栏）。

    page_meta 传入字典时，会按页记下 {pno: {"items": 该页原始块, "bands": 栏边界,
    "bounds": 分带位置}}，供 assign_by_anchor() 用书签精确落点切分。
    anchor_pts 是 {页号: [{"y":…, "text":…}, …]}（书签落点），用来补上没被识别成
    大标题的分带边界 —— **只在该页确实找不到对应标题块时**才补，见下面的注释。
    """
    stream: list[dict] = []
    for pno in pages:
        page = doc[pno - 1]
        spans = collect_spans(page)
        if not [s for s in spans if CONTENT_TOP <= s["y0"] <= CONTENT_BOTTOM]:
            continue

        boxes = detect_boxes(page)
        polys = [(b["poly"], b["rect"]) for b in boxes]

        def in_box(sp) -> bool:
            """中心点落在任一边栏多边形内 —— 与 parse_box 用同一判据，保证不漏不重。"""
            cx, cy = sp["center"]
            for poly, r in polys:
                if r.x0 - 20 <= cx <= r.x1 + 20 and r.y0 - 20 <= cy <= r.y1 + 20 \
                        and point_in_poly(cx, cy, poly):
                    return True
            return False

        body_span_ids = {id(s) for s in spans if in_box(s)}
        free_words = [(s["x0"], s["y0"], s["x1"], s["y1"], s["text"])
                      for s in spans
                      if CONTENT_TOP <= s["y0"] <= CONTENT_BOTTOM
                      and id(s) not in body_span_ids]
        bands = page_bands(free_words)
        if SINGLE_COLUMN:
            # 单栏书：只留最左那条边界，居中大标题不再被当成"另一栏"（见 SINGLE_COLUMN）
            bands = bands[:1]

        items: list[dict] = []

        # ---- 边栏 ----
        for b in boxes:
            parsed = parse_box(page, b, pno, spans)
            if parsed and (parsed["title"] or parsed["paras"] or parsed.get("tables")):
                parsed["band"] = band_of(b["rect"].x0, bands)
                items.append(parsed)

        # ---- 表格（按栏带分别识别，再合并跨栏的同一张表）----
        raw_tables: list[dict] = []
        for i, bx in enumerate(bands):
            nxt = bands[i + 1] if i + 1 < len(bands) else 1e9
            for t in detect_tables(free_words, (bx, nxt)):
                raw_tables.append({"kind": "table", "band": i, "page": pno,
                                   "y": t["y0"], "y0": t["y0"], "y1": t["y1"],
                                   "rows": t["rows"], "rect": t["rect"]})
        table_rects: list[tuple] = []
        for t in merge_cross_band_tables(raw_tables):
            items.append(t)
            for r in t.get("rects") or [t["rect"]]:
                table_rects.append(r)

        # ---- 段落 / 标题 ----
        # 注意：InDesign 常把一个标题和它下面的正文放进同一个 block，
        # 所以要按"行"再切一次：前导的大字号行算标题，其余算正文。
        def in_any_box_rect(sp) -> bool:
            """原始 dict span 的中心点是否落在某边栏多边形内。"""
            cx = (sp["bbox"][0] + sp["bbox"][2]) / 2
            cy = (sp["bbox"][1] + sp["bbox"][3]) / 2
            for poly, r in polys:
                if r.x0 - 20 <= cx <= r.x1 + 20 and r.y0 - 20 <= cy <= r.y1 + 20 \
                        and point_in_poly(cx, cy, poly):
                    return True
            return False

        for blk in page.get_text("dict")["blocks"]:
            if blk.get("type") != 0:
                continue
            blk_spans = [s for l in blk["lines"] for s in l["spans"]
                         if s["text"].strip() and not is_noise_span(s)]
            if not blk_spans:
                continue
            if all(in_any_box_rect(s) for s in blk_spans):
                continue
            blk_spans = [s for s in blk_spans if not in_any_box_rect(s)]
            if not blk_spans:
                continue
            def span_in_table(sp) -> bool:
                cx = (sp["bbox"][0] + sp["bbox"][2]) / 2
                cy = (sp["bbox"][1] + sp["bbox"][3]) / 2
                return any(r[0] - 2 <= cx <= r[2] + 2 and r[1] - 2 <= cy <= r[3] + 2
                           for r in table_rects)

            # 纯标题块（整块都是标题字号）绝不能被表格吞掉：标题行框很高，
            # 中心点常正好压在表格顶边上，一容差之差就会把标题整个丢掉
            is_pure_head = all(round(s["size"], 1) >= HEAD_SIZE for s in blk_spans)
            if not is_pure_head:
                if blk_spans and all(span_in_table(s) for s in blk_spans):
                    continue
                blk_spans = [s for s in blk_spans if not span_in_table(s)]
                if not blk_spans:
                    continue
            if blk["bbox"][1] < CONTENT_TOP or blk["bbox"][1] > CONTENT_BOTTOM:
                continue

            lines = []
            for l in blk["lines"]:
                sps_all = [s for s in l["spans"] if s["text"].strip()]
                sps = [s for s in sps_all if not is_noise_span(s)]
                if not sps:
                    continue
                sizes = [round(s["size"], 1) for s in sps]
                # 同一行里"小字号的那部分"是中文正文，还是只是英文名/点数？
                # 特质条目是「名称(大) + *English*(小)」拼在一行，仍要保留名称结构；
                # 猎魔人的列表项是「引导词(大) + 中文正文(小)」拼在一行，要并成一段。
                small_txt = "".join(s["text"] for s in sps
                                    if round(s["size"], 1) < max(sizes) - 0.4)
                small_is_prose = bool(re.search(r"[\u4e00-\u9fff]", small_txt))
                # body_text：把 GURPSICONS 图标数字换成「〔类型〕」，供**正文**使用；
                # text：原样（图标已丢），供**标题**使用（标题后缀走 #47 的逻辑）。
                body_text = "".join(
                    icon_label(s["text"]) if is_noise_span(s) else s["text"]
                    for s in sps_all).strip()
                lines.append({"text": "".join(s["text"] for s in sps).strip(),
                              "body_text": body_text,
                              "size": max(sizes), "min_size": min(sizes),
                              "small_is_prose": small_is_prose,
                              "x0": l["bbox"][0], "y0": l["bbox"][1],
                              "x1": l["bbox"][2], "y1": l["bbox"][3]})
            if not lines:
                continue
            # 前导的"大字号行"算标题。但**整行都是大字号**才算——本套书的列表项
            # 常把引导词加粗放大（「歼灭出售」12pt）和被引导的正文（10.56pt）
            # 排在同一行里，若只看 max(size) 就会把整行正文误判成标题
            # （实测 P7 的六条战役类型全被渲染成 ### 标题）。
            # 大字号行（整行最小字号 >= HEAD_SIZE）算标题，**不限位置**。
            # ⚠️ 不能只取块**前导**的那几行：Word 导出的版面常把「上一段的正文」
            #    和「下一个条目的标题」并进同一个 block（《魔法》p35 的块 #2 =
            #    「参考气象系下的同名法术。」+「控风术Wind」）。只砍前导的话，
            #    标题会被并进上一条的正文，切分时每条都拿到**上一条**的内容，
            #    自己的正文反而丢给下一条（实测 1239 条里 75 条空、其余串位）。
            #    混合行（引导词大 + 中文正文小）的 min_size 小，不会被误判成标题。
            emitted_cn = ""          # 上一条标题的中文部分，用来识别它下面的英文译行
            para_buf: list[dict] = []
            lead = 0
            while lead < len(lines) and lines[lead]["min_size"] >= HEAD_SIZE:
                lead += 1

            def flush_para() -> None:
                """把累积的正文行合成一个 para 块（原 rest_lines 那套逻辑）。"""
                if not para_buf:
                    return
                rest_lines = list(para_buf)
                para_buf.clear()
                # 段内再切"段"：字号明显偏大的行（特质名称、点数）各成一段，
                # 首行缩进处起新段，其余同一段内直接连（中文不加空格）。
                dom = max({l["size"] for l in rest_lines},
                          key=lambda s: sum(1 for x in rest_lines if x["size"] == s))
                strong_min = dom + 0.8
                left = min(l["x0"] for l in rest_lines)
                segs: list[tuple[str, float]] = []
                buf, bufsize = "", dom
                for l in rest_lines:
                    # 混合字号行要分两种情况：
                    #   · 「名称(大) + 英文名/点数(小)」= 特质条目，仍各成一段，
                    #     交给 render_segments 还原成「#### 名称 + *English*」；
                    #   · 「引导词(大) + 中文正文(小)」= 猎魔人的列表项首行，
                    #     必须并进 buf，否则正文首句会被顶成标题
                    #     （实测 P7 六条战役类型全中招）。
                    if l["size"] >= strong_min and not l["small_is_prose"]:
                        if buf:
                            segs.append((buf, bufsize))
                            buf = ""
                        segs.append((l["body_text"] or l["text"], l["size"]))
                        continue
                    if l["x0"] > left + 5 and buf:
                        segs.append((buf, bufsize))
                        buf = ""
                    buf = (buf + (l["body_text"] or l["text"])) if buf else \
                        (l["body_text"] or l["text"])
                    # 段落字号取段内最大值：混合行（引导词 12pt + 正文 10.56pt）
                    # 被并进 buf 后，若取最后一行的字号会把引导词的字号丢掉，
                    # render_segments 就认不出这是「名称 + 冒号正文」的列表项了。
                    bufsize = max(bufsize, l["size"])
                if buf:
                    segs.append((buf, bufsize))
                text = render_segments(segs)
                if text:
                    items.append({"kind": "para",
                                  "band": band_of(rest_lines[0]["x0"], bands),
                                  "y": rest_lines[0]["y0"], "page": pno, "text": text,
                                  "size": rest_lines[0]["size"],
                                  "rect": (min(l["x0"] for l in rest_lines),
                                           min(l["y0"] for l in rest_lines),
                                           max(l["x1"] for l in rest_lines),
                                           max(l["y1"] for l in rest_lines))})

            for i, l in enumerate(lines):
                # 前导的大字号行**必定**是标题；非前导的看 SPLIT_TAIL_HEADINGS；
                # 属性标签/纯页码行不是标题（长度闸门，PU704 的 ### 27 事故）
                is_head = (l["min_size"] >= HEAD_SIZE
                           and (SPLIT_TAIL_HEADINGS or i < lead)
                           and not is_fake_head(l["text"]))
                if is_head:
                    flush_para()
                    # 纯英文行（CAMPAIGN TYPES 之类）不单独成条目
                    if is_english_subtitle(l["text"]):
                        continue
                    txt = l["text"]
                    # 原书小标题常带尾部页码引用/点数（「受控进化 Controlled Evolution 5 点」
                    # 「发明奇才 Gadgeteer 见pp. B56-57」）——这些尾巴夹在英文之后，
                    # 会让下面的中英剥离判不出来（尾巴里有「点」这个汉字），必须先剥掉。
                    # 整行就是个页码引用时（标题折行，「见p.B49」自成一个块）→ 整条丢掉。
                    txt = C.strip_bookmark_suffix(txt)
                    if not txt.strip():
                        continue
                    # 中英混排的小标题：只留中文（「幽灵GHOSTS」→「幽灵」）。
                    # 英文部分若与中文本身无关（是翻译）就丢掉；若标题就是中英并称
                    # （「使用 GURPS 动作片」）split_heading_translation 会原样返回。
                    cn, en = split_heading_translation(txt)
                    if en:
                        txt = cn
                    # 尾部「（见第N页…）」引用（PDS 全表小标题都带）→ 剥掉
                    if STRIP_REF_PAREN:
                        txt = strip_ref_paren(txt)
                    # 紧跟在中英混排标题后面、内容与英文部分完全相同的**纯英文行**
                    # 也要丢（「幽灵GHOSTS」下面再印一行 GHOSTS）。
                    if emitted_cn and is_pure_translation_of(emitted_cn, txt):
                        continue
                    emitted_cn = txt
                    items.append({"kind": "big" if l["size"] >= BIG_SIZE else "head",
                                  "band": band_of(l["x0"], bands), "y": l["y0"],
                                  "page": pno, "text": txt, "size": l["size"],
                                  "rect": (l["x0"], l["y0"], l["x1"], l["y1"])})
                else:
                    para_buf.append(l)
            flush_para()

        # ---- 插图 ----
        # 原书的整页美术插图与正文无关（用户要求去掉），默认不再提取；
        # 表格影印/整页表单影印在 merge_tiny_table_runs / render_missing_pages 里另行生成。
        if ILLUSTRATIONS:
            items += extract_page_images(doc, page, bands=bands,
                                         pdf_stem=Path(doc.name).stem)

        # ---- 识别不了的密集表格 → 整块影印 ----
        items = merge_tiny_table_runs(page, items, pno, bands, Path(doc.name).stem)

        # ---- 丢掉「同页印了两遍的同一个标题」的第二份（边栏框外/框内各一行）----
        if DEDUPE_DUP_HEADINGS:
            items = _drop_duplicate_headings(items)

        bounds = anchor_bounds(anchor_pts, pno, items)
        if page_meta is not None:
            page_meta[pno] = {"items": list(items), "bands": list(bands),
                              "bounds": bounds}

        items.sort(key=lambda it: (it["band"], it["y"]))
        stream.extend(order_page_items(items, bounds))
    return stream


def order_page_items(items: list[dict], bounds=()) -> list[dict]:
    """页内排序。

    本套书的排版有两层结构，缺一不可：

    1) **跨栏居中大标题把页面横切成"带"**。大标题（战斗轮次、战斗动作…）横贯
       整页，它下面才是正文；正文在带内按"先左栏到底、再中栏、再右栏"读。
       若不做分带，下半页的内容会跑到大标题前面去。
    2) 带内**先栏后行**。带内若按行读，同一行的三栏会被串成一句。

    bounds 是额外的分带位置（书签落点）。有些大标题被 InDesign 并进了正文块，
    没被识别成 big 块，靠书签落点补上边界——否则"战斗动作"这类标题的正文
    会和上一条交错纠缠。
    """
    bigs = [it for it in items if it["kind"] == "big"]
    marks = sorted({round(it["y"], 1) for it in bigs}
                   | {round(float(y), 1) for y in bounds})

    def grp(it: dict) -> int:
        # ⚠️ 必须把块的 y 也 round 到同一位再比：marks 是 round 过的，
        # 而 it["y"] 是原始浮点（如 109.60000000000001）。直接比会出现
        # 「109.60000000000001 > 109.6」这种假阳性，把大标题自己分到下一带，
        # 于是标题排到它下面正文的后面去（P7「战役类型」就是这么错位的）。
        y = round(it["y"], 1)
        n = 0
        for m in marks:
            # ⚠️ 跨栏大标题自己**开启**新的一带（y == 边界也算进入新带）。
            #    以前 y > m 才算，大标题被算进它"终结"的那一带，于是它被排到
            #    同页它上方（上一栏/上一带）的正文**后面**——实测基本集 p15
            #    「次级属性」(y=408.3) 排到第 3 栏 y=279 的「体质(HT)」之前，
            #    导致「次级属性」条目以「### 体质(HT)」开头。
            if y > m or (it["kind"] == "big" and y == m):
                n += 1
            else:
                break
        return n

    for it in items:
        it["_g"] = grp(it)
    return sorted(items, key=lambda it: (it["_g"], it["band"], it["y"]))


# ================================================================ 归位

def stream_item_md(it: dict) -> str:
    """把单个块渲染成 markdown 片段。"""
    if it["kind"] == "box":
        return render_box(it["title"], it["paras"])
    if it["kind"] == "table":
        t = md_table(it["rows"])
        return "\n" + t + "\n" if t else ""
    if it["kind"] == "image":
        return f"\n![]({it['ref']})\n"
    if it["kind"] in ("head", "big"):
        return "\n" + ("#" * (2 if it["kind"] == "big" else 3)) + " " + it["text"] + "\n"
    return "\n" + it["text"] + "\n"


def stream_to_markdown(stream: list[dict]) -> str:
    text = "".join(stream_item_md(it) for it in stream)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def match_item(title: str, items: list[dict]) -> dict | None:
    """把页面上的标题对应到施工图里的条目。"""
    key = norm(title)
    if not key:
        return None
    exact: dict[str, dict] = {}
    for it in items:
        for k in (norm(it["title"]), norm(it["title"])[:10]):
            if k:
                exact.setdefault(k, it)
    hit = exact.get(key) or exact.get(key[:10])
    if hit is not None:
        return hit
    for k, v in exact.items():
        if k and (key.startswith(k) or k.startswith(key)) and abs(len(k) - len(key)) <= 4:
            return v
    # 目录里的译名与页面上印的可能不一致（目录「泛统知识」vs 页面「GURPS 知识」），
    # 退一步用尾部若干字匹配
    for k, v in exact.items():
        if len(k) >= 6 and len(key) >= 6 and k[-6:] == key[-6:]:
            return v
    return None


def anchor_cut(stream_index: dict, page_meta: dict, a: dict) -> int | None:
    """把书签落点换算成"该条目在块流里的起始下标"。

    三级策略，从可靠到兜底：

    1) **锚点原文匹配**。书签的命名目标里带着 InDesign 里被链接的实际文本
       （如「优势列表 K」的锚文本是「快感缺失」），在落点所在页按阅读顺序
       找含这段文字的第一个块，切在它前面。这是最准的依据。
    2) **吸附最近的实块**。找不到原文时，把切分点吸到落点附近最近的块上，
       比按坐标凭空插一刀更贴合段落边界。
    3) 落点附近没有任何块 → 无法切分，返回 None，由调用方退回标题匹配。

    注意别用 x 算栏位：书签的 x 指向文本框左缘，而本书有大量跨栏居中的大标题
    （战斗轮次、战斗动作…），x0 落在中栏，直接算会让切分点跳到下一栏、
    把本条目的正文整段丢掉。
    """
    pm = page_meta.get(a["page"])
    if not pm:
        return None
    ordered = order_page_items(pm["items"], pm.get("bounds") or ())

    # 章封面页的合成锚点：直接切在该页第一个块之前
    if a.get("y", 0) <= -1e8:
        idxs = [stream_index[id(b)] for b in ordered if id(b) in stream_index]
        return min(idxs) if idxs else None

    # ---- 1) 锚点原文 ----
    needle = norm(a.get("text") or "")
    if len(needle) >= 2:
        hits = []
        for k, b in enumerate(ordered):
            if b["kind"] == "image":
                continue
            hay = norm(b.get("text") or b.get("title") or "")
            if hay and needle in hay:
                hits.append((abs(b["y"] - a["y"]), k, b))
        if hits:
            if ANCHOR_PREFER_HEADING:
                heads = [h for h in hits if h[2]["kind"] in ("head", "big")]
                if heads:
                    hits = heads
            hits.sort(key=lambda x: (x[0], x[1]))
            gi = stream_index.get(id(hits[0][2]))
            if gi is not None:
                return gi

    # ---- 2) 吸附最近的实块 ----
    cand = [b for b in pm["items"] if b["kind"] != "image"]
    if not cand:
        return None
    near = [b for b in cand if abs(b["y"] - a["y"]) <= 70] or cand
    # ⚠️ 同一页可能有多个锚点落在**同一个 y**：基本集 p16「伤害表」在左栏 y=40、
    #    「意志」在右栏 y=40。只按 y 找最近块，右栏的锚点会吸到左栏的块上，整条错位。
    #    所以 y 极近（≤12pt）的候选里优先取**同栏**的；没有同栏的再退回按 y。
    #    （别的书别用 x 算栏位这条老规矩仍然成立 —— 这里只是给「同 y」打平局用的。）
    ax = float(a.get("x") or 0.0)
    if ax > 1 and pm.get("bands"):
        a_band = band_of(ax, pm["bands"])
        same_band = [b for b in near
                     if abs(b["y"] - a["y"]) <= 12
                     and band_of(float((b.get("rect") or (0,))[0]), pm["bands"]) == a_band]
        if same_band:
            near = same_band
    best = min(near, key=lambda b: abs(b["y"] - a["y"]))
    gi = stream_index.get(id(best))
    if gi is None:
        return None
    # 吸到的块明显在落点上方 → 它是上一节的尾巴，改从下一块开始
    if best["y"] < a["y"] - 10:
        k = next((i for i, b in enumerate(ordered) if b is best), None)
        if k is not None and k + 1 < len(ordered):
            nxt = stream_index.get(id(ordered[k + 1]))
            if nxt is not None:
                return nxt
    return gi


def merge_cont_paras(blocks: list[dict]) -> list[dict]:
    """把「续行块」并回上一段（只对施工图开了 para_cont_x 的书生效）。

    判据：块的 x0 贴着续行左缘（|x0 - PARA_CONT_X| <= PARA_CONT_TOL）且上一块是正文段，
    就把文字接上去（中文不加空格）。段首块 x0 在缩进位，不会被误并。
    """
    if PARA_CONT_X is None:
        return blocks
    out: list[dict] = []
    for b in blocks:
        if (out and b["kind"] == "para" and out[-1]["kind"] == "para"
                and abs(float((b.get("rect") or (0,))[0]) - PARA_CONT_X) <= PARA_CONT_TOL):
            prev = out[-1]
            prev["text"] = prev["text"].rstrip() + b["text"].lstrip()
            pr = prev.get("rect") or (0, 0, 0, 0)
            br = b.get("rect") or (0, 0, 0, 0)
            prev["rect"] = (pr[0], pr[1], max(pr[2], br[2]), max(pr[3], br[3]))
            continue
        out.append(dict(b))
    return out


def _clean_slice(blocks: list[dict]) -> str:
    """把一段块渲染成正文。落单的跨栏大标题（章名）不写进正文——它们由目录承载。"""
    out: list[str] = []
    for blk in merge_cont_paras(blocks):
        if blk["kind"] == "big":
            continue                      # 跨栏大标题 = 章/节名，交给目录
        md = stream_item_md(blk)
        if md.strip():
            out.append(md)
    text = "".join(out)
    text = re.sub(r"<!--\s*sec:.*?-->", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def assign_by_anchor(stream: list[dict], page_meta: dict,
                     items: list[dict]) -> tuple[dict[str, str], dict]:
    """按书签落点把块流切成各条目的正文。

    不能简单"从本条目的切分点排到下一条目的切分点"：本书有些小条目嵌在大条目
    的页码区间里（「施展法术」是 P235 上的一个框，而「学习魔法」是 P235-238）。
    线性切分会让小条目把大条目后面几页全吃掉。

    规则：一个块归给**页码区间覆盖它、且切分点不晚于它的最内层条目**；
    并集内层都没有时，退回给切分点最靠前的那个条目，保证内容不丢。
    """
    stream_index = {id(b): i for i, b in enumerate(stream)}
    entries: list[dict] = []
    for idx, it in enumerate(items):
        a = it.get("anchor")
        if not a and it.get("node_page"):
            # 章封面页没有书签落点时（本书角色篇的章书签是 InDesign 自动名"书签 N:M"，
            # 不在名字树里），合成一个"切在该章首页最前面"的锚点——
            # 章总是从新页开始，首页从页首到第一节之间全是属于章标题的引言。
            a = {"page": int(it["pages"][0]), "x": 0, "y": -1e9, "text": it["title"]}
            it["anchor"] = a
        if not a:
            continue
        cut = anchor_cut(stream_index, page_meta, a)
        if cut is None:
            continue
        p0, p1 = int(it["pages"][0]), int(it["pages"][1])
        entries.append({"it": it, "cut": cut, "p0": p0, "p1": p1,
                        "span": p1 - p0 + 1, "idx": idx})
    entries.sort(key=lambda e: (e["cut"], e["idx"]))
    if entries:
        entries[0]["cut"] = 0        # 本章开头（章名、引言）归第一个条目

    # 有效页码区间：若切分顺序里的下一个条目从 p1+1 页开始（页码区间连续），
    # 则本条目的内容允许溢出到那一页——原书列表条目的段落经常跨页续到下一页顶部
    # （优势列表 A [34,39] 的正文会续到 P40 页首，而 B 的书签也在 P40），
    # 直到对方切分点为止。嵌套的小条目（框在大节页码区间里）下一项的 p0 与自己的
    # p1 不连续，不会误扩展——「施展法术」[235,235] 的下一项是 [239,239]。
    # ⚠️ 别改成「窗口一直开到下一个从更后面页开始的条目」：那会让切分点落早的条目
    #    （书签锚点偶尔会命中同页的交叉引用）把前面几页整段吸走，
    #    实测 1205-技法 6234→637、学习魔法 6029→1356、章封面拿到 7291 字。
    for i, e in enumerate(entries):
        nxt = entries[i + 1] if i + 1 < len(entries) else None
        e["eff_p1"] = nxt["p0"] if (nxt and nxt["p0"] == e["p1"] + 1) else e["p1"]

    # 章节边界：一节**不许溢进下一章的页**。
    # 没有这条时，「角色0510-新劣势」[165,166] 的 ±1 页容忍会伸到 p167，
    # 把第四章的章首引言整段捞走（实测：那段引言跑进了第三章的最后一条里）。
    # ⚠️ `cap_depths` 可以把"章节边界"收窄到真正的章（见 CAP_DEPTHS 的注释）：
    #    默认（None）任何文件夹页都封顶，那会把"文件夹首页上的续排正文"卡掉。
    cover_starts = sorted({e["p0"] for e in entries if e["it"].get("node_page")
                           and (CAP_DEPTHS is None
                                or str(e["it"].get("category") or "").count("/") in CAP_DEPTHS)})
    for e in entries:
        nxt = next((p for p in cover_starts if p > e["p1"]), None)
        e["cap"] = (nxt - 1) if nxt is not None else e["eff_p1"] + 1
        e["eff_p1"] = min(e["eff_p1"], e["cap"])      # ⚠️ 主规则也要卡章节边界
        e["limit1"] = min(e["eff_p1"] + 1, e["cap"])

    # 单页小条目插在跨页大条目正文中间时的**收口**：
    # 基本集 p16 的「伤害表」[16,16] 是排在「次级属性」[15,16] 正文中间的浮动表，
    # 它的切分点更晚，按「切分点最靠后者得内容」会把生命值/意志/感知/体力值全吞掉
    # （用户看到的就是「表格长条被分散嵌进次级属性里」）。
    # 规则：这类小条目只吃到「自己的标题之后、**同一栏**内下一个标题之前」。
    # ⚠️ 必须是同栏：p16 上「伤害表」在第一栏 y=39.9，而「意志」在第三栏 y=39.9，
    #    按「同页下一个 head」会把 stop 落在表格前面，整张 53 行力量-伤害表就被
    #    推给外层条目（实测就是「伤害表分散」的直接原因）。
    for e in entries:
        e["stop"] = None
        if e["span"] != 1 or e["it"].get("node_page"):
            continue
        # ⚠️ 外层**不能是章节封面页**（node_page）：封面页只承载章首引言，
        #    把「章节正文里的子标题之后的内容」回吐给封面页是错的。
        #    实测基本集 p10「人物点数」[10,10]：它的子标题「起始点数」被当成 stop，
        #    后面三段全被回吐给章封面「第一章 创建角色」。
        #    反过来，p16「伤害表」的外层是正文节「次级属性」，回吐才是对的。
        # ⚠️ 外层必须是**真正把本条目含在页码区间中间**的条目（o 的 p0 早于本条目的
        #    p0）——2026-09-28《太空船》踩坑：同一页上的两个**兄弟**条目（光束伤害
        #    [90,90] 与 弹道攻击伤害 [90,90]）此前也算 outer，于是弹道攻击伤害在它的
        #    第一个未入书签的小标题（核和反物质弹头）处就被截断，后两节正文被回吐给
        #    光束伤害。改成 o["p0"] < e["p0"] 后，同页兄弟不再触发收口；
        #    基本集 p16「伤害表」⊂「次级属性」[15,16] 的浮动表场景不受影响。
        outer = [o for o in entries
                 if o is not e and o["cut"] < e["cut"]
                 and not o["it"].get("node_page")
                 and o["p0"] < e["p0"] <= o["p1"]]
        if not outer:
            continue
        aband = stream[e["cut"]].get("band") if e["cut"] < len(stream) else None

        def find_stop(same_band: bool) -> int | None:
            for pos in range(e["cut"] + 1, len(stream)):
                b = stream[pos]
                if int(b["page"]) != e["p0"]:
                    break
                if b["kind"] in ("head", "big"):
                    if not same_band or aband is None or b.get("band") == aband:
                        return pos
            return None

        e["stop"] = find_stop(True)
        if e["stop"] is None:
            e["stop"] = find_stop(False)

    # 封面页（node_page）在归属时**降级为兜底候选**：正文各节都在时轮不到它，
    # 只有「这一页没有任何正文节覆盖」的内容才归它（章首引言本来就该归它）。
    # ⚠️ 不能简单地给它加 stop：基本集 p5-6「简介」那种整页引言没有别的条目覆盖，
    #    一 stop 就变成无归属块（实测 95 块丢失）。
    for e in entries:
        e["cover"] = bool(e["it"].get("node_page"))

    # 自包含锚点（锚点落在边栏框 box / 表格 table 上的条目）：
    # 框和表本身就是完整的一块，条目正文 = 它自己这一块，不许向外扩。
    # 以前没有这条规则时，这类条目的切分点更晚，会把后面的正文整段吸走
    # （实测 p168「选择你的初始技能」把下一页的属性列表吞了，
    #   「技术等级修正」把第 3 栏的续文吞了）。
    for e in entries:
        cut = e["cut"]
        if cut < len(stream) and stream[cut]["kind"] in ("box", "table"):
            e["self_a"] = cut
            e["self_b"] = cut
        else:
            e["self_a"] = None
            e["self_b"] = None

    bodies: dict[str, list[dict]] = {it["id"]: [] for it in items}
    orphan = 0
    for pos, blk in enumerate(stream):
        pg = int(blk["page"])

        def ok(e: dict, lo: int, hi: int) -> bool:
            return (e["cut"] <= pos and lo <= pg <= hi
                    and (e.get("stop") is None or pos < e["stop"])
                    and (e.get("self_a") is None
                         or e["self_a"] <= pos <= e["self_b"]))

        # 归属规则（四层，按优先级；每层都「切分点最靠后者得」）：
        #
        #   1) 正文节 + 页码区间覆盖本页
        #      —— 主规则。页码区间这一条不能删：多页大条目（角色1205-技法 [304,306]、
        #         战役1004-航空载具表 [465,470]）一旦改成纯线性就会被打乱
        #         （实测改成线性后 6234 字 → 637 字）。
        #   2) 正文节 + 页码相邻（±1 页）
        #      —— 正文跨页连排的兜底。基本集「基于属性」[167,167] 的正文连到 p168
        #         （ST/DX/IQ/HT/Per/Will 六条），只有这一层能接住它。
        #   3) 封面页（node_page）+ 页码相邻
        #      —— 章首引言本来就归章封面页。⚠️ 封面页**只在 1/2 层都没人接时才轮得到**：
        #         它的页码区间常常横跨整章（第四章 [167,233]），放进主规则会把各节内容
        #         全捞走；但完全不给它兜底又会丢整页引言（实测 95 块无归属）。
        #   4) 任何更早开始的条目
        #      —— 最后的保命层，正常不该命中（orphan 必须是 0）。
        cover = [e for e in entries if e.get("cover")]
        plain = entries if COVERS_IN_POOL else [e for e in entries if not e.get("cover")]
        cands = [e for e in plain if ok(e, e["p0"], e["eff_p1"])]
        if not cands:
            cands = [e for e in plain if ok(e, e["p0"], e["limit1"])]
        if not cands:
            cands = [e for e in cover if ok(e, e["p0"] - 1, e["limit1"])]
        if not cands:
            cands = [e for e in entries if e["cut"] <= pos]
        if not cands:
            orphan += 1
            continue
        best = max(cands, key=lambda e: (e["cut"], -e["span"], -e["idx"]))
        bodies[best["it"]["id"]].append(blk)

    out = {k: _clean_slice(v) for k, v in bodies.items()}
    return out, {"anchored": len(entries), "total": len(items),
                 "orphan": orphan}


def assign_bodies(stream: list[dict], items: list[dict]) -> tuple[dict[str, str], list[str]]:
    """把块流分给各条目。

    归属规则（缺一不可）：
      · 块自己带标题，且标题能对上某条目 → 归该条目（字母切分的条目如「优势列表 A」
        在原书里根本没有标题，只靠这一条会全部落空）
      · 否则沿用"上一个对上标题的条目"，但前提是**该页码确实在它的页码区间内**
      · 页码超出当前条目区间时 → 改归"页范围覆盖本页且跨度最长"的条目
        （跨度最长者通常是正主，1 页的边栏不会把几十页的列表整段抢走）
    """
    bodies: dict[str, list[str]] = {it["id"]: [] for it in items}
    if not items:
        return {}, []
    idx = {it["id"]: i for i, it in enumerate(items)}
    by_id = {it["id"]: it for it in items}

    def covers(it: dict, page: int) -> bool:
        return it["pages"][0] <= page <= it["pages"][1]

    cur = items[0]["id"]
    unmatched: list[str] = []
    for blk in stream:
        md = stream_item_md(blk)
        if not md.strip():
            continue
        head = None
        if blk["kind"] in ("head", "big"):
            head = blk["text"]
        elif blk["kind"] == "box":
            head = blk.get("title") or None
        if head:
            hit = match_item(head, items)
            if hit:
                cur = hit["id"]
                if blk["kind"] in ("head", "big"):
                    continue          # 标题本身不写进正文，标题由 front matter 提供
                bodies[cur].append(md)
                continue
            unmatched.append(head)
        curit = by_id.get(cur)
        if curit and covers(curit, blk["page"]):
            pick = cur
        else:
            cands = [x for x in items if covers(x, blk["page"])]
            if cands:
                pick = max(cands, key=lambda x: (x["pages"][1] - x["pages"][0],
                                                 -idx[x["id"]]))["id"]
            else:
                pick = cur
        bodies[pick].append(md)

    out: dict[str, str] = {}
    for k, v in bodies.items():
        text = "\n".join(v)
        text = re.sub(r"<!--\s*sec:.*?-->", "", text)
        text = clean_body_english(text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        out[k] = text + "\n"
    return out, unmatched


def clean_body_english(text: str) -> str:
    """正文里中英黏排的译名：只留中文（**展示级**处理，不改切分结果）。

    原书正文的条目式列表把「中文名 + 英文名」排成一串（丢空格），例如
        腐化巫毒祭祀CorruptBokors:巫毒"巫师"可以用他的力量行善…
        邪恶之眼EvilEye:同惩击(英雄,P44)，但对任何活物造成毒性伤
        未竟之业IncompleteTask:幽灵没有完成某事…
    本站是中文站，这些英文串夹在中文里很难读，统一剥掉。

    ⚠️ 判据只看**紧邻冒号之前**那一小段：形态必须是
       「中文…（夹 ≤2 个中文字符的尾巴）英文…（然后就是冒号）」。
       这样 `惩击(英雄,P44)` 里的 `P44`（页码，后面不是冒号）不会被误删，
       `GM 可以改变这一点…` 这种行首英文也不会被当成词条名。
    ⚠️ 只在**行首**匹配：正文中间出现的英文一律不动，避免误伤。
    ⚠️ 必须在 render_segments 之后调用（粗体标记会在那一步加上）。
    """
    out_lines = []
    for ln in str(text or "").split("\n"):
        s = ln
        # 行首可带 markdown 标记（### / #### / ** 等），先记下再处理
        m_pre = re.match(r"^(\s*(?:#{1,6}\s+|\*\*|\*\s)?)([\s\S]*)$", s)
        pre, body = m_pre.group(1), m_pre.group(2)
        # 「中文（可夹极短的尾巴） + 英文 + 冒号」
        # 尾巴限制在 ≤2 个非字母字符，保证不会跨过 `(英雄,P44)` 这种长括号
        m = re.match(r"^([\u4e00-\u9fff][\u4e00-\u9fff\w()（）·、]{1,24}?)\s*"
                     r"([A-Za-z][A-Za-z0-9'’\- ]{2,40}?)\s*[:：]", body)
        if not m:
            out_lines.append(s)
            continue
        cn, en = m.group(1), m.group(2)
        # 英文侧要像"专有名词"：至少 3 个字母，且不是常见的通用英文词
        if len(re.findall(r"[A-Za-z]", en)) < 3:
            out_lines.append(s)
            continue
        cn2, en2 = split_heading_translation(f"{cn}{en}")
        if not en2 or len(cn2) < 2:
            out_lines.append(s)
            continue
        # 保住粗体：原文若是 `**名**：…` 就还原成粗体，否则保持纯文本。
        # 冒号统一成全角（`:` → `：`），和站点里其它词条式段落的排版一致。
        rest = body[m.end(0):]
        if pre.strip().endswith("**"):
            out_lines.append(f"{pre}{cn2}**：{rest}")
        else:
            out_lines.append(f"{pre}{cn2}：{rest}")
    return "\n".join(out_lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="从 PDF 原位填充正文")
    ap.add_argument("--plan", default=str(C.REPORT_DIR / "skeleton-plan.json"))
    ap.add_argument("--chapter", default="", help="章名（含即可），如 第一章 创建角色")
    ap.add_argument("--items", default="", help="条目 id，逗号分隔")
    ap.add_argument("--all", action="store_true",
                    help="施工图里的条目全部一起填（最安全，避免边界条目吞掉邻章内容）")
    ap.add_argument("--content-bottom", type=float, default=0.0,
                    help="正文区下边界 y（默认取施工图的 content_bottom，再退回 730）")
    ap.add_argument("--content", default=str(C.CONTENT_DIR))
    ap.add_argument("--list", action="store_true", help="列出所有可填充的章")
    ap.add_argument("--dry-run", action="store_true", help="只显示切分结果，不写盘")
    ap.add_argument("--write", action="store_true", help="写入 content/ 并把 status 改为 draft")
    ap.add_argument("--dump", default="", help="把整章带标记的原始流写到该文件")
    ap.add_argument("--no-anchor", dest="anchor", action="store_false",
                    help="不用书签落点切分，退回纯标题匹配（对比排查用）")
    ap.set_defaults(anchor=True)
    ap.add_argument("--no-render-missing", dest="render_missing", action="store_false",
                    help="不要给纯图表的整页条目做整页影印兜底")
    ap.set_defaults(render_missing=True)
    ap.add_argument("--illustrations", dest="illustrations", action="store_true",
                    help="保留原书的整页美术插图（默认不提取）")
    ap.set_defaults(illustrations=False)
    args = ap.parse_args()

    import pymupdf

    plan_file = Path(args.plan)
    if not plan_file.exists():
        C.die(f"找不到施工图：{plan_file}（先跑 book_skeleton.py）")
    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    pdf_path = C.ROOT / plan["pdf"]
    if not pdf_path.exists():
        C.die(f"找不到源 PDF：{pdf_path}")

    # 正文区下边界：默认 730 是《泛统基本集》的页脚位置（页码 y≈759、眉 y≈775）。
    # 别的书版心可能更高——《怪诞》是 Word 导出、没有页脚，版心一直排到 y≈768，
    # 按 730 切会把页底两行整段吃掉（实测「目标」perk 的描述全丢）。
    # 施工图里带 content_bottom 就用它，也可以用 --content-bottom 临时覆盖。
    # 字号阈值同理：`HEAD_SIZE = 11.4` 照基本集定（正文 10.56、子标题 ≥11.4），
    # 而《怪诞》有 12pt 的缩进正文，沿用会把整句正文当成小标题。
    global CONTENT_BOTTOM, HEAD_SIZE, BODY_SIZE, SPLIT_TAIL_HEADINGS, PARA_CONT_X
    global SINGLE_COLUMN, DEDUPE_DUP_HEADINGS, SHOTS_COUNT_HEADINGS, CAP_DEPTHS
    global COVERS_IN_POOL, ANCHOR_PREFER_HEADING, STRIP_REF_PAREN
    cb = args.content_bottom or plan.get("content_bottom")
    if cb:
        CONTENT_BOTTOM = float(cb)
    if plan.get("head_size"):
        HEAD_SIZE = float(plan["head_size"])
    if plan.get("body_size"):
        BODY_SIZE = float(plan["body_size"])
    # 仅施工图点名时打开（见 SPLIT_TAIL_HEADINGS 的注释）
    SPLIT_TAIL_HEADINGS = bool(plan.get("split_tail_headings"))
    # 段首缩进合并（《火炮法术》：WPS 一行一个 block）
    PARA_CONT_X = float(plan["para_cont_x"]) if plan.get("para_cont_x") else None
    # 强制单栏（《武术》：居中大标题被误判成第二栏 → 标题排到正文后面 → 串位）
    SINGLE_COLUMN = bool(plan.get("single_column"))
    # 丢掉同页印两遍的重复标题（《武术》：边栏框外/框内各一行）
    DEDUPE_DUP_HEADINGS = bool(plan.get("dedupe_dup_headings"))
    # 「整页影印」判据把标题块也算作文字（《武术》封面页只有几行 16pt 标题）
    SHOTS_COUNT_HEADINGS = bool(plan.get("shots_count_headings"))
    # 章节边界只认这些层级的封面页（《武术》：只认真正的章，不认文件夹页）
    _cd = plan.get("cap_depths")
    CAP_DEPTHS = {int(x) for x in _cd} if _cd else None
    # 封面页与正文节同池竞争
    COVERS_IN_POOL = bool(plan.get("covers_in_pool"))
    # 锚点原文匹配优先认标题块
    ANCHOR_PREFER_HEADING = bool(plan.get("anchor_prefer_heading"))
    # 尾部「（见…页）」引用剥离（PDS）
    STRIP_REF_PAREN = bool(plan.get("strip_ref_paren"))

    all_items = plan["items"]
    if args.list:
        seen: dict[str, list[dict]] = {}
        for it in all_items:
            ch = it["category"].rsplit("/", 1)[-1] if "/" in it["category"] else it["category"]
            seen.setdefault(ch, []).append(it)
        print(f"共 {len(all_items)} 条，按章分组：\n")
        for ch, its in seen.items():
            pages = [p for i in its for p in i["pages"]]
            print(f"  {ch:<26} {len(its):>3} 条   P{min(pages):>3}-{max(pages)}")
        return

    if args.all:
        # 整本一次填完。**这是最安全的填法**：assign_by_anchor 的分区是相对传入的
        # sel 集合做的，只选一部分时，末条目的页码区间会被相邻章的首页内容撑开
        # （实测只填「介绍」时，「推荐书籍」把 P2 上第一章的正文全吞了）。
        sel = list(all_items)
    elif args.items:
        ids = {s.strip() for s in args.items.split(",") if s.strip()}
        sel = [it for it in all_items if it["id"] in ids]
    elif args.chapter:
        # 除了 category 含章名的，还要把该章的封面页（node_page，category 是父路径）带上
        sel = [it for it in all_items
               if args.chapter in it["category"]
               or (it.get("node_page") and args.chapter in it["title"])]
    else:
        C.die("请用 --chapter 指定章名，或用 --items 指定条目 id，或用 --all 全填，或 --list 先看看。")
    if not sel:
        C.die("没有匹配到任何条目。")

    pages = sorted({p for it in sel for p in range(it["pages"][0], it["pages"][1] + 1)})
    print(f"选中 {len(sel)} 条条目，覆盖 P{pages[0]}-{pages[-1]}（{len(pages)} 页）")

    doc = pymupdf.open(str(pdf_path))
    page_meta: dict[int, dict] = {}
    anchor_pts: dict[int, list] = {}
    for it in sel:
        a = it.get("anchor")
        if a and -1e8 < a.get("y", 0) < 1e8:
            anchor_pts.setdefault(a["page"], []).append(
                {"y": a["y"], "text": a.get("text") or ""})
    global ILLUSTRATIONS
    ILLUSTRATIONS = bool(args.illustrations)
    stream = read_pages(doc, pages, page_meta, anchor_pts)
    md = stream_to_markdown(stream)
    n_box = sum(1 for it in stream if it["kind"] == "box")
    n_tab = sum(1 for it in stream if it["kind"] == "table")
    n_head = sum(1 for it in stream if it["kind"] == "head")
    print(f"解析出：段落 {sum(1 for it in stream if it['kind'] == 'para')} 段，"
          f"标题 {n_head} 个，边栏 {n_box} 个，表格 {n_tab} 个")

    if args.dump:
        C.write_text(Path(args.dump), md)
        print(f"原始流已写到 {args.dump}")

    unmatched: list[str] = []
    if args.anchor:
        bodies, ainfo = assign_by_anchor(stream, page_meta, sel)
        # 没有落点的条目（少数图片页/附录）退回标题匹配补齐。
        # 有锚点的一律以落点结果为准——封面页的正文常常只有一段引言，
        # 若被标题匹配的旧规则（跨度最长者得）覆盖，会把整章内容都吸进来。
        hbodies, unmatched = assign_bodies(stream, sel)
        rescued = 0
        for it in sel:
            if it.get("anchor"):
                continue
            if len(bodies.get(it["id"], "").strip()) < 30 and hbodies.get(it["id"], "").strip():
                bodies[it["id"]] = hbodies[it["id"]]
                rescued += 1
        print(f"按书签落点切分：{ainfo['anchored']}/{ainfo['total']} 条有落点"
              + (f"，其中 {rescued} 条退回标题匹配补齐" if rescued else "")
              + (f"，无归属块 {ainfo['orphan']} 个（应为 0）" if ainfo.get("orphan") else ""))
    else:
        bodies, unmatched = assign_bodies(stream, sel)

    empty = [it for it in sel if len(bodies.get(it["id"], "").strip()) < 30]
    if empty and args.render_missing:
        # 哪些页**真有文字层**——这些页的内容已经归给别的条目了，不能再整页影印一遍。
        _kinds = ("para", "table", "box") + (("head", "big") if SHOTS_COUNT_HEADINGS else ())
        _minlen = 6 if SHOTS_COUNT_HEADINGS else 30
        has_text = {int(b["page"]) for b in stream
                    if b.get("kind") in _kinds
                    and len(str(b.get("text") or b.get("title") or "").strip()) >= _minlen}
        pageshot = render_missing_pages(doc, pdf_path, bodies, sel, has_text)
        if pageshot:
            print(f"整页影印兜底 {len(pageshot)} 条（原书是整页表单/图，无文字层）：")
            for x in pageshot:
                print(f"    · {x}")
            empty = [it for it in sel if len(bodies.get(it["id"], "").strip()) < 30]
    doc.close()
    print(f"切分结果：{len(sel) - len(empty)} 条有内容，{len(empty)} 条几乎为空")
    if unmatched:
        print(f"未对应到条目的标题 {len(unmatched)} 个（作为正文内小标题保留在上一条里）：")
        for u in unmatched[:10]:
            print(f"    · {u}")
        if len(unmatched) > 10:
            print(f"    …… 另有 {len(unmatched) - 10} 个")
    if empty:
        print("内容为空的条目：")
        for it in empty[:12]:
            print(f"    · {it['id']}  {it['title']}   P{it['pages'][0]}-{it['pages'][1]}")

    if args.dry_run or not args.write:
        print("\n[预览] 前两条的切分结果：\n")
        for it in sel[:2]:
            print("=" * 70)
            print(f"### {it['id']}  {it['title']}  P{it['pages'][0]}-{it['pages'][1]}")
            print("=" * 70)
            print(bodies.get(it["id"], "")[:1400])
        print("\n未写盘。加 --write 执行填充。")
        return

    written = 0
    for it in sel:
        body = bodies.get(it["id"], "").strip()
        # 有锚点的条目，落点结果就是权威的——哪怕正文很短甚至为空也要写回，
        # 否则上一次运行的旧内容会残留在盘上（实测封面页残留了 19197 字旧正文）。
        # 没有锚点的条目才沿用"内容太短就不动"的旧规则。
        if len(body) < 30 and not it.get("anchor"):
            continue
        content_dir = Path(args.content)
        target = None
        # ⚠️ 不能用 rglob(f"{id}.md")：id 里的 [ ] * ? 是 **glob 字符类**——太空船系统
        #    条目的 id 全带 [船体]/[任意!]，2026-09-28 实测 87 条永不匹配、被静默跳过。
        #    先按施工图 category 直拼路径，再退回「文件名精确比对」兜底。
        d = content_dir.joinpath(
            *[C.safe_filename(s) for s in it["category"].split("/")])
        cand = d / f"{it['id']}.md"
        if cand.exists():
            target = cand
        else:
            for p in content_dir.rglob("*.md"):
                if p.name == f"{it['id']}.md":
                    target = p
                    break
        if target is None:
            continue
        meta, _ = C.parse_front_matter(C.read_text(target))
        meta = C.normalize_fm(meta)
        meta["status"] = "draft"
        C.write_text(target, C.dump_front_matter(meta, body + "\n"))
        written += 1
    C.print_report("填充完成", [
        ("写入条目", written),
        ("状态", "已从 stub 改为 draft"),
        ("下一步", "运行 build_site.py 看效果，再逐条核对"),
    ])


if __name__ == "__main__":
    main()
