# EvidenceWeave

小型论文团队可以在 Markdown 中跟着页码核对原文，也可以在本机审阅台逐句读稿、对照旧版、写意见和改稿。Python 3.11+，核心工具只用标准库，关键词检索需 SQLite 支持 FTS5。稿件、文献、作者记录和导出文件都保存在代码目录外。

版本变化和兼容性说明见 [变更日志](CHANGELOG.md)。

| 你现在要做什么 | 直接入口 |
|---|---|
| 只核对稿件中的一个判断 | 已生成的 `ledger/quick.md` 或对应章节，找到句号后打开原页 |
| AI 参与核查、读取作者意见、留下建议 | [AI 协作者使用指南](AI_GUIDE.md) |
| 接手维护、排查数据版本、备份和恢复 | [开发与维护交接](HANDOFF.md) |
| 首次接入新稿 | 从下面的演示开始。项目清单、真实路径和在用端口由项目侧 README 说明 |

## 先试一条

从代码目录运行以下命令，在终端阅读[演示清单](examples/paper.json)的单句台账。样例使用虚构内容，无需论文文件。

~~~text
python -B -X utf8 ew_ledger.py examples/paper.json --item S1 --share
~~~

要在浏览器里写意见，把演示清单复制到代码目录旁一个新建的 `case` 目录。以下命令会在该目录中保存审阅记录和台账。若已有名为 `case` 的项目，请选用其他目录，并替换命令中的路径。

~~~text
python -B -X utf8 desk.py ../case/paper.json --check
python -B -X utf8 desk.py ../case/paper.json --start
python -B -X utf8 ew_ledger.py ../case/paper.json --book ../case/ledger --base http://127.0.0.1:8771
~~~

