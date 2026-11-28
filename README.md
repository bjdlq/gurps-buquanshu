# 泛统（GURPS）不全书 —— 中文同人翻译静态站

把散装的 **Word / TXT / PDF** 整理成一本可以像《5E 不全书》那样在线阅读的**静态网站**：
顶部工具栏 + 左侧目录树 + 正文区 + 全文搜索 + 字号调节 + 深浅主题 + 打印。

- **人**（译者）决定：分条粒度、标题、分类、放行哪些条目
- **AI** 负责：按规则把文本切成条目、清洗、补 front matter
- **程序** 负责：格式提取、路径编号、校验入库、生成站点

**线上站点：<https://gurps-buquanshu.pages.dev>**（Cloudflare Pages 免费子域名）

> ⚠️ 本项目为**非官方同人翻译**，免责声明见文末。

---

## 本仓库包含什么

这个 GitHub 仓库只收录**工具链与文档**（`tools/`、`functions/` 与说明文档），用于公开交流与备档。以下内容只存在于本地工作区，**不在仓库里**：

| 不入库的内容 | 是什么 | 为什么 |
|---|---|---|
| `content/` | 19,000+ 翻译定稿 md（唯一真源） | 体量大；完整译文请直接看线上站点 |
| `site/` | 构建产物（可随时重建） | 产物不入库 |
| `work/` | 逐轮入库中间态、备份、读者反馈 | 中间态 + 含第三方个人数据 |
| `文本/` | 原版 PDF / docx 书源 | **版权文件，绝不公开** |
| `wrangler.toml` | Cloudflare 真实绑定（含密钥） | 仓库只放占位符模板 `wrangler.example.toml` |

想复现整套流程：按下面的目录结构搭好本地工作区，装好依赖（`python -m pip install -r tools\requirements.txt`）即可。密钥类配置（Cloudflare token、反馈取件密钥、IndexNow key）一律放 `work/.secrets/`（已 gitignore），脚本运行时读取，仓库里不落任何真实值。

---

## 怎么看站点

**推荐：双击根目录的 `打开站点.cmd`** —— 它会在 8899 端口起本地预览服务并自动打开浏览器。
关掉那个最小化的黑窗口（标题是 `ftbqs-preview`）就停止服务。

**备选：直接双击 `site\index.htm`** —— 浏览器用 `file://` 打开，界面和正文都能正常显示，
但**目录高亮当前项、主题同步到正文、搜索命中高亮**这几个跨 iframe 的功能会被浏览器
的同源策略拦掉（`file://` 下每个文件都是独立来源）。要完整体验就用上面的启动器。

**只想临时看一眼**：`python -m http.server 8899 --directory site`（在本目录下执行），
然后浏览器访问 `http://127.0.0.1:8899/index.htm`。

> 注意：不要 `cd` 进 `site\` 再起服务——会把目录锁住，之后的 `build_site.py` 会失败。
> 必须用 `--directory` 指向它。

## 目录结构

```
不全书\
├─ raw\                  ① 把原始 docx / txt / pdf 丢这里（只读，脚本永不改动）
├─ work\
│   ├─ extract\          ② 提取产物：带 === PAGE n === 分页标记的 md + 图片
│   ├─ queue\            ③ 待处理任务包：NNN.md + NNN.prompt.md
│   ├─ incoming\         ④ AI 返回、你存回来的 md
│   └─ reports\          ⑤ 拒绝入库的条目、断链/缺图报告
├─ content\              ★ 唯一真源（定稿 md，含 front matter）
│   └─ _meta\
│       ├─ site.yml      站点配置：书名、默认页、字号、主题、来源脚注开关
│       └─ categories.yml  分类枚举（分类只能从这里选，防止目录长歪）
│                          也在这里配置目录树的分隔条 separators
├─ assets\               站点图片
├─ site\                 ⑥ 构建产物（可随时删除重建）
├─ tools\                工具链（见 tools\README.md）
├─ manifest.jsonl        源文件哈希 → 处理状态，增量就靠它
└─ README.md             本文件
```

---

## 两条入口：看源文件是什么形态

**A. 源文件是一本结构完整的书（PDF 自带书签/目录）** —— 分级是现成的，不用 AI 分条：

```
PDF 书签 ──book_skeleton.py──▶ content/ 骨架（成百条，标注页码，status: stub）
                                        │
                        站点立刻有完整目录树可点，点进去显示「本节尚未填充 + 源页码」
                                        │
                    之后按 work/reports/skeleton-plan.json 分批填充正文
