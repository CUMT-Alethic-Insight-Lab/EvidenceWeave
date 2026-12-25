# EvidenceWeave · 开发与维护交接

2026-12-19 · 首版可用，功能开发暂停。日常审阅见 [README](README.md)，参与核查的 AI 先读 [AI 使用指南](AI_GUIDE.md)。本文供以后接手开发的人使用。

**恢复工作时先复现作者遇到的具体障碍。** 用演示稿重现，再决定改定位数据、界面还是存储。可以只修项目资料的错误，避免把某篇论文的编号、审稿规则和路径写进通用工具。

## 当前能交付什么

- Markdown 是最轻的阅读入口。每章保留原句与上下文，速查表链接到具体版本的 PDF 文件页或网页章节。保留检索词供人工复位。不要用截图坐标推断原句位置。
- 作者审阅台在本机运行。正文按章连续读，表述、证据、版本、改写和段落意见分别记录。新稿只收用户写入的内容，工具不修改底稿。
- 保存、冲突处理、版本对照、旧便笺导入及审查交接已有可用路径。AI 通过命令行单列建议。图表归因、证据方向和强度仍由读者判断。
- 通用工具接收准备好的清单、译文、页文本和旧稿对应关系。导入某个研究项目的源稿、分句翻译、生成对应表、确定文献版本和原页由项目侧完成。

## 从问题找到代码

| 任务 | 入口 | 回归 |
|---|---|---|
| 清单、文件白名单、版本指纹、旧文件兼容 | [ew_project.py](ew_project.py) 的 `Project` | [test_project.py](test_project.py) |
| 启停、路由、PDF 分段读取、同源保存 | [desk.py](desk.py) 的 `Desk`、`Handler`、`launch` | [test_desk.py](test_desk.py) |
| 逐字段修订、冲突、快照 | [ew_records.py](ew_records.py) 的 `Records` | [test_records.py](test_records.py) |
| 命令行、作者意见、改写及 TSV | [ew_notes.py](ew_notes.py) | [test_notes.py](test_notes.py) |
| 台账、公开链接、章节跳转 | [ew_ledger.py](ew_ledger.py) 的 `render`、`write_book` | [test_ledger.py](test_ledger.py) |
| 文献检索、整页文本 | [ew_library.py](ew_library.py) 的 `Library` | [test_library.py](test_library.py) |
| 独立检索及可选本地向量 | [find_pages.py](find_pages.py) | [test_weave.py](test_weave.py) 只覆盖基础路径，语义检索需另验 |
| 旧版静态单文件 | [weave.py](weave.py)、[review.in](review.in) | [test_weave.py](test_weave.py) |

前端没有构建步骤。[index.html](web/index.html) 加载 [app.js](web/app.js)，后者建立共享上下文、目录、检索筛选和阅读位置。[panel.js](web/panel.js) 管审查及版本对照，[library.js](web/library.js) 管文献，[journal.js](web/journal.js) 管新稿、记录、导入导出与冲突，[store.js](web/store.js) 管字段队列、浏览器暂存与同步。[common.js](web/common.js) 提供转义、页链接和名称。样式分为 [基础](web/base.css)、[审阅栏](web/panel.css)、[文献](web/library.css)、[记录](web/journal.css)。

增加前端文件时同时检查 `desk.ASSETS`、页面引用及 [.gitignore](.gitignore) 的白名单。增加记录类型时同时检查 Python 和 JavaScript 的字段、枚举、权限、显示名称、导入校验及导出。不要把真实材料、运行库、模型或带机器路径的测试产物放在源码树里。

## 三个影响兼容性的约定

**1. 稿件身份。** `Project` 读取可信本地清单。`.data` 是浏览器使用的规范化内容，`.paths` 留在后端，`.files` 只含登记 PDF。原件按内容计算摘要，声明了 SHA-256 时需匹配。`--check` 检查清单、文件和前端资源，不能证明页码对应的实验正确，也不逐页校验语料。网页缓存只提供纯文本。

`dataset` 由 `ew-project-v1`、规范化内容和语料文件摘要计算。译文、提示、旧稿对应、文献顺序和无关候选库变动都可能产生新指纹。`workspace` 另按记录目录的规范绝对路径计算。二者都匹配才能复用运行中的服务。指纹变化时旧记录仍归原版本。新项目先保留旧目录、原件和记录，按原清单关闭旧服务，再从新目录或新端口试用。切勿通过改备份指纹强行导入。

**2. 记录身份。** 数据库键是 `dataset / role / scope / field`。`s:` 关联句子，`p:` 关联段落，`e:` 关联句子下的一条来源。来源 ID 由句号和从 1 起的来源序号生成。来源增删或重排后不能用序号回填旧判断。划注按原文通道和浏览器 UTF-16 偏移校验。自动匹配旧文仅供导航。

**3. 并发和交接。** SQLite 在事务里比较同字段的 `prior` 与当前 `rev`。已保存相同值可幂等确认，过期的不同值进入 `conflicts`。同一批的其他有效字段可保存，调用方必须检查返回的两组结果。`cursor` 只用于增量读取。每次输入先尝试浏览器暂存，后台确认前保留队列。切换角色和关闭页面前，检查整个窗口的未同步项。

## 本机接口速查

默认仅监听 `127.0.0.1:8771`。端口、源码目录和清单位置见实际启动参数。角色由使用者选择，未做账户认证。只在可信电脑使用，不作为远程多人服务部署。

