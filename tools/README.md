# tools —— 工具链说明

统一的 Python 解释器（venv，依赖装在隔离目录，不污染系统环境）。本机路径按
`%LOCALAPPDATA%\Programs\Python\Python312\python.exe` 解析，四个 `.cmd` 启动器
都是这个顺序探测：**Python312 固定路径 → `py` 启动器 → PATH 上的 `python`**：

```
%LOCALAPPDATA%\Programs\Python\Python312\python.exe
```

需要补装依赖时：

```
python -m pip install -r tools\requirements.txt
```

---

## 脚本清单

| 脚本 | 阶段 | 作用 |
|---|---|---|
| `common.py` | — | 公共模块：编码探测读写（UTF-8/GBK/BIG5…）、YAML、sha1、manifest 增量、front matter 解析、分页标记 |
| `status.py` | — | 状态面板：各阶段计数、未完成源文件、待处理任务包、内容体检、下一步提示（`--long` 列出全部待处理包） |
| `audit_text.py` | 体检 | **文本还原度审计（只读）**：对源 PDF 核对「缺文本 / 错位 / 顺序 / 表格」四项，出 `work/reports/text-audit*.md|json` |
| `refill_compare.py` | 体检 | **重灌逐条验收**：比对 `content/` 与暂存区，只把「不变差」的正文写回（`--apply`） |
| `diag_text.py` | 体检 | 文本体检：软连字符/无谓换行/残句开头等 A–G 类信号 |
| `diag_table.py` | 体检 | 表格体检：框内未成形、单列表、列数不一致 |
| `book_skeleton.py` | L1 | **书籍专用通道**：读 PDF 自带书签直接生成目录骨架（L1→篇 / L2→章 / L3→条目 / L4→小节），算出每条对应哪几页；超长节按字母或小节自动细分 | 
| `hunternet_toc.py` | L1 | **书签归一化 + 锚点合成**（猎魔人五书专用）：给 `/Names /Dests` 为空的 PDF 补出精确落点，把层级起点不一的书签统一成 L1=章/L2=节，无书签的书按字号重建；产出 `work/reports/hplan-N.json` + `content/猎魔人/` 骨架 |
| `weirdtoc.py` | L1 | **《怪诞》专用**：书签带**直接目标坐标**（比猎魔人好），支持**任意深度**（本书 5 级）；自动探测 `content_bottom` 与字号阈值写进施工图 |
| `sptoc.py` | L1 | **散装 txt 专用（《SP系统（稳定点）》）**：源文件缩进已压平、无法靠启发式认标题，用**人工骨架表** OUTLINE 切段，直接写 `content/`（status 就是 draft，不必再过 fill_from_pdf） |
| `fill_from_pdf.py` | L2 | **原位填充**：按章整段读 PDF，还原分带+三栏阅读顺序、八角边栏框、无线表格、特质条目结构；按**书签精确落点**（含锚点原文）切分归位，认不出的密集表格整块影印，直接写进 `content/` |
| `extract.py` | L1 | 扫描原始目录 → `work/extract/*.md`：docx 走 pandoc（自带）、txt 自动探测编码、PDF 出 `=== PAGE n ===` 分页标记并抽表格/图片 |
| `make_queue.py` | L1 | 切片成任务包 `work/queue/NNN.md` + `NNN.prompt.md`，维护 `_index.json` |
| `ingest.py` | L1 | 收纳 `work/incoming/*.md`：校验字段与分类枚举、生成稳定 id、搬运图片、更新 manifest、拒收不合格条目 |
| `dftoc.py` | L1 | **地城奇幻 8 分册 + 《恐怖》**：5 本自动（书签反查锚点）+ 忍者层级表 + 龙（专用切段器）/ 恶魔（docx 段号）人工骨架；已泛化出 per-book 的 root/folder/plan 文件名（`--book H`=\恐怖） |
| `preview_server.py` | — | **站内编辑器的本地服务**：静态站点 + `/__edit/*` 写回 API（保存/查找替换/结构管理/快照恢复），只监听 127.0.0.1；`打开站点.cmd` 现在起的就是它 |
| `md_conv.py` | — | HTML→Markdown 转换器（编辑器所见即所得保存用）：白名单净化 + 表格/列表/站内链接还原；`python md_conv.py` 自带自测 |
| `build_site.py` | L3 | `content/` → `site/`：正文渲染、目录树、索引、书签、全文搜索、外壳、构建报告；**没有自己页面的文件夹会自动生成「下级页面」节点页** |
| `pack_deploy.py` | L3 | 打包上线：刷 `robots.txt`/`sitemap.xml`，把 `site/` 打成 `work/dist/泛统不全书-site-<日期>.zip` |
| `check.py` | — | 全库体检：字段/分类/id/图片/内链/manifest 对账 + **「标题里塞了一整段正文」「上一页下一页残留」「顶层分类缺封面页」**，有问题返回退出码 1 |
| `text_fix.py` | 清洗 | **文本清洗（默认 dry-run）**：R1 合并无谓换行 / R2 软连字符 / R3 标题中英同行（含 R3b 并进 title）/ R4 类型数字 / **R5 空格清洗** / **R6 优劣因子加粗** / **R7 逐字碎块合并** / **R8 去掉重复裸标题**；详见下面《文本清洗》一节 |

模板在 `tools/templates/`：`shell.htm`、`shell.css`、`shell.js`、`nav.css`、`topic.css`、
`topic-prepaint.js`、`topic-bridge.js`、`contents.htm`、`nav-index.htm`、`nav-bookmarks.htm`、
`nav-search.htm`、`all.htm`、`favicon.svg`、`editor.js`、`editor.css`（站内编辑器）。

---

## 常用命令

```powershell
$PY = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"

# 看进度和待办
& $PY tools\status.py
& $PY tools\status.py --long

# 从 PDF 原位填充正文（排版还原：三栏顺序 / 八角边栏 / 无线表格 / 特质条目）
& $PY tools\fill_from_pdf.py --list                          # 列出所有可填充的章
& $PY tools\fill_from_pdf.py --chapter "第二章 优势" --dry-run  # 只预览切分结果
& $PY tools\fill_from_pdf.py --chapter "第二章 优势" --write    # 写入 content/（status → draft）
& $PY tools\fill_from_pdf.py --all --write                    # 整本一次填完（最安全）
& $PY tools\fill_from_pdf.py --items 角色0301,角色0302 --write  # 按条目 id 精确填充

# 书籍专用：源 PDF 自带书签时，直接出目录骨架（不花 AI 调用）
& $PY tools\book_skeleton.py --pdf "文本\某书.pdf" --root 泛统基本集 --dry-run
& $PY tools\book_skeleton.py --pdf "文本\某书.pdf" --root 泛统基本集
& $PY tools\book_skeleton.py --pdf "..." --root 泛统基本集 --split-threshold 12 --force

# 猎魔人五书：书签归一化 + 锚点合成（PDF 无命名目标时走这条）
& $PY tools\hunternet_toc.py --list                # 只预演，看归一化结果与命中率
& $PY tools\hunternet_toc.py --write               # 写施工图 + 生成 content/ 骨架
& $PY tools\hunternet_toc.py --book 3 --rebuild-toc  # 看第 3 本按字号重建的候选清单
& $PY tools\hunternet_toc.py --book 1 --write --force  # 单本重做

# 《怪诞》
& $PY tools\weirdtoc.py                # 预演：层级、锚点命中率、探测到的阈值
& $PY tools\weirdtoc.py --write        # 写施工图 + 生成 content/怪诞/ 骨架
& $PY tools\fill_from_pdf.py --plan work\reports\weird-plan.json --all --write

# 《SP系统（稳定点）》（散装 txt，人工骨架表）
& $PY tools\sptoc.py                   # 预演：打印骨架与每条的正文长度
& $PY tools\sptoc.py --write           # 直接写 content/（status=draft）

# 《地城奇幻》8 分册（5 本自动 + 忍者层级表 + 龙/恶魔人工骨架）
& $PY tools\dftoc.py --list                     # 列出 8 本与各自参数
& $PY tools\dftoc.py --auto --dry-run           # 预演 5 本自动本
& $PY tools\dftoc.py --auto --write             # 写施工图 + content 骨架
& $PY tools\dftoc.py --book 12 --write --force  # 忍者（层级表 + 补书签漏掉的标题）
& $PY tools\dftoc.py --book M4 --write --force  # 龙（专用切段器直写正文）
& $PY tools\dftoc.py --book M5 --write --force  # 恶魔（docx 按段号切，直写正文）
& $PY tools\dftoc.py --prune M4 --write         # 删该本不在施工图里的孤儿文件

# L1：提取 → 切片 → （AI 处理）→ 收纳
& $PY tools\extract.py                       # 幂等，只处理新增/改动的源文件
& $PY tools\extract.py --force                # 忽略哈希，全部重跑
& $PY tools\extract.py --only 玩家手册         # 只处理路径含该串的文件
& $PY tools\extract.py --pdf-table image      # PDF 表格一律整块转图片
& $PY tools\extract.py --docx-format html     # docx 输出 HTML（复杂表格更保真）

& $PY tools\make_queue.py                     # 默认 auto 切片
& $PY tools\make_queue.py --mode page --pages-per-pack 2
& $PY tools\make_queue.py --force             # 已切过的也重切
& $PY tools\ingest.py                         # 正常入库
& $PY tools\ingest.py --dry-run               # 只报告不写盘
& $PY tools\ingest.py --strict                # 有警告也拒绝

# L3：构建
& $PY tools\build_site.py
& $PY tools\build_site.py --serve 8000        # 构建后起本地预览
& $PY tools\build_site.py --no-clean          # 不清理上次产物的陈旧文件

# 体检
& $PY tools\check.py
& $PY tools\check.py --quiet
```

---

## 三条硬规则

1. **`raw/` 只读**。任何脚本都不许改动原始文件。
2. **`content/` 是唯一真源**。`site/`、`work/` 随时可删可重建；`content/` 丢了才是真丢了。
3. **AI 只产出结构化文本**。不让 AI 直接写 `site/` 里的 HTML，否则样式改一次就要重跑全部内容。

---

## 一些实现约定（改代码前先看这里）

- **换行**：所有产物用 LF 写盘；`read_text()` 会把 CRLF 归一成 LF。Windows 下手工编辑过的文件
  如果出现"正则匹配不到行尾"的怪问题，先怀疑换行符。
- **编码**：源文件编码靠 `charset-normalizer` 探测，中文 txt 常见 GBK/GB18030，切勿假定 UTF-8。
- **路径**：`extract.py --raw` 指向项目外的目录时，manifest 的 key 会是该目录下的相对路径。
  正式使用请把文件放 `raw/`，key 形如 `raw/某书/第1章.pdf`。
- **页码记账**：`manifest.pages_done` 按**任务包**区间累计（一个包处理完即代表该区间已覆盖），
  而每条内容的 `source.pages` 保留 AI 的细粒度结果，两者用途不同。
- **图片**：提取阶段落在 `work/extract/<名>.assets/`，`ingest.py` 按引用搬进
  `assets/<源文件名>/`，`build_site.py` 再同步到 `site/assets/`。
- **构建清理**：不整目录删除（预览服务占用时会失败），而是读 `site/.build-manifest.json`
  删除上一次生成、这一次不再生成的文件。

---

## 原位填充（fill_from_pdf.py）的实现要点

这本书是 InDesign 排版，页面结构比想象中复杂。下面几条是踩过坑之后的定论，**改代码前务必先读**。

### 1. 页内阅读顺序 = 分带 + 带内按栏

页面被**跨栏居中大标题**横切成若干"带"，带内才是"先左栏到底、再中栏、再右栏"。
`order_page_items(items, bounds)` 负责这件事，`bounds` 是额外分带位置。

书签落点要作为 `bounds` 传进去：有些大标题被 InDesign 并进了正文块，没被识别成
`big` 块，缺少这个边界，同一页上下两节的内容就会交错纠缠（"战斗动作"的正文
会和"战斗轮次"的混在一起）。

### 2. 切分依据：锚点原文 > 吸附最近块 > 标题匹配

`anchor_cut()` 三级策略：

1. **锚点原文**——书签的命名目标里带着 InDesign 里被链接的实际文本
   （`<文件名>.indd:<锚点原文>:<编号>`），例如「优势列表 K」的锚文本是「快感缺失」。
   在落点所在页按阅读顺序找含这段文字的第一个块，切在它前面。**最准**。
2. **吸附最近块**——找不到原文时，把切分点吸到落点附近最近的实块上。
3. 都没有 → 返回 None，由调用方退回标题匹配。

⚠️ **不要用落点的 x 去算栏位**。书签 x 指向文本框左缘，而跨栏居中标题的 x0 落在中栏，
直接算会让切分点整段跳到下一栏，本条目的正文全被丢掉。

### 3. 归属：按页码区间取最内层，不能线性切

`assign_by_anchor()` 不是"从本条目切分点排到下一条目切分点"。本书有小条目嵌在
大条目页码区间里的情况（「施展法术」是 P235 上的一个框，而「学习魔法」是 P235-238），
线性切分会让小条目把大条目后面几页全吃掉。

规则：块归给**页码区间覆盖它、且切分点不晚于它的最内层条目**；内层都没有时退回给
切分点最靠前的条目，保证内容不丢。`--dry-run` 会打印"无归属块 N 个"，
**正常必须是 0**，不是 0 就说明归属有洞。

### 4. 表格：能认的认，认不了的影印

`detect_tables()` 用"逐行格数一致 + 左缘对齐"。它对规整表格（伤害表、负重表、
技能花费表、攻击部位表）很稳。

⚠️ **不要改成"按左缘聚类出列"**。数值列是右对齐的，各位数字宽度不同，左缘会散成
一堆假列，好好的伤害表会被切成几十列。

本书的武器表、载具表这类密集表格，每个单元格是独立文本块且一行里到处缺列，
行列对齐认不出来。`merge_tiny_table_runs()` 兜底：字号 ≤ `TINY_FONT`(8.6) 且
"一个块里挤着 ≥3 个短片段"的碎片块达到 4 个以上时，按**垂直分组**逐组渲染成
`p<n>-tableregion<m>.png` 影印图，并把它区域内的零散规则表一并吞掉。

- 分组要按 y 分（`TINY_GROUP_GAP=26`），不能整页框一张图——页里夹着插画和正文，
  整页框会把它们重复一遍。
- 分组上边界要避开紧贴上方的标题：用 `TITLE_BOTTOM_FACTOR=1.95` 估视觉底边。
  **不能用行框底边**——中文字体行框虚高（12pt 标题的框到 74，基线才 61.6），
  按框裁会连带把表头行切掉。

### 5. 其它易错点

- **八角边栏框**：框是**多边形**，判断文字是否在框内必须用射线法点内测试
  （`point_in_poly`）。用外接矩形会把框外的行吸进来。
  标题 span 的上沿常高出框顶 3.5pt，别用"整体包含"判定。
- **GURPSICONS 字形**：原书用自绘图标字体画优势/等级小标，文本层里是数字噪声，
  用 `is_noise_span()` 丢掉。
- **页脚页码**：孤立的小数字（≤5 位）是页码噪声，`_is_page_noise()` 丢掉。
- **整页表单**：人物卡／NPC 记录卡／时间使用表是矢量绘制、无文字层，也没有可单独
  取出的内嵌图，`render_missing_pages()` 整页渲染成 `p<n>-page.png`。
  ⚠️ **只在"该页确实没有文字层"时才影印**：有些条目自己一段引言都没有
  （标题下面直接就是第一个子条目），页码区间看着是空的，其实内容已经归给了子条目；
  按老逻辑会把那几页整页影印一遍，与正文**重复**（实测《怪诞》的「技能」P4-6、
  「技法」P7-9 全被重复影印）。判据是「这页在块流里有没有 ≥30 字的实块」。

### 6. 每本书的版心与字号阈值可以不同（施工图里配）

`CONTENT_BOTTOM = 730` / `HEAD_SIZE = 11.4` / `BODY_SIZE = 10.6` 都是照
**《泛统基本集》**定的。换一本书就可能不对，施工图里可以覆盖：

| 字段 | 含义 | 《怪诞》实测 |
|---|---|---|
| `content_bottom` | 正文区下边界 y | **778.9**（基本集 730 是它的页脚位置；怪诞是 Word 导出、无页脚，版心排到 y≈768，按 730 切会把页底两行整段吃掉——实测「目标」perk 的描述全丢） |
| `body_size` | 正文基准字号（`render_segments` 判"是否被放大"用） | **12.0** |
| `head_size` | 子标题最小字号 | **13.0**（真标题是 14/16/22/36；怪诞有 **12pt 的缩进正文**，沿用 11.4 会把整句正文渲染成 `###`，实测标题 525 → 179 个） |

`weirdtoc.py` 用**全文字符数分布**自动探测这两个值并写进 `weird-plan.json`
（正文基准 = 占字符数 ≥10% 的最大尺寸；子标题阈值 = 它与上一档尺寸的中点）。
命令行也可用 `--content-bottom` 临时覆盖。**默认值不动**，所以基本集/猎魔人零回归。

### 7. 按整本填，别只填一章

`--all` 是最安全的填法。`assign_by_anchor` 的分区是**相对传入的 `sel` 集合**做的：
只选一部分时，末条目的页码区间会被相邻章的首页内容撑开——实测只填「介绍」时，
「推荐书籍」（P2-2）把 P2 上第一章的正文整段吞了。

同理 `--items` 只适合**补漏**；若补的是章/节封面页，补完必须再按章重填一遍覆盖。

### 8. 书签标题尾部要剥掉「N点 / 见p.Bxx」

原书里这些是**另起一行**印的，所以带尾巴的书签在页面上搜不到整串。
`common.strip_bookmark_suffix()` 负责剥（三个工具共用）：

- 位置在**尾部**，绝不碰中间的英文名——「发明奇才 Gadgeteer 见pp. B56-57」
  剥成「发明奇才 Gadgeteer」，把 Gadgeteer 留给中英剥离那一步判断；
- 整串就是页码引用时返回**空串**（原书标题折行，「见p.B91」自成一个块），
  调用方把这一行整条丢掉；
- 变体要写全：`见p.B49` / `见pp. B56-57` / `见《GURPS异能》，pp94-95` /
  **`见《GURPS生物科技》，`（折行后页码在下半截，没有数字）** /
  `7点` / `90/105/120/135/150点` / `28点/每级` / `6点/等级`。
  写漏一个，标题和正文小标题就会带一串英文尾巴。

⚠️ 它**同时**用于书签定位、标题展示、正文小标题三处，改它要同时回归
「猎魔人 287/287 锚点」和「基本集第二章 39 条」两套。


---

## 猎魔人五书的实现要点（hunternet_toc.py）

这五本和基本集的**根本差别：没有命名目标**。五本的 `/Names /Dests` 全是
`<</Dests 4 0 R>>` + 空 `/Names []`，`get_toc(simple=False)` 只给 (页, x, y)，
拿不到锚点原文 —— 基本集那套最可靠的切分依据在这里完全失效。

### 1. 锚点靠「标题反查」合成

把书签标题去掉空白，在**它标注的那一页**上找这段字，找到就取该 span 的实际坐标，
产出与基本集同形的 `{page, x, y, text}`。实测命中率 100%（287/287）。

三个必须处理的细节：

- **中英混排**。书 4/5 的中文标题与英文印在**同一个 span** 里
  （`引言INTRODUCTION`、`如何使用这本书HOW TO USE THIS BOOK`），书签只给中文那半。
  所以匹配要按**前缀**，不能用整段相等。
- **书签页码会差一页**。书 4 的「硬汉」书签标 p20、标题实际在 p19。
  `synth_anchors` 在本页找不到时往前后各探一页，探到就用真实页码。
- **必须归一化之后再合成锚点**。归一化会删掉书名节点、整体上提层级，
  顺序反了下标就会错位（书 4/5 曾因此命中率掉到 1/42）。

### 2. 层级起点不一，要先归一化

| 书 | 原始形态 | 处理 |
|---|---|---|
| 1 英雄 / 2 使命 | L1 = 书名 / 介绍(简介) / 各章 | 删书名节点，章保持 L1 |
| 4 助手 / 5 应用异种学 | L1 = 书名，章在 L2 | 删 L1，整体上提一级 |
| 3 敌人 | **完全没有书签** | 按字号重建（22pt=章、14.1pt=节） |

判据：看除第一个 L1 之外还有没有别的 L1 —— 没有就说明书在独占 L1。

书 3 重建时两个坑：标题是**中英混排且被拆成多个 span**，必须按行合并（否则
「第一章不死生物THE」+「UNDEAD」会变成两条）；合并后还要卡长度上限
（>34 字的不像标题），滤掉正文里的字号噪声。

### 3. 归属必须按层级嵌套，不能靠页码区间反查

⚠️ **这是最容易错的一步**。书 5 的「角色」和「战役类型」**都起始于 p13**，
若用「谁的页码区间覆盖它」去反查，p13 上的「巫师」会被错挂到「战役类型」下面。
正确做法是 `group_children()` 按下标走一遍层级栈，纯结构判定。

同理，算结束页时**结束页绝不能小于自己子树的最大页**，否则子孙会被挤出父节点
（书 1 的「光学组件」曾因此从「常见装备」跑到「深层设备」）。

### 4. 本工具自带写盘，不复用 book_skeleton

`book_skeleton.book_name_from_title()` 会给标题硬加「篇」字，产出
`GURPS猎魔人1：  英雄篇` 这种脏文件夹名。本批的分类名是**显式给定**的
（`猎魔人/1 英雄`），所以 `hunternet_toc.py` 自己写 stub，
front matter 字段与 `book_skeleton.py` 保持一致。

---

## 《怪诞》的实现要点（weirdtoc.py）

比猎魔人**好办**：它的书签是**直接目标**（`kind=1`），`dest` 里带
`to = Point(x, y)`，x/y 直接可用；猎魔人那边的 dest 是没有坐标的。

但层级更深（**5 级**：章 → 节 → 小节 → 条目 → 子条目），所以建树是**递归**的，
不像 `hunternet_toc.make_items` 是写死的三级。

- 删掉两个书名节点（`怪诞` / `The Weird`），把最顶层压到 L1，**深度保持原样**。
- 锚点：先 `locate_title` 反查（命中就用真实 span 坐标 + 原文，`anchor_cut`
  会优先按锚点原文切），反查不到再退回书签自带坐标（text 留空，走"吸附最近块"）。
  实测 **178/178 = 100%**。
- 有子节点的标 `node_page: True`；**「边栏」也是独立书签**，按独立条目处理。

## 《地城奇幻》的实现要点（dftoc.py，8 个分册共用一个顶层分类）

与怪诞一样走「标题反查合成锚点」，但有两点不同：

1. **命名目标是 WPS 生成的 `wl0/wl1/…`**，不是基本集那种 `<文件>.indd:锚点原文`
   → `book_skeleton.py` 不可用；但书签 `dest` 带**精确坐标**，照怪诞那套即可。
2. **多一层 folder**（`地城奇幻/1 冒险者/…`），所以建树要在条目 category 前多拼一段。

逐本配置在 `BOOKS`（文件名 / folder / 要删的书名节点 / 版心与字号阈值）。要点：

- **删书名节点要用 `H.loose` 比对，不能用 `H.norm`** —— 本批的书名节点带**全角冒号**
  （`GURPS地城奇幻2：`），`norm` 只去空白，比对会漏，结果书名节点留在树里当了空章。
- **head_size 一律写死 13.0**，不要用 `weirdtoc.detect_sizes` 的「≥10% 才算正文档」：
  盟友的 12.0 只占 2.4%、忍者的 12.0+11.1 只占 4.6%，会被误判成标题。
- 每本一个施工图 `work/reports/df-plan-<key>.json`。

### 三本不能自动跑

| 本 | 问题 | 解法 |
|---|---|---|
| 12 忍者 | 67 条书签**全平铺在 L1** | `NINJA["levels"]` 位置层级表（按序号定层级，不用标题匹配，避开「忍者工具」既是能力名又是装备节名的歧义） |
| 怪物4 龙 | **0 书签**，且标题与正文**同字号**（都是 10.4） | `DRAGON["entries"]` 52 条人工骨架 + **专用切段器**（`process_dragon`，绕开 fill_from_pdf） |
| 怪物5 恶魔 | **docx**，672 段全是 Normal 样式 | `DEMON["entries"]` 79 条段号骨架 + `process_demon` 直写 |

- **忍者的 PDF 书签漏了 2 个真标题**（`忍者氏族` / `忍者能力表`，都是 14.1pt）。
  `NINJA["inserts"]` 按 (页, y) 归并回去，归并后校验原有书签相对次序不变。
- **龙的切段器**绕开 fill_from_pdf 的原因：没有字号差 → 标题识别失效；
  属性块（ST/DX/IQ 三栏 9.5pt）与正文在 y 上**交错**（p2 的属性行 y=362.5
  夹在正文 y=355.4 与 y=371.0 之间），表格重建会切成缺值的半张表。
  切段器按「标题精确位置」切片，属性块单独攒、按下一段真正开始时吐出，
  分段判据 = 段首缩进（x≈111）+ 编号条目 + 「上一行句末 + 本行『名：』」。
  标题清洗用 `tidy_raw`（**不能**走 `strip_english`，它会吃掉「酸性（Acid）」的括号英文名）。
- **恶魔**：docx 的标题其实有格式信号（**粗体 + 加大字号**：22/16/14/12pt），
  可用来交叉验证骨架；`read_docx_sequence` 走 `d.element.body` **保序**读出段落与表格
  （`.paragraphs` 会漏掉表格），表格自然落在所属条目里，**不要**再按段号手动注入
  （注入一遍会让《属性》里的 ST 表出现两遍）。粗校版在 `notes` 里标注，正文照收不改。
- `--prune <KEY>`：标题清洗规则一改，id 就会位移，上一次写盘的文件成了孤儿。
  判据用**完整路径**而不是文件名 —— 同一本书里可能有两个目录各躺着一份同名条目
  （实测龙的 `锥形/` 与 `锥形（Cone）/`）。

## 《SP系统（稳定点）》的实现要点（sptoc.py）

散装 txt，**不能靠启发式认标题**：源文件缩进已被压平，
`·你受到了损伤:+1SP。` 这类正文和 `新优势` 这类标题一样顶格；
而 `头脑清醒` 缩进 2、`伤害减免` 缩进 1，缩进根本不是层级信号。

所以用**人工骨架表 `OUTLINE`**：

```python
# (层级, 在原文里用于定位的标题前缀, 展示用标题, 可选的点数注记)
(3, "边栏:我失去了控制", "边栏：我失去了控制", ""),
```

- 定位用**前缀**不用行号：源文件加了空行/改了换行都不影响；
  按顺序前进，所以 `恐惧 Fear`（第 33 行）和 `恐惧（见基本集93页）`（第 171 行）
  不会互相抢。
- 点数注记单独写成 `**±2 点 / ±1 SP**` 当正文首行——标题里挂着点数很难看，
  但直接丢掉又是信息损失。
- 列表：`·` 开头的行转 Markdown 列表，**连续行之间不留空行**
  （否则渲染成一个个独立的单元素列表）。
- 源文件里几处**孤立的「。」**（第 98、121 行）要并回上一段，不能让它自成一段。
- 这份 txt 的内容本来就是成文的，**直接写 `status: draft`**，不必再过
  `fill_from_pdf.py`。

---

## 目录树分隔条

顶层分类太多时，用**纯装饰标签**分组（像 5e 不全书的「——规则扩展——」）。

配置在 `content/_meta/categories.yml`：

```yaml
separators:
  - before: 猎魔人          # 插在这个顶层分类**前面**（须命中 categories）
    text: ——4版扩展——
```

实现要点：分隔条**不是内容条目**（做成条目会被 `check.py` 判缺 front matter、
被搜索索引收进去）。它是树的装饰节点：

- `common.load_separators()` 读配置，`before` 未命中 categories 会忽略并提示。
- `build_site.build_tree()` 顶层排序后按 `before` 位置 `insert` 一条 `{"sep": text}`。
- `contents.htm` 的 `buildSeparator()` 渲染成 `<li class="separator"><span class="sep-label">`，
  **不绑任何事件**；`nav.css` 里再加 `pointer-events:none` 双保险。
- `first_leaf()` / `count_leaves()` / `build_all_html()` 都要跳过 `sep` 节点。
  搜索索引、索引页、书签只遍历 `items` 不遍历 `tree`，所以零影响。

---

## ⚠️ 页面地址必须用 `.htm`，**不要改回 `.html`**（线上事故，2026-09-21）

`build_site.TOPIC_EXT = ".htm"`，正文页是 `topics/<id>.htm`。原因是在
`gurps-buquanshu.pages.dev`（Cloudflare Pages）上实测出来的：

| 请求 | 结果 |
|---|---|
| `GET /topics/SP01-遵守规则，否则就发疯.html` | **308**，`Location: /topics/SP01-éµå®è§åï¼å¦å°±åç¯` ← 中文被当 Latin-1，乱码 |
| `GET /contents.htm` | **200**（`.htm` 不触发这条跳转） |
| `GET /topics/不存在abc.htm` | 200（不存在时不跳） |
| `GET /topics/任意不存在的路径` | **200 + 首页 index.html** ← 托管方兜底 |

事故现场：点任意目录标题 → iframe 请求 `.html` → 308 到乱码路径 → 路径不存在 →
托管方回 200 首页 → **整个站点外壳被塞进正文 iframe**（用户看到的是一屏「目录/全文搜索/字体调整…」），
地址栏还被外壳写回一串乱码 `?page=topics/%C3%A6%C2%B3%C2%9B…`。

配套的三道保险（都别删）：
1. `shell.js: canonicalTopicPath()` 把老 `.html` 归一化成 `.htm` —— 旧书签/旧深链接仍能打开；
2. `shell.js: showMissingPageNotice()` —— 万一正文 iframe 里装的又是外壳，就在正文区写
   「这一页没找到」面板 + 回目录链接，而不是让人看一屏外壳；
3. `build_site` 全量构建时**清掉 `topics/*.html` 残留**（编辑器测试留下过孤儿文件）。
   另：`robots.txt`/`sitemap.xml` 现在也由 `build_site.emit_seo()` 在构建时生成，
   免得改了扩展名 sitemap 还留着一堆失效链接（漏过一次）。

---

## 重灌三件套：暂存 → 审计 → 逐条验收（**改 fill_from_pdf 之后必走**）

> 旧经验是「基本集不能用当前 `fill_from_pdf` 重灌（62 条会变）」——现在有了自动化验收，
> 这条升级成流程，别再靠肉眼逐条看：

```powershell
# 1) 把 content/ 复制到暂存区
#    $PY -c "import shutil,pathlib; src=pathlib.Path('content'); dst=pathlib.Path('work/_stage/content');
#            shutil.rmtree(dst, ignore_errors=True); shutil.copytree(src, dst)"
# 2) 重灌进暂存区（**不要**直接写 content/）
& $PY tools\fill_from_pdf.py --plan work\reports\skeleton-plan.json --all --write --content work\_stage\content
& $PY tools\fill_from_pdf.py --plan work\reports\artillery-plan.json --all --write --content work\_stage\content
#   …其余施工图同理（hplan-*.json 猎魔人五本、df-plan-*.json 地城八册…）
# 3) 审计两边，比完再决定
& $PY tools\audit_text.py --samples 6 --md-out work\reports\text-audit-before-all.md
& $PY tools\audit_text.py --samples 6 --content work\_stage\content --md-out work\reports\text-audit-staged-all.md
# 4) 逐条验收：只把「不变差」的写回 content/（先不带 --apply 看报告）
& $PY tools\refill_compare.py --plan work\reports\skeleton-plan.json --apply
```

**判据（`audit_text.py`）**：整行文字（≥14 字）能否在条目里找到（缺文本）；
条目段落顺序 vs **独立重建**的阅读序（顺序异常）；跨条目断句；表格腰斩/分散。
`refill_compare` 只挡三种「一看就坏了」的情况：变空、暴缩、表格腰斩变多——
顺序/残句这类**条目内相对指标**会误伤「把内容还给正确条目」的搬家，别拿它们当硬门槛。

**逐本接受**：整本书的审计指标变差就整本回滚（用 `work/backups/content-before-*`）。
实测恐怖、怪诞重灌后顺序异常 160→173 / 67→71，就回滚了；火炮法术 80→12、地城1 37→12、
大规模战斗 31→15 则接受。

---

## 目录树：每个标题都能点（需求「只有三角尖管展开」的实现）

- `build_site.synth_node_items()` 给**没有自己页面的文件夹**生成一个「下级页面」索引页
  （`id = node-<sha1 前缀>`、`url = topics/node-xxxx.htm`），照 5e 不全书
  `__generated__/topic-N.htm` 的做法。实测原本有 37 个这样的文件夹（点标题只会展开/收起）。
- 这些节点页**不进** id-map / 搜索索引 / 侧栏索引，只出现在目录树、`all.htm` 与上/下页里；
  目录树里带 `auto:1`，前端据此跳过结构管理右键菜单（它们没有 content 文件可编辑）。
- `contents.htm` 的两热区：三角钮 `.caret-btn`（30×30）**只**负责展开/收起；
  标题（含整行其余地方）**一律**跳页。别把整行点击改回「展开/收起」。
- **点标题不许改三角/展开状态**（用户 2026-09-21 明确要求）：
  `webhelpSetCurrent(url, reveal)` 的 reveal 段必须
  ① 被点节点自己是文件夹时只展开它的**祖先**（从 `parentFolder(selfLi)` 起，不是 `found.closest('.folder')`），
  ② 展开前先 `buildChildren(folder)` —— 懒渲染下 `ul` 是空的，只去掉 `collapsed` 会让
  「三角说展开了、下面什么都没有」，用户得点两次才真展开（实测症状）。
- `nav.css` 里目录字号全部用 `rem`：外壳的「目录与其他界面字体」滑块会写 iframe 的
  root font-size，写死 px 会让滑块失效（老版本就是这么坏的）。分隔条**不许加 border-top**
  （标注栏本身就是分隔符）。

---

## 封面页（node_page）的 category 必须是它自己的路径

**这是踩过的最贵的坑：39 条章引言曾在目录树上完全点不到。**

`build_tree` 是按 category 路径挂节点的：`it.category.split("/")` 逐段建树，
末段那个节点就是"这个条目所在的文件夹"。而 `node_page` 的含义是
「**这个文件夹自己的页面**」，于是：

```python
if it.node_page:
    node["page"] = it      # 一个节点只能有一个页面 —— 后到的覆盖先到的
```

早期 `book_skeleton.py:289` 与 `hunternet_toc.py` 给章/节封面页写的是**父路径**：

```python
"category": f"{root}/{bname}"          # ✗ 错：这是"篇"的路径
"category": f"{root}/{bname}/{ch.title}"  # ✓ 对：章自己的路径
```

后果：同一篇下的 **11 个章封面全部落到「角色篇」这一个节点上**，
互相覆盖、只剩最后一个能点到；其余 10 条章引言在树上彻底消失
（实测 39 条孤儿：角色篇 13 + 战役篇 12 + 猎魔人 14）。

同一模式还让「修正因子」这类**节封面页**去抢章文件夹的页面位。

**现在的规则（三个生成器一致）**：

| 节点 | category |
|---|---|
| 有子节点的节点（文件夹） | **它自己的完整路径** = 父路径 + `/` + 自己的标题 |
| 叶子节点 | **父节点的完整路径**（于是它是父文件夹里的一个条目） |

`build_site.build_tree()` 另加一道保险：同一节点上出现多个 `node_page` 时，
优先取**标题与文件夹同名**的那个，并把冲突写进构建报告的 warnings——
以后不会再无声无息地丢页面。




## ⚠️ 新增顶层分类**必须**建封面页，否则一级标题点不动（2026-09-22《武术》踩过）

目录树里**每个一级标题都必须有自己的页面**（点标题跳页，只有三角尖管展开/收起）。
这本该由「没有自己页面的文件夹自动补节点页」兜住，但 `build_site.synth_node_items()` 里
曾经写着：

```python
if path in have or path.count("/") == 0:
    continue                     # 顶层分类都有封面页；其余已有页面的跳过
```

**「顶层分类都有封面页」是假设，不是保证。** 新分类没建封面页 → 被静默跳过 →
`to_nodes()` 拿不到 `pg` → 输出 `{"n": "武术", "d": [...]}`（**没有 `u`**）→
前端点标题无处可跳，**只能展开/收起，而且不报任何错**。

**两种合法做法（任选其一）**：

| 做法 | 例子 | 说明 |
|---|---|---|
| 建 `content/<分类>/<分类>封面.md` | 11 个分类 | `id=<分类>封面`、`title=`**与分类名完全同名**（否则标签会变成「XXX封面」）、`category=`**分类名本身（单段）**、`node_page: true`、`order: 10000`。生成器：`work/gen_cover_pages.py --only <分类>` |
| 让第一个条目兼任 | 《SP系统（稳定点）》的 `SP01-遵守规则，否则就发疯` | `category` 直接写成**分类名本身** + `node_page: true` |

**第四轮的修法**：`synth_node_items()` 改成只判 `path in have`（顶层同样兜底，会补一个
自动「下级页面」）。**但自动节点页只是兜底**（没有原书名/译者/收录范围），新分类仍应人工建封面页。

**验证（构建后必看）**：该分类在 `TREE` 里必须有 `u`：

```python
import re, json
s = open('site/contents.htm', encoding='utf-8').read()
t = json.loads(re.search(r'var TREE\s*=\s*(\[.*?\]);', s, re.S).group(1))
print([{k: v for k, v in n.items() if k != 'd'} for n in t if n.get('n') == '武术'])
# 必须出现 'u': 'topics/武术封面.htm'；只有 {'n': '武术'} 就是漏了
```

> 同一个坑的「下级」版本：**任何**文件夹（不只顶层）漏了页面都会点不动，
> 所以新增分类时顺手扫一遍 `TREE` 看有没有只有 `n` 没有 `u` 的节点。

**新增顶层分类的配套 4 件事**（详见`项目交接报告.md`「九·补」）：
① `categories.yml` 的 `categories` 加名字（顺序 = 顶层顺序；`separators.before` 要指向该组第一个）；
② `site.yml` 的 `description` 补一句；③ 施工图参数逐本覆盖、不动默认值；④ 按自检模板验收
（`work/reports/自检-武术.md`）。

## 同层节点的排序：min_order 要算上封面页，tie-break 用自然序

`build_tree.to_nodes()` 在非顶层用 `(min_order(子树), 名字)` 排序。两个坑：

1. **`min_order` 必须把 `node["page"]`（封面页）算进去。** 封面页挂在
   `node["page"]` 而不是 `node["items"]`，漏掉的话，「首个条目就是封面页」的
   文件夹会被自己的第一个子条目代表，位置随之后移一格——
   地城奇幻的《19 咒语魔法》就是这么被排到 8 本分册最后的
   （其余 7 本 min_order=2，它是 3，排序还没轮到名字就定死了）。
2. **tie-break 用自然序 `nat_key()`。** 各分册的 `order` 都是**从 1 起、互不相干**
   的计数器，于是跨书比较退化成字典序——「2 地城」会排到「12 忍者」后面。
   自然序把数字段按数值比，`1 冒险者 / 2 地城 / … / 12 忍者 / 19 咒语魔法` 才对。
   中文数字（第一/第二章）不含阿拉伯数字，解析结果退化成原串比较，行为不变。

⚠️ 改这两处的回归判据：整棵树做「父节点 → 子节点相对顺序」的全量对比，
   只允许目标那一层变化（实测 1702 个节点只有地城奇幻那一层变了）。