```

**B. 源文件是散装文档（docx / txt / 无书签 PDF）** —— 走常规三步：

```
raw/ ──extract.py──▶ work/extract/ ──make_queue.py──▶ work/queue/003.md
                                                              │
                                          你 + AI 按「分条说明」处理 │
                                                              ▼
                        content/ ◀──ingest.py── work/incoming/003.md
```

两条路最后都汇到 `content/`，再用 `build_site.py` 出站：

```
content/ ──build_site.py──▶ site/（不全书式站点）
                │
     check.py / status.py（随时对账）
```

---

## 骨架的三种状态

`content/` 里每条正文都有一个 `status`，站点会显示出来，方便看进度：

| status | 含义 | 站点表现 |
|---|---|---|
| `stub` | 骨架条目，正文还没填 | 显示虚线框「本节尚未填充 + 源文件页码」，页脚挂「待填充」 |
| `draft` | 已填正文，待核对 | 页脚挂「待核对」 |
| `reviewed` | 核对过了 | 无标记 |

---

## 日常操作：新增一批文档

1. **丢文件**：把 docx / txt / pdf 放进 `raw\`（可以建子文件夹分类，路径会被保留）。
2. **提取**：`& $PY tools\extract.py` —— 只处理新增或改动过的文件。
3. **切片**：`& $PY tools\make_queue.py` —— 生成任务包，并打印"下一个该处理哪个"。
4. **处理**：把 `work\queue\003.md` 连同 `work\queue\_prompt_template.md` 里的【任务说明】发给 AI，
   在「分条规则」里写清这次怎么切。把 AI 的输出存成 `work\incoming\003.md`。
5. **入库**：`& $PY tools\ingest.py` —— 校验字段与分类，生成 id，写进 `content\`；
   不合格的会进 `work\reports\reject\` 并说明原因。
6. **构建**：`& $PY tools\build_site.py --serve 8000` —— 本地预览，满意就发布 `site\`。
7. **随时体检**：`& $PY tools\status.py`。

> 如果就是在 AI 会话里做第 4 步，不需要复制粘贴：直接说"处理 work\queue\003.md"，
> AI 可以自己读文件、自己写 `work\incoming\003.md`。分条规则仍然由发起者给定。

---

## 发布到公网

**双击根目录 `发布到公网.cmd`**：体检（`check.py`）→ 重建（`build_site.py`）→ 打包
（`pack_deploy.py`）→ 发布（`deploy_cloudflare.py`，经 `wrangler pages deploy` 上
Cloudflare Pages），发布后自动做 IndexNow 推送与线上探针复验。

发布链路的密钥配置：

| 用途 | 放哪里 | 怎么来的 |
|---|---|---|
| Cloudflare API token | `work/.secrets/cloudflare-token.txt` | 控制台自建（脚本内有指引） |
| 反馈收件箱 KV 绑定 + 取件密钥 | `wrangler.toml`（本地）+ `work/.secrets/feedback-key.txt` | `tools/setup_feedback_cloud.py` 自动配置 |
| wrangler 版本钉子（可选） | `work/.secrets/wrangler-version.txt` | 手写 |

仓库里的 `wrangler.example.toml` 是占位符模板：新机器上复制成 `wrangler.toml` 再填值。

读者在公网站点提交的「错误反馈」存进 Cloudflare KV，本地用 **`看看反馈.cmd`** 拉取到
`work\feedback\inbox\`（按 id 去重、只增不漏）。

---

## front matter 字段

每条内容（`content/` 下的一个 md）都必须带上：

| 字段 | 必填 | 说明 |
|---|---|---|
| `title` | ✅ | 原文标题，不美化不缩写 |
| `category` | ✅ | 顶层必须命中 `categories.yml`，可多级：`核心书籍/玩家手册/种族` |
| `id` | 自动 | ingest 生成（源文件名+序号），是 URL 里的稳定标识，别手改 |
| `title_source` | 自动 | `heading` / `filename` / `manual`，标出标题的来源，便于事后统一改 |
| `order` | — | 同级排序号，越小越靠前 |
| `tags` | — | 标签数组，进索引页 |
| `source.file` | 建议 | 源文件名 |
| `source.pages` | 建议 | 覆盖页码 `[起, 止]`，渲染成正文底部的「来源：xxx P12-18」 |
| `status` | 自动 | `draft` → 核对后改 `reviewed` |
| `notes` | — | AI 拿不准时的疑问，会留在文件里等确认 |

---

## 三条硬规则

1. **`raw\` 只读** —— 原始文件永不被脚本改动，出错也能随时从零重来。
2. **`content\` 是唯一真源** —— `site\` 和 `work\` 全删了也能重建；`content\` 才是资产。
3. **不让 AI 直接产出站点 HTML** —— 样式改一次就要重跑全部内容，不可维护。

---

## 当前状态

- [x] 目录骨架、配置、工具链全部就绪（`tools\` 全套脚本 + 模板；逐轮踩坑总文档见 `tools\README.md`）
- [x] **90 个顶层分类 / 19,187 条内容，100% 填充**（`check.py` 体检随每轮发布运行，0 问题；2026-11-28 口径，权威数字随时跑 `tools\status.py`）
- [x] 站点 SEO 基建齐全：robots.txt、sitemap（1.9 万+ URL）、全页 canonical / og / JSON-LD、发布后自动 IndexNow 推送
- [x] Word 级站内编辑器（`打开站点.cmd` 起 8899 服务 → 点「✎ 编辑本页」；**本地保存即时生效**）
- [x] 公网：**https://gurps-buquanshu.pages.dev** —— 改完内容双击 `发布到公网.cmd` 就上线

### 已装入的书（部分书目快照）

> 下表是 2026-11-24 前后的快照；之后各轮新增与改名以**线上站点目录页**与 `tools\status.py` 为准。

| 分组 | 顶层分类 | 条目（含封面） |
|---|---|---|
| 核心规则 | 泛统第四版基本集（角色）/（战役） | 216 / 136 |
| 4E扩展 | 天生武器 · 地城奇幻（16 册） · 武术 · 仪式路径魔法 · 另类仪式路径魔法 · 元科技 · 太空船 · 超级英雄 · 猎魔人 · 怪诞 · 恐怖 · 魔法 · 灵能科技 · 神恩 · 火炮法术 · 大规模战斗 · SP系统（稳定点） | 4 / **2299** / 297 / 218 / **14** / 71 / 464 / **460** / 247 / 179 / 390 / 1240 / 55 / 61 / 83 / 84 / 24 |
| 4E扩展（后批） | 枪斗术 · 阴谋论 · 阈值限制魔法 · 新优势 · 丧尸 · 丧尸：第一天 · 恶魔术士 · 飓风 · 力量提升（6 册） · 生物科技 · 行星数据记录表 · 末日之后 · 夜之造物 · 魔法分册 · 战术射击 | 154 / 152 / 42 / 39 / 116 / 274 / 18 / 21 / **460** / **1035** / 35 / **230** / **85** / **166** / **310** |
| 4E杂志 | 18 篇 Pyramid 短篇（各自独立顶层分类） | 443 |
| 日本扩展 | 魔法怪盗 · Reborn Rebirth · 神秘猫 · 魔装骑士（含 230 页武器防具清单） | 132 / 94 / 126 / **187** |
| 3E扩展 | 克苏鲁朋克 · 龙（GURPS Dragons） | 252 / **432** |

### 填充质量

- **排版还原**：分带 + 栏序阅读、八角红边栏框、无线表格、特质条目、GURPSICONS 图标还原为类型名
- **切分依据**：书签落点（页 + x/y + 锚点原文）
- **无归属块 = 0**（内容不丢）；文本还原度用 `tools\audit_text.py` 对源 PDF 核对

已知格式/风格/翻译债见 [KNOWN-LIMITATIONS](KNOWN-LIMITATIONS.md) 与 [BACKLOG](BACKLOG.md)。

---

## 免责声明

本项目是 GURPS（Generic Universal RolePlaying System）相关书籍的**非官方中文同人翻译**，
仅供个人学习与交流使用，无任何商业用途。GURPS 及相关书籍的著作权、商标权归
**Steve Jackson Games** 及各原作者所有，规则文本的版权归原作者所有。
如需阅读原版，请购买官方产品。若版权方提出异议，将配合下架相关内容。
