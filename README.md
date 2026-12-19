# skill-note-optimize

把已有笔记整理成适合目标读者使用的材料。可以只审核问题，也可以按原稿改写、检查图文并导出。笔记的用途决定改写深度。查命令时能快速定位，排错时能区分原因，学操作时能验证结果，复盘时能还原当时的决定。

**先读 [编辑与验收标准](rubric/gate.md)**。这里统一规定适用范围、风险、证据、自测和严重度。[写作示例](templates/unit-template.md) 展示同一个 Git 知识点如何分别写成速查、操作和原理说明。

## 选择入口

| 需要 | 做法 |
|---|---|
| 直接在聊天中使用 | 复制 [单窗口提示词](prompts/00-all-in-one.md)，附原文和用途 |
| 使用支持 Skills 的智能体 | 按宿主规则加载 [.agents/skills](.agents/skills)，从 note-audit 开始 |
| 检查现有 Markdown | 直接运行 `./tools/note-kit validate 文件.md` |
| 处理长文、多文件或图片 | 运行下方流程，用 AI 或人工完成内容判断和改写 |

可直接这样描述任务：

> 把这份 Git 笔记整理给已经会用终端、经常忘记参数的同事。开头保留速查表，排错章节保留原报错和失败记录。核对版本差异，说明危险操作的后果。另存 Markdown，并告诉我哪些命令实际验证过。

## 可复现的示例

在仓库根目录运行。每份输入用新的工作目录，放在输入目录之外，避免旧改写稿或图表混入。

```bash
./tools/note-kit where
./tools/note-kit extract fixtures/git-notes-broken/notes.md -o work
./tools/note-kit chunk work --type mixed
./tools/note-kit figures work --verbose
./tools/note-kit assemble work -o notes-v2
./tools/note-kit validate notes-v2/notes.md -o notes-v2/validate.json
```

**这个例子最后应返回 1**。样本故意包含把危险操作描述为非常安全的句子，应看到 `R-UNSAFE-CLAIM`。上面的命令没有改写正文。脚本负责解析、分块、图检、装配和校验，不调用大模型。要做内容修订，在装配前执行下面的编辑步骤，然后重新装配和检查。

## 按用途配置

提取后可在 `work/profile.json` 写入以下配置。先从 `work/outline.json` 确认实际单元 ID。

```json
{
  "title": "Git 工作笔记",
  "audience": "已掌握命令行基础的开发者",
  "goal": "查找命令并判断哪些改动会被提交",
  "domain": "programming",
  "type": "mixed",
  "unit_types": {"u-01-01": "reference", "u-01-03-03": "troubleshoot"},
  "toc": true
}
```

`chunk` 写入每个单元的 `note_type`，优先级从高到低为单元覆盖、`--type`、配置中的 `type`、默认 `mixed`。续片继承原单元设置，可单独覆盖。类型用于指导编辑，脚本不会自动推断读者水平。`audience`、`goal` 和 `domain` 供审核者阅读，`title` 和 `toc` 控制装配。

| 类型 | 用途 | 验收重点 |
|---|---|---|
| concept | 概念 | 定义和边界 |
| howto | 操作 | 关键步骤、可观察结果 |
| theory | 原理 | 因果关系和成立条件 |
| compare | 对比 | 按约束做选择 |
| troubleshoot | 排错 | 症状、诊断、处理与复验 |
| reference | 速查 | 可搜索、可复制 |
| project | 实战 | 可核对的完整成果 |
| retrospective | 复盘 | 当时的证据、选择和后续行动 |
| mixed | 混合 | 逐节选择任务 |

`light`、`standard`、`deep` 对应输入正文原始字符数小于 600、600 至 2000、大于 2000。它们只描述规模。`--max-chars` 是切片预算，默认 3000 汉字当量，完整代码块、表格等可超出。相邻且保留的续片会拼回原节。无需按字数拆成多章，也没有固定的 Token、练习或扩写配额。

## 编辑步骤

1. **盘点原稿。** 对照输入清单、`work/intake.json` 的限制和 `outline.json`。短笔记可通读，长材料结合相关原文核对依赖。详见 [note-intake](.agents/skills/note-intake/SKILL.md)。
2. **核对大纲。** 用 [大纲提示词](prompts/01-outline-audit.md) 审查 `chunk_plan.json` 中的全部 ID。保持原顺序时无需额外文件。改序时写 `work/outline_report.json`。删除须显式标记 `delete`，新增须提供 `add` 和对应稿件。遗漏、重复或缺稿会阻止装配。
3. **逐节编辑。** 按 [改写提示词](prompts/02-unit-rewrite.md) 和 [改写手册](templates/rewrite-playbook.md) 处理 `work/slices/`。把返回的 `rewritten` 字符串保存到 `work/rewrite/<unit_id>.md`，纠错依据另存报告。无改写稿的原单元回退到切片。保留环境、版本、经验、完整示例和必要重复。核对 [领域清单](rubric/domains) 时跳过范围外条目。
4. **复核图片。** 从 `work/figure_verdicts.json` 定位可疑图片。尺寸、深色比例和重复哈希仅用于初筛，按 [图片提示词](prompts/03-figure-review.md) 检查语义和实际清晰度。重画时运行 `./tools/note-kit themes work/themes`，在 `work/html/` 写 HTML，执行 `./tools/note-kit render work/html -o work/figures`。同名新图优先于原图，检查裁切、字体和箭头方向。
5. **装配与复核。** 运行示例最后两条命令。需要时给 assemble 加 `--pdf` 或 `--docx`。核对 `manifest.json` 与源文，查看导出效果。另行迁移相对链接的附件，复查重复标题锚点、跨节图号引用及目标阅读器的显示。
6. **验收任务。** 按 [读者测试](prompts/04-novice-test.md) 隔离答案并换例子测试。没有自测题也可以按用途验收。用 [报告模板](templates/audit-report-template.md) 记录实测、模拟和未核实项。原始报告和写作成品分开保存。

## 校验结果怎么读

| 模式 | 返回 1 的条件 |
|---|---|
| 默认 | 存在 P0 或 P1 |
| `--strict` | 存在 P0、P1 或 P2 |

P3 仅供参考，完整明细用 `-o` 写入 JSON。没有可检查文件时返回参数错误。脚本检查部分结构、本地资源、代码围栏、目录和练习核对方式。风险规则仅匹配少数 Git 命令附近的明确安全承诺，可能误报或漏报。脚本通过无法证明操作安全、外链可达、事实无误或真实读者已学会。

## 环境与支持范围

建议 Python 3.10+，可用 `NOTE_KIT_PYTHON` 指定解释器。图像度量需要 Pillow，Word 和 PowerPoint 输入分别需要 python-docx、python-pptx。HTML 出图和 PDF 导出依赖 Chrome 或 Chromium。

| 输入 | 注意事项 |
|---|---|
| Markdown、纯文本、目录 | 轻量解析。无标题材料可使用文件名作为标题。复杂嵌套、行内 HTML、特殊链接需对照原稿 |
| HTML | 核对 CSS 显示状态和图文顺序 |
| DOCX、PPTX | 重点复核文本框、脚注、批注和演讲者备注 |
| PDF | 使用 macOS PDFKit 提取文字层，内嵌图需提供原稿 |
| 纯图片 | 可做图片检查，文字内容需另行识别 |

## 开发与回归

```bash
python3 -m unittest discover -s tests -v
```

测试通过公开启动器操作临时文件，覆盖正常笔记与故意有错的样本，无需联网或调用模型。

## 许可

[MIT](LICENSE)