## 站内编辑器（preview_server.py + editor.js + contents.htm 结构菜单）

Word 式站内编辑：正文/标题直接改，保存写回 `content/**.md` 并增量重建。
开关在 `content/_meta/site.yml` 的 `features.edit`（默认开）。
`打开站点.cmd` 起的就是 preview_server（不再是只读的 http.server）。

### 数据流

    浏览器 contenteditable
      → POST /__edit/save {path, html|body_md, title, base_mtime}
      → md_conv.html_to_markdown()（所见即所得）或直接用源码
      → validate_fm 校验 → 快照到 work/backups/ → 写盘
      → build_site.run_build(only_ids) 增量重建（重渲染该页 + 全量重出 search-index/id-map
        + 标题变了才重建 contents/nav-index/index/all）

### 端点（只监听 127.0.0.1）

| 端点 | 方法 | 作用 |
|---|---|---|
| `/__edit/ping` | GET | 探测服务存在（只读打开时编辑器不注入） |
| `/__edit/meta?path=` | GET | 读 front matter + 正文 + mtime |
| `/__edit/save` | POST | 保存；`base_mtime` 比对防两窗口互覆（409）；title 变了走 metadata 重建 |
| `/__edit/save_batch` | POST | 批量保存（items + ops）；每项可带 `repair` / `force`；失败整包不写并落草稿报告 |
| `/__edit/draft` | GET/POST | 自动草稿：POST `{items,ops}` 原子写 `work/edit-drafts/autosave.json`，`{clear:true}` 清空；GET 读回 |
| `/__edit/find` | POST | 查找：scope = page / folder(同级) / subtree(本层及子层) / all |
| `/__edit/replace` | POST | 替换：**只改正文，front matter 原样重写**（id/category 动不得） |
| `/__edit/structure` | POST | op = newFolder / move / reorder / renameFolder / delete |
| `/__edit/backups` `/__edit/restore` | GET/POST | 快照列表 / 恢复（恢复前也先快照） |

### 易踩的坑（全部实测踩过）

1. **路径基准有两种**：id-map / topic 页 `data-path` 是**相对项目根**
   （`content/地城奇幻/…`，来自 `collect()` 的 `path=C.rel(p)`）；
   服务端 `_safe_content_path()` 统一剥开头的 `content/`，两种写法都吃。
   不要拿 `CONTENT_DIR / rec["path"]` 直接拼 —— 会变成 `content/content/…`。
2. **id-map 的 rec 里没有 id**：`{id: rec}`，rec 内部不带 id。
   `load_id_map()` 已统一注入 `rec["id"]`，下游直接用。
3. **长驻服务会持有旧模块**：`_rebuild()` 每次先 `importlib.reload(build_site)`。
   不然构建代码改了、服务没重启，一次增量重建就把新产物写回旧格式
   （实测：目录树刚加上 id/cat，一次 structure 操作就把 contents.htm 打回旧版）。
4. **同端口会被抢**（Windows + SO_REUSEADDR）：起服务前先确认 8899 没有残留
   监听（`netstat -ano | findstr 8899`）。两个服务同时监听时连接随机分配，
   症状是"有人拿到新文件有人拿到旧文件"，极难排查。
5. **结构操作绝不改 id**：站内交叉链接全靠 id。移动/改名只动
   `category` + 文件路径 + `order`；同层重排发完整 `order_ids` 列表。
6. **find 的 scope=book 已废除**：「一本书」在不同分类下含义不一
   （地城奇幻是 8 册一组，恐怖/怪诞是顶层即一本），改成了无歧义的
   page / folder(同级) / subtree(本层及子层) / all。
7. **shell 的 `?page=` 必须带扩展名 `.htm`**：`canonicalTopicPath()` 不会补扩展名
   （但会把老的 `.html` 归一化成 `.htm`）。编辑器跨页跳转（查找结果点击）传的是完整
   `topics/xxx.htm`。
8. **`打开站点.cmd` 必须纯 ASCII**（cmd.exe 按 OEM 码页读 .cmd，混入非 ASCII
   会炸整个脚本）；改它只能走 `work/_write_cmd.py` 这种脚本生成。
9. **树的右键菜单需要 id/cat**：`build_tree.clean()` 会把节点裁到最小，
   id/cat 是为编辑器加回去的；普通浏览用不到但删了菜单就瞎。
10. **改完前端必须整站重建，长住服务必须重启**：`site/assets/*` 是 templates 的复制品，
   只改 `tools/templates/` 不跑 `build_site.py` 等于没改；只重建不重启 preview_server，
   `/__edit/*` 仍是旧代码（旧服务不认 `repair`/`draft`，前端会自动降级到只读草稿+强存）。
11. **保存失败绝不能只 alert**：必须先把 pending 落到 localStorage / 服务端 autosave，
   再弹可操作弹窗；否则用户一刷新就全丢（2026-10-23 的 27 页就是这么差点丢的）。

### 增量重建

`run_build(content, out, only_ids={...}, metadata=bool)`：
增量只重渲染指定条目 + 全量重出 search-index/id-map（秒级）；
`metadata=True` 才重建 contents/nav-index/bookmarks/index/all（标题/结构变了）。
不做陈旧清理、不重写 `.build-manifest.json`（那份清单只对应全量构建）。

### ⚠️ 保存后**当即生效**，不用发布到公网（2026-09-23 澄清）

用户报过「编辑功能好像没用 / 改了保存后看着还是原来那样」。实测结论：

- **本地保存 = 当即生效**：`_do_save` → 写 `content/**.md` → `_rebuild([id])` →
  `site/topics/<id>.htm` 重生成 → 编辑器 `location.reload()`。
  实测链路：md 落盘 `16:23:38` → 对应 `.htm` `16:23:44`（**6 秒**）。
  保存成功的 toast 会把重建耗时写出来（`已保存并本地重建（0.62 秒）`）。
  `发布到公网.cmd` 只是把 `site/` 快照推给别人看，**不是**本机看到改动的前提。
- **「还是加粗的」的真原因**：段首退格或「在标题里粘贴整段」会把正文并进标题，而
  `topic.css` 给 `h1..h6` 统一 `font-weight:700` —— 在标题里怎么「取消加粗」都不会变。
  现在四层一起挡：
  - `editor.js` 工具条的**块级格式指示器**（光标落在标题上会变红显示「标题 H4」）；
  - 粘贴时若光标在标题里、内容含块级标签或换行，**自动移到标题下面**；
  - 段首 Backspace / 标题末尾 Delete 的 `beforeinput` 守卫：把「标题 + 段落」合并成普通 `<p>`；
  - `md_conv.html_to_markdown()` 清剪贴板注释、把标题里的块级子节点还原成标题后的段落；
  - `preview_server` 用 `heading_is_strong()` 判定「标题塞正文」，批量保存先自动 `repair`，
    仍失败才弹窗；只有 409 / front matter 硬错误不允许强存。
- **批量保存失败必留痕（2026-10-23 事故后加的）**：批量保存只要有一页没通过校验，
  **整包不写盘**（防半存），但会立刻落一份机器可读报告：
  `work/edit-drafts/<时间戳>/{drafts.json,report.json,report.md,pages/}`，固定指针
  `work/edit-drafts/LATEST.json`；`report.json` 的 `errors[]` 带 path / title / error_kind /
  error / line / preview / headings，agent 可按它逐页重存。
  前端同时在 localStorage 存 `webhelp.hb.draft.v1`，刷新/关标签后由草稿条恢复；
  保存失败弹窗会显示服务端草稿目录。报告目录保留最近 20 份，自动草稿保留 1 份。
- **`nav.pager` 必须排除在编辑区外**（上一页/下一页是构建生成的）：
  `editor.js` 的 `editableRegion()` 与 `md_conv.html_to_markdown()` 的排除选择器
  两处都要挡；漏一处，**每保存一次就往正文末尾追加一行「‹上一页 ›下一页」的链接文本**
  （2026-09-23 事故：`content/武术/第一章 历史/MA0301-…md`，
  `check.py` 连带报两条「站内链接指向不存在的条目」）。
  `preview_server._sanitize_body()` 还会兜底把老文件里的残留剥掉。

### 第七轮：改成 Word 级（2026-09-23）

用户原话：「你把操作台放在最下面，我选中文本后还得哼哧哼哧往下翻……
我要的是向 word 看齐的全面编辑功能」。这一轮补齐的东西：

| 能力 | 实现 | 要点 / 坑 |
|---|---|---|
| 工具条固定在最上面 | `editor.js` 用 `body.insertBefore(toolbar, body.firstChild)`；CSS `position:sticky;top:0` | **必须插到 body 最前**：粘性定位只能「粘在它自己所在文档流位置往上滚时」生效，以前 `appendChild` 到末尾，工具条永远躺在页面最下面 |
| 「页面 ▾」菜单 | 工具条上：新建同级/子页、移动到…、移到顶层（独立）、上移、下移、删除本页 | 数据来自 `/id-map.json`；复用 `api("structure", …)`，没有新协议 |
| 超链接可改可删 | 编辑态点 `<a>` → 同一对话框；`Ctrl+K`；填纯 id 自动补 `topics/<id>.htm` | |
| 目录树拖动改层级 | `contents.htm` 每个 `li` 可拖；落点分「前 35% / 后 35% / 中间 30%（仅文件夹）成为子级」 | 见下面《拖动与子树移动》 |
| 空一行能存下来 | 空段落 → `<div class="hb-gap"></div>`；「空行」按钮插同一个标记；`topic.css` 给 1.1em 高 | 以前空段落被 `md_conv` 整个丢掉 —— 用户「空一行保存后都没变化」的根因 |
| 分隔线 | 「分隔线」按钮 → `insertHorizontalRule` → markdown `---` | `md_conv` 的 `hr → ---` 双向本来就通 |
| 加粗小标题 | `build_site.postprocess()` 给「整段只有一个加粗」的 `<p>` 打 `class="bhead"` | CSS `font-size:1.15em; margin:2em 0 1.4em`，`:first-child` 不加顶距 |

#### ⚠️ 拖动与子树移动（`moveNode` / `newPage` / `delete with_subtree`）

- 客户端只发「根 id + 目标父路径」，服务端 `moveNode` 算出新路径后把整棵子树的
  `category` **前缀**一起改写（照 `renameFolder` 的写法）。
  **旧的 `move` 会压平嵌套**：它把 `idsUnder()` 收集来的每个 id 的 `category`
  都设成同一个 `target_cat` —— 文件夹的子文件夹、孙条目全变成同一层散条目。
- 移动后**整体平移 `order`**，让子树落在目标层级末尾而不打乱其内部顺序。
- `newPage`（`mode: sibling|child`）：`child` 会把当前页**下沉一级**变成文件夹节点
  （`node_page: true`）再建子页 —— 这是这套「category 即路径」模型的要求。
- `delete` 带 `with_subtree` 时按 category 前缀把整棵子树一起收进 `work/trash`；
  不带就只删给的那些 id。**文件夹页只删自己会留下点不到的孤儿**，客户端会提示「连同 N 个子条目一起删」。

#### ⚠️ 编辑器两个「一直存在」的 bug（第七轮顺带查出）

1. **`BY_URL[url].id` 永远是 `undefined`**：构建产物 `site/id-map.json` 的记录里**没有 `id`**
   （id 只在最外层的键上；`preview_server` 的内存副本会补 `rec["id"]`，但**服务给浏览器的文件没有**）。
   结果**目录树右键的「移动 / 删除」发出去的都是空 id，服务端静默什么都不做**。
   `contents.htm` 的 `loadIdMap()` 改成 `Object.assign({id: k}, IDMAP[k])` 一并修掉。
2. **编辑区插入位置**：`editableRegion()` 原来把 `.hb-region` 插在 `footer.topic-source` 前，
   而 `nav.pager` 也在 footer 前 → **一进编辑态「上一页/下一页」就跑到正文上面去**
   （用户 2026-09-23：「前一页后一页是放在正文之后，不是之前！」）。
   改成插回**第一个可编辑元素的原位置**；挑锚点时要**跳过元素之间的空白文本节点**，
   否则 ref 会落到 `<h1>` 上、region 跑到标题前面。

#### 验收脚本

- `work/_verify_editor.js`（**对 preview_server 跑**，静态服务下编辑器不注入）：
  工具条位置/sticky/滚动可见、**编辑态块顺序**、页面菜单七项、拖动 payload。
  拖动那几项用 `page.route` 把 `/__edit/structure` 拦下来做桩 —— 既验 payload 又不真动内容。
- `work/_verify_save_fix.js`（同样对 preview_server 跑，保存接口用 `page.route` 打桩）：
  标题内粘贴块、段首退格合并、失败弹窗 + localStorage 草稿、刷新恢复条、自动 repair 重发、
  force 强存、导出 JSON。改保存链路必须两套都跑。
- `work/_verify_opt.js` 里另加了**阅读态**的块顺序断言。


## 《魔法》的实现要点（dftoc.py 的 mode="font"，字号建骨架）

源 `文本/GURPS魔法.pdf`：378 页、Word 2019 导出、**单栏**、中文 72%、**0 图片**、无页脚。
**书签只有 28 条 L1（章）**，没有 L2/L3、也没有命名目标 → 层级只能靠字号重建。

### 字号 → 层级

| 字号 | 含义 | 条数 |
|---|---|---|
| 26pt | 章 | 28（**取书签，不用字号**） |
| 18pt | 法术名 / 大节 | 978 |
| 16pt | 小节 | 159 |
| 14pt | 炼金药剂名、句法魔法小节 | 74 |
| 12pt | 正文 | — |

配置：`"mode": "font"` + `"font_levels": [(17.0, 2), (15.0, 3), (13.0, 4)]`
+ `"font_max": 19.0`。合计 **1239 条**。

### 三个必须注意的点

1. **`font_max` 不能漏**。章标题是 26pt，字号识别一律 >= 17 就判 L2 —— 不设上限的话
   26pt 的 45 行会再生成 20 来条假章节（实测第一版多出 21 条）。章已经由书签提供，
   26pt 直接跳过。
2. **章标题优先取书签**。PDF 页面上印的是「第一章-魔法总纲PRINCIPLES OF MAGIC」
   （短横线 + 英文），书签里是「第一章：魔法总纲」。书签版本更规范，而且带精确坐标。
3. **标题会折行**。26pt 45 行→28 章、16pt 163 行→159 条。合并判据：**同页 + 同层级
   + 同来源（书签/字号）+ y 差 < 字号×2.2**（16pt 折行差 31.2 < 35.2 ✓，
   两条独立标题差 62.4 > 35.2 ✓）。只合并同来源的相邻行，书签与字号标题之间不合并。
   `--book MG --show-merge` 可打印合并明细人工核对。

### 英文原名存 tags（`en_tags`）

法术名是中英混排（「净化空气Purify Air」「辐射吐息（VH）Breathe Radiation」）。
展示按站规剥英文，原名进 `tags`。做法是 `latin_of()`：**取最后一个中文字之后的那截**
—— 不能取「第一段 ASCII」，因为难度标记「（VH）」也是 ASCII，会得到
「VH）Breathe Radiation」。再剥掉开头的难度标记、中点括号、引号，纯点数缩写
（「（36CP）」）不入库。

⚠️ **全文搜索不索引 tags**（`build_search_index` 只吃 title + body）。
tags 的出口是侧栏「索引」页（`nav-index.htm` 的 `k` 字段，显示为
「净化空气　·　Purify Air」并参与过滤）。要在**正文搜索**里也能搜到英文，
得另外往正文里写一行原文。

## 坑：块尾标题与 `split_tail_headings` 开关

`fill_from_pdf.read_pages()` 把一个 PDF block 拆成标题块 / 正文块时，
**默认只认块最前面那几行大字号行**（`lead`）。这在 InDesign 出的书（猎魔人、
地城奇幻）上没问题——标题独占一块。

但 Word 导出的单栏版面会把「**上一段的正文**」和「**下一个条目的标题**」并进
同一个 block：`《魔法》p35` 的块 = 「参考气象系下的同名法术。」+「控风术Wind」。
只认前导的话，标题被并进上一条正文 → 切分点整体错位一格 →
**每条都拿到上一条的内容，自己的正文丢给下一条**（实测 1239 条里 75 条空、
其余串位）。

修法是让「块内任意位置的大字号行」也算标题，但**必须做成开关**：

    SPLIT_TAIL_HEADINGS = False        # 默认关 = 历史行为
    施工图里写 "split_tail_headings": true 才打开

⚠️ **绝不能默认打开**：InDesign 的书里正文块中间本来就夹着大字号行，
打开会把正文绞碎——实测《猎魔人 2 使命》的第一章从 28703 字被切到 1854 字。
目前只有 **《魔法》/ 地城奇幻1 / 地城奇幻5** 打开（前者的串位必须修，
后两者验证过是纯改善：残句归位、标题独立、表格归属修正）。

改动后做过全库回归（对比重灌前后逐条 diff）：
猎魔人 5 本 0 差异、地城奇幻 2/3/12/19 与怪诞 0 差异、恐怖 0 差异、
地城奇幻1 6 条改善、地城奇幻5 2 条改善。
**《泛统基本集》不适用当前 fill_from_pdf 重灌**（62 条会变，成因是历代改动累积，
不是本开关），要重灌得先逐条验收。


## 《灵能科技》《神恩》（书签齐全，标准流程）

- 灵能科技：64 页 Word 2016，书签 55 条（L1×5/L2×10/L3×40）全带坐标；正文 10.6pt，
  **12pt 是中间档**（表头类文字 542 字），head_size=13.0 正好排除；content_bottom=768。
- 神恩：21 页 WPS，书签 61 条全带坐标；正文 10.4pt；**有页脚**（「神恩9」书名+页码在
  y≈760，与正文底 762 只差 2pt）——content_bottom=765，页脚是否残留要看抽查。
- 教训：**别看到 12pt 就当正文或就当标题**，先看它在全书出现多少、出现在哪
  （灵能科技的 12pt 是表头说明，神恩的 12pt 是条目内小标题）。

## 《大规模战斗》（0 书签 + 双栏 + InDesign，字号建骨架的进阶坑）

46 页 Letter（612×792），**0 书签**，双栏（左 x0≈60-68、右 x0≈313-340）。字号：
36pt=章(23 行) / 24pt=节(62) / 12pt=表头(107) / 10pt=正文 / 11pt=表格内文字 /
18pt·14pt=引文块 / **30pt=页脚章节名**（每页一条！）。

1. **页脚比正文还大**：30pt 的 `Elements And Forces` 印在 y≈752，必须靠
   `content_bottom=740` 在 `levels_by_font` 里过滤（**y 过滤是这本书加的**，
   之前字号模式不看 y）。
2. **页眉里有 InDesign 色板名**：左上角 `Cyan`（26.2pt MyriadPro），字号正好落进
   节标题区间 → 加 `font_include: ["SourceHanSerifCN"]` 只认正文衬线体。
3. **36pt 既印章名也印大节名**（「第一章：元素与军队」和「基础」同为 36pt）→
   `font_levels` 只给到 L2，再用 `level_overrides`（`^第X章`、`^附录` → L1）提级。
   最终 84 条 = 6 章/附录 + 17 大节 + 61 节。
4. **折行合并必须加"同栏"判据**：双栏书左右栏的标题 y 常只差十几个点
   （p7 左栏「运输重量(WT)」y=495.2 vs 右栏「费用」y=482.6，差 12.6），
   光看 y 差会把两栏的标题并成一个。判据：`|Δx| <= 字号`（折行的行内 x 基本不变）。
5. head_size=13.0（**12pt 是表头**，设成 11 会让表格被切碎）。

⚠️ **《泛统基本集》要走「重灌三件套」**（见上文）：直接 `--all --write` 会有一部分条目变差
（历代改动累积 + 归属规则演进），必须先写暂存区、审计、逐条验收。

## 《火炮法术》（0 书签 + 标题与正文同字号同粗细，只能靠字体）

82 页 WPS，**0 书签**，全书 2013 行里 2011 行都是 15.9pt 且**无加粗**——
字号、粗体全失效，唯一信号是**字体**（`mode="font_name"`，`read_pdf_lines_ex` 带字体）：

| 字体 | 层级 | 条数 |
|---|---|---|
| 黑体 SimHei | L1 大节 | 3 |
| 楷体 KaiTi | L2 学派/节 | 30 |
| 仿宋 + 以「（非常困难）」等难度标记收尾 | L3 法术 | 49 |

`spell_re` 用 `^.{2,22}[（(](?:非常困难|困难|极易|容易|普通)[）)]$`。
预演清单 82 条与预期完全一致，锚点 82/82。

⚠️ 已知瑕疵（**已修**）：WPS 导出时**一行一个 block**，段首缩进判据（x0 > left+5）失效。
修法是施工图里写 `"para_cont_x": 70.8`（续行左缘；段首缩进在 x≈102.8），
`read_pages` 结尾的 `merge_cont_paras()` 把贴左缘的正文块并回上一段。
实测顺序异常 80 → 12，正文也从「一行一段」还原成正常段落。

## 《武术》（书签完整，但版式有 6 个坑 → 6 个可选开关）

源 `文本/GURPS武术1.04.pdf`：398 页 A4，**Word 2016 导出、单栏、0 图片、无页眉页脚**
（全文无 9pt 行）→ `content_bottom=800`。书签 **298 条（L1×12/L2×36/L3×250）** 全带精确坐标、
`/Names` 为 null → 走「标题反查合成锚点」，**299/299 命中**。

⚠️ **反直觉：这本书不能走 `mode="font"`**。书签在 L1/L2/L3 上是**完整**的——
26pt(29)/24pt(143)/22pt(13) 三个字号档的真标题书签**漏 0 条**。真正没进书签的是
**495 个 14pt 技法/技能**（悬挂缩进 x0≈115/120），用户决定让它们**留在父条目里当正文小标题**
（`_clean_slice` 之外由 `read_pages` 按 `head_size=13.0` 渲染成 `###`，同《灵能科技》）。
所以走**默认书签分支**即可（`key=MA`，`root=武术`，`nodes` **不删**书名节点——
p1 封面有「翻译：76 号」署名，同《神恩》DV01 的做法）。

### 六个必须开的开关（全部是**新增可选键**，别的书不配 = 行为与今天完全一致）

| 施工图键 | 不修会怎样（实测） | 判据 |
|---|---|---|
| `single_column` | **整体串位一格**：单栏书里「居中大标题 + 英文原名」的 x0（≈195-290）与正文（90）差得远，栏位探测把它们当成**第二栏**（p2 实测 `bands=[90.0,232.5]`）→ `order_page_items` 按 (带,栏,y) 排序时**标题排到自己正文后面**。MA01 装进了 p2 简介的正文 | 只留最左一条栏边界 |
| `dedupe_dup_headings` | **边栏正文被上一条吞掉**：边栏标题**页面上印两遍**（框外一行页面级 16pt + 框内一行），两行用词**常只差一个字**（创造/创建、正规/正统、动作/操作、VS/与）→ 框内那行被 `stop` 当成"下一个标题"，边栏只剩 10~16 字 | 同页 + 都是 head + y 差 ≤100 + 编辑距离 ≤2 |
| `shots_count_headings` | 封面页（p1 只有「GURPS武术/翻译版/翻译：76 号」三行短标题）被当成"整页表单"**影印**，还配一句错提示 | 标题块也算"这页有文字" |
| `cap_depths: [1]` | **章封面变垃圾袋**：`cap` 把**文件夹级封面页**也当章边界 → 「文件夹首页上的上一节续排正文」被卡掉，掉给章封面（MA06-第四章 混进「宗教比武」「司法决斗」等比武竞赛内容） | 只认 category 含 1 个斜杠的封面页 |
| `covers_in_pool` | 同上：封面页被降到第 3 层兜底，文件夹封面页自己的引言也会被抢 | 封面页与正文节同池竞争 |
| `anchor_prefer_heading` | **短标题被正文段抢走**：书签标题「武器」，而 p338 边栏箱内正文首句是「**武器**不是在真空中进化…」→ `locate_title` 按"最靠上"挑中**正文段**，整段边栏正文归了「武器」 | `locate_title` 优先取**最短命中**（= 真标题） |

> ⚠️ `anchor_prefer_heading` 由 `dftoc.process()` 临时置 `H.PREFER_SHORT_TITLE`，**用完立刻复位**，
> 免得 `--auto` 多本之间串味。

### 配套修的审计工具

`audit_text.py` 的 `load_plans()` **只透传 4 个字段**（file/pdf/items/content_bottom），
`single_column` 被丢掉 → `read_page` 的"独立重建阅读序"照旧分栏、还会把**每个整宽段落**
当成「跨栏大标题」（正文段落本来就整宽，不到 42pt 高就命中）→ 参考序退化成
"先段落后标题" → **正确的内容被判成满屏倒置（实测 221/299）**。
修法：`load_plans` 补透传 `single_column`，`read_page` 在单栏时**同时关掉分栏与分带**，
退化为纯 y 序 → **顺序异常 221 → 0**。

> 同类单栏 Word 书《灵能科技》也是 40/55（73%）——它们没配 `single_column`，所以数字仍然虚高；
> 想拿到可信顺序指标，给它们的施工图补上这个键即可。

### 实测结果（2026-09-22 入库）

299 条｜锚点 299/299｜页码覆盖 398/398｜无归属块 0｜行覆盖 **97.86%**（缺口全是英文原名剥离）
｜顺序 **0**｜跨条断句 **0**｜表格 **0/0**｜空条目 **4**（封面 / 无引言的文件夹封面 / 原书就写「略」）。

## 已知遗留（四本新书）

- 大规模战斗少数跨栏节（「费用」等 3 条）与神恩 p10 的表格，内容挂到了相邻条目
  —— **内容没有丢**（字量对账：灵能 94% / 神恩 100% / 大规模战斗 104% / 火炮 100%，
  差值是封面装饰与条目间重叠），全站搜索能搜到，但所在条目不对。
  根因是 anchor 切分在「表格紧跟标题」「跨栏节」两个场景下的归属，与地城奇幻
  人物卡连排是同一族问题，要修得动 assign_by_anchor 的栏带归属。
- 灵能科技 129 个正文小标题保留在条目内（原书四级以下的小节没成条目，正常）。


## 文本清洗（text_fix.py）—— 八条规则与它们的判据

**默认 dry-run**，报告落 `work/reports/textfix-dry.md`；`--write` 才写盘（每个文件先快照到
`work/backups/textfix-<时间>/`）。可以 `--rules R5,R6` 只跑某几条、`--book <分类>` 只跑一本。

| 规则 | 干什么 | 实测规模（2026-09-23 全库） |
|---|---|---|
| R1 | 合并无谓换行（上一段没有句末标点 + 下一段不是新块） | 1059 |
| R2 | 软连字符还原（`Direct-ion` → `Direction`，靠全库词表判定） | 36 |
| R3 | 标题中英同行 `#### 中文` + `#### English` / `*English*` → 一行 | 946 |
| R3b | 若该中文标题**就是本条目的 title**，把英文并进 front matter 的 `title`，两个块都删 | 83 |
| R4 | 行尾类型数字 →（心理・生理）（只自动改标题行） | 37 |
| R5 | **空格清洗**（十条子规则，见下） | 17540 |
| R6 | **优劣因子加粗**：`**特殊增强因子**` / `**吸收(Absorption)：**正文` | 415 |
| R7 | **逐字碎块合并**（PDF 分散对齐把中文拆成一字一块） | 34 |
| R8 | **去掉正文首行的重复裸标题**（页面会把标题显示两遍） | 160 |

### R5 的十条子规则（用户 2026-09-23：「取消无意义的空格，尤其是数字前后，代表骰子的 xd 后面」）

`3 d 6`→`3d6`｜`1d 秒钟`→`1d秒钟`｜`15 点`→`15点`｜`第 4 页`→`第4页`｜
汉字间 2+ 空格（`次  要  属  性`→`次要属性`）｜全角标点前的空格｜句读后的前导空格｜
括号内首尾空格｜`p. 12`→`p.12`｜行尾空格。

**明确不动**：拉丁/数字之间的连续空格（属性表 `ST: 38  HP: 38` 的对齐）、
中文与拉丁之间的空格（`d6 HP`、`p.B192`）、代码围栏内。

### ⚠️ 六条必须记住的坑

1. **R3b 只能清 `parts[0..2]`**（中文标题 / 分隔符 / 英文块）。
   多清 `parts[3..4]` 会**删掉正文第一段** —— 2026-09-23 踩过：83 个条目首段被吞，
   武术行覆盖 96.6%→95.4%、错位 19→86，全库缺失行 1809→2243。
2. **R6 的「拆出粘在段尾的标签」必须当场加粗，且小节扫描要按『行』找标签**。
   拆出来的标签是同一个块里的两行；若按块匹配，`in_section` 判不出来，
   后面的因子名全都加不上粗（《天生武器》两个标签拆开了却没变粗）。
3. **`**名字：**正文` 这种写法在 CommonMark 里根本不成立**（加粗/斜体通用）。
   收尾的 `**` 前面是标点、后面是汉字 → **不是「右翼」分隔符** → 整串被当普通文字，
   页面上直接显示 `**吸收(Absorption)：**你的DR…`（2026-09-23 实测 415 处全没渲染）。
   所以 R6 输出的是**内联 HTML `<strong>名字（中+英）：</strong>`**；
   `md_conv._emph_md()` 也加了同款规则：**以标点收尾**的加粗/斜体一律还原成 `<strong>/<em>`，
   保证「编辑器保存 → 再渲染」不掉加粗。**以后写 `**…：**` 一律是坏的**，
   `check.py` 现在会报这一条（注意 `**狂轰滥炸！**（75 条）`、`***斜体加粗***` 是合法的，别误伤）。
4. **front matter 一律走 `common.parse_front_matter` / `dump_front_matter`**。
   自己写逐行 `key: value` 正则认不出 `source:` 嵌套块，
   `dump` 时会写出 `{notes: …}` 这种 Python dict 字面量，id/title/category/source 全丢
   （2026-09-23 踩过：12 个文件、check.py 当场 22 个问题）。
   `work/merge_dup_nested.py` / `work/fold_title_pages.py` 就是为此重写过的。
5. **R9（基本集页码汉化）必须先把 `audit_text.loose()` 的口径改好再写盘**，否则假报「丢字」：
   `基本集第424页` 与 `第B424页` 在审计眼里不是同一串。踩了三层：
   第一版映射丢了「第」→ **+602 行**；改成全量剥离又**吃掉了正文里的字母**
   （`LIGHT CLUB 271`、`消耗FP111`）→ 9 个文件假差异；
   最终每条规则**必须带「页」或带「B」当锚**，且 `B(\d+)页` 那条**不能加 lookbehind**
   （原文 `(第272、B276页)` 去标点后是 `272B276页`，B 前面是数字）。
   还要给**短行**兜底：shingle 是 10 字窗，归一化后不足 10 字的行凑不出窗 → 永远判「找不到」，
   改成「整行是否出现在全书语料里」。修完 R9 的净影响是 **+1 行**。
6. **验证「纯改写」类规则，用不变量而不是数字**：R9 是纯改写，于是拿旧/新正文各自的
   `loose()` 规范形**逐字比对** —— 4170/4179 完全相同、其余各差 1 个标记字符，
   直接证明没有文字丢失。这比看缺失行总数可靠得多。

### 第七轮新增：R9「基本集页码汉化」

`B` = Basic Set = **基本集**。用户 2026-09-23：「p.B.xxx…该翻译成基本集第 xxx 页，
而不要翻译成第 Bxxx 页」。六条规则按从具体到宽泛：

| 形态 | 例 | 变成 |
|---|---|---|
| ① `第B<n>页` | 见第B424页 | 见基本集第424页 |
| ② `p./pp. B<n>` | (p. B171)、pp. B12-13 | （基本集第171页）、基本集第12-13页 |
| ③ 糊掉的 `PB<n>` | 自控检定(PB120) | 自控检定(基本集第120页) |
| ④ `（B<n>）` | （B20） | （基本集第20页） |
| ⑤ `见/参见/查阅B<n>页` | 参见B428页 | 参见基本集第428页 |
| ⑥ 裸 `B<n>页` | 影响(B20页) | 影响(基本集第20页) |

外加：整段就是 `see p. B67` 时 `see` → `见`。
**不动**：本页页码（`第16-17页`）、`p.25`、`TL5`、`SM+1`。
实测写盘 **1580 处 / 713 个文件**。

### 改完 text_fix 之后怎么验收

```powershell
& $PY tools\text_fix.py --rules R5,R6 --samples 5    # 先看报告（默认 dry-run）
& $PY tools\text_fix.py --write
& $PY tools\check.py                                  # 必须 0 问题
& $PY tools\audit_text.py --samples 2 --md-out work\reports\text-audit-r6.md
```

**`audit_text.py` 的口径**（2026-09-23 修过两处，否则会误报）：

- 「全书都找不到」的语料是**同一顶层分类下 content/ 的所有条目**，不只施工图里的条目
  —— 否则把内容并进封面页（如《武术》的出版历史/关于作者）会被判成「真丢了」。
- 条目的**标题**也算「这一条的文字」—— 否则把英文副标题并进 `title` 之后，
  英文那行会「全书找得到、但不在本条目里」，被误判成「错位」（武术 错位 22→86）。

### 实测：八条规则写完，全库**零回归**

13 本书的行覆盖率、缺失行、错位、顺序四项指标**逐本比对前后完全一致**
（缺失行合计 1809 → 1809，`work/reports/text-audit-before-r6.md` 对 `text-audit-r6.md`）。
比对方法：拿 `work/backups/textfix-<ts>/content/` 里**被改过的文件**覆盖回当前 `content/`
副本（**顺序不能反**：当前文件先放、备份后覆盖），再用同一版 `audit_text.py` 审计两边。

### 什么时候必须重跑

**每次重灌（`fill_from_pdf.py --write`）之后都要重跑一遍 text_fix。**
重灌会整段覆盖正文，把清洗成果冲掉 —— 2026-09-21 就是这么丢的：
13:34 跑过 R1 1031 / R2 34 / R3 938 / R4 32，21:00 重灌基本集之后全被覆盖，
2026-09-23 复查时 R3 形态又冒出 152 处。


## 《天生武器》《仪式路径魔法》《元科技》（2026-09-23 入库）

三本都是**真实文本层、0 图片、无印刷目录/版权页**，走 `dftoc.py --book NW/RP/MT`。
施工图参数与踩坑全部写在 `tools/dftoc.py` 里各自的配置块上方（读代码先读那段注释）。

| 书 | 页 | 书签 | 版式 | 关键配置 |
|---|---|---|---|---|
| 天生武器 | 4 | **0** | **双栏** | `mode:"font"` + `font_include:["Bold"]` + `font_max:17.0` |
| 仪式路径魔法 | 115 | 217（4 级） | 单栏，22/16pt 标题居中 | `single_column` + `split_tail_headings` |
| 元科技 | 46 | 70（3 级） | 单栏，表格页被聚成 4 个假栏 | `single_column` + `split_tail_headings` |

### 天生武器的两个要点（4 页小册子最容易被版式坑）

1. **12pt 混装**：4 行非粗体**引文**（罗根/毒蛇/——《金刚狼2》）＋ 4 行粗体**真小节标题**。
   纯字号判据必然误伤一边 → 用 `font_include: ["Bold"]` 按**字体**滤
   （引文是 `DengXian`、真标题是 `DengXian-Bold`）。
2. **不要产出 L1**：18pt 篇名「天生武器」就是书名（= 分类名），让它成条会在目录里多一层
   `天生武器 › 天生武器`（用户明确反对的套娃）→ `font_max: 17.0` 跳掉；
   12pt 粗体「天生武器」（优势本体）与 14pt 平级 → `font_levels` 第一档给 2 级，
   于是它无子级、直接挂顶层分类。最终 6 条：
   `天生武器 / 特殊情况（天生武器和近战部位·天生武器与技能·天生还是固有?）/ 范例能力`。
3. **不要走 `entries` / `cut:"dragon-manual"`**：`read_pdf_lines()` 按 `(y,x)` 排序**不分栏**，
   本书左右栏 y 完全相同 → 正文逐行交错；且 p1 有两个同名「天生武器」，
   `locate_exact()` 取第一个匹配 → 第一条空、第二条吞整本，**且不报错**。

### 实测（2026-09-23）

| 书 | 条目 | 锚点 | 页码覆盖 | 行覆盖 | 顺序 | 断句 | 表格 |
|---|---|---|---|---|---|---|---|
| 天生武器 | 6 | 6/6 | 4/4 | **100.00%** | 0 | 0 | 0/0 |
| 仪式路径魔法 | 217 | 217/217 | 115/115 | 97.77% | 0 | 3 | 0/0 |
| 元科技 | 70 | 68/70 | 46/46 | 95.43% | 0 | 0 | 0/0 |

元科技 2 条锚点未命中（`物品普及性的缩放成本`、`Perks`）退回坐标兜底，内容正常。



## 手机/局域网使用（preview_server --lan + 移动端优化）

### 怎么用

1. 双击根目录 **`手机访问.cmd`**（纯 ASCII，脚本生成）→ 起 `preview_server.py --lan`
2. 终端会打印手机地址与 4 位口令：
   `http://192.168.x.x:8899/index.htm`　口令：`1234`（`--lan` 不给就随机生成）
3. 手机连**同一个 WiFi**，浏览器打开那个地址（或扫 `work/preview-qr.png`）
4. 不给口令 = **只读**（能看能搜不能改）；想改就在页面上点「✎ 启用编辑」输一次口令，
   之后存在 localStorage 里
5. 手机上还能「添加到主屏幕」（PWA），全屏阅读、断网也能看已读过的页

⚠️ **Windows 防火墙**：Python 第一次监听 0.0.0.0 会弹窗，点「允许访问」。
漏点了用管理员身份跑：
`netsh advfirewall firewall add rule name="BuQuanShu-8899" dir=in action=allow protocol=TCP localport=8899`

### 口令怎么做的

`--lan` 时生成 4 位口令，`/__edit/*` 的**写操作**校验 `X-Edit-Token` 头（或 `?t=`）。
`/__edit/ping` **不校验**，它返回 `edit_ok` 让前端知道「能看不能改」：
没口令就只注入「✎ 启用编辑」，有口令才注入工具条和校对条。
口令只存在浏览器本地，服务端不留任何用户信息。

### 移动端为了不卡，改了三处（都是真瓶颈）

| 原来 | 现在 | 为什么 |
|---|---|---|
| `contents.htm` 581 KB（含 id/cat） | **268 KB** | id/cat 只给编辑器结构管理用，改为需要时才读 `id-map.json`（1MB，且只在右键/校对时下） |
| 目录树一次建 3639 个 `<li>` | **分帧建**（首屏只建顶层十几个，每帧 ≤24ms） | 手机上一次性建完要白屏 1-3 秒。筛选/展开全部/定位当前项前会 `flushBuild()` 补完 |
| `search-index.json` 13.8 MB | **主索引 0.57 MB + 11 个分片** | 主索引只留 docs/tpost；正文倒排与摘要片段按顶层分类分片，搜索时**先出标题结果、再逐片补全文**（状态栏会写「先按标题出的结果，全文还在加载…」） |

手机首屏（index + contents + 主索引）合计约 **1 MB**（原来 14.4 MB）。

### 手机校对

正文页底部固定条（有口令时才出现）：`‹ 上一条 | ✓ 已核对 | ⚠ 有问题 | 下一条 ›` + 进度。

- 上下条顺序取 id-map 的 **`seq`**（全书朗读顺序）；`order` 只保证同分类内有序，跨分类没意义
- 标记走 **`/__edit/mark`**：只改 front matter 的 status/notes，**绝不碰正文**
  （走 `/__edit/save` 会因为在编辑态之外、body_md 为空而把正文清掉）