| 读取入口 | 用途 |
|---|---|
| `GET /api/status` | 应用名、稿件指纹和记录目录标识。诊断服务时优先用此接口 |
| `GET /api/project` | 稿件指纹、记录目录标识、规范化稿件、旧稿、文献和来源条目。包含未公开文稿 |
| `GET /pdf/{docid}#page=N` | 浏览器根据片段跳页，后端按 ID 返回完整 PDF 或 Range 分段 |
| `GET /api/search?q=...&doc=...`、`GET /api/text?doc=...&page=...` | 按页查找与取回页面文本。当前网页检索用 SQLite FTS5 |
| `GET /api/ledger?item=...&share=1` | 单句及相邻上下文。`item` 可换成 `group` 或 `tag`，省略范围取全文 |
| `GET /api/records?after=N`、`GET /api/history?scope=...` | 当前值的增量与修订历史。返回内容可含作者意见，避免把响应及会话头写入日志 |
| `GET /api/export?role=...&format=...` | 按角色导出现值，支持 `notes`、`draft`、`tsv` |

页面以首次 `/api/project` 的 `dataset` 和 `workspace` 绑定记录。上表最后两行的三个接口要求 `X-Review-Dataset` 和 `X-Review-Workspace` 请求头。`POST /api/save`、`/api/snapshot` 和 `/api/stop` 在同源、会话校验后检查 JSON 中的这两个标识。缺失或不匹配返回 409。前后端一起升级，先按 [README](README.md) 备份旧页。

`workspace` 来自规范化目录路径。移动目录会改变标识，原路径替换数据库则无法识别，请先退出所有窗口并备份。暂存按浏览器来源、稿件和目录分开。显式选择的 JSON 仍可在同稿不同目录之间预览并确认补入。

## 备份与恢复

1. 先确认所有窗口已同步。断开或有冲突时，先用“即时备份当前窗口”救出未提交的输入。勿清站点数据或切换端口后再找暂存。
2. 下载完整 JSON 并在项目留快照。`ew-review-v1` 可含 `records`、`history` 和 `pending`。确认 `complete`、`hasPending` 和 `historyAvailable`。`ew-events-v1` 是服务端该版本全部已存事件。备份需与清单、引用原件、页文本和同版代码一起保留。
3. 日常合并在同版工作区预览后只补未写字段。旧值已主动清空也视为写过。含待保存项的文件要核清哪些是暂存，导入不会重演旧修订号。旧单文件 `{stamp,role,notes}` 没有直通导入路径。可选 `legacyEdition` 只处理匹配格式的 `{edition,rows}` 旧便笺，逐项核对中英原句并由用户选记录人。
4. 需要原样保留历史时，待服务和写入方退出，再完整复制项目记录目录到新位置，保留原副本。正在运行时勿只复制 SQLite 主文件。先用独立端口和副本验证几条现值、清空项和早期历史，再决定后续切换。

## 复工验证

从源码根目录运行。无文件演示可验证记录操作。要同时验证跳页，按 [README](README.md#用两页虚构材料核对这两分) 生成两页样例，将下方的 `../case` 换成 `../scores-demo`。这里只需生成文件，无需另启默认端口服务。

~~~powershell
python -B -X utf8 -m unittest discover -v
python -B -X utf8 desk.py ../case/paper.json --check
$trial = Join-Path ([System.IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('N'))
python -B -X utf8 desk.py ../case/paper.json --state-dir $trial --port 0
~~~

安装 Python Playwright 和 Chromium 后，可另跑 `python -B -X utf8 browser_workspace.py`，用演示稿自动验收同端口 A → B、A 草稿下载与取回、同库重启。

最后一条在前台打印随机回环地址，用独立浏览器配置打开。按 Ctrl+C 结束这个测试服务。命令行查看测试记录也要用 `--state-dir $trial`。不要把浏览器测试指向正式库。真实资料的验收和截图保存在项目自己的私有目录。

最短人工回归依次检查中文输入和换句、刷新恢复、两作者隔离、两个窗口同时改同字段、断线后导出和重试。若动了版本对照，再测同文、拆合句和未配对旧句。若动了生成器，再测 Markdown 渲染、章节锚点、跨版本页号与空输出目录保护。

用两页样例时，在随机地址的 S1「证据」中分别点击第 2 页和第 1 页。核对阅读器实际页码和内容，依次应是表 2 的 76、78 分和同题同计分规则。复用同一个 PDF 标签页时，部分阅读器可能忽略片段变化。导出台账时把 `--base` 换成实际地址，对照 `quick.md` 和 `public-links.md`。前者应有两个本机页链接，后者应保留表名与页码且无本机链接。

## 继续开发的判断依据

| 观察到的障碍 | 先排查什么 |
|---|---|
| 文献能打开但指错实验 | 核对原件版本、物理页、表注及定位范围，先检查项目数据 |
| 发现审阅记录像是消失了 | 比对 `dataset`、`workspace`、记录人和浏览器来源。服务端查不到未提交草稿 |
| 需要按中文找英文证据 | 先试目录中的中英稿句和单篇原文检索。需要向量时先用离线 CLI 验证真实增益，网页的 `hybrid` 请求当前回退到关键词检索 |
| 频繁换版，重复核对成本高 | 用拆句、合句、证据换版、清空字段做样本，先验证候选对应和冲突预览。跨版作者意见目前无自动迁移 |
| 大量改写需要恢复 | 检查浏览器备份是否含待存项。当前导入最多接受 20,000 条记录与待存项合计，批量导入可能分批成功。保留原始备份，按预览补缺 |

上述事项用于定位具体问题。没有真实需求时维持当前实现。