打开 [本机审阅台](http://127.0.0.1:8771/)。重复启动会核对稿件指纹及记录目录。同一台电脑同时审不同项目时指定不同的 `--port`，台账的 `--base` 与之对应。保存后用 `python -B -X utf8 desk.py ../case/paper.json --stop` 关闭。省略启动及停止参数即可在前台运行。不要把端口映射到公网。

### 用两页虚构材料核对这两分

可选的[生成脚本](examples/make_demo.py)从同一条 S1 生成带文献的清单和 `scores.pdf`，只需 Python 标准库。选一个不存在的目录。若上面的演示仍在运行，先停止它或另选端口并同步修改 `--base`。

~~~text
python -B -X utf8 examples/make_demo.py ../scores-demo
python -B -X utf8 desk.py ../scores-demo/paper.json --check
python -B -X utf8 desk.py ../scores-demo/paper.json --start
python -B -X utf8 ew_ledger.py ../scores-demo/paper.json --book ../scores-demo/ledger --base http://127.0.0.1:8771
~~~

打开 [S1 的证据栏](http://127.0.0.1:8771/#s=S1&tab=evidence)或 `ledger/quick.md`，分别在新标签页打开两个页码。第 2 页表 2 列出 76 分和 78 分。第 1 页说明两次使用相同的 100 道题，每题答对得 1 分。两页合起来支持“在这项测试中，得分提高了两分”，其他测试的表现仍未知。

对照 `ledger/public-links.md`，应能读到原句、表名和页码。样例没有公开原址，分享版没有 PDF 链接。实际分享前仍须检查正文和提示中是否包含私有内容。结束后运行 `python -B -X utf8 desk.py ../scores-demo/paper.json --stop`。

## 两种读法

- **按证据读。** 打开导出目录的 `index.md`。用 `quick.md` 从核查要点进入原页或查中英原句，用各章台账连续阅读。`all.md` 含全稿。`public-links.md` 去除本机路径和审阅记录，仍含稿件和定位提示。新导出请换空目录。未提供 `--base` 时本机链接使用 file URI，一些阅读器会限制这类链接。
- **按行文读。** 左侧查找中英文本、编号、文献或待讨论项，按 `/` 定位搜索框，`j` 和 `k` 切句。点正文或原文页码读上下文。右边可写表述、版本和证据意见，也可独立改写句子或段落。各字段选填。已填写不等于已认可。复制本句会附带前后各一句及公开文献链接。
- **两人协作。** 右上角切换记录人，作者与协作建议分开保存。打开 [建议窗口](http://127.0.0.1:8771/?role=assistant) 时界面仅能写建议。角色用于署名，没有登录鉴权。仅在可信本机上使用。

## 接入自己的稿件

每个项目一份可信的本地清单。顶层 `documents` 逐份登记文件，`doc`、`previousDoc` 可分别指向稿件和旧版文件的 ID。每句的 `sources` 指向它要核对的文献。下面是一份完整清单，假设清单旁的 `papers/a-v2.pdf` 有 12 页。换成自己的文件时，请一并替换页数、定位和演示文字。

~~~json
{
  "name": "带文献的审阅示例",
  "documents": [
    {"id":"paper-a-v2","title":"Sample report","short":"Team A · v2","kind":"citation","path":"papers/a-v2.pdf","pages":12}
  ],
  "items": [{
    "id":"S1","tag":"01","section":"结果","group":"P1",
    "en":"Team A reported a score of 0.456.",
    "zh":"A 团队报告的得分为 0.456。",
    "sources":[
      {"doc":"paper-a-v2","pages":[5,4],"label":"表 2、§3","anchor":"0.456","via":"cite","note":"先查第 5 页分数，再核对第 4 页的对照设置。"}
    ]
  }]
}
~~~

文献可加 `origin` 记录公开 HTTPS 原址，`sha256` 锁定文件。不同版本必须分 ID。PDF 从物理第 1 页起算，列表按主定位、补查排序。网页只展示抽取文本段，原站可指定章节链接。定位不清时用空列表。来源的 `via` 表示本句显式引用（cite）、同段（paragraph）、旧版（previous）或整理线索（guide），不推定支持方向和强度。

句子至少有稳定的唯一 `id` 及非空的 `en` 或 `zh`。段落 `group` 跨章唯一。同一 `oldId` 可对应多个新句。只有英文逐字相同才能用 `match: "same"`，文字相似用 `candidate`，没有对应句用 `unpaired` 并省略 `oldId`。版本页还能查未配对的旧句。

顶层 `corpus` 可填下文的 JSONL 路径。文件须与登记的原件对应，按文献和页码唯一编号。网页位置用 `html-1` 等分段。浏览器按需建立内存关键词索引，不上传材料。PDF 中跨栏排版、图表和数学公式仍应看原页。

## 记录、导出与命令行

作者输入默认写入清单旁的 `state/evidenceweave.sqlite3`（指定 `--state-dir` 时数据库和快照都保存在该目录），按稿件指纹、角色、位置和字段追加修订。Ctrl+S 立即同步。发生同字段冲突可从保存状态比较后选择或合并。未连接时尽量暂存在当前浏览器，关闭前仍应保存 JSON。编辑期间不要更新同一路径的清单或替换原件。

**升级或切换记录目录前**，先在各窗口“即时备份当前窗口”，再关闭旧页。旧版浏览器暂存缺少目录标识，新版保留原数据但不会自动取回。若同一地址换了稿件或记录目录，原窗口会停止同步，仍可下载 JSON。用同一浏览器和地址重新打开原稿及原目录，从“本机保存状态”核对并取回暂存。原稿和原目录都不变时，服务重启后可继续同步。

“导出”可下载个人意见、新稿、TSV 或全员 JSON。导入同一指纹的 JSON 需预览，只补从未填写的字段。已有意见和主动清空的字段都会保留。原备份保留原历史，接收端把导入现值记作新的修订。清单、资料及语料改变可能生成新指纹，先备份并保留旧版本目录。版本间不会自动转移作者判断。

~~~text
python -B -X utf8 ew_ledger.py ../case/paper.json --item S1 --share
python -B -X utf8 ew_notes.py ../case/paper.json --since 0
python -B -X utf8 ew_notes.py ../case/paper.json --item S1 --history
python -B -X utf8 ew_notes.py ../case/paper.json --role 一作 --format notes
python -B -X utf8 -m unittest discover -v
~~~

读台账无需开服务。查作者意见需要已创建的同版库，`--check` 不建库。单句查询带该句关联的段落和证据记录。AI 只能通过命令行留下独立建议，首次写入和后续修订的用法见 [AI 指南](AI_GUIDE.md)。工具不会主动把修改发送给其他人。

## 旧版单文件查看器

旧版可在没有本机服务时打开，记录独立保存在浏览器。需要本机协作时使用上面的入口。

在代码目录外编写 paper.json。id 用稳定的大写编号，资料链接用 file URI 或 HTTPS。

~~~json
{
  "name": "Demo · r2",
  "items": [
    {
      "id": "S001",
      "loc": "p.1 L2–4",
      "en": "The mean fell by two points.",
      "zh": "均值下降两点。",
      "priority": true,
      "hint": "核对基线和区间。",
      "link": "file:///C:/Example/paper.pdf#page=1",
      "sources": [
        {"label":"Table 2","link":"file:///C:/Example/source.pdf#page=5"}
      ]
    }
  ]
}
~~~

~~~text
python -B weave.py ../paper.json ../review.html
python -B test_weave.py
~~~

用浏览器打开输出，输入编号或搜索文本。审查者独立记录证据方向、强度、竞争解释和处置。机器命中不等于验证。导出 TSV 用于交接，JSON 用于恢复。角色只隔离同一浏览器的草稿，不能认证身份。版本或来源列表改动会更换草稿键，更新前先备份并另取输出名。

若两个版本的编号稳定，在顶层加入 "compare": "older.json"。仅显示同编号英文词差异。遇到重排、拆句、合句，先人工确认对应关系。不要按新旧序号强配。

## 页面检索

私有目录准备 pages.jsonl。逐行写入一页，按版本和页码排序。docid 应区分不同版本。link 带页码，body 保存本页提取文本，图表和公式回原页核对。

~~~json
{"docid":"demo-v1","position":"p.1","title":"Demo","link":"file:///C:/Example/paper.pdf#page=1","body":"Example text. The reported loss was 0.456."}
~~~

~~~text
python -B find_pages.py ../pages.jsonl "0.456" --doc demo-v1
~~~

独立命令行用临时 SQLite FTS5 按任一检索词找候选，最多返回五页。审阅台对小数、百分比和中日韩文本另作处理，两边排序可能不同。核对数值请回原页。

可选命令行语义模式需要已安装的 PyTorch、Transformers、NumPy 和本地 Qwen3-Embedding-0.6B safetensors，不会自动下载。编码时传入整份语料。向量缓存检查语料分组签名，未记录模型指纹。即使向量维度相同，更换模型、分词器或语料后也要换独立向量目录。实测环境为 PyTorch 2.12 开发版、Transformers 5.14.1 和 CUDA 12.8。

~~~text
python -B find_pages.py ../pages.jsonl --encode --model ../model --vectors ../vectors
python -B find_pages.py ../pages.jsonl "Which method reduced loss?" --model ../model --vectors ../vectors
~~~

语义匹配按页内片段的最高分排页，再与关键词结果按名次融合。只输出候选页和前后页链接。没有命中不能排除反证。只在本机可信的数据和模型上运行。

## 许可

[组织公开治理说明](https://github.com/CUMT-Alethic-Insight-Lab/governance-public/blob/94ed3fddd77527c6e4726b1707e2756ee5f89046/README.md#L25-L31)列出的默认约定为代码 MIT、文档和教程 CC BY 4.0、资源清单 CC0。本仓库目前没有独立的 `LICENSE`。代码、文档及演示材料各自适用的许可范围仍待权利人确认。稿件、文献和模型适用各自的授权条款。