- `⚠ 有问题` 把备注写进 `notes`，前缀「待改：」；重复标记会替换旧的「待改：…」而不是越堆越长
- ⚠️ **mark 的重建是异步的**：一次 collect 要把 3591 条 md 全解析（约 7 秒），
  手机上一条条点根本等不起。服务端立刻回 ok（实测 0.05s），页面 html 在后台线程里更新

### PWA

构建时生成 `manifest.webmanifest` + `sw.js`（`%VERSION%` = 构建时间戳）：

- **导航请求 network-first**：在线永远拿最新，断网才回缓存 —— 所以「电脑上改完内容
  手机看不到」这个经典坑不存在
- 静态资源 stale-while-revalidate；`/__edit/*` **绝不缓存**
- 每次构建改写 sw.js（版本号变）→ 浏览器重装 SW → activate 里清旧 cache

### 顺手修掉的两个真 bug

1. **`navigate()` 用相对地址赋值给 iframe 的 `location.href`**：正文 iframe 自己就住在
   `/topics/` 下，`'topics/x.htm'` 会被解析成 `/topics/topics/x.htm` → 404。
   首次导航时 iframe 还在站点根所以看不出来，**第二次以后必坏**（目录树点第二条、
   搜索跳转、校对条「下一条」全中招）。改成先 `new URL(url, document.baseURI)` 转绝对地址。
2. **增量构建不复制静态模板**：静态资源整个挂在 `if full:` 下面，于是「改了 editor.js /
   shell.js 却只跑增量构建」→ 站点里还是旧文件，怎么刷新都不生效。改成**按 mtime 按需同步**。
3. （附带）`contents.htm` 里结构管理的 `allFolders()` 与筛选用的 DOM 版**函数重名**，
   后者被覆盖 → 「展开全部 / 全部收起」直接 `f.classList undefined`。已改名 `folderCats()`。

## 公网发布（手机随时能看，电脑不用开）

- 当前线上：**https://gurps-buquanshu.pages.dev**（Cloudflare Pages，免费子域名）。
  链接形如 `https://gurps-buquanshu.pages.dev/index.htm?page=topics/xxx.htm`。
- 发布三件套：`check.py` → `build_site.py` → `pack_deploy.py`，然后
  **要么**在 Cloudflare 里 Create new deployment 传 `work/dist/*.zip`，
  **要么**把 API token 放到 `work/.secrets/cloudflare-token.txt` 后跑
  `tools/deploy_cloudflare.py`（用 wrangler 一条命令发）。
  完整步骤见 `work/DEPLOY-公网部署.md`。
- 平台备选（也免费、后缀去不掉）：`https://gurps-buquanshu.app.workbuddy.host`，
  要在应用里点「更新/发布」（平台的 `workbuddy_sites_deploy` 工具不是每个会话都有）。
- ⚠️ **发的是 `site/` 的当时快照**：本地改完内容必须重新构建 + 重新发布，线上才会变。
- ⚠️ **页面地址必须 `.htm`**（见本文开头的线上事故那节）。
- 公网上**没有 `/__edit/*`**（那是本地服务才有的），所以页面会自动退化成**纯只读**：
  `editor.js` 与 `contents.htm` 各有一份 `editHostOK()` —— 公网域名下**一个探测请求都不发**
  （否则每页一个 404、控制台一片红），也不注入工具条/校对条/结构菜单。
  将来用隧道映射了公网域名，网址后加 `?edit=1` 可强制启用探测。
- 想在手机上**改内容 / 打校对标记**，仍要双击 `手机访问.cmd`（本地服务 + 口令）；
  公网版只管「随时能看、能搜、能离线看已读页」。

## 目录树懒渲染（手机首屏的关键）

- 首屏**只建顶层**十几个 `li`，下层「用到才建」：
  点开文件夹 → `buildChildren(li)`；筛选 / 展开全部 → `flushBuild()`；导航到某篇 → `buildAlongPath(key)`。
- 启动时先算两个**纯数据**索引：`TREE_TOTAL`（计数标签用，= 3591）与 `CHAIN`
  （url → [顶层…目标] 祖先链）。以前这两件事都靠遍历 DOM，于是每次打开都先把全树
  flush 出来（3591 个 li），懒渲染等于没做。
- 三个必须记住的坑：
  1. **`flushBuild()` 不能只清 `BUILD.queue`** —— 懒渲染下队列里只有「点开过的」分支，
     必须从根 `<ul>` 往下逐层 `buildChildren` 补齐，否则筛选永远搜不到没建的分支。
  2. **叶子的 `li` 也要 `li.__node = node`** —— `buildAlongPath` 靠 `li.__node === chain[i]`
     认人；只有 `buildFolder` 记了这行的话，路径匹配到第二层就断，永远返回 null（高亮丢失）。
  3. **当前条目的路径不看 `reveal`**：首屏同步（`reveal=false`）也要建出路径并标 `current`，
     否则深链接进来在目录里看不出自己在哪；父级仍保持 `collapsed`，所以不会撑开目录。
- 效果：首屏 DOM **3591 → 12** 个 `li`；搜索索引 13.8 MB → **主索引 0.57 MB + 11 个分类分片**
  （先出标题结果，再逐片补全文）。

## 第八轮（2026-09-23）：编辑模式重做 + 自动互链 + 公网反馈 + 三处修复

### ① 真·编辑模式（跨页累积，最后一次性保存）

用户原话：「为什么我不能复制子分级内容粘贴后直接再点击子分级内容复制再粘贴，
为啥非得就有一个必须保存……等我把改动都做完后，再点击保存，就一并保存」。

- **根因**：编辑态原本住在正文 iframe 里（`editor.js` 的 `STATE`），而
  `shell.js` 的 `navigate()` 靠 `contentFrame.contentWindow.location.href = absUrl`
  换页 —— iframe 一换地址就是整页重载，页内变量全丢。所以老实现只能靠「先保存」落盘。
- **现在**：状态搬到**外壳**（`shell.js` 的 `window.HB`）。
  - `HB.pending[源md路径]` = 各页改过还没保存的正文；`navigate()` 换 iframe 之前
    先调 `hbStash()`（内部走正文页暴露的 `window.HB.collect()`）把当前页收进来；
    切回来时 `editor.js` 的 `applyPendingFromShell()` 把暂存内容贴回编辑区。
  - `HB.ops[]` = 待保存的**目录结构**改动（拖动/删除/新建）。编辑模式下
    `contents.htm` 的 `act()` **不发请求**，只记账 + `applyLocal()` 就地改 DOM；
    点「保存全部」时外壳按顺序把这一串 op 发给服务端。
  - 「撤销上一步」= 弹掉最后一个 op + 重载目录 iframe 再把剩下的重放一遍
    （没有逆操作，DOM 与 op 序列永远一致）。
- **一次保存**：`POST /__edit/save_batch`（`preview_server._do_save_batch`）。
  三段式保证「要么都写、要么都不写」：先全部校验（一个字不写）→ 全过才逐页写（每页先快照）
  → 按序执行目录 op（`_DEFER` 把每个 op 内部的重建攒起来）→ **只重建一次**。
  老实现一页一存、每存一次整站重建（7-20 秒），攒十页就是十次重建。
- **入口**：编辑模式由顶栏「✎ 编辑」/ `Ctrl+E` 统一开关，正文页不再有「编辑本页」按钮。
  编辑态记在 `sessionStorage`，保存后整壳刷新会自动回到编辑模式。
- **垃圾箱**：编辑模式下侧栏底部浮出 `🗑 拖到这里删除`，拖上去松手弹确认框，
  「只删这一页」和「连同子级一起删」是两个按钮（默认不连带）。

### ② 三处修复

- **粘贴重叠**：`.hb-gap` 原来是 `height:1.1em` 定高，往空白行里粘进内容后块高不变、
  内容溢出压住下面的字。改成 `min-height:1.1em; height:auto`（`topic.css` + `editor.css`）。
- **粘贴丢字**：`md_conv._is_gap_div()` 只认 class **不看内容**，于是粘进空白块的文字在保存时
  被整块换成空标记。现在加了内容判定；顺手补了 `div` 里**裸文本**子节点被丢掉的老 bug；
  纯文本粘贴也接管（Chromium 会按换行生成裸 `<div>`，结构不可预测）。
- **删页后分页不重算**：增量构建只重渲染 `only_ids`，被删页的邻居不在里面。
  现在每次构建都写 `site/pager.json`，增量时新旧一比，**有变化的页自动补渲染**，
  消失的页从 `site/` 里删掉。验收脚本 `work/_verify_pager.py` 就验用户举的那个例子。

### ③ 选中文字改字号（Word 式）

- 工具条 `字号` 下拉 → 把选区包成 `<span class="fs-90|100|115|130|150">`。
- 字号定义**只在** `topic.css`；`md_conv` 把 `span.fs-*` 当内联 HTML 原样往返
  （Markdown 表达不了字号，和 `<strong>` 走同一条路）；`sanitize_dom` 只放行字号类，
  Word 带来的 `MsoNormal` 之类会被剥掉。

### ④ 自动互链 + 返回（`tools/autolink.py`）

- 构建期在**渲染出来的 HTML** 上加链接，**绝不写回 `content/`** —— 所以
  「引用的内容现在还没有，以后有了再补」是自动成立的。
- 三类目标：`基本集第 N 页`（按 `source.pages` 区间找最内层条目）、
  `《书名》pN`（站内真有这本书才链）、`详见/参见/参考/见 + 标题`（**全站唯一**标题 +
  后面必须跟标点/空格/结尾）。
- 实测：**933 页共 3310 处**（页码 2865 / 详见 387 / 书名 58）。
  全库校验（`work/_verify_autolink.py` + 逐条对比）确认**一个字都没变**。
- 页面上带点线下划线，`topic-bridge.js` 拦截点击交给外壳 → 外壳在右下角浮出
  `↩ 返回：<上一页>`，**5 秒后自己淡出**，旁边 `✕` 可立刻关掉，返回时连滚动位置一起还原。
- 单页想关掉：front matter 写 `autolink: false`。

### ⑤ 错误反馈（公网也能用，这是重点）

用户原话：「公网也要有这个按钮，因为我一般都在公网上看……看到问题上报」。

- 顶栏右上角常驻 `⚑ 反馈`；正文里**选中文字**会浮出 `⚑ 反馈问题`
  （`tools/templates/feedback.js`，**不受 `features.edit` 管辖**，公网照常加载）。
- 弹窗：原文（从右上角按钮打开时**隐藏这一行**）→ 错误原因（必填）→ 修改建议 → 取消/发送。
- 两条投递路，运行时自己挑：
  - 本地 `preview_server` → `POST /__edit/feedback` → 直接落盘 `work/feedback/inbox/`
  - 公网静态托管 → `POST /api/feedback` → **Cloudflare Pages Function + KV**
    （`functions/api/feedback.js`，仓库根目录的 `functions/`，**不在 `site/` 里**）
- **永远**先写进 localStorage 的「反馈箱」，提交成功才出队；失败留在箱里，
  顶栏角标显示积压条数，可以「复制全部」贴给我或「重发」。原因输入框边打边存草稿。
- 云端一次性配置：`tools/setup_feedback_cloud.py`（幂等，`deploy_cloudflare.py` 发布前自动跑；
  **任何失败都不挡发布**）。它建 KV 命名空间、写 `wrangler.jsonc`/`wrangler.toml` 的绑定与
  `FEEDBACK_KEY`，并把同一个 key 写进 `work/.secrets/feedback-key.txt`。
- 我读反馈：`GET https://gurps-buquanshu.pages.dev/api/feedback?key=<KEY>&format=md`
  （探针：不带 key 应该返回 `{"ok":false,"error":"need key","service":"feedback"}`，
  返回 SPA 的 HTML 就说明 `functions/` 还没部署上）。
  也可以用 `看看反馈.cmd` → `tools/fetch_feedback.py` 归档到 `work/feedback/inbox/`。
- 线上真机验收：`node work/_verify_feedback_live.js`（对线上站点跑，会真的写一条带
  `【验收】` 前缀的记录，跑完记得 `?done=<id>` 标记掉）。

#### ⚠️ 云端反馈的两个「配好了但其实没生效」的坑（2026-09-23 都踩了）

`wrangler.toml` 里**两件事必须同时成立**，否则函数部署上去但读不到变量/绑定，
症状都是**带上正确密钥也返回 401**（不是显眼的报错，很容易以为「已经好了」）：

1. **必须有 `pages_build_output_dir = "./site"`。**
   没有它 wrangler 只打印一行 `⚠ WARNING ... Ignoring configuration file for now`，
   然后**整份配置被忽略**，照样「Deployment complete」，看起来一切正常。
2. **绑定与变量必须写在 `[env.production]` 里，不能放顶层。**
   文件里有 `[env.production]` 段（`wrangler pages download config` 导出的）时，
   顶层配置**不会被继承**：wrangler 会警告
   `"vars" exists at the top level, but not on "env.production" ... is not inherited by environments`。
   正确写法是 `[[env.production.kv_namespaces]]` + `[env.production.vars]`。

发布脚本固定用 `--branch main`（= production），所以写 `[env.production]` 就够。
`tools/setup_feedback_cloud.py` 现在两种写法都认（`config_state`），而且**发现文件里有
`[env.production]` 时会自动写进那个环境**，不会再往顶层追加重复块。

### ⑥ 顺手修掉的一个线上 bug：全文搜索只搜得到一个分类

`build_site.py` 里 `shards.append({"i": n, "name": top})` 被顶格写在循环**外面**：
站点里 16 个 `search-post-*.json` 全都生成了，但主索引只报了最后一个 ——
`nav-search.htm` 按 `index.shards` 加载，于是**全文搜索实际只搜得到「魔法」**。
一行缩进的修复；现在主索引列出全部 16 个分片。

### ⑦ 返工：编辑栏一直显示 / 骑在顶栏上 / 按钮点了没反应（2026-09-23）

用户报障原话：「一打开就显示启用了编辑模式，编辑栏还和最上面那一栏重叠了，
部分字都被遮住了，还关都关不了……点退出编辑也没反应，点保存全部也没反应」。

**根因一句话：`[hidden]` 只是浏览器默认样式表里的一条 `display:none`，
作者样式里的任何 `display`（`flex` / `inline-flex` / `block`）都会把它盖掉。**

本轮新加的四个元素全是「JS 里 `el.hidden = true` + CSS 里 `display:flex`」，于是全都**永远显示**：

| 元素 | 冲突规则 | 后果 |
|---|---|---|
| `#editBar` | `.edit-bar{display:flex}` | 一直渲染；非编辑态 `--shell-editbar-h:0px` → 盒子高 0，`align-items:center` 把按钮对中在这条 0 高度线上（y≈52）→ **正好骑在顶栏上、字被遮住** |
| `#editModeButton` | `.command-button{display:inline-flex}` | 阅读态和公网站点上也显示「✎ 编辑」 |
| `#refBack` | `.refback{display:flex}` | `opacity:0` 但**仍占位、仍吃点击**（右下角） |
| `#trashZone` | `.trash-zone{display:flex}` | 侧栏底部「🗑 拖到这里删除」一直显示 |
| `.hb-toolbar` | `.hb-toolbar{display:flex}` | **既有 bug（不是本轮引入）**：本地阅读态工具条一直显示 |

它把用户看到的每一条都解释干净了：
「一打开就在编辑模式」= 栏子根本不受 `hidden` 控制；
「点退出/保存没反应」= 这两函数头一行都是 `if (!HB.on) return;`，而用户**从没真正进过编辑模式**；
「只有放弃全部有反应」= 只有 `hbDiscard()` 没有那个守卫，所以刷新后栏子照旧在。

**修法**：
1. `shell.css` / `nav.css` / `editor.css` 各加一条兜底 `[hidden] { display: none !important; }`
   （必须 `!important`：`[hidden]` 与 `.edit-bar` 特异性相同，靠先后顺序不可靠）。
2. `body:not(.hb-editing) .edit-bar { display: none; }` —— 编辑栏的显示与否**只认一个来源**，
   不再依赖 `hidden` 属性与 CSS 变量同步。
3. 编辑模式的 `sessionStorage` 标记改成**一次性续期**：只有「保存成功后的那次自动刷新」
   才写，`hbBoot` 读到就立刻消费掉。以前是「进过一次就永远记住」，
   于是手动 F5 也一直进编辑模式、一旦卡住就再也退不出来。
4. `hbExit()` 里「有没有未保存改动」的判断整段包 `try/catch` —— **出口永远不能变成静默无效**。

**测试为什么没抓到（这条最值得记）**：原来的 37 项全绿，因为断言的是 **JS 属性**
`el.hidden === true`，而属性是 `true`、元素照样画出来。现在新增
`work/_verify_chrome.js`，它只认**渲染结果**（`getComputedStyle` /
`getBoundingClientRect` / `elementFromPoint`），并且做了一条不变量：
**遍历文档里所有带 `hidden` 属性的元素，断言 `display === 'none'`** ——
以后谁再加一个 `display:flex` 的隐藏元素，这里直接红。
同时把 `_verify_editor.js` 里几处 `.hidden` 属性断言也换成了 `display`。

### 本轮的验收脚本

| 脚本 | 内容 | 结果 |
|---|---|---|
| `work/_verify_opt.js` | 原有界面/导航/正文顺序 | 26/26 |
| `work/_verify_fix.js` | 原有三角热区/深链接/兜底 | 13/13 |
| `work/_verify_editor.js` | **重写**：编辑模式、跨页累积、一次保存、拖动暂存、垃圾箱、撤销、粘贴与字号 | 39/39 |
| `work/_verify_chrome.js` | **新增**：所有 `[hidden]` 元素都不渲染 + 编辑栏几何/不重叠 + 按钮真能点到 + 退出闭环 + 不再自动粘住编辑模式 | 12/12（公网形态）· 30/30（本地形态） |
| `work/_verify_feedback.js` | 反馈：公网形态 + 本地形态各跑一遍 | 21/21 ×2 |
| `work/_verify_pager.py` | 删除一页后上/下一页自动重算（隔离的合成站点） | 9/9 |
| `work/_verify_autolink.py` | 互链：**只加 `<a>`、一个字不改**的不变量 | 22/22 |

⚠️ 跑 JS 套件要 `node work/_verify_xxx.js <port>`；前两个和 feedback 用静态服务（8811）：
`$PY -m http.server 8811 --directory site --bind 127.0.0.1`；编辑器那个用
`$PY tools/preview_server.py --port 8899`。

## 第九轮（2026-09-23）：编辑入口不再静默 + 查找并入顶栏搜索 + 按反馈清理封面页

### ① 为什么「在脚本打开的非公网网页上点编辑没反应」

**不是按钮坏了，是那一页根本没有可编辑的源文件。**

- `build_site.py:214` 造合成目录页时写的是 `path=""`，`:687` 把它写进页面 →
  `<article class="topic" data-path="" …>`；
- `editor.js` 开头原本是 `if (!PATH) return;` —— 在正文页里**直接退出，连 `window.HB` 都没暴露**；
- 于是外壳那边：编辑栏出来了，正文却什么都不发生（没有工具条、不能打字），**而且一句提示都没有**
  → 用户看到的就只是"点了没反应"。

站点里这样的页面有 **35 个**（`site/topics/node-*.htm`，目录里带「下级页面」标记的那些）。

**修法**：
- `editor.js` 不再默默 return，而是先暴露一个 `editable:false` 的**只读存根**，
  再把 `editable:true` 加进正常的钩子里 —— 外壳从此能问出「这一页正文能不能改」；
- 外壳新增 `hbSyncPageNote()`：进编辑模式时 / 每次换页后都同步一次，
  不能编辑就把编辑栏提示改成「本页是自动生成的目录页（没有源文件），正文改不了；
  但左栏目录照样能拖动整理」，并弹一次说明；
- 「编辑」按钮的点击回调整体包 `try/catch` —— **这个入口不允许再出现"点了没动静"**。

### ② 本地预览不再被缓存坑住（"我明明改了却还是旧行为"）

三条一起改，因为它们是同一个症状的三个来源：

1. `sw.js` 的 `assets/*` 策略从 **stale-while-revalidate 改成 network-first**（断网才回缓存）。
   原来每次重新构建之后**第一次打开拿到的还是上一版的 shell.js / editor.js** ——
   人看到旧行为，会以为代码没生效，查半天查不出来（本轮返工时的重大嫌疑之一）。
2. SW 的 `CORE` 列表补上 `editor.js` / `editor.css` / `feedback.js` / `topic-bridge.js` /
   `topic-prepaint.js` —— 以前它们不在里面，重建后要等下一次访问才更新。
3. **本地不注册 service worker**（`shell.js` 里 `isLocalHost()`），
   并且 `preview_server.py` 给所有响应加 `Cache-Control: no-store`
   （`SimpleHTTPRequestHandler` 只发 `Last-Modified`，浏览器会按启发式规则缓存好几个小时）。

### ③ 右下角「🔍 查找」并入顶栏搜索（精确 / 模糊）

- 删掉正文页右下角那个浮动按钮；要查找/替换就在**编辑态工具条**上用「查找替换」（Ctrl+H），能力没丢。
- 顶栏搜索框里加了 `模糊 / 精确` 两段式切换，和侧栏搜索页**共用 `state.searchMode`**，两边永远一致。
- 语义：
  - **模糊** = 原来的行为（中文按两字切分、空格多词需同时命中、按命中次数 + 标题加权排序）；
  - **精确** = 把整串当**连续子串**匹配（先用 `tokenize()` 缩候选集，再用 `indexOf(raw)` 复核标题与正文）。
- 手机/桌面两处样式分别落在 `shell.css` 与 `nav.css`。
- ⚠️ **已知限制**：全文分片合计约 **20 MB**，精确搜索要扫完才完整。
  本轮把分片加载从**串行改成 4 路并发**，并让状态栏写清楚「已扫 N/M 片，结果还会增加…」
  （以前只说"全文还在加载"，看着像坏了）。要彻底解决得改索引结构（比如只给候选文档取正文），
  那是另一轮的事。本地（localhost）几乎瞬间扫完。

### ④ 封面页按反馈清理（15 个文件 + 生成器）

用户通过站内「⚑ 反馈」报的三条（编号 210106 / 210140 / 210223），已归档在
`work/feedback/inbox/`：

| 编号 | 报的什么 | 怎么改的 |
|---|---|---|
| `…-210106` | 「收录范围不需要有，删掉」 | 15 个封面页全删掉 `- **收录范围**：…` 行 |
| `…-210140` | 「本篇内容……不需要有这个，左边分级一打开就知道了，无意义，删掉」 | 15 个封面页全删掉 `## 本册内容` / `## 本篇内容` 整段 |
| `…-210223` | 「译者和校对就是 cyan，不是待补」 | **只有**基本集（角色/战役）两页改成 `Cyan（早期版本：苍空之语）。` |

- 清理脚本：`work/trim_cover_pages.py`（幂等，跑第二遍报告 0 改动）。
- **生成器 `work/gen_cover_pages.py::build_body` 同步删掉了这两段** —— 不改它，下次重新生成就复活了。
- 用户确认「只有这两页写错了」，所以其它 13 本书的译者行**一个字都没动**，
  并且 `work/_verify_covers.py` 把它们逐个**白名单化**了 —— 谁要是"顺手统一改一下"，那条会立刻红。

### ⑤ 反馈链路本身验过了（发送 → KV → 取件 → 归档 → 标记已处理）

`tools/fetch_feedback.py --done` 跑通：**新增 3 条 / 跳过 0 / 失败 0**，
云端标记已处理 3 条，收件箱回到 `{"ok":true,"count":0,"items":[]}`。所以这套东西是能用的。

### 本轮的验收脚本（当前全绿）

| 脚本 | 内容 | 结果 |
|---|---|---|
| `work/_verify_chrome.js` | `[hidden]` 全量不变量 + 编辑栏几何/不重叠 + 按钮真能点到 + 退出闭环 + **本地不注册 SW** | 13/13（无编辑服务）· 31/31（本地可编辑） |
| `work/_verify_editor.js` | 编辑模式全套 + **自动目录页必须给出解释** + 工具条仍有「查找替换」 | 46/46 |
| `work/_verify_search.js` | **新增**：精确/模糊两模式、精确结果逐条回正文核对、模式持久化、浮标已删 | 14/14（本地与线上） |
| `work/_verify_covers.py` | **新增**：封面页三段已清 + 13 本书译者行白名单未动 | 13/13 |
| `work/_verify_opt.js` / `_verify_fix.js` | 原有界面/导航/兜底 | 26/26 · 13/13 |
| `work/_verify_feedback.js` | 反馈双形态 | 21/21 ×2 |
| `work/_verify_pager.py` / `_verify_autolink.py` | 分页重算 / 互链不丢字 | 9/9 · 22/22 |

合计 **229 项**，`check.py` 0 问题，构建 0 断链 0 缺图。

## 第十轮（2026-09-23）：字号做成真·Word 式 + 补齐 Word 该有的编辑功能 + 两栏去重 + 搜索下拉

### ① 字号为什么「怎么调都回不去」——它是**相对**的，物理上做不到

- `.fs-*` 原来是 `font-size: 1.15em` —— **em 相对父级**。而同一页里「滤镜标题」有两种来源：
  整段加粗的段落（构建期打上 `p.bhead`，1.15em）和 `###` 标题（`h3`，1.2em）。
  同一个 `fs-115` 落到这两种元素上是 **1.15×1.15** 和 **1.2×1.15**，永远不是一个大小 →
  用户「怎么都没法恢复最开始的大小」「比其他滤镜标题有差异」。
- **改法**：基准挪到 `html`（`html{font-size:var(--topic-font-size)}` + `body{font-size:1rem}`），
  `.fs-*` 全改 **rem**。rem 的基准就是顶栏那根全局字号滑杆，所以**绝对**（同一档在哪儿都一样大）
  且仍然跟着全局缩放。`topic.css` 原本一处 rem 都没用，改动是安全的。
  实测：两个原本字号不同的块设成同一档后，`getComputedStyle().fontSize` **完全相同**。

### ② 另外三个把字号搞坏的 bug（都在 `editor.js`）

1. **跨块守卫比的是标签名**（`blockAncestor` 返回 `"p"`/`"h3"`）：两段 `p` 被判成"同一块" →
   走 `insertHTML` → **把两段合并成一段**；`p` + `h3` 则被直接拒绝（点了没反应）。
2. **应用之后选区被清掉**（`execCommand("insertHTML")` 的副作用）→ 每调一次都要重新选。
3. **`FS_RANGE` 是过期副本**：点完下拉再点别的按钮时，代码还在用"上次选的地方" →
   「清除格式」把别处的格式清掉了。

**现在统一走一套「行内格式引擎」**：`wrapSelection()` 用 DOM 的 `extractContents/insertNode`
**逐块**包（绝不跨块，所以不合并段落）、包完**重建选区**（选区还在）、`selectionRange()`
**优先取实时选区**（只有 `<select>` 导致失焦时才退回存下来的副本）。

### ③ 抄 Word（以及**不抄**什么、为什么）

原则：**只做「Markdown 能原样存回来」的功能** —— 存不回来的宁可不做，做了保存即丢更糟。

| 做了 | 说明 |
|---|---|
| **格式刷** | 单击刷一次、**双击锁定**连续刷、Esc 或再点退出（和 Word 一样）。抄的是行内格式，套用前先清掉目标选区原有的行内格式（"复制样式"而不是"叠加"） |
| **清除格式** | 解掉 `span.fs-*` / `span.hl-*` / `strong/em/u/del/sup/sub`，**链接保留**。嵌套的同类 span 一次全解（先收集再按深浅排序解包） |
| **下划线 `<u>`** | Markdown 没有 → 内联 HTML 往返 |
| **上标 / 下标** | ⚠️ 原来 `md_conv` 对 `sup/sub` 是**脱壳**的（返回 inner）→ 编辑器里加的一保存就没了。已补成原样往返（GURPS 正文里 `[10]`、幂次很常用） |
| **高亮（突出显示）** | `span.hl-yellow/green/red`，校对/翻译标"这条不确定"的刚需；同样内联 HTML 往返 |
| **A＋ / A－** | 按档位增减字号 |
| **B/I/S/U 的选中态** | Word 的按钮在光标处于该格式里时会亮；以前完全没有这个反馈 |
| **表格** | 插入时可选行列；光标在表格里时才出现「＋行 / ＋列 / －行 / －列」 |

**不做**：居中 / 右对齐 / 缩进 / 行距 / 字体 / 文字颜色 —— Markdown 承载不了，
**保存即丢**，比没有更糟。（拼写检查、字数统计也没做，可以以后加。）

### ④ 两栏去重

正文工具条原来有 `保存`、`退出`，外壳编辑栏又有 `💾 保存全部`、`退出编辑` —— 同一件事两个按钮。
现在**正文工具条只干排版**（Word 的 ribbon 也不放保存/退出），模式与提交全部归外壳编辑栏；
外壳那个「撤销上一步」改名「**撤销目录改动**」（免得和正文的文本撤销 `↺` 混淆），
「左栏可直接拖动分级…」那句提示收进一个 `?` tooltip。

### ⑤ 搜索：下拉菜单 + 默认精确 + **把「查找」真正并进来**

上一轮我只把「精确/模糊」做成了搜索框后面的行内小胶囊，用户：「你就直接放后面，这么图省事呢，好看吗」
「我让你把功能并进来……你是完全没在听是吧」。这一轮照做：

- 删掉行内胶囊 → **点搜索框后弹出下拉面板**：匹配方式（**默认精确**）/ 范围（全站、当前页、本层、本层及子层）/
  选项（区分大小写、全字匹配、正则）/ **替换为 + 全部替换**。全部存进 `state.searchPrefs`。
- 执行：全站且不用正则 → 客户端索引（精确=整串子串，模糊=两字词切分）；
  **其余范围 / 正则 → 服务端 `/__edit/find`**（那个端点本来就支持 `scope/regex/case/whole`），
  结果渲染到侧栏；「全部替换」→ `/__edit/replace`（二次确认）。
  **公网下这几项自动置灰并写明「要本地编辑服务」**，不装作能用。
- 旧查找面板的「上一个/下一个」能力没丢：结果点开后有现成的高亮导航条。
- 搜索框一获得焦点就**预取分片**（精确要扫完 16 片才完整）。⚠️ 2026-10-24：预取已整体删除，见第 107 节。
- ⚠️ **踩到一个隐蔽的坑**：搜索选项面板里加了一个「替换为」文本框之后，
  HTML 规定「表单里没有提交按钮、且有多个文本输入」→ **回车不再触发表单提交**，
  表现就是"按回车毫无反应"。修法是表单里加一个隐藏的 `type="submit"` 按钮。

### ⑥ ⚠️ 事故：浏览器测试真的写进了 content/（已恢复，并加了闸）

跑 Playwright 套件时 `preview_server` 是活的，有几次操作真的落盘：
`猎10202-动机滤镜.md` / `NW01-天生武器.md` 被**烙进了构建期自动互链**、丢了 `###` 标记，
`猎101-介绍.md` 被写进 `<span class="fs-*">`，`猎10201-战役类型.md` 只有格式归一化，
`猎10200-第一章 猎魔人模板.md` 在层级间被移动过。
（`check.py` 报的「站内链接指向不存在的条目」其实是**症状**——正文里多出来的那段链接文本。）

- 从 `work/backups/` 里**本次会话之前的干净快照**恢复了 4 个文件，恢复前多出来的一份已撤回，
  受损副本留档在 `work/trash/round10-damaged/`。
- **两道闸，缺一不可**：
  1. `preview_server.py --readonly`：**所有写接口一律 403**（只有 `/__edit/find` 放行，它是读），
     但 `/__edit/ping` 照旧报 `edit_ok:true` —— 界面行为完全一样，一个字节都写不出去。
     **浏览器套件必须用它起服务**（不能拿纯静态服务跑，编辑器套件要 ping 才能进编辑模式）。
  2. `work/_guard_content.py --save` / `--check`：跑测试前后核对 content/ 的 sha256 指纹。
     跑完实测：**284 项全绿，content/ 逐字节未变**。
- 顺带记一笔 `check.py` 的一个**潜伏 bug**：它在**同一个循环里**一边建 `by_id` 一边查链接，
  目标条目只要排在后面就会被误报成"不存在的条目"（顺序一变就冒出来）。
  ⚠️ **当时只记了没修**（写在这里是"待办"的意思，看起来像"已修"，误导了两轮）。
  真正修掉是第十四轮，见那一节「发布会话里那条『不存在』」。

### ⑦ 遗留问题：公网正文精确搜索恒为 0 —— 下一轮定位并修掉

现象：**同一份 `site/`，「仅供个人学习与交流使用」本地 15 条、公网 0 条**（标题能中，正文永远 0）。
上一轮怀疑是"主索引与分片版本错位"，**猜错了**。真实根因有两个，都在前端：

**根因 A（致命）：`loadFull()` 的手写并发计数会被一次异常永久卡死。**
老代码用一个 `inflight` 计数器限制并发 4，递减写在链尾的 `.then` 里，而那个 `.then`
**同时负责调用 `run(pending)` 继续下一批**：

```js
.then(function () { inflight--; run(pending); })   // run 里任何异常 → 这句不执行
```

`run()` 一旦抛出（哪怕只是某一片的正文里有个意外值），这个 `.then` 就直接进入 rejected 分支：
**计数器永远减不回去 → 后面 15 片全排不进来 → `fullState` 永远到不了 2**。
表现就是状态栏停在「已扫 1/16 片」，正文精确搜索**恒为 0**，而标题走的是主索引，所以正常。
本地之所以"好"，只是本地那几片里没有触发异常的那一条 —— **同一份代码同一个 bug**。

修法：改成结构化并发，让异常无处可逃。
- `Promise.all` 分批 + 每片自带 `.catch` 记录进 `SHARD_FAILED`；
- 每片跑完调 `safeRun()`（`try/catch` 包住 `run(pending)`），**管线再也不会被掐断**；
- 失败**不许静默**：状态栏追加 `failNote()`，明确写「有几片没加载成功，结果可能不全」；
  区分「全文索引还没加载完，暂时没查到」/「没有查到（但有几片没加载成功…）」/「没有连续出现该整串的内容」。
- 顺带把 `snippet()` / `highlightIn()` / `renderRows()` / `renderMatches()` 全部加了取值兜底
  （`node.textContent || ''`），非字符串正文不再能把渲染整条打断。

**根因 B：`<shard>?v=` 版本号只有搜索页带了，预取没带 —— 而且预取会挤死正式加载。**
- `shell.js` 的 `prefetchShards()`（搜索框一聚焦就触发）请求的是**不带 `?v=`** 的 URL，
  与搜索页请求的不是同一条 URL ⇒ **预热等于白做**，还白占一倍连接。已统一带上 `index.stamp`。
  ⚠️ 2026-10-24：该函数已整体删除（它会让 nav-search 导航被浏览器取消，`net::ERR_ABORTED`），见第 107 节。
- 更要命的是它**一次 16 片全冲出去**（约 20MB）。实测在公网冷缓存下会和搜索页自己的加载抢带宽，
  把正式加载拖到「已扫 1/16 片」长时间不动。改成**一次 2 片**滚着焐热：预热比正式加载慢没关系，反正不阻塞。
- 另外给每片加了 **45s 超时**（`withTimeout`）：一次挂住的请求（CDN/代理半死不活）
  在 `Promise.all` 下会让整批**永远等下去**。超时后记进 `SHARD_FAILED`，界面照实说"结果可能不全"。

**顺带排查出的同类隐患**（"静默永久等待"这一族，一起补掉了）：
- `loadIndex()`（主索引 `search-index.json`）**也没有超时**，挂住就是永远"正在加载"。
  现在同样吃 `withTimeout`（30s），并把"正在加载索引…"显式写进状态栏；
  加上原有的重试上限 3 次 + 失败文案，这条路上再没有无声的等待。
- ⚠️ 我自己先把 `withTimeout` 写在了 `loadFull()` **内部**，而 `loadIndex()` 在外层作用域 ——
  **函数声明只在自己那层 hoist**，外层直接 `withTimeout is not defined`。
  已提到顶层，并在注释里写明原因（用 `node --check` 抽出内嵌脚本做语法闸，
  这类"定义位置"错误语法检查查不出来，靠的是跑真套件）。
- 全模板搜了一遍 `inflight` / 手写并发计数 / 裸 `fetch`：**没有第二处**同类写法了。

**版本戳**：`build_site.py` 现在把 `BUILD_STAMP` 写进 `search-index.json` 的 `"stamp"` 字段，
分片 URL 一律带 `?v=<stamp>`，主索引与分片不可能再错位；`sw.js` 的 `VERSION` 同源，
`CORE` 里补上 `nav-search.htm`，新构建上线即时生效。

**验证**：公网实测从「0 条」变为 **「15 条精确命中 · 精确」**，与本地逐条一致。
`_verify_search.js` 也把这条钉成了**硬断言**（含"分片真的加载完成""没有分片加载失败""请求带版本号"），
并把等待条件从"看到『结果还会增加』"改成"看到『还没加载完』"——
旧正则匹配不到新文案，会在半加载状态上误判，这是套件自己的一处陈旧假设。

### 本轮的验收脚本（当前全绿，且都在 `--readonly` 服务下跑）

| 脚本 | 内容 | 结果 |
|---|---|---|
| `work/_verify_editor.js` | 编辑模式全套 + 字号绝对/保选区/跨段不合并 + 格式刷 + 清除格式 + 两栏去重 | 59/59 |
| `work/_verify_search.js` | 下拉面板（默认精确）、两模式差异、逐条回正文核对、范围走服务端、公网置灰、**分片加载完成/无失败/带版本号** | 20/20（本地）· 19/19（公网） |
| `work/_verify_formats.py`（新） | `u/sup/sub/hl-*/fs-*` 往返 + **全库 4178 条"渲染→转 MD→再渲染"纯文字不变** | 21/21 |
| `work/_verify_chrome.js` | `[hidden]` 全量不变量 + 几何/可点性 + 退出闭环 + 本地不注册 SW | 13/13 · 31/31 |
| `work/_verify_opt.js` / `_verify_fix.js` | 原有界面/导航/兜底 | 26/26 · 13/13 |
| `work/_verify_feedback.js` | 反馈双形态 | 21/21 ×2 |
| `work/_verify_pager.py` / `_verify_autolink.py` / `_verify_covers.py` | 分页重算 / 互链不丢字 / 封面页 | 9/9 · 22/22 · 13/13 |
| `work/_guard_content.py` | **跑测试前后 content/ 指纹必须一致** | ✓ 逐字节未变 |

合计 **288 项**。

---

## 第十二轮（2026-09-24）：13 篇 4 版杂志入库 + 反馈箱 19 条

### ① 接手别人做了一半的杂志入库

上一轮把任务派给了别的 agent，它做到一半就断了。交接面是这样的：

| 环节 | 接手时状态 |
|---|---|
| `文本/杂志/` 13 份源料（7 pdf + 4 txt + 2 docx） | ✅ 已就位 |
| `content/_meta/categories.yml` 13 个杂志分类 + `——4版杂志——` 分隔条 | ✅ 已写 |
| `category` 改名 `——4E扩展——` → `——4版扩展——` | ✅ 已改 |
| `tools/dftoc.py` 7 本 PDF 的配置（`MAG_PDF_COMMON` 等） | ✅ 已写完，可跑 |
| **content/ 下的杂志条目** | ❌ **0 条** |
| 4 本 txt 的通路 | ❌ `sptoc.py` 仍是 SP 专用硬编码 |
| 2 本 docx 的通路 | ❌ 没有 |

**补的三条通路**（各自源料形态不同，不能共用）：

- **7 本 PDF**：`dftoc.py --book <K> --write` → `fill_from_pdf.py --plan work/reports/mag-<k>-plan.json --all --write`。
  配置是现成的，跑通即得 213 条。
- **4 本 txt**：新建 **`tools/magtoc.py`**。为什么不用 `sptoc.py`：它的
  `SRC/CATEGORY/ID_PREFIX/OUTLINE` 是模块级常量、写死给 SP 的，改它会碰到已入库的 33 条。
  ⚠️ 用**行号**而不是前缀定位（这几篇里「更好」「近战」「枪械」等短行反复出现，前缀会串位），
  脚本会逐行校验原文、对不上直接报错退出。
  ⚠️ 编码不统一：3 篇 UTF-8、**`技术与工具3` 是 GBK**，读取必须带编码回退。
- **2 本 docx**：新建 **`tools/magtoc_docx.py`**。信号比恶魔那本干净得多：
  **全粗体段 = 标题骨架**；**字号给层级**（36/22/16/10.5pt）。
  ⚠️ 两个坑：① 粗体 + 制表符的段落（`天使血脉 Angel-Blooded⇥15点`）**是标题不是表头**，
  一刀切排掉会丢 12 条；② 这两篇 **0 个 Word 表**，表格是**制表符分隔的段落**，要自己合表。

**踩到并修掉的一个真问题**：txt/docx 那 6 本的 L1（篇名）原本声明为**顶层分类那一页**，
和 `gen_mag_covers.py` 生成的封面页**抢同一个位置**，构建时按「标题与文件夹同名者优先」
把文章页丢掉（100~300 字的引言就没了）。改成把篇名挂成封面的**子级**，
形态与 7 本 PDF 一致（封面页 → 文章 → 小节）。

### ② 反馈箱 19 条

云端 `state=new` 有 19 条（本地那 3 条早已 `handled`）。按根因分成几族，其中**三族是系统性的**：

- **「表格没做」其实是表格做了、源文本没删**。`fill_from_pdf.py` 建完表**没吃掉源行**，
  同一份内容在正文里还留着一份压碎的副本（`MC0604` 第 26-34 行那种）。
  写 `work/strip_table_dupes.py` 精确清扫：判据是「段落归一化后是表格单元格拼接串的子串」。
  ⚠️ 第一版把 `MC020201` 里「…但更喜欢肉搏而不是」＋「步兵」误判成残留（那是**折行断句**）
  → 加了一道**续句保护**：前一段是真正文且未以句末标点收尾时跳过。
  ⚠️ 第二版保护过头（残留段落是**连续成串**的，从第二段起全被跳过）→ 改成两趟：
  只有「前一段是**非候选**的真正文且未收尾」才跳过。全库清掉 **103 条 / 2834 段**。
- **「莫名换行」是标题被折行拆碎**。同一句话的续行各自成了 `###`。
  写 `work/join_split_headings.py`，判据是「连续的 `###` 里，**最短的以句末标点收尾的前缀**」。
  ⚠️ 试过一版「合起来 ≤30 字」的标题拆半判据，全库命中 **586 处**，绝大多数是
  `### 条目标题` + `### 小节`、`### 边栏：流` + `### Ryu` 这类**合法相邻标题** —— 幸好没跑，
  改成 4 处手工白名单。共修 **45 处**。
- **表格竖向滚轮**：`topic.css` 里的 `.table-scroll { max-height: 72vh; overflow-y: auto; }`
  给每张长表套了第二层滚动条。用户明确反对 → 删掉（横向滚动保留，手机上不能没有）。
  顺带把 `h5/h6` 的暗色去掉（表格标题看着不像标题）。

其余按条修：`战役1402/1403/1405` 对着 PDF 重画（补回丢失的引言、缺的表头、缺的整列）、
`战役0315` 恐惧表建表、`战役1408` 补回缺失引言与四条修正、`SP22→SP21` 与 `SP04` 合并、
返回按钮改为常驻、第十二章补 **11 张插图**（`assets/GURPS_4th_Ver.C.1.1.2/p38x-imgN.jpg`，
图其实早就提取好了，只是一直没引用）。

### ③ 顺带扫出并修掉的

- `content/` 里两处 Word 粘贴残渣 `StartFragment` / `EndFragment`。
- `_verify_opt.js` 的断言写死「两个标注栏 / ——4E扩展——」，加完杂志必然判红 → 同步为 3 个。
- `_verify_covers.py` 把封面总数写死成 15，加完 13 张杂志封面变 28 也判红 → 拆成「非杂志 15 + 杂志 13」。

### 本轮验收

| 脚本 | 结果 |
|---|---|
| `check.py` | **[问题] 无**（4504 条） |
| `build_site.py` | 断链 0　缺图 0　**0 警告**（4611 个产物） |
| `_verify_opt.js` | **27/27**（+1：4版杂志组紧跟 SP系统） |
| `_verify_editor.js` / `_verify_chrome.js` | 59/59 · 31/31 |
| `_verify_search.js` / `_verify_fix.js` / `_verify_feedback.js` | 20/20 · 13/13 · 21/21 |
| `_verify_pager.py` / `_verify_autolink.py` / `_verify_formats.py` | 9/9 · 22/22 · 21/21 |
| `_verify_covers.py` | **14/14**（+1：13 本杂志各有封面） |
| `work/_guard_content.py` | ✓ 跑测试前后逐字节未变 |
| 线上 | 3 个分隔条 ✓　13 个杂志分类各指向封面 ✓　抽查 4 页正常 |

⚠️ **本轮的 `workspace-write` 沙箱下 Playwright 与 wrangler 都会 `spawn EPERM`**
（Chromium / 上传器要开命名管道）——这两类命令需要提权跑一次，不是脚本坏了。

⚠️ **本轮是有意修改 `content/` 的**（不像上一轮是只读验证），
所以开工前做了 `work/backups/content-before-round11-*` 全量备份，
收工后 `_guard_content.py --save` 重设了基线。**下次跑回归前请确认基线是新的。**

---

## ⚠️⚠️ 第十三轮（2026-09-24）：一次**删掉整本书**的事故 —— 根因、修复、防线

用户原话：「我拖动一个页面到删除区域，结果显示的是把整本书都删了，我试着点了下确定，
结果真的把整本都删了」。**两个独立的 bug，各自都能做到"删一页 = 删一整类"。**

### 真凶 A：`editor.js` 的「删除本页…」**无条件**带 `with_subtree`

```js
// 老代码（editor.js）
api("structure", { op: "delete", ids: [ID], with_subtree: true })   // ← 永远带
```

服务端见到它就把 id **按 category 扩展成整棵子树**：

```python
extra += [j for j, rr in id_map.items()
          if str(rr["category"]) == cat or str(rr["category"]).startswith(cat + "/")]
```

于是：
- 删 `SP04-变得不稳定的途径`（category = `SP系统（稳定点）/变得不稳定的途径`）
  → 命中该目录下**全部 8 条**（`work/trash/20260924-190631.*` 里那 8 个文件，同一次操作）；
- 删任何**顶层分类下的叶子页**（如 `SP01`，category = `SP系统（稳定点）`）
  → **整本书全没**。

代码上方那段注释写的正是"文件夹页才要带 with_subtree"——**条件漏了**。

**修法（两层）**：
1. `editor.js`：只有 `isFolder`（`node_page` 且同层有子条目）才带这个参数；
   叶子页一律 `{op:'delete', ids:[ID]}`。层级页的对话框也重写了：
   「删除整个层级（含 N 个子条目）」/「只清空这一页的正文」二选一。
2. `preview_server._do_structure`：**服务端兜底** —— `with_subtree` 只对 `node_page`
   记录生效，叶子记录一律忽略并在返回里带 `warning`。
   就算前端哪天又写错，也炸不掉整本书。
   配套新增 `clearPage` op（清空正文、保留层级与子条目）。

### 真凶 B：目录树里**文件夹的 `<li>` 就是整个层级**

`buildFolder()` 把文件夹渲染成 `<li class="folder">` +
它自己的 `<button class="node" data-url="…文件夹页…">`。所以
`liById(文件夹页的id)` → `closest('li')` → **拿到整个层级的 li**。三个后果：

| 位置 | 老行为 | 现在的行为 |
|---|---|---|
| `applyLocal('delete')` | `li.remove()` → 整棵子树从界面上消失 | 命中的是 folder 就**不 remove**，只把这一页标成"已删"（去 `data-url` + `hb-pending`） |
| `askDelete(li)`（拖到垃圾箱） | 对文件夹算 `idsUnder(cat)`=全部后代，弹「连同 N 个子级一起删」——N 可能是整本书 | 文案按「这一条是页还是层级」分开；**层级页不再提供"只删这一页"** |
| 右键「删除此条目」落在一张**文件夹页**上 | 只发 `ids:[id]` → 服务端删掉层级那一页 → 子条目全成孤儿 | 文件夹走「删除此层级」分支，本来就不会命中这条 |

另外 `idsUnder(cat)` **本来就含这一条自己**，老代码又 `unshift(id)` 了一次 —— 已去重。

### 数据损失：**零**，全在 `work/trash/`

全库哈希比对（当前 `content/` vs 事故前备份）：**只丢了 `变得不稳定的途径` 那 8 个文件，
其余 4491 个逐字节完好**。恢复时**不是无脑全放回去**：

- `SP04`（合并后的正文）+ `SP08`/`SP10`（用户要独立留的两个边栏）→ 恢复；
- `SP05/06/07/09/11` → **丢弃**。它们的正文早已内联在 SP04 里，目录里留着就是
  「同一节有两份」的重复 ——**这正是用户当时想删的东西**。
  ⚠️ 这也暴露了**上一轮我自己的错**：SP04 合并时只删了 SP12/13/14，忘了删这 5 个重复项。
  丢弃前逐字校验过 SP04 内联小节与子条目**完全一致**，对不上就整体停下报错
  （`work/restore_sp_from_trash.py`）。

### 补的防线（这次事故真正的教训）

1. **`preview_server.py --content <dir>`（沙盒模式）**
   以前 `CONTENT_DIR` 是模块常量，任何写接口的端到端测试都只能拿**真实 content/** 开刀 ——
   这正是事故能发生的土壤。现在破坏性测试一律跑副本。
   ⚠️ 光改 `preview_server.CONTENT_DIR` **不够**：`build_site.collect()` 是先
   `C.iter_content_files()`（glob `C.CONTENT_DIR`）再用 `content_dir in p.parents`
   **过滤**的，两者不一致时构建恒为空（0 条、0 警告、id-map 是 `{}` —— 实测踩了三次）。
   `C.CONTENT_DIR` 也要一起指过去（`--content` 已经代劳）。
2. **`work/_verify_delete_server.py`（11 项，跑副本）**
   逐条钉死：叶子页普通删除只少一个文件；**叶子页带 `with_subtree` 也只少一个**（核心）；
   层级页带 `with_subtree` 只删该层级、**别的顶层分类一条不动**；`clearPage` 只清正文；
   `untrash` 能逐字节还原。
3. **`work/_verify_delete_ui.js`（13 项）**
   ⚠️ 写这个套件时踩了两个坑，注释都留在代码里：目录树是**懒建**的，不先点「展开全部」
   `querySelectorAll('li.folder')` 一个都找不到；`applyLocal` 内部靠 `liById()`，
   而它要 `IDMAP` —— 不先 `await window.hbLoadIdMap()`，删除什么都不做，
   于是「层级还在」会**假通过**（第一版就是这么绿的）。
4. **回收站入口**：删掉的东西进 `work/trash/`，以前界面上**没有任何入口**能把它们放回去
   （确认框只写「可手工找回」）。新增 `GET /__edit/trash` + `POST /__edit/untrash`，
   编辑栏一个「🗑 回收站」按钮，能列出来一键放回原位（落点从 front matter 的
   `category` 读，不按文件名猜）。

### 同轮还修的

- 《3-01 死灵工具》层级重构（5 条反馈）：砍掉「死灵术工具」中间层（正文并进封面页、
  17 条上提到顶层），`秽恶亡灵手臂`/`颅骨杖`/`僵尸集群` 升为层级，各带 5/5/4 个子条目。
- 能力名加粗 20 行。⚠️ **必须写 `<strong>名字：</strong>`，不能写 `**名字：**`** ——
  行内加粗接正文时本项目的转换器不渲染，`check.py` 的 `UNRENDERABLE_BOLD_RE` 会直接拦下来
  （第一版就是这么被拦的，改对了才过）。
- 顶层分类 `杂志3-26 水下优势（水中战斗相关）` → `杂志3-26 水下优势`（括号是注释不是标题）。
  ⚠️ 顶层分类名同时登记在 `categories.yml`，改名要**四样一起改**：yml、目录名、
  每条 category 前缀、封面页 id/title/文件名 —— 漏一处 `check.py` 就报分类越界。
- 杂志封面的通用版权行去掉（用户：「没有写版权和作者的就不写了」）。
- `magtoc_docx.py` 的英文剥离规则修了一处：后顾断言 `(?<![\u4e00-\u9fff])` 会把
  `秽恶亡灵手臂 FOUL UNDEAD ARMS` 这种**汉字 + 空格 + 英文**的挡掉，标题剥不干净 —— 去掉它。

### 本轮验收

| 项 | 结果 |
|---|---|
| `check.py` | **[问题] 无**（4498 条） |
| `build_site.py` | 断链 0　缺图 0　**0 警告** |
| `_verify_delete_server.py`（新） | **11/11** |
| `_verify_delete_ui.js`（新） | **13/13** |
| 其余 10 个套件 | 27/27 · 13/13 · 59/59 · 31/31 · 20/20 · 9/9 · 22/22 · 14/14 · 21/21 · 21/21 |
| 全库哈希核对 | 与事故前备份比：只少了那 8 个文件，其余逐字节完好 |
| 反馈箱 | 本地归档 28 条，云端 **0 条待处理** |

## 第十四轮（2026-09-24/25）：《火炮法术》整本错位 + 空行翻倍 + 发布报错 + 反馈箱 4 条

用户原话（三条）：
「我发现火炮法术这一本书错位非常多……整本火炮法术，每一页都有错位问题，修复。顺带修一下换行的
问题，我修过的似乎在编辑模式看是正常的，但保存后公网看中间有很多空行」；
「双节发布到公网脚本……中途显示了一个错误，什么不存在还是什么的」；
「反馈箱有新的反馈，检查修复一下」。

### ① 《火炮法术》"每一页都错位" —— 根因：**每个段落只留了第一行**

不是随机错乱，是一个规则性错误：提取时**每个段落只保留首行**，第 2 行起被丢到父章节页、
首尾相接连成一片。实测（`work/refill_artillery.py`，按 PDF 行重切）：

- 82 页 / 2015 行、**0 张图**、无表格、无页眉页脚；
- 行首 x **只有两簇**：`x≈103`（段首/标题）1307 行、`x≈71`（续行）701 行
  → 段落拼接规则唯一：`x ≥ 95` 起新段，否则接到当前段尾；
- 标题只有三个信号，互不重叠：`SimHei` 3 行（大部）/ `KaiTi` 30 行（节与学派）/
  `（非常困难）` 正则 49（法术名）→ 3+30+49 = **82 个标题 ↔ 82 个条目，1:1**。
- ⚠️ **字号与粗体完全没用**：正文与标题同为 `FangSong 15.9` 且都非粗体
  （全书 46794 字 FangSong、KaiTi 仅 133 字、SimHei 仅 12 字）。
- ⚠️ 法术条目里的 `范围法术` 是**法术类型行（正文）**，只有 L2 节里的同名行才是小标题 ——
  白名单必须按层级区分，否则每条法术都会被切掉第一行。

验证：`介绍` 重填后 **841 字，与用户手修的版本逐字一致**（最强的正确性证据）；
封面外 82 条全部重填、覆盖审计 **604/604 段**、0 段串位、12 处重复短行经核对为原书重复。
重跑该脚本是**幂等**的（现在报告"变长 0 条 / 持平 82 条 / 变短 0 条"）。

### ② 保存后多出空行 —— 根因：**点一次「空行」= 两个空行**

`editor.js` 的 `insertGap()` 插的是 `<div class="hb-gap"></div><p><br></p>`
（尾随的空 `<p>` 是给**光标落脚**用的，不能删）；而 `md_conv` 里**空段落也会变成 `hb-gap`**
（`_convert_block` 的 `if _is_empty_block(node): return GAP_HTML`）→ 一次点击存出两个标记。

证据链：全库只有 3 个文件带 `hb-gap`（共 36 处，都在《火炮法术》、都是用户改过的），
每个文件在 `work/backups/` 里都有一份**保存前**快照，里面 `hb-gap = 0`；
而 `AR02` 出现 **6 个连续 hb-gap** = 用户点了 3 次。markdown→HTML→markdown 往返本身
是幂等的（10/22/4 处不变），所以问题只在"插入"这一步。

修法（两处一起）：
- `md_conv.html_to_markdown`：末尾裁掉空行之后，**把连续的 `GAP_HTML` 折叠成一个**；
- 已有的 36 个标记用 `work/strip_hb_gaps.py --write` 清掉（全库现为 0），
  `work/_verify_regress.py` 把它钉成不变量。

### ③ 发布会话里那条"不存在" —— 根因：`check.py` 的链接检查**只扫了一遍**

`check.py` 一边扫文件一边建 `by_id`，**链接检查挤在同一个循环里**：目标条目只要排在
自己后面，就会被判成"站内链接指向不存在的条目"。实测：
`AR02-火炮的艺术.md` 是第 2814 个文件，它链的 `AR0202`/`AR0203` 是第 2816/2817 个 →
一遍扫描 = **2 条误报**，两遍扫描 = **0 条**。用户的链接本来就是对的。
（`发布到公网.cmd` 不看 `check.py` 的退出码，所以最后照样传上去了 —— 这就是"中途报错、
最后还是成功"的原因。）

修法：把链接检查挪到**第二个循环**（`by_id` 建完之后）。
`work/_verify_regress.py` 用临时目录造了"A 链到排在后面的 B"这个用例钉死它，
同时断言**真断链仍然报得出来**（别把检查整个关掉）。

### ④ 反馈箱 4 条

| 反馈 | 处理 |
|---|---|
| MC04「无意义分行 + 引用要用正文字号、不加粗、斜体」 | 引文合成 `<em>引文……——署名</em>`；被引文劈成两半的句子接回；封面页只留引文+导语，串到封面页的正文搬回 `战役/准备` 与 `进行战斗/6. 胜利?`（旧封面页 27 段**逐段核对无丢失**） |
| MC03「这一页是不是也有文本错位问题」 | 整章重排（下一节） |
| 杂志3-01 死灵工具封面「标题重复一遍是什么意思，删了」 | 删掉正文里那行重复的 `# 杂志3-01 死灵工具` |
| SP08「链接连的是劣势限制，不是自控检定」 | `autolink` 页号并列消歧（下一节） |

### ⑤ MC03：整章错位（双栏 + 大图/大表压栏的典型伤）

第三章（PDF 20-25 页）是**双栏 + 大图占据左栏**的版式，当年按内容流块序硬拼，三类错位：

1. **跨栏断句**：`…因此被` ＋ `认为是能够抵消海军力量，但不能获得制海权。`；
   `主战坦克…巨型机器人而不` ＋ `是坦克！`。
2. **整段串页**：第 23 页左栏是「陆军元素」的尾巴（是坦克！／机动SAM／反坦克导弹车／
   自行高射炮／自行火炮／超级坦克），却全被塞进**章节封面页 MC03**；
   第 24 页的「核潜艇」被塞进**空军元素页**。
3. **表格被打散**：三张元素表是"窄栏正文 + 宽表格并排"，提取后一半是 Markdown 行、
   一半连成一片纯文本，行序也乱；条目正文还被表格从中间截断
   （`轻型高射炮(轻AAA) (TL6):一种卡` ＋ 30 行之后的 `车或轻型装甲车，装有多挺机枪…`）。

修法（`work/fix_mc_ch03.py`，内容**一个字没新写**，只做顺序与形态）：
- 按"左栏→右栏、先图后文"重排；跨栏断句逐句核对拼回；
- 三张表按 PDF 行序重建成 Markdown 表（**36 + 9 + 20 行**）；
- 两条跨页装饰引文从 `###` 改回 `<em>`；`低科技升级`/`步兵元素、总部和武器组`/
  `牵引式重武器元素`/`车辆元素`/三张表标题统一成 `###`；
- `阅读数据` 侧栏原来**每行一段**、还按行首缩进断错了段 → 按缩进并回 5 段。

⚠️ 写工具时踩的两个坑，都值得记：
- **按 char 的 bbox 中心分行会把表格行劈成两半**：汉字框高 28.6（cy=段首+14.3）、
  数字框高 12.8（cy=段首+6.4），同一行里两者差 7.9 —— 必须用 **span 的 bbox y0** 分行。
  更早一版还漏了"换行时也要收下当前这个字"，于是**每行第一个字都被吃掉**
  （`反坦克炮` → `坦克炮`）。
- 单元格**不能按"离哪个列心最近"归列**：`兵科` 的 `Arm,Cv,F,Rec` 会一直顶到 `WT` 列的 x 上，
  最近归列会把尾巴切给隔壁（`40A | rm,Cv,F,Re | c4`）。按"字符中心间距 > 13"切单元格才干净
  （格内字距 ≤10、格外 ≥16）。

验证：`work/verify_mc_ch03.py` 把 PDF 第 20-25 页的**每一行**归一化后回头对 content ——
**413 行 0 缺失、0 重复段落**，三张表行数齐。

### ⑥ 全库引文形态盘点（用户："检查一下不全书其他内容的引用文本"）

子代理只读扫全库（`content/` 未改一个字节），报告在 `work/reports/round13-quotes.md`：

| 类别 | 处数 |
|---|---|
| 引文/署名被写成 `###` 标题 | 51（`### ——署名` 45 + `### 引文……——署名` 6） |
| 署名单独成段 | 14（普通段落 12 + `>` 引用块 2） |
| 一句引文被拆成多块 | 23 |
| 只报告不改：以「。」结尾的 `###` 短句标题 | 51 |

**本轮只改判定得到确认的**（`work/fix_quotes2.py` / `fix_quotes3.py`，共 21 处）：两条 `>` 引用块、
三处「引文行 + `### ——署名`」相邻、十九处"连续的多个 `###` 行拼回一段 `<em>`"。
⚠️ 自动拼接必须**只认中文破折号**：认了 ASCII `-`，《角色》里那族
「`### 瘦` + `### -`」的坏结构会被拼成 `<em>瘦-</em>`（等于删正文）—— 第一版就是这么干的，
dry-run 里抓到了。
剩下 24 处"署名孤零零挂着、四周找不到引文"**没动**：那需要回原书 PDF 逐条核对，
报告里按文件列了位置。

### ⑦ `autolink` 页号并列消歧（SP08 那条反馈）

老版本 `page_target` 在"多个条目覆盖同一页、且页数区间一样窄"时**按 url 字母序**定胜负。
《基本集》第 120 页有 **4 个宽度为 0 的条目**（劣势限制/隐藏劣势/劣势类型/心理类劣势的自控），
于是「自控检定(基本集第120页)」被链到了 `劣势限制`。现在的打分是两级：
① 最长公共子串；② 还并列就数"标题里有几个字在上下文里出现过"（去重、去虚字），
并把 `自制力/自我控制` 归一成 `自控`。实测：81 条 p120 链接里 **80 条 → 心理类劣势的自控**，
剩 1 条上下文确实只提"劣势" → `劣势限制`。
另外修掉两处正文里的坏引用（`(p.` ＋ 换行 ＋ `基本集第120页)`）。

### 本轮验收

| 项 | 结果 |
|---|---|
| `check.py` | **[问题] 无**（4498 条） |
| `build_site.py` | 条目 4533　目录 4498　断链 0　缺图 0 |
| `work/verify_mc_ch03.py`（新） | 413 行 **0 缺失 0 重复** |
| `work/_verify_regress.py`（新） | **10/10**（空行折叠 / 库内无 hb-gap / 链接两遍扫描） |
| `_verify_opt.js` / `_verify_fix.js` / `_verify_chrome.js` | 27/27 · 13/13 · 31/31 |
| `_verify_search.js` / `_verify_editor.js` / `_verify_feedback.js` / `_verify_delete_ui.js` | 20/20 · 59/59 · 21/21 · 13/13 |
| `_verify_pager.py` / `_verify_autolink.py` / `_verify_covers.py` / `_verify_formats.py` / `_verify_delete_server.py` | 9/9 · 22/22 · 14/14 · 21/21 · 11/11 |
| `_guard_content.py` | 跑完 284 项后 content/ 逐字节未变，随后重设基线（`92fa3641…`） |
| 反馈箱 | 4 条新反馈本地归档 + 云端标记已处理 |

⚠️ `_verify_covers.py` 里两本书的译者署名基线过期了：`火炮法术`（用户自己填成"荒宅劣绅"，
PDF 标题页有"荒宅劣绅◎译"）、`天生武器`（去掉了括注）—— 是**用户有意改的**，
跟着更新了期望值，不是套件坏了。

## 第十五轮（2026-09-28/29）：《超英》《太空船》入库 + 两个真 bug + 批处理护栏

源料：`文本/超英/`（5 篇散装 txt，GURPS Supers 第一~六章未译）+
`文本/太空船/`（12 个文件，GURPS Spaceships 系列）。计划与取舍详见
`work/计划-超英与太空船.md`、`work/reports/自检-超英与太空船.md`、两个封面页的「说明」块。
入库 **545 条**（全库 4498 → 5043）：超英 79（`magtoc.py` txt 通路）、太空船 docx 114
（`magtoc_docx.py`）、太空船 PDF 350（`dftoc.py` 新 `SHIP_*` 6 配置，书签分支，锚点 350/350）。

### 取舍（都写进了封面页，别再翻源文件重查）

- 主书三版（99页旧版/「修订」/「1最新勘误版」）逐段比对 → **取勘误版**：数值与官方勘误一致
  （聚变炬 TL9 0.02G、高推力 ×2 与 ½ΔV/箱）。另两版不入库。
- 「太空船2-8新系统.pdf」只取太空船7 部分：其太空船4 部分与 docx4 第三章**同内容不同译**
  （0 重合）→ `dftoc.py` 新增 **`skip_titles`**（按标题剔整棵书签子树）。
- 「太空机甲.txt」是 docx4 同节的另一份翻译 → 跳过。

### 两个真 bug（都会静默丢内容）

1. **id 里的 `[船体]` 是 glob 字符类**。`fill_from_pdf` 写盘时用
   `content_dir.rglob(f"{id}.md")` 定位条目，太空船系统条目 id 全带 `[船体]/[任意!]`，
   **永远匹配不上** → 87 条静默留 stub（fill 还报「填充完成」）。修法：按施工图
   category 直拼路径 + `p.name == id` 精确比对兜底；`refill_compare.py` 同款同修。
   ⚠️ 以后凡是用条目 id 拼 glob 模式的地方都要过一遍脑子。
2. **「单页小条目收口」把同页兄弟当外层**。fill 的收口规则（基本集 p16「伤害表」⊂
   「次级属性」[15,16] 的浮动表场景）里 `outer` 的条件是 `o["p0"] <= e["p0"] <= o["p1"]`，
   于是同页两个兄弟条目（光束伤害/弹道攻击伤害 同为 [90,90]）互当外层——
   弹道攻击伤害在自己的第一个未入书签小标题处被截成 25 字，后两节被回吐给光束伤害。
   修法：`o["p0"] < e["p0"]`（外层必须起始于更早的页）；浮动表场景不受影响。

### 批处理护栏（`common.guard_batch_targets`）——防「配置漂移重建旧书」

本轮重跑批处理工具时连出两起事故：ZSH 的分类被改名而工具 root 没跟（24 条重建到错误目录）、
ZDSG 盘上删过 L1 改平铺而工具仍生成 L1（17 条进了多余子目录）。两起都已逐条比对后删除、
旧数据零损失，且都发生在「工具照旧跑、盘上结构早被人改了」的场景。现在
`magtoc/magtoc_docx` 写盘前（含 dry-run）必过两道护栏：root 顶层 ∈ categories.yml；
root 树下已有 .md 若不在本次骨架目标里（= 会变孤儿）→ die。封面页（`*封面.md`）豁免。
**教训：改分类名/改盘上结构，必须同步改工具配置；护栏报错先人工核对，别 --force 硬闯。**

### 其余改动

- `magtoc.py`：按本 `dir`；outline 5 元组（+点数注记、+正文起始行——章名在文件名里时用）。
- `magtoc_docx.py`：按本 `size_level`/`skip`/`dir`；`strip_glued_en` 剥黏连英文尾巴
  （**最短 8 字符**，防误伤 `边栏-新PERK` 这类术语；先黏连后空格，顺序不能反）；
  `bold0` 过滤器（载具灌注的「默认值：/先决条件：」统计行也是全粗体）；`drop_l1` +
  `level_overrides`（对齐盘上旧布局，护栏兜底）。
- `gen_cover_pages.py`：BIB 可选 `extra`（封面尾部「底本与缺失说明」引用块）与 `src_key`。

### 本轮验收

| 项 | 结果 |
|---|---|
| `check.py` | **[问题] 无**（5043 draft） |
| `build_site.py` | 条目 5088　断链 0　缺图 0 |
| 锚点 | PDF 6 册 **350/350**；页码覆盖 101/105·53/56·50/54·4/4·26/28·2/2 |
| `audit_text --book 太空船` | S1 96.41%（缺 80 行全是英文节名）/ S2 99.69% / 其余 **100%** |
| TREE | 31 个一级标题 + 太空船/超英全部嵌套节点有 `u` |
| 自检报告 | `work/reports/自检-超英与太空船.md`（含已知取舍：合并统计表归属、腰斩 15 处） |

## 第十六轮（2026-09-29）：反馈清账 + 地城奇幻职业页重抽 + 3 版扩展《克苏鲁朋克》入库

用户这一轮给了 6 件事 + 1 个新任务（入库克苏鲁朋克）。本节只记**工具侧的坑**，内容侧的账在
`项目交接报告.md` §七 第十六轮 与 `work/reports/`。

### ① 新工具 `tools/audit_pages.py`：页级/条目级结构体检（只读）

`audit_text.py` 给的是**每本书**的覆盖率，回答不了「**这一页**东西呢 / 内容错放在前面了 / 表格没做」。
本工具按条目出工单，五类判据 + 一条漂移检查（口径与反例都写在脚本注释里）：

| 判据 | 定义 | 实测踩过的坑 |
|---|---|---|
| 串位 | 拿每条**自己的开头文字**（施工图 anchor 之后第一块）问「现在谁拿着它」，拿它的是别的分支 | 第一版按「声明页里所有块」判定 → 每张章封面页都被误报（地城奇幻 767 条假阳性） |
| 缺行 | 声明页里、**本册谁都拿不到**的文字块 | — |
| 空页 | 声明页 ≥15 块文字而正文 <40 字 | 第一版把 `blocks` 只在「丢失」时累加 → 空页永远判不出来 |
| 表格没做 | PDF 侧有表区、该条目一个 Markdown 表都没有 | 表区归属必须**按施工图逐本**限制 id，否则甲册的页会算到乙册头上（786 条假串位） |
| 碎段 | ①连续短段 ≥8 ②>30% 段落只有 1~2 字 | ②在统计块多的书（魔法/太空船）会高估，要按样例复核 |

漂移检查输出「施工图 ↔ 盘上」的 id/pages/category 不一致，`check.py` 现在也内建了一份（只报提示）。

### ② docx 入库《克苏鲁朋克》（`magtoc_docx.py`）

配置就一条 `BOOKS` 项，判据是实测出来的：**全粗体段 = 标题，字号给层级**
（46pt 书名不成条 / 26pt 章 / 18pt 节 / 15pt 小节）；⚠️ **14pt 那 26 个粗体段全是表头**
（`#`/`A`/`B`/`C`…），不排除就会多出一堆假条目。该 docx 有 **77 个真 Word 表**，
`read_docx()` 已经按文档流保序把它们渲染成 Markdown 表（444 行）。

### ③ 双栏书的「块级读取」三条铁律（`work/refill_df1_ch1.py` / `rebuild_df1_ch2.py`）

1. **按块读，不按 line 读**：本书表格的「一行 = 一个块，块里三条 line（名称/点数/页码各一条）」。
   按 line 读会得到「一行 = 一个单元格」，切格逻辑永远切不出表行（实测 0 行）。
2. **排序方式看块内 x 跨度**：表行三条 line 的 x 差得远（90/185/253）→ **按 x 排**；
   折行正文段各行 x 差不多（首行缩进 111、续行 90）→ **按 y 排**。
   *反过来排*就会：表行认不出来 / 折行段拼成乱码（两种都踩到了）。
3. **栏判据用版心，别用 x 聚类**：`audit_text.read_page` 的 COL_TOL=18 会把「首行缩进 21pt」当成第三栏，
   于是 `250 点 你是唯一真正学识渊博的探索者。牧师` 这种模板首行被排到整页最后。
   本书只有两栏（x≈90 / x≈308），按 `x0 < 200` 一刀切就对了。

另外两个具体坑，都写进脚本注释了：
- `k and 0 or 1` **不是**三元表达式（`0 or 1` = 1）→ 左右两栏被当成同一栏，表行按 y 交错；
- `rawdict` 的 span **没有** `"text"` 键（那是 `"dict"` 模式才有的）→ 判空要用 `any(c["c"].strip() …)`。

### ④ 跨栏续排的合并（R1 接不了的那种）

`text_fix.py` 的 R1 刻意保守（上段要以「的/了/，」这类虚词或标点收尾才合并），
接不了**断在实词中间**的栏缝（`…当邪` ＋ `恶需要打击的时候…`）。
但抽的时候我们**知道**那是栏缝，所以按「同页 + 左边是左栏最后一块 + 右边是右栏第一块 +
上块不以句末标点收尾」直接接 —— 这比事后猜可靠得多。

### ⑤ 站级三处（都在 `tools/templates/`）

- **手机「字体调整」点了没反应**：`shell.css` 的 `@media (max-width:860px)` 里写着
  `.font-adjust-control, .print-button { display: none; }` —— 而菜单本体 `#fontAdjustMenu`
  **就在这个控件里面**，「更多 → 字体调整」做的事是 `fontMenu.removeAttribute('hidden')`，
  控件整个 `display:none` 时菜单永远画不出来。现在只藏 `.font-adjust-button`，菜单在手机上 `position: fixed` 贴视口。
  新增 `work/_verify_mobile.js`（10 项，含手机视口 + touch）。
- **默认字号 16/14 → 20/16**：`site.yml` + `shell.js` 兜底 + `shell.css/topic.css/nav.css` 三处 CSS 兜底。
  ⚠️ 还要 `FONT_VERSION` 迁移：老访客 localStorage 里存着旧字号，不升版本改了默认他们也看不到。
  **以后每改一次 site.yml 的 font 默认值，就把 `FONT_VERSION` +1。**
- **图片路径含空格 → 整条 Markdown 语法被吞**：`![](assets/有 空格/x.png)` 不合法，
  页面只剩裸文本（用户报「图片没整过来？」）。写法必须是 `![](<assets/有 空格/x.png>)`。
  ⚠️ **光改内容不够**：`build_site.py` 收集资产用的 `re.finditer(r"!\[[^\]]*\]\(([^)\s]+)")`
  遇空格就截断、也认不出尖括号 → 图片不会被复制进 `site/assets/`，构建直接报「缺图 3」。
  现在两个正则（`build_site.py` 的资产收集、`check.py` 的 `IMG_REF_MRE`/`MD_LINK_RE`）都认两种形态并做 `unquote`。

### ⑥ 套件里两处**假设过期**（不是功能坏）

- `_verify_covers.py`：非杂志封面页写死 15 → 加了《太空船》《超英》《克苏鲁朋克》后是 18。
- `_verify_opt.js`：断言「4版杂志紧跟 SP系统」—— 扩展组里加了书之后，分隔条前面那条已经变成「超英」。
  改成**可持续的不变量**：「分隔条紧贴杂志组第一位」；并新增一条「`——3版扩展——` 紧贴《克苏鲁朋克》且可点」。

### ⑦ ⚠️ 踩到并修好的大坑：`work/` 瘦身删掉 `.npm-cache` → **发布静默失败**

- **现象**：`发布到公网.cmd` 走到 `[4/4]` 只打印「发布失败（看上一条 wrangler 输出）」，
  而 wrangler **一个字都不输出**；日志里全是 `npm warn cleanup Failed to remove some directories`
  （`EBUSY/EPERM … node_modules\workerd`）。线上仍是旧版（Cloudflare 是原子部署，所以站点没坏）。
- **根因**：`tools/deploy_cloudflare.py` 把 npm 缓存指到仓库内 `work/.npm-cache`（受限沙箱下必须这么干）。
  第十六轮 `work/prune_work.py` **把它当「可再生缓存」删了** → 下一次发布时 npx 现场重装 wrangler，
  中途把 `_npx` 目录搞成**半装状态**：`npx wrangler --version` 返回 1 且无输出，
  真正的 wrangler 根本没被启动（所以看不到任何 wrangler 报错）。
- **修法**：`Remove-Item work\.npm-cache\_npx -Recurse -Force`，再跑一次发布即可（npx 会干净重装；
  实测重装后 `wrangler --version` → `4.143.0`，发布立刻成功：`Uploaded 83 files … Deployment complete`）。
- **教训**：① `work/.npm-cache` **不是**纯可再生垃圾，删它=下次发布会重装（网络差时会失败）；
  ② 发布失败的排查顺序：先看 `work/.npm-cache/_logs/*-debug-0.log` 的 `error/cleanup`，
  再单独跑 `npx --yes wrangler --version` 判断「是 npx 坏了还是 wrangler 报错」；
  ③ `prune_work.py` 已把 `.npm-cache` 从删除名单里拿掉（只删 `dist`）。

### ⑧ 新模块 `tools/pdfblocks.py`：块级阅读（双栏 / 表格 / 数据框版式通用）

`audit_text.read_page()` 是按「行」聚类的通用读法，三种版式会读错，都实测过：

| 版式 | 按行读会怎样 | `pdfblocks` 的对策 |
|---|---|---|
| 表格（一行 = 一个块，块里三条 line = 三格） | 得到「一行 = 一个单元格」，永远切不出表行 | `read_rows()`：块内 **x 跨度 > 40** 判表行，按 x 排序取格 |
| 正文首行缩进 21pt（x111 vs 正文 x90） | x 聚类把它当**第三栏**，模板首行被排到整页最后（地城奇幻 11 个职业页整页串位） | `read_blocks()`：分栏用**版心**（`x0 < 200`），不用聚类 |
| 一个块里既有折行正文又有表格格 | 按 x 排或按 y 排单一排法都会拼错 | 按块内 x 跨度**分别**选排法（>40 按 x，否则按 y） |

`merge_column_breaks()` 负责接**跨栏续排**（一个段落从左栏末尾续到右栏开头，断在实词中间，
`text_fix` 的 R1 刻意保守接不了，但这里我们**知道**那是栏缝）。
回归证明：与 `work/refill_df1_ch1.py` 的旧实现**逐块一致（地城奇幻1 全 38 页）**。

### ⑨ 船只页重抽 `work/refill_ship_pages.py`（太空船 2 第一章，25 条已上线）

- **版式**：一页两栏 —— 左栏是船的描述，右栏是**系统表**（`[位置]系统`，用 `前/中/后/核心` 分段）
  + **数据框**（标签在 x308、数值在 x427 两列）。按行聚类读出来会三者串成一条流（审计里的「碎段-表格」）。
- **几何 y 带切船**：一条船 = 「它自己的标题」到「下一个 ≥15pt 标题」之间的所有行（两栏都算）。
  ⚠️ 边界必须按 **(页, y)** 排，**不能**按「栏, y」排 —— 按栏排的话右栏页眉（y 很小）会排到
  左栏船只标题**后面**，带子变空；而只认左栏标题又会把下一个小节正文吃进来
  （实测：`S2020105` 吃进「定期货轮」引言、`S2020802` 吃进奥罗拉级的描述）。
- **两个小坑**：① 同一行常常是**多条 line**（`[6]` y262 与 `核热火箭（0.5G加速度）` y263；
  `TL` y376 与 `9` y376 x427）→ 必须按 y（±4）归组成行，否则系统表/数据框一行都配不出来；
  ② 同一行两条 line 的 y 差 1pt 时值可能排在标签前面（`['-2/5','操控性/稳定']`）→ 按 **x** 判标签/数值。
- **安全闸**（`gate()`）：重抽后**字数变少**、或系统表 <3 行 / 数据框 <6 行 → **一律不写只报告**。
  为什么必须有：一条条目的声明页里可能不止一条船（或多版本、甲板图），
  实测 `S2020301-恩底弥翁级` 3618 字 → 1091 字（丢 70%）。**宁可留着碎段，也不能把内容写没。**

### ⑩ 拍平副本清理 `work/strip_flat_table_copies.py`（全库 65 条）

「表已经做对了，但下面又跟了一份逐格拆开的同一张表」。判据：表后连续短段里，
每一段都能**被这张表的单元格完全解释**（`explains()`：整段等于某格，或能切成 ≥2 个格拼接，
如 `+15US dDR`）。⚠️ 两个必须记住的坑：
- 收集段时要**跳过空行**（拍平副本是一段一个值、段间有空行）—— 不跳的话收完第一段就停，全库 0 命中；
- 别把「补行」逻辑塞进循环里反复调用：`leftover_row()` 永远从表尾起算，`k = row[2]+1` 会把 k **往回拨**
  → **死循环**（实测卡死 10 分钟）。补行现在只在表尾判一次，且默认**不写**
  （内容侧残渣可能已经缺值，硬塞会串列 —— 实测 `价格` 行 PDF 是 11 格、内容侧只剩 10 个）。
  要补对得回 PDF 按行抽，工单在 `work/reports/表格补行工单.md`（61 条）。

### ⑪ ⚠️⚠️ 差点酿祸的一课：**只看「散文变少」的闸门拦不住碎片丢失**（第十七轮）

批量重抽脚本（`work/refill_ship_pages.py` / `refill_sections.py`）第一版的安全闸是
「散文不得少 5%、总字数不得低于 60%」。跑完一轮 55 条，回头做**字符级**核对才发现：
**24 条丢了 2%~60% 的字符** —— 丢的全是**短碎片**（数值、英文副标题、边栏小字、脚注标记），
而散文一行没少，闸门全放过。最惨的 `S20302-船与船员.md` 179 字里丢了 107 字（60%）。

**现在的闸门**（两道都要过，缺一不可）：
1. 散文不得少 5% 以上、总字数不得低于 60%；
2. **字符袋**（忽略 markdown 语法字符 `|-\s#*`>`）对比：旧文里的字符在新文里必须还在，
   **丢 >1% 直接拒绝写盘** —— 对「重排/重组/进表格」稳健，对「真丢字」敏感。
   实现：`refill_ship_pages.charbag_lost(old, new)`。

**回滚与复核流程**（这次就是这么救回来的）：
```powershell
# 找出本轮改过、且字符级丢失 >2% 的文件，从**最早含它的备份**恢复
& $PY -X utf8 -c "..."      # 见 work/reports/待办-第十七轮.md 附录的即用脚本
```
教训一句话：**批量重写正文的脚本，闸门必须做在「字符」粒度上**；
「字数没少」不等于「内容没丢」。

### ⑫ 分节切分：`work/refill_sections.py`（第十七轮）

「按表头列位切表」的手法（表头定列边界 → 区内每行按 x 落列，**不再看字距**，
解决 `200K600K2M` 粘成一格）本身是对的，但**整页扫会串条目**：实测
`S1040302-货物装卸`（210 字、只声明 1 页）切出 5 张表 82 行，因为那一页上有好几张**别人的**表。
所以必须先按「标题」把页面切给条目（`segments()`：≥15pt 正文标题 / ≥11.5pt 且 ≤14 字的表标题），
匹配条目标题后再抽。带字符袋闸之后：太空船2 可写 9 条、军舰 12 条、太空船7 6 条、太空船1 0 条
（其余全被闸门拦下 —— 那是**对的**，宁可不动）。

### ⑬ 跨栏行合并**只能认位置码**（第十七轮，改紧过一次）

《太空船1》的系统表横跨两栏（位置码 `[1]` 在 x95、系统名在 x273，同一 y），所以要跨栏并成一行。
但第一版放宽到「两边都 ≤20 字也并」——在《太空船3》上把左栏数据框标签与右栏表格行并成了
`Hnd/SR-4/5 舰艏系统HT13 [1-2]类金刚石装甲(共dDR140)` 这种混合行，**整条描述全糊**。
现在只认「有一边是 `[n]`」这一种形态。**宁可少并，不可乱并。**

另外，《太空船3/7》的数据框是「标签+值粘在一格」（`dST/HP30`、`航天器哨兵级`），
靠 `BOX_LABELS` 已知标签表正则拆成「项目/数值」两列；不拆就会一行一个留在描述里（就是审计里的碎段）。

### ⑭ 表格行会被撕成「左半 + 右半」两条（第十七轮下半场，收益最大的一处）

《太空船7》的数值表在 PDF 里是**跨栏**的：SM | +5 | +6 在 x90、+7 | … | +15 在 x201，
**同一 y、不同栏**。而行归组只并「同一栏」的行 → 表格被读成 ['SM','+5','+6'] 与
['+7',…,'+15'] 两行，永远拼不回 12 列（实测 S7B23 的 12 列表、岗位/价格 行全散）。

**判据**（跨栏合并的第二个分支）：同一 y（±4）且**两边都 ≥2 格、每格 ≤30 字** → 并成一行。
⚠️ 必须要求「两边都 ≥2 格」：数据框标签行只有 1 格，放进来就会并出
Hnd/SR-4/5 舰艏系统HT13 [1-2]类金刚石装甲(共dDR140) 那种混合行（《太空船3》踩过）。
并上之后 S7B23 立刻得到完整的 | SM | +5 | … | +15 | + | 岗位 | … | + | 价格 | … |。
另外表标题的字号门槛从 11.5 降到 **10.0**（《太空船7》的表标题是 10.6pt）。

### ⑮ 安全闸的**最终形态**：3-gram + 整词（别再退回「字符袋计数」）

第十七轮试了三版闸门，最后一版才对：

| 版本 | 判据 | 结果 |
|---|---|---|
| v1 | 散文不少 5% + 总字数 ≥60% | ❌ 放过 24 条碎片丢失（最惨丢 60%） |
| v2 | 加「字符袋计数丢失 ≤1%」 | ❌ 太严：把**有意去重**（拍平副本收进表）判成丢字，S7B23 等 17 条被误拦 |
| **v3（现行）** | **缺片 ≤3**（中文 3-gram 子串 + 数字/拉丁整词）+ 字符袋 >35% 兜底 + 散文/总字数 | ✅ 好重写 0~1 缺片、去重 0 缺片、真丢字 4~10 缺片 |

⚠️ 为什么不能用「最大汉字段落」当 token：跨栏两半合并后 token 边界会变
（旧 较快的航 ＋ 线(如地球轨道… → 合并后前者不复存在），会把正常重抽误判成丢 6 个词。
**3-gram 子串匹配**对合并/换行稳健。

work/check_char_loss.py 已同步成**双指标**输出（字符袋 % + 缺片数），并标注
「（去重/重排，安全）」还是「⚠️ 真丢」。实测「真丢」的 6 条已从备份回滚。

### ⑯ 🔑 最省事的一条路：直接用 page.find_tables()（第十七轮，地城奇幻扫尾时发现）

前面那些几何判据（按字距切格、按表头列位切）在两类表上一定失效：
  · **单元格之间没有可利用的字距**（全文等距排的，精准命中+1武器\ 是一整串）；
  · 表格跨栏/跨页、行列不齐。
PyMuPDF **自带版面表格识别**：page.find_tables() →   `t.extract()` 直接给二维数组。
实测《地城奇幻1》p38 的「魔法武器铠甲列表」**24 行 × 6 列一次全对**（表头
法术|效果|基础装备|花费|前缀|后缀 都在）—— 这类表前面几条路都抽不出来。

新脚本 **work/refill_pdf_tables.py**（只**追加**表、不改正文，风险低）带三道闸：

| 闸 | 判据 | 不加会怎样 |
|---|---|---|
| 像不像表 | 3~8 列、≥3 行、85% 单元格 ≤24 字、首行每格 ≤12 字、过半行满列 | find_tables() 会把**双栏正文**当表（实测报出 19~33 列的假表） |
| 是不是它的 | **表头那一行**的词命中 ≥50%，或整体单元格命中 ≥34% | 同一页的邻居会被误配（实测魔法武器表一度分给 DF10609-魔法物品） |
| 一张表只给一条 | 取「列说明按序且**挤在一小段**里」（span 最小）→ 命中率 → 页距 | 同一张表被复制进好几条 |

⚠️ 去重必须查**两样**：同列数 **或** 单元格重叠 ≥50%。只比列数会漏掉
「find_tables() 把同一张表认成 6 列与 5 列两份」的情况（实测重复补进两条条目）；
只比重叠会漏掉「同一张表多几行」的情况（实测 DF10302-合适优势 28 行版本重复补到 26 行表后）。

⚠️ 别在正文里留 <!-- find_tables p38 #0 --> 这种**溯源注释**：_verify_formats.py 的
「全库往返后纯文字不变」会因此判红（33 条差异）。溯源信息写到报告里，别写进内容。

**本轮战果**：全库 **47 条**条目补上了原本缺的表（地城奇幻 24、魔法 10、仪式路径魔法 7、
元科技 5、恐怖 5、怪诞 4、神恩 2…），全库「表格没做」212 → **175**。

### ⑱ 审计剩下两处口径修正（第十七轮收尾，把工单做实）

**① 文件夹页（node_page）不参与结构工单。** 它在目录里承担的是「分组」，正文为空、
内容全在子条目里是**设计如此** —— 之前只对「空页」做了这条豁免，现在推广到全部指标
（缺行/串位/表格没做/碎段）。实测《太空船》「缺行 101」里 28 条是章页
（第二章 航天器系统 35、系统描述 33…），全是这一类。

**② 缺行要给「已进表格的块」豁免。** 把拍平副本收进 Markdown 表之后，那些 PDF 块就没人
「持有」了 —— 但值本来就在表里，不算丢字。判据：块的 token 有 **≥80% 出现在本册所有
表格单元格**里 → 视为已被表格覆盖。实测缺行 280 → 223（再叠加①后 → **148**）。

**③ 「表格没做」的最终核对结论（全库 13 条，逐条看过）**：**全部是假阳性** ——
都是「同页/邻段的表属于另一条」（例：后勤部队数据 p13 的表其实是同页 供养军队
的 2×2 修正表；气囊 p9 的表其实是**星之花号的数据框**）。也就是说：
**全库已经没有「已知的真·缺表」**，剩下的是 碎段-表格 那 150 条（拍平成一段一行的表，
见下一节）。

### ⑲ 写文档时的大坑：**PowerShell here-string 会吃掉反引号转义**

用 `pwsh` 的 here-string 往 Python 里塞文本时，PowerShell 会**先**把反引号转义解释掉：

| 你写的 | PowerShell 给出的 |
|---|---|
| `t.extract()` | **制表符** + `.extract()` |
| `f / `v / `b | 换页 / 垂直制表 / 退格 |
| `n | 换行 |

本轮就因为这个，把 `find_tables()` 写成了 `ind_tables()`、`tools/README.md` 写成了 `ools/README.md`，**三个文档一共 18 处**。

**还有一类同源事故：双引号 here-string 会把 `$` 当变量。** 本轮把 PDF 原文
`…切割10U$504110短柄斧…` 写进文档时，`$504110` 被 PowerShell 当变量吃掉了 ——
文档里只剩 `切割10U`。**价格、`$` 开头的字段一律用单引号 here-string 写。**

**规避**：① 用**单引号 here-string**（`@'...'@`，不解释任何转义）；② 需要反引号时用 `chr(96)` 拼；③ 把 Python 写进临时 `.py` 文件再跑。

**自查命令**：改完文档必扫一遍控制字符与断词（见 `work/_check_docs.py`）。

### ⑳ 流式表（拍平成一段一行）的尝试与结论（第十七轮收尾）

新脚本 `work/refill_flow_tables.py`：用**施工图 anchor** 取「anchor → 下一条 anchor」这段只属于它的 PDF 区域，再按 **y 聚行、表头词序列定列**（表头那一行的每个词就是一列），把拍平的碎块换成 Markdown 表。

**能做对的（已验证）**：条目自己就是一张完整的表时——
例《恐怖》p97「盾牌（DX-4）」（8 列）、p99「枪械（手枪）」（13 列），表头词序列与 x 列位一次对齐。

**为什么最后没批量写**：《恐怖》的武器表是**一张父表**，被拆成若干「技能组」子条目（斧/锤、阔剑、短刀、盾牌…），而每条的 **anchor 都落在这张表内部**：
按「anchor → 下一条 anchor」取区域，会把**父表的行**当成自己的（实测「盾牌」拿到了 棒球棒/带钉木板… 那批属于第一组的行），写进去就是**同一张表被复制进好几条**。

已加的保护：① 表头必须紧贴 anchor（≤35pt）；② 正文碎块要覆盖表格≥60%；③ 同一张表被多条认领则全部跳过。**加上这三条后，全库可写 0 条**——
说明这一类**不能靠现有 anchor 自动化**，正确做法是：把父表归给**父条目**，子条目只保留自己那几行（需要先把施工图的 anchor 精细到行）。

**另一个统计口径事实**：`碎段-劈字 431` 里绝大多数和 `碎段-表格` 是**同一类问题**（数值表被拍平）——
实测《魔法》的「控制动物能量消耗表」（`目标 1 2 2 3 5 3`）、「长距离修正」（`距离 减值 0 -1 -2 -3…`）都是拍平的数值表，并非两种毛病。

---

## 第十八轮（2026-09-30）：项目规范 + 三角复发根治 + 中英标题 + 来源署名 + 流式表结案

### ㉑ 目录里「没有下级却画三角」的**根因**（用户报过很多次）

**症状**：目录里有些条目（《克苏鲁朋克》的 `引言`/`索引`、武术的 `简介`、超英的 `原型`、
地城奇幻 11 个职业页…**实测全站 24 个**）点不动也展不开，却画着一个三角。

**根因在 `build_site.py`，是「判断写法」的问题，不是数据问题**：

```python
# to_nodes()：无条件写 "d" —— 空数组也是 key
n = {"n": name, "d": kids, ...}
# clean() 的老判据：只看 key 在不在
if "u" in n and "d" not in n:      # 永远不成立
```
```js
// templates/contents.htm：`[]` 在 JS 里是 truthy
return node.d ? buildFolder(node) : buildLeaf(node);   // 空数组 → 画三角
```

**修法（两处判据都改成「子项数量」）**：
- `to_nodes()` 给「有页面且没有下级」的节点打 `_nl`；`clean()` 里空 `d` **不输出**，
  改输出 `{"u","t","p":1}`（`p:1` 只是给编辑器留记号：它自己是一层，但底下什么都没有）；
- `contents.htm` 新增 `hasKids(n)`，`buildNode` / 右键菜单都按它判；
- **叶子标签要 `node.t || node.n` 兜底** —— 这一类节点只有 `n`，写死 `node.t` 会出空标签；
- 右键菜单的「是不是一层」**不能**只看 `li.folder`，要 `|| data-leafnode === '1'`，
  否则用户就再也不能重命名这一层/在它底下新建子层级了（功能回退）。

**守门人（防它再复发）**：
- `tools/check.py`：读 `site/contents.htm` 的 TREE，**有页面却带空 `d` 数组**的节点一律报 `[问题]`；
- `work/_verify_fix.js` 新增 4 条断言（按 `data-url` 点名 `引言/索引/简介/原型` 不许有 `.caret-btn`，
  另加一条全树扫描「空文件夹不许带三角」）→ **13/13 → 18/18**。

⚠️ 断言里点名必须用**条目 id 拼的地址**（`topics/CTP01-引言.htm`），
不能按标题文本（`引言` 在别的书里是真章页，会抓错）也不能按分类路径（那是 `data-text` 不是 `data-url`）——
两种错法都真踩过。

### ㉒ 中英标题合并：`strip_en` 剥掉的英文要**并进 title**，不是丢在正文里

**规范**（用户 2026-09-30 定，`项目规范.md` §3）：中文在前、空一格、英文在后，同一行：
`引言 Introduction`；英文里的 `Chapter One:` 这类**原文记号按需去掉**，
但中文侧原有的 `第N章` **保留**（`第一章 克苏鲁神话 The Cthulhu Mythos`，否则不知道第几章）。

**《克苏鲁朋克》的现状与修法**：入库脚本 `magtoc_docx.py` 的 `strip_en()` 把英文从标题里剥掉了，
而英文段又留在正文里 → 页面顶上挂一行孤零零的英文（实测 243 条首块是纯拉丁行）。
一次性脚本 `work/merge_title_en.py`：236 条合并、8 条纯英文标题进「待人工定名」、
1 条括注形态（`Rain-on-Wings（原名 Cyndy-Anne Davis）`）交人工。

**判据要放宽到「短词也算」**（`text_fix.is_en_subtitle(short_mode=True)`）：
默认口径要求 ≥6 个字母，会把 `Index`/`Islam`/`China`/`Cop`/`Yig` 这类**真原文**静默跳过（实测 15 条）。
⚠️ `short_mode` 自己判黑名单，**不能**直接用 `EN_HEAD_STOP` —— 里面那条
`[A-Za-z]{1,4}$` 是为正文噪声设计的，会把 `Cop`/`Yig` 一起拉黑。

**三个真踩过的坑**（都在代码注释里）：
1. `U.S.A.`（美国）没有**连续**两个字母 → 用 `[A-Za-z]{2}` 当「有没有英文」的判据会误杀，
   改成「字母数 ≥3」；
2. `_CHAPTER_RE` 里 `book/part/section/chapter` 后面的号**必须必填**：
   写成可选会让 `U.S.A.` 的 `U` 被当成 chapter 关键字吃掉（`Part-time Work` 同理）；
3. 合并后正文会以 `\n` 开头（首块与分隔符一起消失）→ 拼回时 `lstrip("\n")`，
   否则每一条都留个前导空行（`work/_verify_titleen.py` 会报出来）。

**核对脚本** `work/_verify_titleen.py`：逐文件断言「front matter 除 title 外一致 +
正文恰好少 1 块且是首块 + 新 title = 旧 title + 空格 + 那块」。
⚠️ 比块序列时**必须 strip 每块首尾空白**，否则 233/236 全被误报成「正文变了」（数据其实对）。

### ㉓ 来源署名：docx 是**排版副本**，不是来源（规范 §4）

用户：「克苏鲁朋克的来源不是那个 word，因为那个 word 也是照抄的别人的翻译，
真正的来源应该是 trow.cc 的帖子，作者是钛豌豆」。

- 252 条 + 封面页的 `source` 加 `url` / `translator` / `note` 三个字段
  （`file`/`key` 保留 = 副本留档，`audit_pages.AT_number` 不受影响）；
- 封面页生成器 `work/gen_cover_pages.py` 支持可选 `src_url`：有它时
  `来源文件` 这一行改名成 **`排版副本`**，并多出一行 **`原始发布`**；
  **其余 30 多个封面页的 source 结构一个字不变**（零回归）。
- T.R.O.W. 有浏览器校验（JS 挑战页），**抓不到正文** → 译者名以用户给的信息为准，文案写「以原帖为准」。

### ㉔ 章号：**目录分组名与 title 两处都要留**（一次误改的教训，别重犯）

**用户口径**（2026-09-30 原话）：「**中文不改** …… 怎么把目录的第X章也删了，**给我加上**」。
即 `第N章` 属于中文的一部分，`项目规范.md` §3.1.6 写死「中文一个字都不许改」——
**目录分组名带章号（`第一章 克苏鲁神话`），条目 title 也带章号**
（`第一章 克苏鲁神话 The Cthulhu Mythos`）。

- **误改经过**：先只保留了 title、把 8 个章的目录名去掉了章号（还加了
  `magtoc_docx.py` 的 `strip_chapter_dir` 开关「以免重跑写回来」）。用户当场指出，
  已全部还原；**`strip_chapter_dir` 这段代码连同开关一起删掉了，不要再加回来**。
  目录树里只显示中文短标签是**前端显示层**的事（`build_site.nav_label`，见 ㉕），
  与目录名本身无关 —— 当初就是把这两件事混在一起才改错的。
- **还原脚本**：`work/restore_ctp_chapter_dirs.py` → `work/fix_ctp_chapter_dirs.py`
  （后者是幂等收敛版，推荐用后者）。做法：从「该目录 node_page 条目的 title」取章号
  （那是权威来源），加「剥干净已有章号后的语义名」，拼成唯一目标名。

⚠️ **这类「批量改目录名」的脚本必须同时做到三件事**（这次三条都踩了）：
1. **幂等**：目标名要先**剥掉已有的章号前缀**再拼 —— 否则目录已带章号时会拼出
   `第一章 第一章 克苏鲁神话`（实测踩过）；
2. **两步改名**：盘上同时存在旧名与新名（旧名是非空壳）时直接 `rename` 会
   「目标已存在」失败 → 先把要改的全挪到 `__tmp_rename/dN`，再挪到目标名；
3. **空壳先清**：目标位上若只是个**空目录**，`rmdir` 后继续；**非空才 die**
   （那才真的会覆盖数据）。半途 die 会留下「改一半」的中间态，比不改还麻烦。

### ㉕ 目录树 vs 正文：**两套标题显示口径**（用户 2026-09-30 定）

原话：

> 「正文（不管是标题还是正文里）里有中文+英文，使用**中文 英文**的格式排列，
> 中文和英文之间**不要提行**，中间用空格隔开就行。」
>
> 「目录里标题是中文+英文的，**只展示中文**；目录里只有中文的，原原本本用中文；
> 目录里没有翻译的，原原本本用原文（这是为了防止目录过长影响阅读）。」

| 场景 | 正文（H1） | 目录树 |
|---|---|---|
| 中文 + 英文 | `引言 Introduction` | `引言` |
| 中文 + 章号 + 英文 | `第一章 克苏鲁神话 The Cthulhu Mythos` | `第一章 克苏鲁神话`（**章号必须留**） |
| 只有中文 | 原样 | 原样 |
| 只有英文（没翻译） | 原样 | **原样** |
| 拉丁在前／夹中间 | 原样（`NPC 种族`、`基于Speed 的技能`） | 原样 |

**实现要点**：
- `build_site.nav_label(title)`：找**最后一个 CJK 字符**，若它后面紧跟的是
  「空格 + 拉丁字母」，就从那里截断；否则原样返回（这一条同时管住了
  `NPC 种族`／`Del Rey 平装书`／`说明 Note 补充` 这类不该动的形态）。
- **只在真的更短时才写 `lbl`**（`lbl != t` 才带这个字段）—— 全库 5000 多个节点，
  白加一个字段要多吃体积与首屏。
- `t` 始终是**完整 title**：正文页 H1、面包屑、搜索、上一页/下一页都用它。
- 前端 `contents.htm`：**显示与 `data-text` 都用 `lbl`**。只改显示不改 `data-text`
  会出现「看得短、搜得长」的不一致（筛选、编辑器重命名、`catOfLi` 都读 `data-text`）；
  完整标题留在 `btn.title` 悬停可见。
- 守门人 `work/_verify_titles.py`：全库跑（实测 404 个带标签节点 / 5327 个 H1）——
  目录标签不许以「空格+英文」结尾、正文 H1 必须完整且**不换行**。

### ㉖ 流式表：结案（不是做完，是**证明现状是对的**）

给 `work/refill_flow_tables.py` 加了 `--group-split`（按「下一个组标题」收口区域）：
**《恐怖》可写 0 → 11 条**，且**归属已验证正确**（7 个技能组首列零重叠）。

**但写下去之后列会错位、13 列的表只剩表头 → 11 条已整批回滚**，结论与下一步做法写在
`work/reports/待办-第十七轮.md` 的「流式表结案」。根因是 `cut()` 拿「整行 token 数」拟合列心，
**一个格被 PDF 拆成两个 word 时必然错位**（`thr+3` + `(0.5)`）——
要做得先把切格改成「用页面上真实存在的列边界」。

---

## 第十九轮（2026-10-03）：四扩展入库（枪斗术/阴谋论/阈值限制魔法/新优势）+ outline 模式 + safe_dirname

> 详细验收数据见 `work/reports/自检-四扩展.md`。新增 383 条 + 4 封面页，全库 5669 条。

### ㉗ magtoc_docx.py 新增 `mode:"outline"`（零结构信号 docx 的兜底通路）

**适用**：docx 里**没有**标题样式/字号差异可用（阴谋论三份、阈值一份全是普通段落），
但人工读得出章节结构 → 配置里直接写**段号骨架**：

```python
"mode": "outline",
"skeleton": {  # 段号 = 非空段落序号（1 基，与 work/_src_dump/*.txt 导出一致）
    1: (1, "引言"), 10: (2, "事情就这样发生了…… And So It Came to Pass ..."), ...
}
```

**护栏**：`build_outline()` 对每个段号做 `_norm_title` 归一（去空白+全角→半角标点）
后**前 8 字符前缀比对**，源文本对不上**立即 die**——段号位移不会静默错位。
spans 走与既有通路共享的 `_assemble`，`tables: True` 照常收表。
四本 outline 书（YMQ12 98 条 / YMQ3 33 / YMQ4 20 / YZ 41）全部一次校验通过。

### ㉘ `safe_filename` 与 `safe_dirname` 必须分开（本轮踩出来的真坑）

**事故链**：阴谋论某条目录段「…And So It Came to Pass 」尾部带空格 →
Windows 剥**目录**组件的尾空格/尾点 → `mkdir` 建的名 ≠ `open` 找的名 → FileNotFoundError。

- ❌ 第一次修法：给 `safe_filename` 加 `rstrip(". ")` —— **过界**！护栏随即报孤儿
  `ZDSG04-……接续新肢 . . .md`：那批历史文件名就是旧函数生成的（`strip(".")` 遇空格停，
  内部 " . . " 保留，`.md` 后缀保护文件名本身），新函数会生成**不同**文件名 → 旧文件成孤儿。
- ✅ 正确修法：**`safe_filename` 原样回滚**（文件/id 用，保留尾空格以匹配盘上历史文件），
  新增 `common.safe_dirname()`（= safe_filename 结果再 `rstrip(". ")`），**只给目录段用**。
  替换点共 4 处：`magtoc.py` ×2（guard gen_paths / write_items）、`magtoc_docx.py` ×2。

> 铁律：**文件名有 `.md` 后缀保护不受 Windows 剥尾点影响，目录没有**——所以只有目录段需要剥。

### ㉙ 本轮配置增量（下次重灌/追加要看）

- `magtoc.py` BOOKS 14 本：+GFS1/GFS2/GFS3/GFP（枪斗术，`dir: 文本/枪斗术`）+XYS（新优势，
  **UTF-16**，`read_lines` 编码链已加 utf-16）。GFS3 用 `skip_lines` 切掉 110-344 行内嵌
  PERKS 段（与精修版 GFP 逐字几乎相同，GFP 承担 PERKS，不重复入库）。
- `magtoc_docx.py` BOOKS 10 本：+YMQ12/YMQ3/YMQ4（阴谋论）+YZ（阈值限制魔法），全 outline。
  阴谋论正文里的「（占位符3）」是**源 docx 译者的术语占位符**（327 处/96 文件），如实保留，
  替换方案待用户拍板——**别擅自替换成「光照会」**。
- 新分类四本全进 `——4版扩展——` 组末尾（超英之后）；封面页译者一律〔待补〕（用户更正：
  没有明确译者就留空待补，不臆测 trow.cc）。

### ㉚ 验证 TREE 的新姿势（contents.htm 内嵌 `var TREE`）

- 树数据在 **`site/contents.htm` 的 `var TREE = [...]`**（不是 TREE_JSON 占位符——那是
  build_site 内部名；index.htm 里也没有）。节点键：`n` 标题 / `u` 链接 / `t` 完整标题 /
  `lbl` 目录短标签 / **`d` 子级数组**（不是 `c`！）。
- 探针写法：`re.search(r"var\s+TREE\s*=\s*")` 后**括号配平 + 字符串感知**提取
  （引号内的 `]` `}` 不算层级）。验收口径：无 `u` 的节点应**只有分隔条**（`sep` 键、无 `n`）。
- bash 内联 Python 带 `\\` 转义会被 shell 吃掉 → 探针一律 Write 成文件再跑。

---

## 第二十轮（2026-10-03）：四扩展复核 + 反馈清账 29 条 + 发布失败复盘

第十九轮的四本扩展**入库本身是对的**（源段覆盖率 阴谋论 100.00% / 阈值 98.96% /
新优势 96.99% / 枪斗术 92.09%；未命中的全部归因于既定规则的字面差异，**没有丢内容**；
`audit_pages.py` 四本 串位/缺行/空页/表格没做 全 0）。本轮修的是**用户看得到的三类问题**。

### ㉛ txt 通路的「制表符伪表」—— 一个从没接上的能力

**症状**：用户报「表格也没整好」。实测全库正文含制表符 **9 条**，其中 6 条是**真表**
（枪斗术 `GFS204-边栏：简化射程`、`GFS227-边栏：精密射击`；超英 `CYYZ19`、`CYYZ11`；
杂志3-26 `ZSH06-氮麻醉表`、`ZSH08-减压表`），整块留在正文里成裸文本。

**根因**：`tools/magtoc.py`（散装 txt 通路）里**本来就有**制表符转表的代码
（`clean_body(raw, tables)`），但它只处理**显式声明在 `book["tables"]` 里的区间**，
而本通路 14 本书**一本都没声明**（`book.get("tables") or []` 恒空）。
`magtoc_docx.py` 有「连续含制表符段落 → 表」的能力，txt 通路**没有**。
更坑的是 `ZSH` 那本**声明了** `(20,25,None)` / `(37,41,None)`，但行号口径对不上
（`tbl_at` 空、一行都没进表分支）→ 声明了等于没声明。

**修法**：新增 `tools/table_from_tabs.py`（两个通路共用），`clean_body` 末尾兜底调它；
`ZSH` 那条失配的显式声明**删掉**（注释里写明原因，别再写回去）。

判据演进（每一步都是踩出来的，**别简化回去**）：
| 判据 | 为什么 |
|---|---|
| 按**块**（空行分隔）判，不按行 | 源里表行常常「一行一块」，按行永远凑不出「连续 2 行」→ `detect()` 返回 `[]` |
| 列分隔 = 制表符 **或** 连续 2 空格 | 《减压表》表头用制表符、数据行用空格对齐 |
| 单空格也当分隔（`dense`，宽度多数决） | 《减压表》数字之间**只有一个空格**，稀疏切法只有 2 格 |
| 段内长度上限 **60**（原 24 太紧） | 《减压表》行宽 34~47 字，被长度门槛全挡掉 |
| **不要**用 `width_of(...) >= 3` 当段内门槛 | 同上，稀疏切法只有 2 格 → 把整段筛没 |
| `_cells` **保留内部空格**（只裁首尾） | 老写法丢掉空内部格 → 列位左移、宽度多数决算不出来 |
| 满列判据放宽 2 格 | 表里允许「空首格行 / 末尾缺值列」 |
| `TAB_MAX = 7` | 《超英·范例结论》是 6 列（5 个分隔） |

修旧数据用 `work/fix_tab_tables.py`（6 条自动 + 1 条手工兜底《减压表》）；
守门人是 `work/probe_tab_tables.py`（全库扫「制表符残留 + 表格行被空行拆开」）。
剩下 3 条含制表符的（战役1308 / 战役1401 / 角色0409）是 `1.\t正文` 的**列表编号缩进**，
**不是表**，已列进 `fix_tab_tables.NOT_TABLES` 白名单。

### ㉜ 发布失败取证与自愈（用户双击失败、报错文本全丢的那一次）

**证据在哪**：`work/.npm-cache/_logs/`。
失败那份 `2026-10-03T09_31_15_151Z-debug-0.log`（42 KB，17:31:15→17:40:09，`verbose exit 1`）
里 **wrangler 一个字都没输出**；成功那份 `2026-10-03T09_50_14_579Z` 只有 1.5 KB、`info ok`。

**根因**：`deploy_cloudflare.py` 用 `npx --yes wrangler`（**没锁版本**，永远 latest）。
10-03 那天 latest 从 `4.143.1` 跳到 `4.147.0` → npx 现场重下约 40 MB
（日志实测 wrangler 34.5 s / workerd 33.6 s / miniflare 48.6 s），
`_npx/32026684e21afda6` 装到一半 wrangler 静默失败。实测该目录是**半装混版**：
`wrangler/`、`miniflare/`、`.bin`、`@cloudflare/` 是 10/3 17:34 的，
`undici/`、`sharp/`、`esbuild/`、`@jpegwell/` 还是 9/29 的。

（同一个坑第十六轮 ⑦ 记过一次，当时的触发源是 `prune_work.py` 删 `.npm-cache`；
它现在已经把 `.npm-cache` 明确排除。**这次的触发源是 wrangler 自己发新版**。）

**修法（`tools/deploy_cloudflare.py`）**：
1. `_run_once()`：`stdout=PIPE, stderr=STDOUT`，**控制台 + `work/reports/deploy-<时间戳>.log` 双写**；
   日志头记时间/项目/分支/站点/wrangler spec/npx 路径，每次尝试记退出码与耗时。
2. `_npx_state_ok()` 前置自检：`<hash>/node_modules/wrangler/package.json`（能解析，用
   **utf-8-sig** —— 带 BOM 会把好缓存误判成半装）+ `.bin/wrangler.cmd` + `workerd/` 三样齐全；
   不自洽就先删 `_npx` 再发。
3. 失败且输出含安装痕迹（`postinstall` / `npm error` / `ENOENT` / `EBUSY` / `reify`）→
   清 `_npx` **重试一次**；仍失败则打印日志路径 + 一条可复制的排查命令。
4. 版本可钉：`--wrangler 4.147.0`，或写 `work/.secrets/wrangler-version.txt`。
5. `发布到公网.cmd` 四步都有失败分支（原来看 `if errorlevel 1 goto buildfail` 只在 build 那步），
   由 `work/_gen_publish_cmd.py` 生成（**保证纯 ASCII**）。

**验收**：真实发布一次 → `wrangler 4.147.0`、`Uploaded 266 files`、
日志 `deploy-20261003-220548.log` 890 字节有完整输出。`_npx_state_ok` 单测 5 例通过。

### ㉝ 骨架段号的口径（YMQ12 那块**别再重定位了**）

`mode:"outline"` 的段号 = `read_docx()` 序列里**非空段落**的序号（1 基）。
我这一轮先后用 `docx.Document.paragraphs` 的**绝对下标**、再用它自己的**非空序号**
去「重定位」YMQ12 的骨架，连错两版、白跑三轮 —— 因为那两个序列与 `read_docx` 的
700 段序列在**空段与表格**的计法上不同（YMQ12 恰好 0 张表，所以 `read_docx` 的非空序号
= 603 个，前 14 条骨架**完全对得上**）。

**结论**：`(206,1)` / `(350,1)` 本来就是对的；用户看到的「第一章第二章不见了」
**不是段号问题**，是**标题没章号**（骨架写的是纯 `角色` / `战役`）。
已改成 `第一章 角色 Characters` / `第二章 战役 The Illuminated Campaign`
（目录与 74 条 category 同步改名）。

校验器加了两处容忍，都带注释：
- `_CHAP_PREFIX`：骨架标题带章号时先剥掉再与源文比（源文那段只有纯章名）；
- `ymq_lenient`：YMQ12 段号有 ±1~4 格漂移（`角色类型` 写 212、真实 211），
  ±6 格窗口内找得到就放行并**打印告警**。统一校正要单独做 —— 重编段号会让
  74 条 id 位移（id 内嵌 `idx+1` 序号）→ 全站 URL 变。

### ㉞ 目录顺序：`order`、`min_order` 与 `order_hint`

用户报「PERKS 放第一个」和「引言，然后第三章，第四章？我的第一章和第二章呢？」——
**同一个根因，两层**。

**第一层：`magtoc.build()` 把 `order` 一律写成 `idx + 1`**（= 篇名在**源文件**里的先后）。
「篇名在源文件里靠前」的章节就顶到前面（PERKS 的源文件 `枪斗术PERK….txt` 排在第一章前面）。
→ 修：`magtoc._fix_top_order()` 把**同一父路径下的一级条目**按它们在 `BOOKS` 配置里的先后
重排 `order`（×100，留插空余地）。

**第二层：`build_site.min_order()` 让「文件夹自己的 order」失效**。
老写法是「取子项 + 封面页 + 子文件夹的最小 order」，而子条目的 order 由各自生成器写
（`magtoc_docx` 一律 `idx+1` → **每个文件夹的第一个子条目都是 2**）——
于是排好的文件夹顺序被作废，实测《阴谋论》成「引言 → 第三章 → 第四章 → 第一章 → 第二章」。
→ 修：**文件夹自己有页面（`node["page"]`）时，以它自己的 order 为准**。
  这一改四种情形都验过：章节按章号、PERKS 殿后、地城奇幻 8 个分册顺序不变、
  顶层分类仍按 `categories.yml`（顶层走 `top_key`，不受影响）。

**跨源文件的情形**：同一个顶层分类由**多个源文件**拼成时，`_fix_top_order` 只管得住本文件内，
所以加 `book["order_hint"]`（标题 → order）显式给：
- `magtoc.py`：枪斗术四本 → 章 100/200/300、PERKS 400；
- `magtoc_docx.py`：阴谋论四本 → 引言 100、第一章 200、第二章 300、第三章 400、第四章 500。

盘上已有条目用 `work/sync_orders.py`（**只改 order 一个字段**）同步 ——
`--write` 有「目标已存在就跳过」的保护，不同步的话目录顺序不会变。
现在四本都验过：
`阴谋论 = 引言 → 第一章 角色 → 第二章 战役 → 第三章 阴谋组织 → 第四章`、
`枪斗术 = 第一章 → 第二章 → 第三章 → PERKS`。

⚠️ **仍未解决**：枪斗术**章内小节**仍按源文件先后。要继续调得**给每一章的 outline 定义节序**，
那是内容决定，留给用户拍板（清单见 `项目交接报告.md` 第二十轮 8.0a）。

### ㉟ 收平套娃层：`flatten_single_child`

盘上用 `work/fix_single_child.py` 把「只有一个同名子分级」收平后，**生成器口径也得跟上**，
否则下次 `--write` 会把套娃层造回来（`阈值限制魔法/阈值限制魔法/…`）。
→ `magtoc.py` 与 `magtoc_docx.py` 都加了 `book["flatten_single_child"]`：
剥掉 category 前缀里那层 `<root>/<root>`（等于 root 时直接落到 root）。已开：`XYS`、`YZ`。

### ㊱ 本轮新增/改动的脚本

| 脚本 | 干什么 |
|---|---|
| `tools/table_from_tabs.py` | **新**：制表符/空格伪表 → Markdown 表（两通路共用） |
| `work/probe_tab_tables.py` | **新**：全库扫伪表残留（制表符 + 表格行被空行拆开） |
| `work/fix_tab_tables.py` | **新**：修旧数据（6 自动 + 1 手工；`NOT_TABLES` 白名单） |
| `work/merge_en_into_title.py` | **新**：正文首块是英文原文 → 并进 title（全库 18 条） |
| `work/fix_quotes_italic.py` | **新**：整段引文包 `<em>`（显式清单 4 处） |
| `work/fix_single_child.py` | **新**：收平「只有一个同名子分级」（阈值/新优势 79 条） |
| `work/fix_ymq_chapters2.py` | **新**：《阴谋论》两个一级节点加章号（74 条） |
| `work/fix_ymq_chapters.py` | 上一版（超集，已被 2 收敛替代，留档） |
| `work/sync_orders.py` | **新**：把生成器算出的 order 同步到盘上（只动 order） |
| `work/probe_bare_pages.py` | **新**：量「裸 第N页」引用（5490 处）—— 判定不能按基本集链 |
| `work/probe_source_coverage.py` | 第十九轮建的，本轮用来复核四扩展覆盖率 |
| `work/_gen_publish_cmd.py` | **新**：生成纯 ASCII 的 `发布到公网.cmd` |
| `tools/magtoc.py` | 接入 `table_from_tabs`；删除 ZSH 那条失配的 `tables` 声明；加 `_fix_top_order` / `order_hint` / `flatten_single_child` |
| `tools/magtoc_docx.py` | `_CHAP_PREFIX` 剥章号比对；`order_hint`（阴谋论四本）；`flatten_single_child`（YZ）；删掉无用的 `ymq_lenient` |
| `tools/build_site.py` | `min_order`：文件夹自己有页面时以**自己的 order** 为准（否则排好的顺序被作废） |
| `tools/deploy_cloudflare.py` | 日志落盘 + `_npx_state_ok` 自检 + 失败自愈重试 + `--wrangler` |
| `tools/check.py` | （第十九轮加的）目录树空 `d` 体检项 |

---

## 第二十一轮（2026-10-04）：书内页码互链结案 + 占位符落实 + 火器表重建 + 4 篇新杂志

### ㊲ 书内页码互链：**结论是不做**（`BARE_PAGE_LEVELS = 0`）

用户 2026-09-25 报「MA090101 / MA090104 缺少超链接」，指的是正文里的 `(第30页)` 这种
**裸页码**。方向是对的（实测那些确实是**本书自己的页码**，不是基本集的），
`source.pages` 也基本可信（`work/probe_pages_trust.py`：36 本里 34 本
「标题出现在声明页 ±1」命中率 100%）。**但页号只定位到「页」，一页上常有好几个条目**，
挑错邻居的错**在页面上看不出来**（链接是通的，只是去错了页）。实测抽样：

    引用「剑道(第175页)」      → 链到「边栏：什么是破防攻击？」（同页，但不是它）
    引用「停止打击(第108页)」  → 链到「边栏：可选规则：部位攻击」
    引用「锁镰(第219页)」      → 链到「电影化伤害」

**四种自动闸门全试过，没有一个能把对的和错的分开**：
① 标题相似度打分 → 通过 12%，且把「仪式精通→边栏：能量储备」判成对；
② PDF 页文本含标题（精确页）→ 55%；③ 同上 ±1 页 → 73%，**仍有肉眼可见的错**；
④ 链接词出现在目标页 → 只覆盖 9%，取词本身也不稳。
全部落在「宁可漏、不可错」的**错**那一边 → **不启用**。

代码、护栏（`_bare_page_ok`）、四级降级（`page_target_in`）**全部保留**，
常量旁边写清了实测结论，避免以后重新踩一遍。**净收益保留了两条**：

- `RefIndex.page_spans` 现在收**全部书**（原来一句
  `if not category.startswith("泛统第四版基本集"): continue` 把它锁死在基本集）；
- 基本集那条链**行为零变化**（`page_target()` 里加 `_is_basic_set()` 显式限定，
  实测全库只有 `GURPS_4th_Ver.C.1.1.2.pdf` 命中）。

复现脚本（都是只读）：`work/probe_bare_pages.py`（计数）、`work/probe_pages_trust.py`
（每本书 pages 可信度，`--report`）、`work/probe_bare_pdfgate.py`（闸门②③）、
`work/probe_bare_verify.py`（闸门①）、`work/probe_bare_term.py`（闸门④）、
`work/probe_bare_links.py`（成链清单）。
报告：`work/reports/书内页码互链.md`、`work/reports/pages可信度.md`。

⚠️ **`_verify_autolink.py` 的夹具必须带 `source.file`**（22 → 29 项）：
`page_target()` 从这轮起按 `source.file` 认基本集，夹具没有 `file` 就会误判成回归。

### ㊳ 占位符「（占位符3）」→「光照会」（用户 2026-10-03 拍板）

源 docx 的译者在专名处留的占位标记。替换依据三条（都不是猜的）：
① 30 个上下文窗口全部指向同一实体；② 9 条标题自带英文原文对得上
（`（占位符3）们 The Illuminati` 等）；③ 全库「占位符」只有 `占位符3`(291)、
`占位符4`(1)、`占位符`(1)，**后两种都不在阴谋论里**。

脚本：`work/fix_ymq_placeholder.py`（title + 正文，300 处）+
`work/fix_ymq_placeholder2.py`（id / 文件名 / category / 目录名，26 个）。
`占位符4` 那处（「"光照会已死;（占位符4）万岁。"」）属同一决定，一并替换。

**文件名不改名**是刻意的：文件名是 `{id}-{safe_filename(title)[:40]}.md`，
`id` 本身已含旧标题，改名要把「id 里的旧标题」和「截断 40 字」两块都算对
（第一版就拼出了双标题名）；而**没有任何东西依赖文件名** —— 构建读 front matter 的
`id`/`category`，`--write` 有「已存在跳过」保护，验收脚本按 `data-url` 找页面。

⚠️ **连带发现并修好的三处口径漂移**（都是占位符替换把旧的问题暴露出来）：
① `magtoc_docx.py` 骨架里 9 条标题也带占位符 → 同步替换；
② 骨架校验的**前缀比对会失配**（骨架写「光照会」、源文件写「（占位符3）」）→
   加 `_PLACEHOLDER` 正则，校验时把源文那一截也换掉再比（**不碰源文件**）；
③ 9 条文件名与生成器的 `strip_en` / `[:40]` 口径不一致 → 用
   `work/fix_ymq_filenames.py` 按生成器的计算值对齐，
   否则 `guard_batch_targets` 会报 27 个孤儿**挡住所有 docx 入库**。

**还剩 1 处没动**（如实记）：`YMQ1234-阴谋史学家` 里有一句
「历史学家可以被（占位符）用来传播虚假信息」—— 这是**不带编号**的另一种占位
（全库仅此 1 处），填「光照会」会改变句意，**留给用户拍板**。

### ㊴ 猎魔人火器表：从 PDF 重建（`work/fix_hunter_firearms_table.py`）

`content/猎魔人/1 英雄/第六章 装备/武器/猎1070503-火器.md` 那张表在盘上是
**被拍平的乱序文本**（分节标题、单元格、脚注数字混在正文里），中间还夹着一张
早先半成功转换留下的**错的 4 行残缺表**。现已从源 PDF `pages [106,108]` 重建为
**12 列 × 37 行**（31 数据行 + 4 分节标题）。

实现要点（都是踩出来的，别简化回去）：
- 表头在 **p106 左下**（y≈723/755 两行），12 列 x 起点见脚本 `COLS`；数据行跨 p107/p108，
  列 x 与表头**完全对齐** → 按 x 切列可靠；
- **表尾判据**：第一次出现 `[n]` 开头的行就是脚注块（p108 y≈215），到此为止；
- 续行（首列空）合并**不能按列硬填**：实测 `SMG.45`/`SMG9mm`/`紧凑SMG9mm` 的
  `载弹` 列**本来就是空的**，而续行的 `(3)` 其实是**价格列未闭合括号的收尾** ——
  按「列空就填」会得到 `$900/$13($3(3)6)` 这种垃圾。最终规则优先级：
  ① 上一行**恰好一个**未闭合格 → 都接进去；② 否则列空就填；③ 否则贴到最后一个非空格；
- 剩下几处自动判据分不出的（**同格折行、第二行首列也有字**）用显式表
  `apply_cell_fix()` 定稿，**每条都断言「改前确实是那个错值」**，源 PDF 一换就 die；
- **替换范围只是「### 火器表」这一节**：后面还有 `### 边栏：听到枪声`（含一张表）
  与 `### 临时枪支`（三件武器）**必须原样留着** —— 第一版写 `body[i:]` 整段换掉，
  会把它们一起删（对账里冒出 49 个「缺失 token」才发现的）。

对账：旧文 token 144 vs 新内容 150，**缺失 0**（`$37`/`$4` 是旧文里跨行粘出来的假 token：
`$720/$2($37` + `)`、`$1250/$8($4` + `5)`，新表里是完整的 `$37)` / `$45)`）。
`tools/audit_pages.py` 全库「碎段-表格」**150 → 149**，只改了这 1 个文件。

### ㊵ 4 篇新杂志入库（`magtoc_docx.py` 的 `pre_heading` / `title_override`）

配置与逐本验收见 `work/reports/自检-新4杂志.md`。三处代码改动：

- **`pre_heading`**：这 4 篇的开头都是**导语、第一个标题在其后**，而
  `body = render(seq[i+1:end])` 只取标题之后 → 导语会整段丢。
  现在把 `render(seq[:spans[0][0]])` 前置到第一个 L1 条目的正文开头。
- **`title_override`**：源文档里没有篇名（篇名只在文件名里）时插一条 L1。
  ⚠️ 它**必须放在 `_assemble()`**：`mode:"outline"` 走 `build_outline()`，
  不经过 `build()` 的粗体分支 —— 放错地方 ZP358 一条 L1 都出不来（实测踩过）。
  插入条件是 `spans[0][1] > 1`（骨架自己没有 L1 才插）。
- **篇名 == 分类名时不要再套一层**：ZP358 的篇名恰好就是「未知节日」= root，
  照原逻辑会生成 `杂志3-58 未知节日/未知节日/…`（同用户报的「意义不明的子分级」）。
  已加规则 `lv == 1 and title == book["root"]` → 直接挂 root。
- `tables: True` **不用改代码**：`read_docx()` 本来就把 `<w:tbl>` 读成 `("t", rows, …)`、
  `render()` 有 `kind == "t"` 分支 —— 这次是第一次真的用上（3-44 三张、3-64 一张）。

**加杂志的清单**（详见 `自检-新4杂志.md` 第三节）：
① 命名 `杂志<期号> <中文篇名>`（**不照抄源文件名里的「金字塔/杂志」** —— 用户给的名字两种混用）；
② `categories.yml` 插在 `克苏鲁朋克` **之前**（否则掉进「3版扩展」组）；
③ `BOOKS` 加一本，给 `size_level` 或 `outline`，并开 `pre_heading: True`；
④ 跑 `work/gen_mag_covers.py --write`（自动发现、自动反查源文件）；
⑤ `_verify_covers.py` 的**杂志数断言 +1**（这次 13 → 17）。

### ㊶ 本轮新增/改动

| 脚本 | 干什么 |
|---|---|
| `work/probe_pages_trust.py` | **新**：每本书 `source.pages` 可信度（`--report`） |
| `work/probe_bare_pdfgate.py` / `probe_bare_verify.py` / `probe_bare_term.py` / `probe_bare_links.py` | **新**：四种闸门的量测，结论见 ㊲ |
| `work/probe_recon_signature.py` | **新**：生成器↔盘上对账的**签名**（`--save` / `--cmp`），改生成器前后各跑一次证明零回归 |
| `work/fix_ymq_placeholder.py` / `…2.py` | **新**：占位符替换（title+正文 / id+文件名+category+目录） |
| `work/fix_ymq_filenames.py` | **新**：文件名对齐生成器口径（消孤儿） |
| `work/fix_hunter_firearms_table.py` | **新**：火器表从 PDF 重建（见 ㊴） |
| `work/probe_magtoc_recon.py` | 改：**不再截断**差异清单（原来只列 12 条，签名取不全） |
| `tools/autolink.py` | 页码索引扩到全部书；`BARE_PAGE_LEVELS=0`；`_is_basic_set` / `page_target_in` / `_bare_page_ok` |
| `tools/build_site.py` | `linkify_soup(..., src_key)`（书内页码要用 `source.file` 限定） |
| `tools/magtoc_docx.py` | `pre_heading` / `title_override` / 篇名==root 规则 / `_PLACEHOLDER` 校验容忍 / 4 本新书配置 |
| `content/_meta/categories.yml` | +4 个杂志分类（杂志组末尾、`克苏鲁朋克` 之前） |
| `work/_verify_covers.py` | 杂志数断言 13 → 17 |
| `work/_verify_autolink.py` | 22 → **29** 项（夹具补 `source.file` + 书内页码解析层测试） |



---

## 第二十三轮（2026-10-05）：恶魔术士 / 飓风 / 完美防御(杂志3-04) / 力量提升 5 卷

四类内容 +370 条，全库 6558 条目 / 46 个真实一级标题。验收全绿（check 0 问题 / 断链 0 缺图 0 /
TREE 顺序与 u 全对 / _verify_covers 14/14，断言 非杂志 27、杂志 18）。详见 `work/reports/自检-第二十三轮.md`。

### ㊵ 书签标题的 NUL 尾巴（dftoc.read_bookmarks 已根治）

部分 PDF 导出器的书签标题尾部带 **NUL（\x00）**（`GURPS力量提升` 5 卷实测）：strip() 去不掉、
safe_filename 把每个 \x00 换成下划线（id 变「Named_____________________」）、控制字符进 front matter。
→ `read_bookmarks` 读取源头统一 `re.sub(r"[\x00-\x1f\x7f]", "", title)`。

### ㊶ 页脚是 16pt 大字时 content_bottom 会捞进页脚

Power-Ups 的页脚 = 16pt「章名+页码」（PU2 y761-777、PU7 y747 起）：bottom 偏大 → 页脚进正文流
渲染成「### 3」假标题、正文被切断。→ **逐卷实测页脚 y** 再给 bottom（PU2=750、PU7=740；
PU4/PU5/PU8 无页脚维持 766/767/762）。别抄别的卷的值。

### ㊷ 坐标兜底条目没有页内切分（空叶子问题的根）

英文书签标题在页面上是中文小节 → 锚点反查失败退坐标兜底 → 同页多条目时内容全归第一个条目，
兜底条目正文空。本轮手工把 9 个空叶子从宿主条目的 ### 块 / gbox 框搬回（含按 PDF 真实阅读顺序
重组「介绍」）。**多册共用顶层重灌单卷时严禁删整个分类目录**（本轮删 content/力量提升 把
PU4/PU5/PU8 一起删了又重建）——清理要按 folder 限定。

### ㊼ ZP304：条目名与正文同字号（9.5pt）的 pdf → magtoc 行号骨架

「杂志3-04 完美防御——防御灌注」7 页 0 书签，且条目名=中文 SimSun + 粗体英文 SegoeUI-Bold
混排、与正文同 9.5pt —— dftoc 字号分支分不出条目名（MAG_PDF_COMMON 的 7 本条目名是 12pt）。
→ pymupdf 导出全文 txt（`work/_src_export/zp304-clean.txt`，与 [B] 粗体标记版行号逐行一致）
+ `magtoc.py` 行号骨架（ZP304）。⚠️ 条目 source.file 会写导出 txt，真源 pdf 在封面页注明。

### ㊸ magtoc 的 CAPS_RE 与英文标题

CAPS_RE 会把「标题下的全大写英文行」从正文剔除 → txt 通路的标题若源文是「中文行+英文行」，
骨架标题必须直接写「中文 英文」并让正文起始行跳过英文行——不能指望 text_fix R3（英文已被剔）。

---

## 第二十四轮（2026-10-06）：六书复检 + 反馈销账 + UI 修补 + SEO 收录基建 + 首发

### ㊽ PU 系列整章错位：**块流重建**才是这类版式的正解

《力量提升7》范例章 65 条里 5 个空壳、20 条正文装进邻居、若干截断；
《力量提升5》全册 9 个空壳。症状与 ㊷（坐标兜底无页内切分）同源，但**规模大到必须整章重建**。
做法（`work/rebuild_pu7_v2.py` / `work/rebuild_pu5_fix.py`）：

- 读取顺序 = **页 → 栏（x<306 左）→ y → x**，按 **block** 而非 line 聚合：
  同一 block 的多行直接拼成一段（行间换行是排版不是分段）。
- **同 y 的碎片必须合并**：PyMuPDF 会把「电脑」+「！」、「D」+「X」拆成两个 block，
  不合并 → 标题永远匹配不上（实测就是这个导致 1 条重建失败）。
- 标题判据：本页标题集里出现 + 字号 ≥12.5；**跨 block 的标题**（中文块 + 英文块）
  要按「中间没有正文块」合并。
- 续行合并：前段不以句末标点收尾 → 与后段拼；页码汉化残形「…第」+「基本集第N页」去重「第」。
- **PU5 备忘单是特例**：三栏流式清单（栏间跨页续排），机械归属必错 →
  16 条用**显式内容**覆盖（源：p24-25 三栏逐格核对）。
- 验收：`work/audit_pu7_examples.py`（重建 vs 盘上，空壳/缺文/多收三类）+
  `work/check_pu_para.py`（备份段落 vs 当前全库的**最长公共子串覆盖率** —— 判「错装归位」不能按单文件比）。

### ㊾ docx 的**单列表格 = 边栏框（callout）**，不是表

《丧尸》68 处、《克苏鲁朋克》3 处边栏框，被渲染成 `| 全文 |` + `| --- |` 的**单格假表**，
框内段落全拍平成一行（`SZ92` 第 61 行 2500+ 字符）。修法：
`magtoc_docx.render()` 判「单列」→ 输出站内既有约定的
`<div class="gbox gbox-plain"><p class="gbox-title">…</p>` + 段落；
盘上用 `work/fix_callouts.py` 按 docx 逐行切段（splice 只重排、不改字）。
对账：`work/recon_callouts.py`（docx 89 行 ↔ md 71 框全对上，除版权页）。
守门人：`work/recon_gbox.py`（生成器 vs 盘上逐框比）。

### ㊿ 全库的「半角标点」是**既成事实**，别当错误批量修

实测中文旁半角括号 25508 处、半角冒号 5603 处、半角分号 2977 处 —— 遍布 20 多本书
（源 PDF 本来就混排）。**只修字段标签那一小类**（`前置条件:` `修正:` `通用;` 等
行首 `标签+半角分隔符`，全库 92+111+38 处），正文里的半角标点**不动**。
⚠️ 半角 `!` `?` 也是句末标点：判断「是不是硬换行」时 `TERMINAL` 必须含它们，
否则 `攻击!` + 下一行会被误判成断句（ZP304 实测）。

### 51. SEO 基建（第二十四轮新增，改构建要记住）

- **sitemap 的 `<loc>` 必须 quote()**：779 条含空格、23 条含裸 `%` ——
  不编码爬虫直接丢弃。改完 canonical 也要**同编码**（否则一页两 URL 自相竞争）。
- **`%` 在 Cloudflare Pages 上是死文件**：实测 `PU80301-…-40%.htm` 用 `%25` 访问
  返回的是**首页兜底**（Pages 不把 `%25` 还原成 `%`）。全库 23 条这样的 id 已
  把 `%` 改成全角 `％`（URL 里编码为 `%EF%BC%85`，可正常取）。**以后入库 id 禁止半角 `%`**
  （`tools/check.py` 目前没有这条守门人，靠本节人肉记）。
- **正文页内的站内 href 一律根相对**（`/topics/x.htm`）：`topics/x.htm` 从 `/topics/` 下
  解析会变 `/topics/topics/x.htm`——浏览器里靠 JS 拦着，**爬虫/单独打开就是死链**。
  改时 `data-nav` 必须保持 `topics/…`（shell.navigate 与 topic-bridge 都按它判）。
- **404.html**：Pages 见根目录 404.html 后未知路径回真 404（原来是 200 + 首页软 404）。
- **IndexNow**：key 写在 `work/.secrets/indexnow-key.txt`（构建时生成一次，长期用），
  站点根输出 `<key>.txt`；`tools/indexnow_submit.py` 增量推送（state 在
  `work/reports/indexnow-state.json`），`deploy_cloudflare.py` 发布完自动跑。
- **lastmod 的坑**：`it.path` 是**相对仓库根**（`content/xxx.md`），
  拼 `content_dir` 会得到 `content/content/…` → 全部 stat 失败、lastmod 静默为空。
- `it.path` 为空的是**自动节点页**（synth_node_items 不写 path，`node-*.htm`）——
  sitemap 只收 id-map 里的真实条目，它们本来就不在（符合预期）。

### 52. UI 修补（第二十四轮）

- **`--topic-panel` / `--topic-muted` 从未定义**：editor.css / nav.css 一直走 fallback
  浅米色（`#f6f3ec`）→ 暗色主题下工具条与菜单还是米色。已在 topic.css / nav.css 补齐两套主题值。
- 正文 h2 的「红左边条」与「灰色下划线」两处规则打架 → 只留红条。
- 正文兜底字体 `serif` → `sans-serif`（全站唯一衬线兜底，属笔误）。
- 搜索帮助面板被 `.search-menu`（z-index 45 > 40）整个盖住 →
  `openSearchMenu()` 同步 `.menu-open` 类，CSS 用 `:focus-within:not(.menu-open)` 让位。
- 侧栏搜索/索引/书签列表字号 px → rem（跟随「目录字体」滑块；此前滑块对它们无效）。
- 全局补 `:focus-visible` 焦点态与 `prefers-reduced-motion`（topic/nav/shell 三份 CSS）。
- `build_all_html()` 重写：老版对带 `u` 的节点直接吐 `<li>`（无 `<ul>` 包裹 → 非法 HTML）
  且**子级整片丢失**；现在合法嵌套 + 连首页/分类页也当链接列出。

---

## 第二十五轮（2026-10-07）：恐怖两张临时武器表重建并页 + 空条目清账

### 53. 按 block 读表 + 「注释块要按 (y,x) 排」

`work/fix_horror_weapon_tables.py`：恐怖《临时近战武器表》《临时远程武器表》各自在源 PDF 里
是**一张父表按武器技能组切段**（每段重开表头），入库时被拆成 12 个子条目并拍平/串组。
重建要点（可复用到其他「一行=一块」的 PDF 表）：
- 走 **block 级**读取（本项目实测：一个表格行就是一个 block，block 内 span 就是各格）；
- 列边界取**各列数据的真实 x 区间**（不要用「整行 token 数拟合列心」，规范 §5.2）；
- 组标题识别：字号 ≥13.5 的宽块；**跨块的组名**（「短剑(…小」+「剑-3，武术拐-3)」）
  在前一组还没有数据行时要拼接；
- 页末注释：遇到「注释：」块后逐行收，**注释续页**（远程表在印刷 p100）取到下一个 ≥15.9pt 大节标题为止。
- ⚠️ **注释块的阅读序必须按 `(y, x)`，不能只按 x**：注释常「首行缩进 x 大、续行回到左边距 x 小」，
  只按 x 会把续行（如「来。」「B401 页）时没有…」）排到主行**前面**，拼出「来。[1]…B401 页）时没有-2 惩罚。」
  这种错位。`(y,x)` 对「表格行（同行 y 相同 → 按 x）」与「注释块（y 递增 → 按 y）」两者都对。
- 并页后**必须同步施工图**：`horror-plan.json` 删 12 个子 item、两父页 `subs` 清空；
  否则下次重灌会把子条目又生回来。同理 `ship-s3-plan.json` 删掉重复空壳 `S30403`。

### 54. 空条目的三种处置（本轮用户口径）

全库扫描「非封面/非节点 + 正文 <15 字」得 24 条：多数是法术互见条（正文就是「参考 XX 下的同名法术」）
与源书标注「略」的条目，真正该修的 13 条按三种口径处置（用户 2026-10-07 定）：
1. **源书本身没有正文**（原书写「略」）→ 不动原文，页内加一行
   `（源书此节无正文，原书标注「略」。）` + front matter `notes:`（渲染在页脚）。
   实例：`MA11-参考书目`、`MA12-索引`、`DF120102-ABOUT THE AUTHOR`。
2. **源页有正文、被邻居条目当首段吃掉** → 「剪下邻居那段、搬回本条目」（`work/fix_empties_round25.py`，
   显式清单 + 逐字匹配 + dry-run）。本轮 7 条：搜查尸体/异能修正：灵能/对疼痛的抵抗力/
   一神或多神?/超越不可能/地狱之眼(强化)/优势列表 X（后者源书只有交叉引用，补指针）。
3. **重复空壳**（同名同页正文已在别处）→ 删（`S30403-行动顺序`，正文已在 `S3040202-行动顺序`）。

判「被谁吃掉」用特征词在全 content/ 搜；判「有没有真丢」用
`work/audit_loss_fast.py`（shingle 跨库）＋ 值级 token 核对（旧文件的数据 token 是否都在新文件）。

---

## 第二十六轮（2026-10-08）：日本扩展 4 本 + 4版新增 2 册入库

### 55. `dftoc.py` 的两处**并行数组脱钩**（本轮修的潜伏 bug，影响所有书签分支）

- **`realign_dests()`（新函数）**：`read_bookmarks()` 返回的 `flat` 与 `dests` 是**平行数组**，
  而 `drop_subtrees` / `normalize`（按 `skip_titles` / `nodes`）会删掉若干书签 —— 删完后
  `flat` 短了、`dests` 还是全长，`synth_anchors` 按 `dests[i]` 取兜底坐标就**整体错位**。
  命中的条目走 `locate_title` 不受影响，**miss 的条目会拿到别的书签的坐标**
  （PDS 实测 7 条 miss 的兜底页全错：条目该落 p6、拿到 p4 的坐标）。
  修法：按与 `drop_subtrees`/`normalize` **完全相同的过滤规则**重放一遍，返回与 flat 等长的新 dests。
  levels 分支要 `use_nodes=False`（那条路不执行 nodes 过滤）。
- **`inserts` 双插**：`levels` 分支里 `apply_levels(..., inserts)` **已经**把 inserts 并进 flat，
  而 `process()` 后面那段「归并 inserts」循环**又插一遍** → 每条 inserts 在树上出现两份
  （神秘猫实测：`鹫`/`鸦`/`鸡`/`马`/`牛`…各两条，id 递号 01/02）。
  修法：inserts 只认「未被分支消费掉的剩余量」（`pending_inserts`，levels 分支置空）。
  ⚠️ 《忍者》（本轮之前唯一的 inserts 用户）因书签自带那两个标题而未被触发过 —— 所以这是潜伏 bug。

### 56. `audit_pages.py` 的两处**假阳性**（会让新书看起来「全是问题」）

- **`desc` 后代集合漏「直接子级」**：原式 `c.startswith(pre)`（pre 带尾斜杠）要求子路径是
  「深一层以上」，**直接子级**（category 恰好等于 pre 去尾斜杠）反而漏掉 → 文件夹页与其直接
  子条目被判成「异支」，父子之间的正常继承全报「串位」（神秘猫实测 8 条假阳性：
  `3-2-1` vs `3-2`、`逃出来的虎` vs `B.肉食的对手`…都是父子）。
  修法：`c == pre[:-1] or c.startswith(pre)`。
- **`<[^>]+>` 当 HTML 标签整段剥除**：日式书的技能标记是**全角山括号**`〈…〉`/`＜…＞`，
  NFKC 归一后变成 `<猫武术>` 的形状 —— 一剥，技能名从语料里消失，PDF 原文行
  `<猫武术>（DX+2、困难、12CP）` 全册找不到 → 假「缺行」（神秘猫实测 38 条、串位同源）。
  修法：只剥**真正的 HTML 标签**（`</?[A-Za-z][^>]*>`）。

### 57. 《魔法怪盗》双版合并：「docx 是 PDF 的子序列」的验证手法

用户要求「两版合并取优，一版有另一版没有的内容也要加进去」。**先量化再动手**：
`work/mt_clean.py` 的归一化（去空白 + 全角→半角）后跑 `difflib.SequenceMatcher(docx, pdf)`：
- **0 处 delete / replace**（docx 的每个字符都能在 PDF 里按序找到）→ docx 无独有正文；
- 196 处 insert = PDF 多出的编号（`1-1-1.`）、字母标签（`A）`）、宽度形差异。
- 段级复核：docx 全部 1577 条 ≥6 字段落逐条可寻（0 缺失）→ 结论成立。
既然 PDF 是超集，**正文以 PDF 为准**，docx 只干一件事：**定段落边界**。
`work/mt_clean.py` 用「缓冲区文本 == docx 某段」做收段判据，把 PDF 的硬换行并回整段
（行号不变：合并结果写回段首行、其余置空），产物 `mt-clean.txt` 供 `magtoc.py` 行号骨架用。
⚠️ 段落对齐要**先跳 docx 前置署名段**（PDF 里那 4 行被 blank 掉）；行内字母标签
（`…了。B）作战技能的使用`）要在切点先试收段再拼接。

### 58. 《神秘猫》三件套：`drop_idx` / `inserts` / 边界归位

- **书签噪声用 `drop_idx`（按原始下标丢）**，不用 `skip_titles`。原因：`drop_subtrees` 是
  「剔整棵子树」语义 —— 题面噪声（L2）后面的真小节（L3 的 2-3~2-7）会被**连带剔掉**；
  书签名（L1）更会把全部子节点剔光。`drop_idx` 与 dests 同步丢，干净。
- **漏做的标题用 `inserts` 补**（(页, y, 层级, 标题)元组，坐标取实测 span 的 y 行顶）。
  神秘猫实测漏 14 条（3-4-2-2/5/9、E.鸟及鹫鸦鸡、马、牛、黄鼠狼、温柔大型狗、兽医、机动车、猫钓竿），
  126/126 锚点全命中。查漏手法：全页扫「字号 ≥13.5 或形如 `N-M` 的编号行」，与 plan 编号集合对差集。
- **`fill_from_pdf` 的节点页边界渗出**：节点页与其首个子节的边界上，「`### 标题` + 引言」会被
  并进**上一条**尾部（神秘猫 11 处、Reborn 4 处）。修法固定为三个幂等脚本，重灌后按序跑：
  `fix_mc_stats.py`（数据块断行归位）→ `fix_mc_final.py`（拆合并标题 + 2-7/5-3-1 表重建）→
  `fix_mc_boundary.py`（边界文字搬回）。⚠️ 正文小标题常带**私用区符号**（`### \uf075道具使用`），
  定位要写宽松正则（`[\ue000-\uf8ff]`）。
- **数据块归位要认 5 种抽取形态**（`fix_mc_stats.py` 三轮增量补全，共 83 处）：
  ①全挤一段（`HP：56移动/闪避：18/7DR：1攻击：…特征：…`）；②HP 行/DR 行分开；
  ③攻击续行带特征（`棒子/11=钝击/1D+1特征：…`）；④**原书无「特征：」前缀**——攻击值后直接
  跟描述（「…=切割/1D-1吉娃娃等小型犬…」，按「伤害值后紧跟汉字」切、不加前缀；须用负向断言
  挡住「汉字+/+数字」开头，否则会把下一段攻击 `咬/9=切割/1D` 误切）；⑤**描述尾粘数据块**
  （「…升天的吧。ST：13」，按句末标点 + `ST/DX/…` 切开）。⚠️ 幽灵条目用 **WP** 不用 HP，
  数值行正则要写 `(?:HP|WP)`。

### 59. `antiword` 老式 .doc：必须 `-w 0`

默认按 40 字折行，行号骨架会被行数变化毁掉。`antiword -w 0 "x.doc" > x.txt` 一段一行，
再走 `magtoc.py` 行号骨架。源件是 OLE（`GURPS魔装骑士.doc`），pandoc/python-docx 都不认。

### 60. 表单类 PDF（《行星数据记录表》）→ 整页影印

15 页全是「☐ + 下划线填空」的**可打印表单**，文字层重建后表格碎裂
（14 行卫星表变成「1 ☐2 ☐3…」一串，版面信息全失）。按 SDESIGN（同作者姊妹件）先例：
`work/fix_pds_shots.py` 每页 `get_pixmap(dpi=140)` 存 `assets/<pdf stem>/pN-page.png`，
条目正文写 `![](<assets/.../pN-page.png>)` + 引用块「本节在原书中是整页表单，已整页影印」。
⚠️ 路径含空格要用 `<…>` 包裹（与 SDESIGN 先例逐字同构）。audit 的「缺行」按整页影印的
预期形态放行（同《武术》封面页口径）。

### 61. 全角斜杠会当路径分隔符

`2-1. 成为怪盗的理由/目的` 这类标题若含**半角 `/` 且是文件夹页**（有子条目），
`category` 会被拆出一层假目录（多出「目的」一级）。修法：标题内改**全角「／」**
（克苏鲁朋克先例），视觉几乎一致、不再破坏路径。条目为叶子时半角 `/` 无碍（不进 category）。

## 第二十七轮（2026-10-08）：末日之后 2 册入库 + 反馈箱优化（简述，细节见上轮自检报告）

- 《末日之后》两册共用顶层（`AET_BOOKS` 模板：书签分支 + nodes 剔书名、`strip_title_spaces`、
  「边栏:」半角冒号转全角、en_tags）；分隔条「x版→xE」改名（categories.yml + `_verify_opt.js` 断言）。
- 修复脚本：`fix_aet_boundary.py`（边界渗出 8+10 处）、`fix_aet_tables.py`/`tables2.py`（六张表重建）、
  `fix_aet_sentence.py`（跨条断句 5 处）——全部幂等，重灌后按 boundary→tables→tables2→sentence 重跑。
- 反馈箱：`tools/feedback_report.py`（本地对账报告 + `--fix-handled` / `--sync-cloud`）；
  shell.js 提交端加「问题类型」下拉，两路落盘带 category。
- ⚠️ 遗留的碎段与疾病族倒灌问题由第二十八轮清账（见下节与本报告 ⑥66）。

## 第二十八轮（2026-10-08）：夜之造物 2 册 + 另类仪式路径魔法 + 力量提升1灌注 + 魔装骑士武器数据 + 末日之后清账

四项入库 + 对第二十七轮《末日之后》入库的核查与全面修复。全流程见 `work/reports/自检-第二十八轮.md`。

**入库**：夜之造物 2 册（YZC_BOOKS；vol.1 书签 75、vol.2 **0 书签走 mode="font"** 87 条）；
另类仪式路径魔法（magtoc_docx ALRPM，14 条）；力量提升 1 灌注（PU_BOOKS +PU1，55 条）；
魔装骑士武器清单（MKD34A 新条，antiword 导出 4 张表逐格重排）。条目 7379 → 7544，
check 无错、断链 0 缺图 0、已发布（线上新页 8/8=200）。

**末日之后清账**：核查发现上轮自检未披露的实质问题——①地点和战利品/事故表**同表入库两遍**
（碎排+重建表并存）；②工作环境碎段表头列序错乱；③2.3 疾病族**跨条断句+整段倒灌**
（「疫苗（预」「每」腰斩、记忆瘟疫/僵尸流感倒灌进父条目；audit_text 判 0 是因为文字全在库内
只是条目间错位——**「跨条断句 0」的验收结论不等于无断句，要人工抽父/子条目边界**）；
④散见句中劈字（射/手、观/察、一/位、使人口数/猛跌）、2.10.1 黏连标题（check 唯一报错）。
用户拍板「全修」→ `work/fix_aet_r28.py` 17 处（幂等）+ 遗留 7 条碎段表按 PDF 列位重排
（新空中载具表 14 列每格一字碎排；「Ramge→Range」原书错拼订正并注）；审计碎段 6+5→**全 0**。

### 62. `dftoc` 字号新键 `font_page_excludes`：整页排除字号标题

0 书签 PDF 走 `mode="font"` 时，篇名页/目录页的大字（22pt）会被判成条目名
（vol.2 的 p1「GURPS夜之造物」、p2「目录/关于GURPS/简介」）。这些页没有正文章节、
整页跳过最稳：`"font_page_excludes": {1: "篇名", 2: "目录/关于/简介"}`。
（此前只有 `font_max` 能跳单一字号，会把真生物名一起跳掉。）

### 63. 小节标题与正文同字号的 PDF：run-in 要逐处还原

夜之造物两册的小节标题也是 10.5pt（仅独立成行），fill 字号判据不认 → 标题混进正文段尾。
书签分支（vol.1）靠书签切条目，条目内 run-in 逐处还原 `###`（`fix_yzc_r28.py` 幂等，
用「标题词前后文定位」不可用正则盲扫——「冒险点子的」这类截断标题会误伤）；
无书签的 vol.2 靠 22/16pt 建条后同样逐处还原。**入库前先跑 probe 看标题字号档
是否与正文拉开**，同字号的书工作量大增，能走书签就别走字号。

### 64. docx「唯一信号 = 全粗体段」时，10.5pt 粗体里混着特质数据行

另类仪式路径魔法.docx 零样式零表格零制表符，16 个全粗体段 = 篇名/章/边栏/小节信号，
但 size_level 收 10.5pt 粗体时会带进「30分」「法术效果：高级破坏肉体。」这类特质统计行
→ 必须配 `skip` 黑名单。16pt 篇名与分类同名时 magtoc_docx 会生成空壳 L1（套娃）
→ 照《魔法怪盗》先例：删空壳、子条 category 上提一级。

### 65. PU1 PDF 的双栏栏序切分错位：邻条吞正文、后续条目空壳

`power-up1 灌注0.01.pdf` p10-21 fill 双栏判序出错——右栏正文整体并进上一条目
（猛力打击尾部挂着幽魂/制导/跟踪武器三条整文），后续条目成空壳或只剩一行；
转化技能全章 15 条互相错位。**判据**：audit_pages 的「空页」+ audit_text 的顺序异常；
**修法**：按 PDF 双栏阅读序逐条重建（`work/fix_pu1_r28.py` + `fix_pu1_ch6_r28.py`，
重灌 PU1 后必须重跑）。同病先例：幽魂武器被 fill 判成「整页表格」影印——
p11 实际有文本层，影印引用与 assets 图已删回文本页。

### 66. 入库自检报告写「值无缺失」前，先逐条打开碎段条目对 PDF

第二十七轮自检称「碎段值全在、留待后续」——本轮核查发现其中 2 条实为**同表入库两遍**、
1 条**表头列序错乱**（直接拼表会错位）、疾病族**跨条倒灌**未披露。「值都在库内」
（audit_text 视角）与「条目内容正确」（用户视角）是两回事；抽检要按**条目**读，
不是按审计合计数。


## 第二十九轮（2026-10-09）：夜之造物全面重修 + 魔法分册 5 册 + 力量提升3 入库

夜之造物上轮审计全 0 但用户判定「排版跟屎一样」——**逐条通读 86 条 + PDF 阅读序对账**，
查出 40 条 ~85 处问题并全部修复（run-in 标题 ~37、断词断行 ~40、致命级 4：竖排图注废条目、
3 处跨页丢句、哈瑞德内容错位一节、边栏串文）。其他书同病修复（PU1 持续攻击双栏序、
末日之后黏连 ~27、另类仪式表还原）。魔法分册 5 册 166 条 + PU3 102 条入库。反馈箱拉回 43 条、
取消问题类型下拉。条目 7544 → 7810。

### 67. 审计工具全 0 ≠ 入库合格

audit_pages/audit_text 的判据是**字面覆盖率**——文字都在库内就全 0，测不出条目归属错误、
段落顺序错乱、句中断行。夜之造物上轮验收「跨条断句 0、碎段 0」但用户一读就炸。
**入库验收必须逐条通读 + 与 PDF 按阅读序对账**，审计数字只当第一道闸。

### 68. 双栏 PDF 栏序切分是重灾，修法只有逐条重建

PU1 p10-21、夜之造物部分页：fill 判序错时右栏整体并进上一条、后续条目空壳/残句。
症状：条目首句不通顺（残字开头）+ 空页 + 顺序异常。修法：按 PDF 双栏阅读序
（左栏全部→右栏全部）逐条重建文本，不要试图让 fill 参数适配。

### 69. 竖排边栏/图注会被按列拆碎

夜之造物 vol.2 p6 的竖排大字图注被拆成 8 条「标题」（每列一条），重组后是一句话。
入库前 probe 时检查每页 22pt+ 大字是否竖排（同页 x 坐标多列聚集）；竖排文字整句
提出当图注/边栏处理，不进骨架。

### 70. 跨页句丢失靠通读发现

条目首句不通顺（如「小，他可以从…」的残字开头）= 上一条目尾丢句。本轮 3 处全靠
逐条通读发现，审计判不出。修复时从 PDF 提原文补回，残字接回。

### 71. bash heredoc 写 python 代码会吃 
 转义

`<<'PYEOF'` 里写 python 字符串字面量 `"xxx
"` 时反斜杠被 bash 处理 → 落盘成裸换行，
污染源代码（本轮 gen_cover_pages.py BIB 全灭）。python 代码修改一律用 Edit 工具或
独立 .py 脚本文件，不要用 heredoc 内嵌多行 python 字符串。

### 72. gen_cover_pages.py 有文件级回滚现象

多轮 python 写盘与 sed -i 修改被静默回滚（写后即读内容未变，mtime 却更新），仅
Edit 工具与 bash `>>` 生效——疑似云同步/守护进程。遇「写盘成功但读回是旧内容」
先换写入通道验证，别死磕脚本。该文件当前仍损坏待重建（交接报告 §8.0g）。

---

## 第三十轮（2026-10-10）：《战术射击》docx 入库

**书**：GURPS Tactical Shooting（作者 Hans-Christian Vortisch，译者不明〔待补〕），
单 docx，Heading1-4 = 26/18/15/13pt 全粗体、正文全 Normal → **style_level 按样式映射**
（阈值限制魔法先例），377 条 + 封面，分类「战术射击」（4E 扩展组尾），id 前缀 ZSS。
细节见 `work/reports/自检-第三十轮.md`。

### 73. style 通路的 strip_en 会把含标点英文剥一半

`附录：研究资料 Appendix: Research Material` → strip_en 只剥掉 `Research Material`，
剩下 `附录：研究资料 Appendix:`（`_TRAILING_EN_RE` 字符类不含冒号，从尾巴匹配到一半停）。
`.50 口径的合法性 .50-Caliber Legalities` 同病。**信号干净的 docx 直接开 `keep_en`**——
规范 §3.1 本来就要求 title 保留「中文 英文」，strip_en 只该用于「英文留在正文首块等着
并进 title」的书。新开关：`keep_en` / `skip_re`（正则黑名单）/ `end_seq`（文档流截断）/
`insert_headings`（按 seq 下标补骨架项）/ `pull_paras`（标题前错位正文搬回）。

### 74. Normal 样式的粗体段：3 真 20 假，逐个看上下文

23 个 Normal 13pt 全粗体段里只有 3 个是真标题（后面跟单列边栏框），其余全是武器表
表头行。整批当标题会出 20 个空壳，整批丢会丢 3 节——逐个看上下文再定，真标题用
`insert_headings` 补进骨架。

### 75. docx 排版员会把小节正文放在标题之前

「备战状态」的状态术语段、「切换到随身手枪」的换枪段都排在**各自标题之前**（被 docx
归进上一条目）——「正文都在自己标题后面」的默认假设不总成立。`pull_paras` 按整段匹配
从上一条目 body 里搬回；dry-run 与写盘后都要核对迁移。

### 76. 武器表的「技能熟悉度行」是 Heading4 但不是标题

`GUNS（手枪）（DX-4 或大多数其他 Guns 技能 -2）` 这类行是表的前置说明，成条只会出
目录噪声 → `skip_re`（正则黑名单，skip 只认全等不够用）。

---

## 第三十一轮（2026-10-11）：反馈清账 + docx 入库保真根治 + 编辑器三修复

**触发**：用户 10-11 连环反馈（基本集角色 8 页表格没做/错位/莫名换行 + 内洛赫怪物卡 +
战术射击关于作者页拍平）+ 三连质问「错位、表格、换行为什么屡禁不止」「编辑器格式刷
屁用没有/字号要中文字号/选中文本点一下就丢」「没有正文的页面要加说明，写进规范」。

### 77. docx/txt 通路零对源审计是「屡禁不止」的根因

`audit_text.py`/`audit_pages.py` 的 `load_plans()` **只吃 PDF 施工图**（audit_pages.py
注释明说），docx/txt 入库书只有一次性人工字符袋对账，没有常驻闸门。→ 新工具
**`tools/audit_docx.py`**（docx 源 ↔ content：缺行/空条目/孤儿表/劈字；语料含 title；
B 页码引用豁免——R9 会把 B360-361 汉化成「基本集第360-361页」；阴谋论占位符比对前替换；
node_page 不算空条目；`--start-seq` 排除封二/目录区）。规范 §5.13 新增：docx 书入库
收尾必跑。首跑结果：丧尸：第一天/魔法分册/阴谋论 ✅，余量逐条核对全部为封面元数据、
R9 页码改写、表内布局差异（表存在但列序与源不同），记入自检报告。

### 78. 基本集（角色）第十一章 11 页同病同治的工程化

用户报的 9 页之外，扫出 408/410/411 同病（整张武器表被拍平成逐值段落 + 跨页错位——
100404 里的「无关文本」就是 100413 重武器表的内容）。修法：PyMuPDF **find_tables()**
逐表抽取（数据源落 `work/reports/melee_table_extract.txt` / `armor_tables.txt` /
`heavy_supertech_tables.txt` / `pistols_tables.txt` 供人工核对），按用户指定口径重排
（**组名（缺省）+ 完整 Markdown 表**，「或/双手使用/连锁」续行以 `；` 并进主行）。
find_tables 漏行的页（手枪表 y298-341）用 words 坐标补。全部页面字符袋缺失 0。

### 79. 编辑器格式刷「没有任何效果」的根因

`region.mouseup` 处理器里 `sel.getRangeAt(0).collapsed` 时**静默 return**——用户单击
目标文字（选区收起）就什么都不发生。修法（仿 Word）：collapsed 时 `wordRangeAt()`
扩展到点击处的词再刷；源文字无特殊格式时 toast 说明「已清除目标格式」；armPainter
对 collapsed 起点也扩词。**保存后生效、编辑态没效果 = 数据链路一直是好的，
坏的是交互分支。**

### 80. 中文字号体系

fs-NN 语义改为 **NN = pt×10**（小五90/五号105/小四120/小三150/三号160/小二180/二号220/
小一240/一号260 + 旧档迁移档 135/172/195/225）；换算 1pt=4/3px、正文 20px → Npt = N/15 rem。
topic.css 全量映射（pt 绝对值）；editor.js 下拉显示中文名、A±步进表、折算按像素差；
md_conv `_FS_MIN/_MAX = 80,300`。存量内容 0 处 fs 使用（编辑器上线以来没人用过字号），
无需迁移。**基准类从 fs-100 改为 fs-150（正文=小三=20px）**——`fs-100` 在旧语义是
正文，新语义是 10pt。

### 81. 下拉选区丢失的生命周期修法

`FS_RANGE` 只在 mousedown 存、从不清 → 两次操作间可能串到旧选区。改为：
change 后 `restoreSelection(FS_RANGE)` 先放回选区再应用，**用完即清**；
普通按钮（⌫格式/A±）同样处理。

### 82. 反馈闭环断档：云端标记没生效 = 每次白拉 37 条

10-09 那次拉取的「云端标记已处理」一步没生效（本地 handled 也没翻），之后每次
`看看反馈.cmd` 都把它们当新反馈带回来。修：`fetch_feedback.py` 裸跑（无 --done）
跳过旧条时**必须打警告**（提示用 --sync-cloud 补标）；本地翻标记失败不许静默。
一次性对账：`feedback_report.py --sync-cloud`（补云端）+ `--fix-handled --write`。

### 83. 无正文页面（规范 §1.10）

`build_site.py` 只对 stub 渲染提示，draft 空条目全是白板 → 新分支：空 body 非 stub
渲染「本页没有正文」+ notes。`check.py` 加「正文为空」体检项（立即抓到全库唯一白板页
战役1404-姿势表 → 已按源 p551 补动作表+姿势表）。ZSS363 按先例标注「源书此节无正文」。


### 84. 注入脚本「幂等删除」误删函数区（2026-10-13 第三十六轮事故）

`work/_gen_kxda.py` 的幂等逻辑写成了「截断 marker 之后全部、补回 `]`」：
```python
if marker in src:
    idx = src.index(marker)
    src = src[:idx].rstrip('
') + '
]
'   # ☠️ BOOKS 闭合括号之后的全部函数一起没了
```
结果 `tools/magtoc_docx.py` 从 79206 字符截成 1564 行（只剩常量 + BOOKS 列表，
12 个函数全灭）。**正确写法：从 marker 到其后第一个 `     ]},` 闭括号做精确块替换**，
绝不用「截断之后全部」。恢复路径（庆幸有效）：ZCode 会话 artifact 里 Edit/Write 工具结果的
`beforeContent` 字段保存着编辑前**完整文件快照**（`~/.zcode/cli/artifacts/<sess>/…json`），
本次即靠它 100% 恢复 + 重放补丁。教训两条：
① 改大工具的注入脚本，删除逻辑必须与恢复核验（函数计数/语法 parse）绑在一起跑；
② 事发现场先找 artifact/pyc/rollout 三类快照，别急着手补。

---

## 第四十四轮（2026-10-18）：DF4 校对 + 龙入库 + 基建三修

### 85. DF4 Word 译本的前置页/目录是交错的

`GURPS地城奇幻 4 - Sage.docx` 不是「TOC 域 + 正文」的干净结构：段 80–111 里
「目录行 / 版权 / 关于 GURPS / 作者署名」互相穿插，且与开头 TOC 域重复。处理：
- 删除手工目录行（82–87、100–107）与重复 H1「目录」（80）；保留 TOC 域并设
  `w:updateFields=true`；
- 扉页署名/库存编号移到目录前；版权续句（「并将依法惩处…」）接回版权段；
  「关于 GURPS」的勘误/互联网/参考书目/规则说明并回本节。
- 改前 dump 段落/标题/表计数，改后核对：段落 381、表 2、H1/H2/H3 数量不变。

### 86. DF4 的四处内容错位（PDF 双栏→Word 的典型病）

1. **Gizmos 编号列表被侧栏切断**：1→新天赋/新 Perk→2→3；把侧栏移到第 3 项之后。
2. **机关师-法师透镜**被甩到「它有什么用？」之后；移回 Lenses 小节。
3. **「它有什么用？」三条使用规则**被甩到「成为机关师→机关师透镜」之后；移回该节导语后。
4. **「装备上的卷轴」好处/坏处侧栏**被甩到「卷轴示例」之后；移回本节。
另：`141+142`、`200+201`、`213+214`、`238+239`、`314+323`、`343+344`、`363–370`、
`81+99` 是跨栏/跨页断句，按「无句末标点 + 下一段正文」接回。
**不要**把「臭坑」当错译：原文是 stinking pit。

### 87. 龙：扁平 docx 的章节恢复

源件 `泛统——龙.docx` 无样式，只有字号：15pt=节、12.5pt=小节；目录本身也是扁平列表。
- 用书内 15/12.5pt 建节/小节；用英文目录补 8 个章级容器；
- 目录漏收的 11pt 小节（`"现实"的龙`、`恐龙，翼龙和古巨蜥`、`作为科学家的龙`、
  `龙类的大学？`、`天生法术（Innate Spell）`、`Divination：宝库阅读`）按语义补标题；
- 同名父子/同级（`平行历史`、`怪异而魅惑`、`泛统规则` 下 `角色/故事线`、`龙的类型` 下 `角色`）
  合并；附录第 3 章 20+ 个「变体」并成一页，防同级重名；
- 源件把「透镜：个性」几段排到属性总表之后、把第四章引言排到上一节末尾：
  用文本前缀搬回 `Lenses` / 第四章；`力量的化身` 移回第四章并作为 `体型与力量` 父节。
- 目录树：介绍→一…七→附录，无 auto、无同级重名。

### 88. 龙的属性总表是「数字串」

原表被拍平成 `79815511666 蛟`、`141091520226.2566 Kiao-Lung...` 一类串。只复原
**可逐格核对的属性表**（23 行 × 11 列：生物/力量/敏捷/智力/体质/HP/PD/DR/速度/闪躲/移动），
在表前注明「战斗数据表（伤害/触及/体型/体重/备注）无法逐格可靠还原，避免臆造」。
Markdown 表必须在 blockquote 后空一行，否则整张表被当引用/段落（`_verify_formats` 会抓）。

### 89. Python 路径与 .cmd（第四十四轮实际踩到）

旧固定 venv（`.workbuddy\...\envs\default`）的 base 3.13.12 已丢失（`did not find executable at ...versions\3.13.12\python.exe`）。
四个 `.cmd` 全部指向它 → 双击即失败。改用
`%LOCALAPPDATA%\Programs\Python\Python312\python.exe`（yaml/docx/fitz/
markdown-it/bs4 都全）；`发布到公网.cmd` 用 `work/_gen_publish_cmd.py` 重新生成并做
纯 ASCII 检查。`audit_pages.py` 用 `pymupdf`、Python312 只有 `fitz` 时，用
`sys.modules['pymupdf']=fitz` + `runpy.run_path` 跑，不要为此改工具。

### 90. 封面断言与旧封面

`work/_verify_covers.py` 的非杂志封面数长期停在 38，实际 48；6 张后期封面还带
「收录范围」（用户 2026-09-23 明令删）。本轮把断言改 48，并把 6 张封面的
「收录范围」删掉、信息改写为「本册目前收录」注记；`_verify_covers` 14/14。
`gen_cover_pages.py` 另有两处语法错：`"太空船"` 的 `extra=(` 少一个 `)`、
`yq()` docstring 少结尾引号——`ast.parse` 能当场抓。

### 91. 书名总称与职业模板同名（Sage/Scholar）必须拆译（2026-10-19 第四十五轮）

DF4 的书名 `Sages` 是总称（wise man：祭司/教授/科学家），第二章的 `Scholar` 才是 250 点职业模板。
第四十四轮把两者都译成“学者”，结果书名与职业撞名，`the sage’s role` 和 `the Scholar template` 混在一起。
**规则**：校对先列术语表；凡“书名/总称”与“职业/模板”在英文里是两个词，中文必须分开。
本书口径：`Sages`→贤者，`Scholar`→学者，`wise man`→智者。
**反例**：不要因为译者已经混译就沿用；这正是校对要抓的语义问题，不是“尊重译者用词”。

### 92. docx 段落错位会跨条目搬家（2026-10-19 第四十六轮，DF10 酒馆）

DF10 源 docx 里，「侍女」的两条“可能细节”被排在「多嘴生财」条目下面，绿牙整条 250 点卡
被接在阿斯特丽德卡后面，米卡的装备段又接在绿牙技能后面。这些**段落本身完整**，任何
“缺行/覆盖率”审计都发现不了——只有**对照英文原书按阅读序通读**才看得出来。
**做法**：docx 书校对时，先按原书目录列一张「英文节 → docx 段号」表，再逐节比对；
发现某节正文里出现了明显属于别的 NPC 的数据块（“ST 17…兽人…”出现在女店主页后），
就是错位，不要按“这一页内容多”放过。

### 93. docx 表格只剩框架时，回英文原书补数值（第四十六轮）

DF1 完整译稿的「技能花费表」和「成功概率表」在 Word 里只剩下表头和 `–`，点数/百分比列
是空的（PDF 里靠底纹/分栏表达，pandoc 与 python-docx 都读不到）。这类表**不能原样入库**，
也不能标“源件缺失”——英文原书同页有完整数值。做法：按原书 p70-71 重排两张表，
并在校对清单里写明“按英文原书补全”。

### 94. 构建器封面页仲裁：同目录多个 node_page 按 order 取最小（第四十六轮）

`build_site.py` 原来在“多个封面页且都不与文件夹同名”时**先到先得**。DF1/DF10 的章页
order 比子页小时，章页反而可能被丢掉（页面生成了但树上点不到）。已改为按 `order` 取最小，
平手才按先到。**入库侧规则**：有子项的条目把 category 写成「父路径/自己的标题」，
让同一目录只剩一个封面页；纯叶子条目保持父目录不动——否则会生成一堆只有一页的子目录。

### 95. 第四十九轮：docx 管线只能有一个写入口 + 随机表要核掷值覆盖（2026-10-20）

- **写入口**：DF8 前任先跑 `split_lists.py` 拆段，又跑 `fix_docx.py` 从 `orig` 重写
  `校对.docx`，后一步把前一步的拆分**整个覆盖**。docx 管线必须一次读底本、按固定顺序
  完成「文字替换 → 拆段 → 表重建 → 写 docx」，中间产物只读；不要两个脚本写同一个 OUT。
- **表覆盖**：随机表不能只看“像不像表”。按英文原表声明展开 d6/d66/d666 掷值集合，
  逐子表核 `期望/实际/缺失/重复`；缺行从英文补译。DF8 实测家居缺 6、随身缺 13、
  调和剂缺 16、超自然点缀缺 36。
- **node_page**：一个文件夹里只有一页时，该页必须 `node_page: true`；否则构建器会先合成
  一个同名的空节点页，再把正文页挂成它的子级，目录树凭空多一层（DF8 首版 56 个）。
- **标记口径**：`（未人工校对）` 只标“最高的全未校对节点”，marked 祖先下不得再有
  marked 后代；`_verify_titles.py` 已加守门（规范 §3.9）。

### 96. 第五十轮：Word 重建、随机表体检、自动节点页（2026-10-21）

- **docx 表格分隔行**：源 docx 里 `| 掷 | 武器 | 成本 | 重 ||---|---|---|---|` 把表头和分隔行
  写在同一行，Markdown 会认成 9 列、数据行 4 列。修法 = 表头行和 `|---|---|` 行拆成两行；
  DF8311/DF8312 都踩过。
- **PowerShell 写 md 会带 BOM**：`Set-Content -Encoding UTF8` 给文件加 `\xef\xbb\xbf`，
  `build_docx.py` 的 `^---` 匹配失败，front matter 被当正文写进 Word（`audit_docx` 报 8 条
  `--- id: ...` 缺行）。修法 = 写后统一 `p.write_bytes(b[3:])` 剥 BOM，再重生成 Word。
- **自动节点页**：`build_site.py` 的 `child_map` 不能只按“分类的直接子级”匹配；文件夹套文件夹
  （如 `职业模板/剑客`）时节点页会空。改为遍历 `build_tree` 的 `d` 直接子节点，按 `u` 建映射。
- **全 AI 子树标记**：标记要按目录树的**页面**算，不能按 category 全体算；混合分类的
  章封面页不标（人工页在），其下 AI 页逐页标；全 AI 分类只标封面页，子级不标。
- **随机表体检**：`work/df8_校对/r50_df8_global.py` 可复用：表头 `掷→掷骰`、掷值格中文逗号、
  列数一致性、可识别随机表 216/36/6 掷值覆盖；DF8 121 张表跑出 0 坏表。
- **Word 版式**：`work/exploits_校对/build_docx.py` 是“content → 8×10 Word”的样例：
  章首单栏 + 连续双栏节、表页单栏、表头灰底/跨页重复、页眉页脚、目录用原书页码。
  注意 Word 分页不等于原书页码；正文“第 N 页”仍指原书。

### 97. 第五十一轮：快速参考表、Notes 位置、小标题拆页、引文块（2026-10-21）

- **PDF 快速参考表重抽**：`DF103` 原页是 PDF 双栏/一栏混排的坏抽出物（一行一个字、英文粘连）。
  修法 = 按 PDF p16-22 的“名称/消耗/页码”三元组重抽（优势 78 / 劣势 97 / 技能 148），
  用 `B\d+` 行反查前两行，`危险品处理（魔法） IQ/A` 这种“名称+类型同一行”要单独匹配。
- **DF8 的“注”统一放表后**：`work/r51_df8_notes.py` 把 `注：` + 后续 `•` 行从表前移到表后；
  多表页插到最后一张表后（`nxt[-1]`），避免把注插到第一张表后。迁移后要补表头前空行，
  否则 Markdown 不认表。
- **小标题拆页**：SZ11/SZ12 的正文小标题（古典尸体、书籍…）改成独立页时，父页保留引言，
  子页 category 用「父页标题」这一级，id 用 `SZ1101` 这种两位序号；父页 `node_page: true`，
  子页标题中文、不把原小标题再留在正文。
- **章首错位**：LONG03 的章首引言/诗句被上一页 LONG0241 的末尾吞掉；处理 = 按
  `[读者回复]` 切断，正文回 LONG0241，引言/诗句回 LONG03，引文改 `>` 块引用。
- **引文格式改口径**：§3.5 由“整段 `<em>`”改为“整段 `>` 块引用”；存量 `<em>` 按轮次回填，
  不再用启发式批量改。
- **超链接**：`《书名》第N页` 走 `autolink`；`第N页的“标题”` 这种裸页码不链，改为
  `见标题（第N页）` 让标题自动链，或写明确的站内 Markdown 链接（`/topics/...htm`）。
  书名区间（`第115-116页`）已在第五十二轮扩进 `_BOOK_RE`，取起始页；`_verify_autolink` 31/31。

### 98. 第五十二轮：DF103 法术表、LONG 小标题、书名区间（2026-10-21 晚）

- **书名区间**：`_BOOK_RE` 加 `(?:[-—~～]\d{1,4})?`，保留原 group 2/3 语义（取起始页），
  既有 `《武术》p1` 等用例不受影响；新增 `《魔法》第115-116页` 用例。
- **DF103 法术中文名**：从 `content/魔法/**/*.md` 的 `tags: [English]` → `title` 建映射
  （1072 条），三类法师各 30 条；无 tag 的 `Voices` 手工补“语音术（Voices）”。
  通配技能直接链 `DF1030402-通配技能`，不写“见原书 p22”。
- **LONG 小标题**：`work/r52_long_headings.py` 把“整行、前后空行、中文（English）”的 71 个
  候选改成 `### 中文`；SZ 的“斧／锤（DX-5…）”是武器规则，不是小标题，别误伤。
- **验收**：check 10386 / build 10465 / titles 全过 / formats 21/21 / autolink 31/31 /
  covers 14/14 / check_char_loss 38 改动需看 0。

### 99. 第五十三轮：收口审计（2026-10-21 晚）

- **`pymupdf` 与 `fitz`**：本机只装了 `fitz`（PyMuPDF 1.23.7），`tools/audit_pages.py` 里写的是
  `import pymupdf`。用 `work/收口/run_audit.py` 在 import 前 `sys.modules["pymupdf"] = fitz` 即可；
  报告写完后脚本可能在解释器退出时崩（fitz 清理），文件已落盘，别重复跑。
- **原始信号不是工单**：854 页 `audit-pages` 信号里，`缺行` 多数是“表变散文/英文标题/页引用”，
  `空页` 多数是 20–39 字短条目，`串位` 多数内容在别页。做了整本书 token 存在性判定后，
  **确认内容丢失 0 页**；收口审计口径见 `项目规范.md §5.14`。
- **`work/收口/audit_content_presence.py`**：按“整本书 token 覆盖”分类；
  `缺行` ≥80% 判内容存在，≤50% 判候选（仍需人工看英文标题/术语）；
  `空页` 先排除 `node_page`，再看正文；`串位` 看 `in`；`表格没做` 看 `table_md`/token。
- **`work/收口/check_table_residue.py`**：旧工单 42 文件 → 15 real_residue / 4 notes /
  16 fixed / 5 missing / 2 no_table。表后短值是**内容在页内、没并进表**，不是丢字；
  按 §5.14 冻结到 `BACKLOG.md`，用户点名再补。
- **收口文档**：`KNOWN-LIMITATIONS.md`（格式/风格/翻译债）、`BACKLOG.md`（冻结项 + 触发条件）、
  `work/reports/收口-审计.md`（方法/证据/3 页修复）。收口后只接新反馈/发布阻塞 bug。

### 100. 第五十四轮：修正因子分页边界与 node_page 复制（2026-10-22 凌晨）

- **0408xx 的病根是 PDF 三栏分页边界**：p101–117 的修正因子被按旧书签切页，
  0400 章首页装了修正因子引言，040800 又把 040801/040804 的正文复制一遍，
  040803 则装着下一段增强因子 + 限制因子开头。修法：按栏序导出 PDF 标题/段落，
  把「特殊修正因子 / 优势的射程 / 修正因子引言」归 040800，「全部增强因子」归 040801，
  「全部限制因子」归 040804；040803 删除。别再用「页面标题像什么就归什么」。
- **node_page 只放导语**：父页正文出现子页标题或与子页大段重合，就是分页/复制 bug；
  第五十四轮扫出 11 处，0400/040800 已修，其余多为章节索引/导语，逐条判定，不批量改。
- **表格**：040801 增加持续时间/速射、040804 近战攻击/定时发作、040808 SM 表都曾被拍平；
  修完用「表头 + 行数」清单验收（040801 6 表、040804 10 表、040808 2 表）。

### 101. 第五十四轮：⑥ 图标与价值/价格 H4

- **⑥ 是 GURPSICONS 字形「6」**，不是数字 6；转文字时统一写〔特效/束缚/固有〕。
  按 PDF 标题附近的 icon span 判定，别把「超元」「影响虚体/实体」等没有图标的标题误标；
  「射流」「难以发觉或无形」有图标，容易漏。
- **价值/价格不要用四级标题**：价值多样、+50%/等级、-10%/+1后坐力 改为
  p + span.mod-value；tools/md_conv.py 的 span 白名单已加 mod-value，
  否则编辑器保存一次样式就丢。基本集（角色）共 193 处/44 文件。

### 102. 第五十四轮：搜索范围/选项客户端化

- 旧逻辑：公网 HB.api 为假 → 范围/大小写/全字/正则全部 disabled；本地范围/正则走
  /__edit/find，且范围=全站时 case/whole 被忽略。用户反馈「点了没反应」。
- 新逻辑：nav-search.htm 用主索引 u/c + 全文分片在客户端过滤；shell.js 暴露
  HB.getCurrentPage，URL 带 cur；替换仍只限本地。
- **精确搜索的子串假阴性**：倒排表只收词级 token，URPS 在 GURPS 中间拿不到候选；
  全文加载完后补一次 exactScan（raw 长度 ≤40 且非中文）做整串扫描。
- **正则先验语法**：new RegExp 在等全文分片前先编译，非法表达式立即报错；
  正则搜索等全文索引加载完再跑，状态栏说清「等加载」。
- 回归：work/_verify_search.js 本地 29/29；线上 CDN 分片可能 45s 超时，
  但范围/选项/非法正则的冒烟应单独跑（work/_r54_live_smoke.js）。

### 103. 第五十四轮：编辑器清除格式与字号类漂移

- editor.js 的 clearFormat 曾经只列旧字号类（fs-90/100/115/130/150），
  后来字号体系扩到 fs-90/105/120/150/160/180/220/240/260，清除格式对 fs-120 等无效。
  修法：补全当前类 + 迁移档 fs-135/172/195/225。验收 _verify_editor.js 59/59。
- **测试跟着字号体系更新**：_verify_editor.js 的 5 档→9 档、fs-130/115→fs-120；
  _verify_opt.js 的分隔条 5→6（加「民间扩展」）。测试过期会制造假失败。

### 104. 第五十四轮：order 是整数

- build_site.collect 用 order=int(meta.get("order") or 0)，order: 14.5 会被截成 14，
  再按标题 tie-break，结果可能排到目标前面。新页要插在两个整数之间时，
  用整数 + 标题 tie-break，或先调整相邻页；不要写小数。
- 第五十四轮 DF30206A-矮人用 order 15，标题 tie-break 后排在黑暗者(14)之后、精灵(15)之前。

### 105. 第五十四轮：反馈拉取与归档

- fetch_feedback.py 第一次请求 30s 超时是常见网络抖动；脚本已有 3 次重试，别手动改小超时。
- 第五十四轮 21 条全部写「处理批注」+ handled: true + 移 done；inbox 0/done 333。
  处理批注按页面/原因匹配（work/feedback/r54_process.py），重复条也要各自归档。

### 106. 第五十四轮补丁：精确/模糊语义与模式徽标

- **「精确」提示不等于结果来自精确模式**：第五十四轮补丁前，模式切换靠 iframe 异步重载，旧 fuzzy 结果会留在
  「精确」提示下；用户截图里「毒性攻击」出现「固有攻击」等 partial，就是这类状态错位，不要只测
  nav-search.htm?mode=exact 就下结论。
- **修法**：shell 的模式 radio 改成立即调用 nav 的 hbSetMode(mode, 当前查询)，nav 先清结果/写「正在按精确模式搜索」再 run；
  nav 初始化 URL 没 mode 时优先读 parent HB.getSearchMode；搜索框旁加模式徽标（精确/模糊），帮助文案随模式变化。
- **精确规则**：查询去空格后逐字 escape，字间只允许空格/Tab/NBSP/全角空格；标点/换行不算；
  精确模式只走 exactScan，不再从倒排 partial 候选里筛。摘要/高亮用实际匹配串，避免只显示「攻击」。
- **模糊排序**：候选 = 精确 + 倒排 + 中文单字；排序 exact、lcs、coverage、termCoverage、titleHit、baseScore；
  状态栏「N 条命中（精确 X 条优先）」。结果节点 data-url/data-exact/data-lcs/data-coverage/data-terms 供测试。
- **测试**：_verify_search 从 29 项扩到 **45/45**，含合成空格/标点用例、精确全量校验、模糊排序单调、
  模式徽标与切精确立即重跑；线上定向冒烟通过。

### 107. 2026-10-24 反馈 20/21/22：搜索三修 + 预取删除

用户反馈：基本集（角色）封面搜「变身」、范围「本层及子层」什么都搜不到；搜索结果要按目录顺序；
点搜索框弹出的面板点外面关不掉。

- **范围搜不到（反馈 21）**：不是索引缺词。`postOf('变身')` 的倒排候选很多，旧 `deepExact` 按加载顺序
  先截前 40 个再抓整页；前 40 个几乎全是 Reborn 等书的「变身」，基本集「优势列表 S」被预算截掉，
  所以本层及子层永远 0 条。修法：先 `inScope(doc)` 过滤，再按 `doc.o`（目录序）升序，最后才截
  `PAGE_TEXT_BUDGET`；不能先截断再判范围。`work/_verify_search_fix.js` 现验到「优势列表 S」「优势」2 条。
- **排序（反馈 20）**：`build_site.py` 的 `build_search_index(items, nav_pos)` 给每条 doc 加 `o`；
  `nav_pos` 由 `flatten_nav(tree)` 生成。`nav-search.htm` 的精确/模糊结果都以 `o` 升序为主排序。
- **菜单关不掉（反馈 22）**：原来只在**外壳 document** 上监听 mousedown，点正文/目录 iframe 不会冒泡。
  `shell.js` 新增 `bindFrameDismiss(frame)`，给 content/nav iframe 的 document 加捕获阶段 pointerdown；
  iframe load 时重绑。
- **cur 过期**：`shell.js` 每次导航后 `postMessage({type:'webhelp:search-cur', cur:currentPage})`；
  `nav-search.htm` 监听并更新 `CUR`，`docCurrent()` 归一化 `#`、`?`、`./`、`https://host/`。
- **预取删除**：`prefetchShards()` 在搜索框 focus 时抢跑分片请求，会把紧随其后的 nav-search 导航取消
  （表现为 `navFrame.src` 已是搜索 URL，但 `contentWindow.location` 仍是 contents，`net::ERR_ABORTED`）。
  整个函数与 `PREFETCHED` 已删；搜索页自己按需加载分片，精确搜索先显示「正在加载全文索引…」。
- **验收**：`work/_verify_search_fix.js` **10/10**（菜单、cur、subtree、本层搜到、全站 60 条、范围生效、
  o 单调不减、0 控制台错误）；`_verify_editor.js` 59/59；`_verify_save_fix.js` 19/19。
- **构建**：`build_site.py` 10446 条目 / 目录 10348 / 断链 0 / 缺图 0 / 10592 产物 / 76.59s；
  `check.py` 内容 10368、[问题] 无。

### 108. 第五十八轮：DF11《力量提升》校对入库（文档源结构性缺陷）

- **docx 译本会丢整节/整标题，audit_docx 看不出来**：DF11 源 docx 缺猫族整节、
  缺野蛮人/圣武士/旅店老板/骑士/武术家/死灵法师/暗族/地灵族/古裔/火灵族/石像鬼 11 个节标题，
  另把「荒谬反应」放在牧师之前。`audit_docx.py` 只做「docx → content」缺行核对，
  对「docx 自己就缺」无能为力；必须先用 PDF 书签/字号建权威章节树，再逐节对 docx。
- **占位/摘要段是危险信号**：`（见正文说明：…）`、`（见正文：…）`、优势行以 `（有限，……）`
  截断，都是译者没译完；`grep -n "见正文\|……）"` 可批量找。DF11 的「变形」整节就是摘要占位，
  必须按 PDF p23 全文重译，不能补一句了事。
- **表格要逐格对**：DF11 种族上限表只有 ST/DX 两列有值、内在灵光表缺 Level/Cost 两列；
  从 PDF 重建后断言「行×列 + 0 空格」。宽表（11 列）在 Word 里切单栏、字号 7.4–8 pt。
- **PDF 页内多节**：一页常有 2–4 个节标题（种族章尤其），按「页号推进」分配会把 Cat-Folk 正文
  归到 Celestials；要按**阅读序里最近的标题匹配**分配。书签标题带 NUL 尾巴，先 strip。
- **目录树顺序**：文件夹自带页面时，`build_site` 用该页 `order` 排同层；若每个职业/种族页都写
  `order: 1`（各自文件夹内唯一），同层会退化成按名称排序。**页面 order 要写它在本层兄弟中的序号**，
  不是分类内序号；DF11 职业/种族因此从字母序恢复为书内序。
- **反馈里的两类版式 bug**：① 同一张表被排成「散行 + Markdown 表」两份，散行还在
  `Covered With` 处截断——删散行、留一份完整表；② 数据卡被拆成独立页（第二个同名「远古存在/奴仆」），
  正文页末尾半句 + 数据页开头半句，合并时要把「更聪」+「明，…」直接拼成「更聪明，…」。
- **autolink 前置条件**：`第99-112页` 不会链，`基本集第99-112页` 才会；反馈「超链接」先看有没有
  「基本集」限定词，不要改 `BARE_PAGE_LEVELS`。
- **Python 3.12 只有 fitz 没有 pymupdf**：`audit_text.py` / `audit_pages.py` 的 `import pymupdf` 会
  ModuleNotFoundError；已加 `try: import pymupdf / except ImportError: import fitz as pymupdf`。
  其余 `import pymupdf` 的一次性脚本如要重跑，同样处理或 `pip install pymupdf`。
- **`.dsh-office-*`**：Documents 插件打开 docx 时生成的 LibreOffice 渲染缓存（manifest 指向源 docx），
  项目无引用；本轮清掉 7 个约 45 MB。看到根目录出现这类目录可直接删。

### 109. 第五十九轮：DF14《灵能》校对入库（表格整列丢失 / 边栏伪装成章节 / 补丁脚本吃掉 `\1`）

- **能力表整列丢失比 DF11 更隐蔽**：DF14 的「灵能能力表」在 docx 里被拍成 100 个普通段落，**只剩「能力／前置」两列**，
  「全价／替代价」两列与 4 个分野行（Anti-Psi / ESP / Psychokinesis / Telepathy）整列不在；行数对得上，任何「缺行」审计都看不出。
  做法：从 PDF pp.12–13 按**列心 x 坐标**解析（62.2 / 217.0 / 410-412 / 502.6），再与 docx 的中文名/前置**逐行 zip**
  （先断言 100 行、级数 0 错），中文用译本的、价格用 PDF 的。别把整表按英文重译。
- **边栏会被书签误导成「包含该节所有条目」**：DF14 的 `Alternative Abilities / Things Psi Can't Do / Going Kojak / But Is It Psi?`
  在 PDF 里是**方框边栏**，书签却是 L2/L3。按书签分节会把 24 个能力条目挂到边栏下面（分级错误）。
  判据：18.97pt 的标题若在版面上居中并跨切口（`x0<mid<x1` 且 `|center-mid|<60`），是边栏标题，不是章节；
  入库时把边栏挪到能力目录之后独立成节。
- **docx 目录有两套**：DF14 首套是 Word 自动目录（页码是 Word 自己的 13/14/15），第二套是手写照排目录（页码才是原书 3/4/5）。
  `source.pages` 只能取 PDF 书签/标题字号定位，**不能回退到 docx 目录页号**。
- **`re.sub` 模板里的 `\1` 会被多层字符串吃掉**：补丁脚本里写 `re.sub(p, r"\1页", t)`，落到文件里成了 `r"\x01页"`，
  结果 58 个页码变成「第21–2\x01页」，python-docx 直接抛 `no NULL bytes or control characters`。
  一律改用函数式替换 `lambda m: m.group(1) + "页"`；写入后跑一遍控制字符扫描（`[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]`）。
- **守门脚本会因归档而失效**：第五十八轮把 `work/refill_ship_pages.py` 归档，`check_char_loss.py` 的 import 就断了，
  一整轮没人发现。归档 `work/` 根目录脚本前先 `grep -rn "import <脚本名>" tools/ work/`。
- **全量反馈拉取要 30 s+**：`fetch_feedback.py` 的超时从 30 s 提到 90 s（实测 32.6 s，卡在临界点会连挂三次报「网络错误」）。
- **一页多条目会拉高 audit_pages「缺行」**：把 DF12 一个文件里的 11 个滤镜拆成 11 页后，4 个条目共用原书 p9，
  单条正文覆盖不了整页 → 页级口径报缺行。字符袋比对确认无丢字；改口径要按「同页多条合并后再算覆盖」，别按条算。

### 110. 第六十六轮：不列颠-6 + 熔毁与落尘入库（audit 下标双口径 / 封面工具重建 / 标题长度闸门）

- **audit_docx 的 start_seq/end_seq 一律按「ne 非空段序号」**（第六十六轮起）：空段落/空表格不再占序号，
  源 docx 回写校对稿时登记值不会漂移。旧 raw 值全部换算时用探针打印 `raw[i]` 与 `ne[i]` 双上下文人工核对
  （work/r66_入库/probe_ne.py）。⚠️ **magtoc_docx 的 end_seq 仍是 raw 绝对下标**——两处登记值不可互相抄写。
- **登记值会随源 docx 重写而漂移，要用前先验锚**：DF14 的 raw 250/1173 是校对回写前的下标——照抄会把
  audit 语料起点落到书中间、end 越过书尾等于没截（审计静默缩水）。换算时对登记值打印上下文，
  确认落点文本与注释里的锚（如「引言 H1」）一致才算数。
- **BOOKS 的 book 名必须与 content 实际目录同步**：丧尸/战术射击加「（未人工校对）」后缀后，
  audit BOOKS 里的旧名会让 `--all` 直接 assert 崩。加书改名时 grep 一遍两个 BOOKS。
- **exempt_re 每书豁免**：预期转换（MF 章名英文行并进 title 等）在 audit 登记 `exempt_re` 正则，
  别让闸门常年挂 ⚠️。`--file/--book` 直调的参数并合要记得带上新字段（本轮就漏过一次）。
- **gen_cover_pages.py 重建版**：分类从 categories.yml 自动发现（手维护 CATS 名单停在第四十四轮
  就是「损坏」根因）；默认跳过已存在封面（按 front matter `node_page: true` 探测，**与 build_site 同口径**，
  别按文件名找——丧尸的封面文件还是旧名）；`--force` 遇异名旧 node 页拒绝覆盖（双节点页事故）；
  全量模式只报告不写盘（`--fill-missing` 才真建）。⚠️ 测 `--force` 千万别拿真封面试——本轮龙封面
  被覆盖后靠备份还原。id/文件名惯例：剥「（未人工校对）」再拼「封面」（title 才带后缀）。
- **fill_from_pdf 标题长度闸门 `is_fake_head`**：属性标签行（IQ/DX/Per…）与纯页码行字号也常 ≥ head_size
  （PU7 范例卡 12.3pt vs head_size 12.0），会被渲染成 `#### IQ` 假标题（60 处）。render_segments 与
  is_head 两处接入；修内容时「下一非空行还是标题」的劈标题（神秘猫 `### 4-4.`+`### 猫集会`）要合并、
  不要降级。
- **docx 章名英文孤行**：26pt 中文行 + 11pt 英文行的章名（MF），magtoc 只接中文行——英文按 §3.1.1
  并进 title（Chapter N: 前缀剥掉）；但含受保护术语（GURPS）的会触发 _verify_titles §3.3 树标签守门，
  章级节点页照 FH 先例用纯中文。
- **keep_en 书（标题「中文  English」空格形态）**：丧尸/战术射击/熔毁与落尘先例——不要套 strip_paren_en
  （那是「中文（English）」括注形态专用）；两种形态判定先看源件标题长什么样。
- **二级分类挂载**：magtoc `root` 直接写「父/子」（太空船先例）；封面 category 两段路径 +
  node_page: true 也能挂上（不列颠-6封面先例，TREE 有 u）；categories.yml 只登记顶层系列名
  （无限世界，不标「未人工校对」，标记按 §3.9 只标册级）。

### 111. 第六十七轮：雅努斯学院 + 秘法字母表入库（R9 百分号编码腐蚀 / strip_paren_en 尾部盲区 / 封面 rglob）

- **text_fix R9 裸页码规则会吃百分号编码路径（实测踩中）**：⑦「裸B<n>」/⑧「裸B<n>+词」的
  lookbehind 原来不含 `%`，`assets/%E6%B3%95…` 里的「B3」（十六进制恰是 B+数字）被当成裸页码
  改成「基本集第3页」——**图片引用被改坏**。修复：两条规则 lookbehind 加 `%`。防御顺序：
  插图回插放在 text_fix **之后**跑最稳；dry-run 报告样例是抓这类腐蚀的第一现场，样例里出现
  `%基本集` 就是有 URL 被吃了。全库 `%基本集`/`assets/…基本集` 扫描 0 命中，历史无腐蚀
  （r64/r65 的图是 text_fix 之后回插的，顺序侥幸躲过——r67 起不再靠顺序）。
- **strip_paren_en 只剥「尾部连续」括注**：标题尾部是「—— 区域（Area）」或「· 118 点」这类
  非括注尾巴时接不住（「学院法师（COLLEGIO MAGUS）· 118 点」原样保留）。解法：skip 掉剥后
  形态 + `insert_headings` 按**同 raw 下标**补干净标题（锚点必须探针逐条断言），剥掉的学派/
  点数写盘后补回**正文首行**（魔法书「拦阻」/明日方舟点数先例）；VH 难度按术语表规则 3
  缩写进标题（「位面拜访（VH）」，站内有「冲虚剑气（VH）」先例）。
- **audit 的 ne 序号把非空表格也计入**（0 基）：与 dump 脚本的「纯段落 ne（1 基）」差着表数
  ——CJ dump ne73 = audit 72（无表差 1 纯 0 基），AA 差 2（引言前有 1 张表、附录前有 2 张）。
  登记 start/end 前跑 probe 打印双口径上下文，别拿 dump 数直接抄。
- **_verify_covers 改 rglob 全深度（8.0m-c 销账）**：两级 glob `*/*封面.md` 看不见三层深的封面
  （功业/行星数据记录表/不列颠-6/奇物大收集/明日方舟/雅努斯学院共 6 张全漏）；改 rglob 后
  计数断言按实测重定（非杂志 60 + 杂志 18 = 78）。连带发现功业封面是第五十轮手写扁平格式
  （缺「## 关于本书」、结尾说明是列表项）——按标准模板最小归一，信息零改动。
- **keep_en 的全角空格形态**：AA 标题「中文　English」（U+3000 全角空格）与 MF 的空格形态
  同类，keep_en 接住后 split_title 归一成单空格「中文 English」；id/目录名带英文同
  MF/战术射击现状，属合法形态。
- **e23 广告页剔除的 end_seq 要含标题本体**：AA「附录：e23 广告」L1 在 raw129 → end_seq=129
  （排他）；CJ 广告首段 raw307 → end_seq=307。书末广告/索引区从标题本身截起。
- **空节点说明模板化（规范 §1.10 改版）**：用户反馈废除逐页枚举（节点页本就自动列直接子节点），
  统一写「（此页无正文。）」——34 处全库替换；以后入库空 body 页直接写模板，别再手写枚举。
- **反馈清账 12 条的几类典型**：title-only 改名（边栏：前缀，URL 不动）；插图移正文首
  （泰拉诸国 16 页统一）；种族大图统一缩 1/3（PIL LANCZOS，原件备份）；错挂图删除前先
  全库 grep 引用（fur-image6 仅 FUR153 挂错，r65 锚点错位，正确归属未定——见 8.0n-c）。

### 112. 第七十轮：低科技：即时护甲 + 猎魔人力量提升 1 入库（R9 范围页重复前缀 / nav_label 复合尾丢 Perk / 零回归探针失联）

- **text_fix R9「裸B<n>页」会展开译者半手工的范围页码**：「（基本集第475-B477页）」（前页已转、
  后页残留 B）经「裸B<n>页」展开成「基本集第475-基本集第477页」——范围里重复前缀。修复：R9 加
  ⑩ 归一 `基本集第(\d+)-基本集第(\d+)页 → 基本集第\1-\2页`（所有子规则之后、行级）。
  全库 grep 该畸形形态 0 存量，规则纯防御。
- **nav_label 的复合尾「中文 术语 译文注释」**：标题「突击队员 Perk Commando Perks」的尾巴是
  「Perk Commando Perks」——TERM_KEEP 只对「整段尾=单个术语」生效，整段剥掉后标签丢 Perk
  （用户 2026-10-12「perk 保留」口径）。修复：尾段以术语**开头**且后面还有英文时，术语串留在
  标签（「突击队员 Perk」）；**术语已出现在中文头里则照旧剥**（MF64「GURPS 扩充 GURPS
  Supplements」→「GURPS 扩充」不回归）；尾段全是术语时整条不动。`_verify_titles` ⑥ 的
  「丢术语」检查同步改成只查「中文头 + 尾段开头术语串」——注释段里的术语（Sage Perks 的
  Perks）本来就是被剥的译文，不算丢。**改 nav_label 这类全库函数后必须全库扫一遍受影响标题**。
- **probe_recon_signature 的依赖会被 work/ 清理删掉**：它跑 `work/probe_magtoc_recon.py`，
  那个文件在 r68/r69 前后的清理中被删，探针自 r69 起一跑就 FileNotFoundError——**r68/r69 两轮
  的生成器改动实际没跑过零回归签名**。r70 重写为自包含结构签名（对 magtoc_docx BOOKS 全量
  dry-run，签名=每条目 category/title/level/node_page/len(body)），基线
  `work/_recon_sig_r70.json`（48 书/3417 条）。下轮改生成器：改前 `--save`、改后 `--cmp`，
  既有书漂移必须为 0。
- **docx 零样式零粗体书走 mode:outline**：《猎魔人力量提升 1》正文标题全是非粗体纯字号
  （26/18/15pt），size_level 分支的粗体闸门过不去；且 13pt 一层混着三类东西（力量提升条目 /
  表题「设备尺寸成本表」/ 范例外壳「EV 脉冲步枪」）。**别给 magtoc_docx 加「关掉粗体闸门」的
  开关硬扫**——直接 mode:outline 人工骨架（阴谋论先例），条目级挑真条目、表题留正文，
  每条过 build_outline 的源文前缀校验。13pt 段数要和 outline+排除清单账（76 = 63+12+1）。
- **书首题词在第一个标题之前时 pull_paras 接不住**：pull_paras 只从**既有条目**的 body 里搬
  （引言是第一条时没有「上一条」），pre_heading 又会把扉页+目录域整段带进来。解法：写盘后
  fix 脚本从源 docx 取题词原文补进首条页首（不手抄，保字面一致）。
- **build_outline 现已支持 end_seq**（r70 加的）：截断放在 outline 段号校验之后、只影响组装；
  outline 模式书书尾广告/索引从标题 raw 下标截起（同 build() 语义）。
- **`text_fix --book <顶层>` 会波及同顶层全部旧书**：《猎魔人》分类下 6 册共用顶层，R5 dry-run
  命中 243 处大多在 1~5 册——**新书清洗别用 --book 写盘**，复用 text_fix.process_body 写定向
  脚本只扫新书目录。
- **IA12 式「短百分比行」是 audit_pages 劈字启发式的假阳性**：「5%」（部位价格百分比，源 docx
  与原书同形）被当劈字症状。登记不修；同类误报多了再考虑加「纯百分比/纯数字短行」豁免。

### 113. 第七十六轮：地城奇幻《魔法物品》入库（T03 花费格锚定行序重排 / audit_docx subs 选项 / 连排段顺序游标拆分）

- **T03 施法物品表对齐原书行序的通用范式**：PDF 侧以**花费格**（正则 `^\$[\d,]+` 且 x 落在价格列）
  锚定行，名列跨行拼接（行 y+11 处无花费格 → 是上一行的换行名）；抽得原书行序（名/价/型/页）
  后与 docx 行做双射匹配（有（EN）注记按 key 全等、未译行按（花费,页码）、撞车按内容序取最早未用），
  断言 263↔263 后整体重排。docx 译者的表格错位（相邻倒置/整块后移）全部一次性消除，
  不再逐对手工交换。`work/r76_入库/scripts/build_r76.py` + `pages/t03_rows.json`。
- **拆连排段用顺序游标**：`txt.find(mark, pos)` 逐段推进；逐个 `str.partition` 会让
  「再充能」误配「可再充能」（拆点必须是单调递增的位置序列）。
- **audit_docx 每书 `subs` 选项**：入库术语归一（《功绩》→《功业》、delver 定名等）在 docx 侧
  先替换再比对，免逐行 exempt_re；**直调 `--file/--book` 的并合逻辑要带全可选字段**
  （本轮它丢了 subs——第六十五轮写并合时只搬了当时的字段）。
- **`rm -rf 书目录` 重建会把手写封面页一起删掉**：本轮 魔法物品封面.md 被删过一次，
  构建退回自动节点（tree u=node-xxxx）。重建书目录后**记得补封面**，或把封面放在书目录外。
- **封面页一行两个 `**加粗**` 会被 check.py 拦**（「**：…；**」不渲染）→ 拆成多个列表项。
- **book 目录 order 0 是 falsy**：build_site 的 min_order 把 order 0 当「无序号」过滤，
  封面页 order 0 实际按「子树最小 order + 自然序」排——挂二级的书用 order 0 正好排在
  同层 order 1 的书后面（本轮 魔法物品 落在 法术 之后 功业 之前）。
- **EN↔ZH 段落机审的经验**：复杂双栏页的栏序穿越无法用简单 (栏,y) 序还原（p3 下半幅横带、
  p5 Weapons/Resist 交叉、p4 浮框）——advance 加前瞻 ≤3 + 标题前缀碎片匹配后，剩余 flag
  逐节人工复核即可；段落级差多为「类型标签行/Cost 行并入正文段」的排版惯例，非缺失。
  脚本 `work/r76_入库/scripts/audit_enzh.py` 可改造复用。

### 114. 第七十七轮：地城奇幻《魔法物品 2》入库（gbox 内 Markdown 不解析 / check 未渲染粗体改配对模拟 / 星串三分类）

- **print 每件一整页的书，框位置必须逐页按 y 序裁定，不能套模板**：DMI2 的 15 个
  「新武器/新物品/…」文本框有的在页末（宝物后）、有的在 stats 后、有的插在正文中间
  （匠工护目镜正文被框隔成两段）——build 脚本用 `{框标题段: (宿主, 正文段, 表, 锚段)}`
  五元组逐框显式声明，锚段断言必须在宿主段序里，重排件（暗剃刀/黑夜/疾咒/韵述者/壶）
  给显式段序并与流序做集合相等断言。
- **gbox 的 `<div>` 是 HTML 块，内部 Markdown 一律不解析**（markdown-it 行为）：
  `<p>` 里的 `**…**` 原样漏出、`| … |` 表格原样漏出。必须输出 `<strong>` 与 `<table>` HTML。
  DMI1 表全在正文区所以从没踩过；DMI2 首次把表放进框（直剃刀/克赫曲剑/骨甲）就中招。
  `work/r77_入库/scripts/build_r77.py` 的 `md_bold_to_html` + `html_table`。
- **docx 粗体 run 三分类再落站内**：书名引用（《…》）→ 平文本（全库惯例）；
  标点收尾的 lead（「例：」「惊险一剃。」）→ `<strong>`（`**…标点**` 不构成 CommonMark
  右翼）；其余 → `**…**`。风味文本整段粗体是译者对 print 斜体的替代标记 → 整段 `<em>`。
- **check.py 未渲染粗体检查从单正则改成 `**` 配对模拟**（第七十八轮生效，函数
  `find_unrenderable_bold`）：旧正则会把「`**甲**`夹着的正文，`**乙**`」误报
  （相邻两组合法粗体、中间夹以标点收尾的普通文本，正则跨组误配，DMI2 实测 11 处假阳性）。
  模拟器按 CommonMark 左/右翼顺序配对，配不上的 `**` 才按字面输出。改准后**全库暴露
  28 处存量真问题**并已修：孤立 `**` 残留 5（DF3 混职模板、LOOT 部落萨满、怪诞虚拟口袋）、
  表格脚注星串未转义 21（魔装骑士 16 文件、海战/超英/猎魔人/神秘猫/龙）、lead 1。
- **星串是三类东西，判据是配对关系**：md 粗体标记（保留）；字面脚注符号
  （`(*)／(**)／(***)` 表行引用 + 注行定义，转义 `\*`——markdown-it 支持，站内编辑器
  写回也走转义）；误入残留（删除）。**删之前必须确认没有对应的注/引用**（LOOT 部落萨满
  的 `**` 一开始被当残留删了，实际是「仅适用于有真实精魂的战役」注的引用符，已改回转义）。
- **`rm -rf 书目录` 连手写封面页一起删的坑第二次踩**（r76 第一踩）：本轮重灌把
  魔法物品2封面.md 删了，TREE 退回 `auto:1` 自动节点。判别信号：`contents.htm` 的 TREE
  里该书节点 `u=node-xxxx` 且带 `auto:1`，而不是 `topics/xxx封面.htm`。
- **每件一整页的神器书无需栏目级子节点**：风味文本/描述/数据/宝物是页内栏目不是层级，
  全部进同一节点正文；拆页粒度（44 件=44 节点+15 框）由 PDF 书签定。
- **字量对账快速筛漏译**：ZH字/EN词 比值逐件算一遍，正常带 1.2–1.7（含大量英记号的
  武器页偏低属正常）；<1.05 的件才值得逐句对。配合 audit_docx 的整行缺口（0）基本排除漏译。

### 115. 第七十八轮：地城奇幻《怪物2 黏糊糊》入库（audit norm 剥 HTML 标签 / run-aware 拆分 / 显式 BOXES 表）

- **audit_docx 的 norm() 必须剥 HTML 行内标签**（本轮工具 bug）：r77 起正文 lead 与 gbox 正文用
  `<strong>`/`<em>`，而 norm 只剥 `*`/`>` 不剥标签文本 → 属性卡等标签密集行 4-gram 失配，
  《怪物2》首轮实测 61 条假缺行里 20 条源于此。norm 现先剥 `</?(?:strong|em|b|i)>` 再比对；
  剥标签只会把「未命中→命中」，方向安全，DMI2 回归全绿。**以后凡是站内出现新的 HTML 行内
  范式，记得同步进 norm**。
- **中文 Word 模板的标题 styleId 是 3/4/5 而非 Heading1..9**：本书 docx（`GURPS地城奇幻 -
  Monsters 2 - Icky Goo.docx`）的 Heading 1/2/3 样式 styleId 是数字，`skip_headings=True`
  （只认 Heading1..9）跳不掉 → 38 条书签标题全成假缺行。按《明日方舟》先例在 BOOKS 登记
  `"skip_styles": ["3","4","5"]`。**中文 Word 译本入库先探一次 styleId**（python-docx 的
  `p.style.style_id`），别信样式名。
- **拍平段拆分必须 run-aware**：按 raw 文本 `find` 拆点会把 run 级粗体丢掉——属性卡的
  「特征/类别/备注」、攻击条目名、术语表词条 lead 全变平文本（与 print 的 BoldItalic lead 不符）。
  build_r78 的 `split_ranges`（原文偏移区间）+ `md_for_range`（按 run 偏移映射逐片过 bold_md
  triage）解决；拆点若落在粗体 run 内部，各片独立包 `<strong>` 也是平衡的。尾随空格 rstrip。
- **框体归属要显式 BOXES 表，不要按「框标题到下一框标题」推导**：胶冻页「趣味黏液」框按区间推导
  会把框外的洛夫克拉夫特引文吞进框里；框正文段若不在 owner_items 里排除还会整段重复渲染两遍
  （框内一份+正文一份）。r78 用 `{框标题段: (宿主, [正文段…])}` 显式声明 + `GBOX_AFTER`
  锚链（同锚多框按 print 序）+ BOX_PARAS 排除，三处断言（锚在宿主段序、框宿主一致、渲染数=声明数）。
- **本书结构模板**（后续 DF 怪物类分册直接参考 `work/r78_入库/scripts/build_r78.py`）：
  书签 L2=节点；L3 双关语边栏框=宿主页内 gbox；docx H3 无书签小节=页内 `#### `；
  章首导语+前三个小节（与 print 同页）折进章节点；书首题词进封面页；
  两套目录/credits/索引/封底广告不入库（§3.8）。
- **print 的「框打断表格」是版面伪影，站内按整表归节**：史莱姆 3d 效果表（3-8 行 p15、9-18 行 p16
  框下）与孢子云「我吸到了」表（1-2 行 p17、3-6 行 p18）docx 照 print 列序错挂在别的节里；
  反过来软泥池尾参+软泥表 docx 已是逻辑序而 print 被框打断——**判据：内容归属优先，
  docx 与 print 列序冲突时逐处裁定并记录在 pages/对读工作区.txt**。
- 字量对账：7 个怪物节 ZH字/EN词比 1.36-1.46 全过；样板文字节（关于 GURPS）0.90 属正常
  （地址/URL/专名不译）。

### 116. 第七十九轮：地城奇幻《冒险1 火魔之镜》入库（gbox 流式落位 / 标题文本路由 / 图片锚按命中序 / 引文打头页标题）

- **边栏框纯流式落位**：本书 docx 序 = print 阅读序（逐页对读确认），17 个框不需要 r78 的 GBOX_AFTER
  锚链——流式走查遇框标题开收、框体段数显式登记（`GBOX_BODY_N`）、框满即收口；仅两框后接正文而非标题
  （遇见贤者的引子、审问风之灵的引子），用 `GBOX_NEXT_PREFIX` 断言「框满后下一段前缀」防串段。
  框收口断言「实收段数=登记数」+ 全书段覆盖率断言双保险。
- **标题路由按文本而非段号**：r78 用 HEAD_PARA 硬编码段号，本轮改 `ROLE[标题全文去空白]`——
  重复键（起因与动机/资源/主角/事件/漏洞 ×3、量身定制 引言=页 vs 冲突章=sub）按章上下文区分；
  H3 未登记默认 sub、H2 未登记报错（防新标题漏接）。**注意路由键统一去空白**，登记表里别留空格。
- **图片锚按「前缀第 n 次命中」放图**：同页 7 个相同锚文本（1 六边形 = 1 码）时，计数器必须**每次命中
  只加一**、第 n 次命中放第 n 张图——首轮实现按条目各自计数，7 张图全插在第一次命中处。
- **引文打头的页面会丢 ### 标题**：write_node 的 `startswith(("###","####",">"))` 豁免里带 ">"，
  页首块是块引文时标题不前置（渲染 h1 来自 front matter，DOM 断言拦不住）——**豁免只留标题**，
  块引文打头也强制 `### 标题` 前置；靠段映射全查（两指针）才暴露，渲染断言防不住这一类。
- **挂起引文不要再包 `>`**：p726 引文改挂下一页时，para_blocks 已产出 `> text` 形态，落页时再包
  一次成嵌套引用 `> >`。挂起引文按「已成品」处理。
- **「探窟（Dungeon Delving）」不是 delver 术语**：2026-10-29 拍板废的是「探窟者」（人）→探索者；
  探窟（活动）是功业「第二章 地城探窟」的既有译名——TERM_FIXES 只放 `("探窟者","探索者")`，
  全局 `("探窟","探索")` 会把本节标题改成「探索」。
- **内嵌图是模版掩码（image mask）时 fitz 抽不出 RGB**：DFHex/GrottoBW/DungeonBW 全是 stencil，
  `pix.save` 报 grayscale/rgb 才能写 PNG——直接 `page.get_pixmap(clip=…, matrix=3x)` 渲染区域更稳。
- **标题在正文里的重复键**：量身定制（Custom Fit）在引言是页、在冲突章是 3 个 rival 页的 #### 小节——
  ROLE 表按键全局唯一，需按章上下文覆盖（CH5_SUB_KEYS 先判章再查 ROLE）。
- 冒险书结构模板：6 章 + 引言；每节一页；NPC/怪物数值卡 `<strong>` 引导行（专版式仍是债）；
  原书表格里的称谓不一致（T2/T5「高阶祭司」vs 节名「高阶女祭司」）**是原书原文，别顺手统一**。

### 117. 第八十一轮：二战两书入库（中断会话接手收尾 / emit_id_map 目录朗读序 / nav_index 逐段自然序 / synth 同名单页自动提升）

- **emit_id_map 的 seq 必须按目录朗读序**：docstring 承诺「全书朗读顺序」，实现却是 items 的文件收集序
  （os.walk 路径序）——目录里「魔法物品」排在「魔法物品 2」之后时（order 3000/3001 是封面 order，
  路径序里半角空格 < 全角括号），编辑器/手机「上一条/下一条」整册跟着反。修法：调用点把已算好的
  nav_pos（flatten_nav 目录序）传进去，`sorted(enumerate(items), key=nav_pos.get(url, 垫底))`。
- **nav_index 分组排序不能直接比 category 字符串**：「魔法物品 2（未人工校对）」<「魔法物品（未人工校对）」
  是半角空格（U+0020）< 全角括号（U+FF08）的collation 伪反序；剥标记还不够（空格仍在）。
  逐段（按 / 切）nat_key 且**段内剥「（未人工校对）」与全部空格**：同名无号卷 < 同名带号卷、号自然序。
  nat_key 顺势从 build_tree 内嵌函数提升为模块级（目录树行为不变）。
- **§2.7 的构建侧自动提升**：synth_node_items 遇「叶子文件夹 + 恰好一张与文件夹同名页」直接把该页提升为
  node_page、不再合成 node-*.htm 重复页——全库一次性少生成 737 个重复页（r80 打包 18294 → r81 17557 的差值）。
  目录树/URL 全不变，纯删重复壳。
- **标题截断别只看目录名**：用户报「反噬和啥」的根因是入库时标题尾缀拉丁词被截（「附录 反噬（Botch）和」）。
  同类排查要对 PDF 书签 × 页 title 做前缀比对（scan_rp_truncation.py）；**先对照规范 §3.1.7 再定性**——
  法术页约 100 处「疑似截断」实为「已翻译标题不带英文」的合规形态，真正的截断只有 Sephiroth 与 Decan 一节
  （含「### 与」这种正文标题只剩虚词的极端态）。
- **并格错位表的复原依据**：源 PDF 表三组首行「交会 美丽 | Isrö | 水瓶宫/木星 | (空)」是路径+Sephiroth
  并格后整体左移一格——按全书既有的「路径(中文)=Sephiroth(中文)」映射（交会=美丽、魔法=慈悲、物质=胜利）
  把 4 列拆回 路径|Sephiroth|Decan|黄道带组合，36 行与原书逐行核对。
- **掷值列表要做表**：附录里 2-3/4-5/6/7/8/9/10/11-12 的 Quirk 效果列表是 2d 随机表，列表形态过不了
  §3.7 四关——转「| 掷骰 | 效果 |」管道表（对齐 WA185-恐惧检定表 先例），（即时）/（持续）标记随文保留。

### 第八十二轮（2026-11-21）· 金字塔特辑入库 + 三个工具坑

- **IndexNow 的 URL 必须按 front matter `id` 取，不能按文件名**：`indexnow_submit.py` 原用 `f.stem`
  拼 `topics/<stem>.htm`，文件名≠id 的书（如 `PYR201-正义执行者.md`，id=`PYR201`）全部 `cand.exists()`
  为假而被静默跳过——本书首轮发布只推了封面 1 条。build_site 的 URL 口径是 `it.id` 原样；
  cand/url 都改用 `meta["id"] or f.stem` 后，210 条新 URL 全推。**新书写文件也建议 id.md**（与 r81 一致）。
- **nav_label 的「中文 + 英文注释」要允许标点/引号隔断**：旧正则只认 `\s+[A-Za-z]`，
  「第六章 出动！ Move Out!」「边栏：打眼睛！ “Go for the eyes!”」整条英文留在目录里。
  现在先找第一个拉丁字母，再向前跳过空格与开引号（“”"'「『），保留中文侧的 ！？。
  GURPS/Perk 等术语仍走 TERM_KEEP 白名单；「角色0505」这类没英文的不动。
- **右下角「↩ 返回」条要显示来源页名**：`navigateRef(url, label)` 的 label 原来取被点链接的
  title/text（= 目标页名），用户看到的永远是「现在这一页」。改为导航前从正文 iframe 读
  `h1.topic-title`（源页标题），链接文字只作兜底；同时把 topic-bridge 里「5 秒自动消失」的过时注释改掉。
- **docx「。 + 空格」= 丢失的段界**（本书源件特征）：中文句子之间本无空格，`(?<=[。！？])\s+` 拆段
  一次修回 484 处（长段 8→1）；但要排除英文式句间空格的「关于 GURPS」页，并把 <10 字的续句并回上段。
- **1×2 的 docx 表先判是不是引文框**：本书 46 张表里 30+ 张是「引文 + 空列」的拉引框，按块引用收，
  不是真表；真表只有 8 张。**别把「表题在正文、表体是 T 记录」误判成丢表**（气爆表即此）。
- **字号定级的边界**：PDF 34.2pt 只在同一篇里成组（≥2）时才是大节级；孤立一个 34.2 是板块横幅，
  真正的节级要看 19.0（精华魔法、怪物奴役者实测）。地图页标题（MAP OF …）与「作者简介」要强制成页，
  否则会掉进上一节当 `####`。

### 第八十三轮（2026-11-24）· Bio-Tech 入库 + docx 分级/页内标题

- **docx Heading 级别不是书的层级**：同一 `Heading3` 既可能是节也可能是页内小标题。Bio-Tech 的
  docx 把「基因工程流程」提成 H2、把「干细胞」塞进「生长舱」下、把「堕胎药」与「治疗性药物」都标 H3。
  正确做法：以 PDF 书签（56 L2 + 242 L3）定脊柱，再用 PDF 字号四档 **34.2 / 19.0 / 13.3 / 10.4pt**
  细分（Bio-Tech 与 r82 的 34.2 边界同源），逐条写 `level_by_raw`。
- **`magtoc_docx` 新增 `level_by_raw` / `level_by_raw_file`**：键 = `read_docx()` 序列下标（含表格），
  值 1-4 = 成页层级，**0 = 页内 `####`**。0 的 span 不进 items，而是把「#### 标题 + 正文」并入上一条目；
  lead 阶段则并入 `pre_heading`。Bio-Tech 有 197 个页内标题、1034 个页级条目。
- **`has_kids` 必须跳过 level 0**：原逻辑只看 `spans[idx+1]`；若父标题后紧跟页内 ####，
  会被误判为叶子页（写到章目录），后续 L3 全挂章级（DNA测序→人类基因组计划/DNA检测程序实测）。
  现在取 `next(s[1] for s in spans[idx+1:] if s[1] > 0)`。
- **页内标题的英文括注要单独清**：`#### 气溶胶（Aerosol，价格×10）`→`（价格×10）`、
  `#### 阿耳忒弥斯（Artemis，+69点）`→`（+69点）`、`#### 手术器械（Surgical Instruments，var.）`→`（可变）`；
  `VH`/`TLx` 保留。页级标题走 `tl_paren` + `title_fixes`（带冒号/引号/问号/`[P, X]` 尾缀的括注要显式映射）。
- **`第Bxx页` 是漏汉化，`第211页` 未必**：Bio-Tech 66 处 `第Bxx页` + 3 处漏 B 裸引汉化为「基本集第N页」，
  但「零重力下不退化（第211页）」是**本书页码**（No Degeneration in Zero-G 在本书 p211），不能补「基本集」；
  逐条对 PDF 原文判定。
- **书目/影视条目会被 docx 并成一整段**：PDF 每条独立成行，入库后按条目拆回独立段落；
  章末或框后的「多余条目」按字母序/分类搬回（Body Bazaar→Popular Science、Chadwick 2300→Games）。
- **方框页会吞并节正文**：docx 把 Purchasing Microorganisms / Ecological Warfare / Biofilm Growth
  等边栏做成节点后，把节主体若干段收进框页；对读时按 PDF 栏序把正文段移回节首页，框页只留框文。
- **旧顶层并入全本**：原《生物载具》顶层 25 文件是 Bio-Tech 第三章的大佬译本，逐段核对与 docx 一致；
  用户拍板并入并标「生物载具（已校对）」、旧顶层删除（旧 URL 404 已批准）。

### 第八十五轮（2026-11-26）· DF18/DF22 入库 + 反馈拆行 + deploy 超时

- **英文尾注正则不含 `? !`**：`_TRAILING_EN_RE` 只吃字母/空格/点横撇，DF22 的「什么是传送门？ What Are Gates?」
  和「为何进去？ Why Go In?」剥不掉，slug 会带 `Why_Go_In`；这两条必须写进 `title_fixes`。
  同理「关于 GURPS About GURPS」会被贪心剥成「关于」，也要显式映射。
- **单行制表符段会在 `render()` 丢粗体**：DF18 的 Perk 行「更佳力量物品†\t1 点」是 Normal 段、首 run 粗体，
  旧逻辑把 tab 压成空格输出普通段。新增配置键 `bold_para_re`（编译后从 `lead`/`body` 传入 `render`），
  命中单行段即输出 `**整行**`；连续 ≥2 行 tab 仍走 Markdown 表分支。
- **`audit_docx` 的 start/end_seq 是「非空段 ne 序号」**，与 `magtoc_docx.end_seq` 的 raw 元素下标不是一套口径
  （空段不占 ne）；照抄 magtoc 的 end_seq 会多审/少审段落。DF18 start 27、DF22 start 54/end 192。
- **PDF 的两张并排子表 ≠ docx 错位**：DF18 力量物品表在 PDF p6 是两张各带「Value FP」表头的 4 列子表，
  译者并成 21×4 单表；逐格对平后保留 4 列 20 数据行，报告里写明依据，别“修”成 2 列。
- **没有编号/项目符号就按普通段落地**：DF22「弄臣传送门」三条特性 docx `numPr=None`、PDF 英文也无 `•`，
  保留三段普通段落；不要按前一句的冒号自造 `- ` 列表（§3.5/§3.7 同理：不自造形式）。
- **引文诗行按 §3.5 逐行 `> `**：本轮 6 页（DF18 四页、DF22 两页），多行诗每行 `> `、行间空 `>`、
  出处 `> ——…`；行内书名《追影者》《冒险者》不另包块引用。
- **探窟者→探索者只改词形**：独立「探窟」按全库既有 36 处保留（功业有「第二章 地城探窟」），`audit_docx.subs`
  只登记 `["探窟者","探索者"]`；两书标题/id 不含该词，URL 不受影响。
- **deploy 超时**：`deploy_cloudflare.py` 的 `_run_once` 改 `Popen + communicate(timeout)`，
  `WRANGLER_TIMEOUT` 默认 1800s（`--timeout` 覆盖，0=不限），`TimeoutExpired` 时 `taskkill /F /T` 杀进程树、
  返回 **124**，随后走既有「直连本地 cli.js」自愈。测试 `work/r85_入库/test_deploy_timeout.py` 用 30s 休眠
  + timeout=1 断言 124 与日志“超时”字样。
- **测试脚本别用系统临时目录写日志**：Windows 沙箱下 `TemporaryDirectory` 里写文件曾 PermissionError；
  改落 `work/r85_入库/_test_deploy_timeout.log` 并 finally 删除。
- **npx 卡 registry 时用 `--direct`**：`deploy_cloudflare.py` 新增 `--direct`，跳过 npx 直接跑
  `work/wrangler-local/node_modules/wrangler/wrangler-dist/cli.js`；`direct_cmd` 候选也改成**本地安装优先**、
  `_npx` 缓存兜底。本轮 npx 又卡了约 2 分钟零输出（日志只有 212 B 头部），`--direct` 101 秒完成发布。
- **Cloudflare Pages 删页 ≠ 边缘缓存立刻 404**：删掉的 `topics/SZ106-索引.htm` 部署后仍 `cf-cache-status: HIT`
  （`s-maxage=604800`，age≈1.9 天），直连 200、加 `?x=1` 才 404；sitemap/IndexNow 已不含它。
  验收删页要带 cache-buster，别把 CDN 缓存当“没删掉”。
- **封面计数是硬断言**：新册封面必须同步 `work/_verify_covers.py` 的 79→81 与注释，否则 14/14 全绿也会红。
- **跨册书名旧译不擅改**：DF18/DF22 正文写《11：能力强化》《8：宝物表》《2：地下城》《3：更上一层楼》，
  与本库目录简称不同，属译者原译；登记 8.0ac-b / KNOWN §3，等用户拍板全库统一。

### 第八十七轮（2026-11-28）· 太空全本入库 + LOOT 精校版重灌

- **书级 `strip_en_re` 超集正则会吃「中文标题自带的拉丁短词」**：`外星创造 V Alien Creation V`
  剥完剩 `外星创造`——罗马数字被当成尾巴一起吃了（六条全撞名）。此类标题必须 `title_fixes` 钉死；
  探针信号 = audit 缺行列表里 [90%] 相似度的那条（差一格即损伤）。
- **默认 `_TRAILING_EN_RE` 接不住的尾巴形态**（数字/括号/标点）：`健康 Fit`（<4 字符续写）、
  `早期TL0 Early TL0`（数字）、`药剂学（草药） Pharmacy (Herbal)`（括号）、`…） Axe/Mace (DX-5, …)`
  ——太空这类「中文 English」双语标题书直接用书级 `strip_en_re` 超集：
  `[\s\u3000]+(?=[A-Za-z])[A-Za-z0-9 \u3000(（）)）"'‘’“”&,:;!?\.\-–—…·*/%+]*$`。
- **render 2x1 框拆双框的合并正则要点**：2 行 1 列表（题行+体行）render 出两个独立 gbox；
  体行**单行**时第二框也是 title-only 形态（`</p>\n</div>` 只隔一个 `\n`），合并正则的体必须可选、
  闭标签前容忍单换行——漏了会静默少合并 5 处（首轮 80/85 就是这么漏的）。
- **重灌丢历史后处理是必然**：r64 对 LOOT 的星串转义、粗体还原、引文块等全部要重放
  （`work/r87_入库/fix_loot_r87.py` 对照 `work/r64_入库/fix_loot.py` 逐项复核）；check.py 是兜底闸
  ——本轮 LOOT103 `**` 脚注符裸奔（r64 老账）就是 check 的「加粗不渲染」抓回来的。
- **audit 缺行≠都是缺陷**：书首（start_seq 前）/书末封底（end_seq 后）的行也会被列进缺行——
  按「余量逐条写核对结论」把预期排除逐条写进 audit 报告，别盲目补内容。
- **`gen_cover_pages.py` 封面 id 会跨书撞车**：id 惯例剥「（未人工校对）」，
  `太空（未人工校对）→太空封面` 与旧顶层「太空」的封面相撞；已加全库查重
  （`_cid_taken`），撞了退回全名 id。**新顶层与既有顶层只差一个「（未人工校对）」后缀时必撞**。
- **gen_cover_pages BIB 的正文说明字段是 `extra` 不是 `notes`**（notes 是 front matter 字段，
  写错只会静默丢正文说明节）。
- **render 的 html.escape 把撇号转义 `&#x27;`**：audit 文本比对会差一格（超级英雄 CYS308 同款存量）；
  后处理把 `&#x27;/&#x39;` 还原直引号即可，别动 render（实体本身是合法 HTML）。
- **同一标题文本在书里多次出现时（如「表：xxx」表题）粗体还原按 norm 全量命中**：hit ≥ 源段数，
  断言写 `>=` 别写 `==`。
- **旧顶层与新全本并存的布局**（用户拍板「保留现有的，只补充缺的」）：新顶层挂组内紧邻位、
  categories.yml 注释写清并存关系与待裁定事项，BACKLOG 记去留工单——别擅自删旧节译。

### 第八十八轮（2026-11-28）· 太空合并（r87 布局修正）

- **audit_docx 的 start_seq/end_seq 是绝对 seq 下标（含表）**：区间里有表时 ne≠seq——太空第一·二章
  有 28 张表，ne 964（第三章 H1）的绝对下标是 994。按 ne 抄 start_seq 会把窗口起点算错
  （缺行 39 暴露），逐 ne 抄前先 probe 对齐。
- **顶层改名/合并时，子分类封面（id 不带书前缀，如 行星数据记录表封面）不会命中按 id 前缀
  （PDS/SPC/TK12）分流的合并脚本分支**：分流逻辑要显式处理「封面类 id」，否则它的 category
  仍指旧顶层。
- **改 assets 目录名时，正文引用是百分号编码形态**：按 `urllib.parse.quote` 后的整串替换；
  裸中文替换命中 0（本轮实测）。
- **「保留现有的」类口径要先问清对象**（r87 教训重申）：是保留**文本**还是保留**分类/页面**——
  r87 做成了两顶层并存，r88 返工合并。译者署名同理：AI 译部分用户明示不标，只署人工译者及其负责范围。
