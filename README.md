# skill-note-optimize

把已有学习笔记整理成**读者真的能用**的材料：只审核、按原稿改写、图文复核、装配导出与最终验收。

**一句话定位**：让读者读完之后，能在声明的条件下把这件事做成。  
深度轴是**学习有效性（读者任务完成度）**——不是字数、不是漂亮、不是覆盖率。详见 [POSITIONING.md](POSITIONING.md)。

## 30 秒上手

```bash
./tools/note-kit where
./tools/note-kit extract fixtures/git-notes-clean/notes.md -o demo-work
./tools/note-kit chunk demo-work
./tools/note-kit assemble demo-work -o demo-out
./tools/note-kit validate demo-out/notes.md -o demo-out/validate.json --strict
./tools/note-kit gate demo-out/notes.md --report demo-out/validate.json --strict
./tools/note-kit status demo-work --out demo-out
```

这条 clean 路径应当一路退出码 0。想验证门禁能抓错，再跑故意有问题的样本：

```bash
./tools/note-kit extract fixtures/git-notes-broken/notes.md -o work
./tools/note-kit chunk work
./tools/note-kit assemble work -o notes-v2
./tools/note-kit validate notes-v2/notes.md -o notes-v2/validate.json
```

**这个例子最后应返回 1**。样本故意包含把危险操作描述为非常安全的句子，应看到 `R-UNSAFE-CLAIM`。上面的命令没有改写正文；脚本负责解析、分块、图检、装配和校验，不调用大模型。要做内容修订，在装配前执行下面的编辑步骤，然后重新装配和检查。

## 从哪里开始

| 你需要 | 做法 |
|---|---|
| 在支持 Agent Skills 的宿主里使用 | 加载 [`SKILL.md`](SKILL.md)。**这是唯一入口**（旧的 note-intake / note-rubric / note-figure / note-verify 已收为它的 references） |
| 直接在聊天中使用 | 复制 [单窗口提示词](prompts/00-all-in-one.md)，附原文和用途 |
| 检查一份 Markdown | `./tools/note-kit validate 文件.md -o report.json [--strict]` |
| 看现在到哪一步 | `./tools/note-kit status work --out notes-v2`（写 `work/state.json`） |
| 看提示词是否膨胀/断链 | `./tools/note-kit audit` |

可直接这样描述任务：

> 把这份 Git 笔记整理给已经会用终端、经常忘记参数的同事。开头保留速查表，排错章节保留原报错和失败记录。核对版本差异，说明危险操作的后果。另存 Markdown，并告诉我哪些命令实际验证过。

## 一次完整的优化（8 步）

1. **盘点原稿**。`note-kit extract 原稿 -o work`；读 `work/intake.json` 的 `limitations` 与 `work/outline.json`，每条限制都要写进最终报告。长文/多文件/HTML/DOCX/PPTX/PDF/图片，再读 [`references/intake.md`](references/intake.md)。
2. **切分**。`note-kit chunk work [--type …]`；读 `chunk_plan.json`。第一次生成前可运行 `note-kit status work` 看下一步。
3. **大纲审核**。按 [大纲提示词](prompts/01-outline-audit.md) 处理 `outline_report.json`；原 ID 必须各出现一次；删除要显式 `delete`，新增要 `add` 并有独立稿。
4. **逐节改写**。按 [改写提示词](prompts/02-unit-rewrite.md) 与 [改写手册](templates/rewrite-playbook.md) 处理 `work/slices/`。每单元保存两份文件：
   - `work/rewrite/<unit_id>.md` — 成品正文
   - `work/report/<unit_id>.json` — **证据账本**（见下）
   然后运行 `note-kit reports work`。
5. **复核图片**。`note-kit figures work --verbose` → 按 [图片提示词](prompts/03-figure-review.md) 核对。重画时 `note-kit themes work/themes`，在 `work/html/` 写 HTML，再 `note-kit render work/html -o work/figures`。
6. **装配、复核**。`note-kit assemble work -o notes-v2` 原子写出 `notes.md` + `manifest.json`（含 `notes_sha256`、输入哈希），上一次成品保留为 `notes-v2.prev/`。要 PDF/DOCX 加 `--pdf` / `--docx`。
7. **校验 + 门禁**。`note-kit validate notes-v2/notes.md -o notes-v2/validate.json [--strict]` 产生带 `target_sha256` 的报告；`note-kit gate notes-v2/notes.md --report notes-v2/validate.json [--strict]` 确认它属于当前产物、未被改过。缺报告、旧报告、指纹不符 → 单独跑 validate 也不算通过。
8. **验收**。按 [`references/verify.md`](references/verify.md) 与 [读者测试](prompts/04-novice-test.md)：先让零基础读者顺序通读全文并登记未解释的术语、配置键、变量和选项，再隔离答案做任务测试；按 [报告模板](templates/audit-report-template.md) 分开记录两层证据、实测、模拟与未核实项。

> 门禁：`非零退出永远不是成功`。读 `rule / where / problem / fix` → 改对应层 → 重验；修复不超过 2 轮（图 3 轮）。没有验证过的内容写「待核实」。

## 证据账本（work/report/<unit_id>.json）

每个改写单元必须有一份，和 `work/rewrite/<unit_id>.md` 成对：

```json
{
  "schema_version": 1,
  "unit_id": "u-01-01",
  "note_type": "reference",
  "actions": ["rewrite"],
  "fixed_errors": [{
    "severity": "P0",
    "evidence": "原句",
    "source": "官方文档 URL / 版本 / 访问日期",
    "status": "verified",
    "now": "修订后的写法"
  }],
  "removed": [{"what": "删了什么", "why": "为什么删"}],
  "added": [{"what": "补了什么", "why": "缺什么导致任务做不成"}],
  "unverified": [{"claim": "未能核实的说法", "why": "为什么无法核实"}]
}
```

`status`：`verified`（对过来源）/ `observed`（隔离实跑看见）/ `inferred`（推断未验证）/ `unverified`（无法核实）。
没有来源不得写 `verified`。结构与示例：[schemas/unit-report.schema.json](schemas/unit-report.schema.json)、[templates/unit-report-template.json](templates/unit-report-template.json)。
`note-kit reports work [--strict]` 会检查字段与改写稿/报告配对。

## 按用途配置

提取后可在 `work/profile.json` 写配置（先从 `work/outline.json` 确认实际单元 ID）：

```json
{
  "title": "Git 工作笔记",
  "audience": "已掌握命令行基础的开发者",
  "reader_prereq": "会打开终端，有一个本地 Git 仓库",
  "goal": "查找命令并判断哪些改动会被提交",
  "task": "查看改动、暂存一个文件并提交，然后用日志确认",
  "success_criteria": "能说出怎样确认 notes.md 的改动是否已暂存",
  "must_keep": ["原报错文本", "版本约定", "危险操作的后果"],
  "out_of_scope": ["远程仓库部署"],
  "domain": "programming",
  "type": "mixed",
  "unit_types": {"u-01-01": "reference", "u-01-03-03": "troubleshoot"},
  "toc": true
}
```

`reader_prereq` / `task` / `success_criteria` / `must_keep` / `out_of_scope` 是**任务契约**的新字段：写给审核者和改写者看，越具体，改写的取舍越稳定。`audience`、`goal`、`domain` 也供审核者阅读；`title` 和 `toc` 控制装配。类型用于指导编辑，脚本不会自动推断读者水平。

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

`light` / `standard` / `deep` 只描述输入规模（<600 / 600–2000 / >2000 字符）。`--max-chars` 是切片预算，默认 3000 汉字当量，完整代码块、表格等可超出。相邻且保留的续片会拼回原节。无需按字数拆成多章，也没有固定的 Token、练习或扩写配额。

## 校验结果怎么读

| 模式 | 返回 1 的条件 |
|---|---|
| `validate` 默认 | 存在 P0 或 P1 |
| `validate --strict` | 存在 P0、P1 或 P2 |
| `gate`（默认） | `validate` 报告不存在 / 过期 / 指纹不符 / manifest 指纹不符 / P0–P1 > 0 |
| `gate --strict` | 在上一行基础上还要求 P2 = 0 |

`validate` 报告记 `schema_version`、`ruleset_version`、`target_sha256`、`file_sha256`、`generated_at`、`strict`、`severity`、`issues`。
`gate` 只在报告**属于当前 notes.md** 时放行。`validate` 通过无法证明操作安全、外链可达、事实无误或真实读者已学会。
`--no-fingerprint` 只用于诊断，不能用于 release。

P3 仅供参考（`N-SPEECHY-OPEN`、`N-SKELETON-UNIFORM` 等口味类规则都在 P3，不阻断）。P2 里唯一与自测相关的是 `N-SELFTEST-NO-ANSWER`（有题没答案）。按 `rubric/gate.md` 复核，保留误报记录，不要为了消灭提示而改坏内容。

`C-CODE-TERM-REVIEW` 是 P3 候选提示：只从显式标记的配置/命令行代码块（YAML、JSON、TOML、INI、Dockerfile、HCL、shell 等）提取正文未出现的键、选项、变量、枚举和 `$$`/占位符，不扫描 Java/Python 等普通源码。它不判断解释质量，需逐项人工复核；零基础逐页审查见 [读者测试流程](prompts/04-novice-test.md)。

`S-NUM-PARENT`/`S-NUM-PREAMBLE`（P2）检查父子章节编号不一致，以及章标题到首个编号子节之间是否漏了操作步骤的编号。`C-PARA-LONG`/`C-SENT-LONG`/`T-LONG` 只是篇幅线索（P3），仍需按读者测试精简冗长重复；不能把 P3 数量或门禁通过当成“已经通俗易懂”。

## 设计原则与边界

- [POSITIONING.md](POSITIONING.md)：北极星、设计原则、非目标、不适用场景、新能力准入 5 问。
- [rubric/gate.md](rubric/gate.md)：验收标准的唯一 owner。
- [docs/ownership.md](docs/ownership.md)：规则 → owner → 加载集；提示词分层与预算。
- [docs/prompt-budget.json](docs/prompt-budget.json)：预算清单；`note-kit audit` 检查断链、重复行与超预算。

**不适用于**：只要摘要、只要翻译、只要排版、没有原文依据却要“核实”、需要专业资质结论的场景。

## 环境与支持范围

建议 Python 3.10+，可用 `NOTE_KIT_PYTHON` 指定解释器。图像度量需要 Pillow；Word 和 PowerPoint 输入分别需要 python-docx、python-pptx。HTML 出图和 PDF 导出依赖 Chrome/Chromium（可用 `DSH_CHROME` 指定路径）。

| 输入 | 注意事项 |
|---|---|
| Markdown、纯文本、目录 | 轻量解析；无标题材料用文件名作标题；复杂嵌套、行内 HTML 需对照原稿 |
| HTML | 核对 CSS 显示状态和图文顺序 |
| DOCX、PPTX | 重点复核文本框、脚注、批注和演讲者备注 |
| PDF | 用 macOS PDFKit 提取文字层；内嵌图需提供原稿 |
| 纯图片 | 可做图片检查；文字内容需另行识别 |

Windows：`tools/note-kit` 是 bash 启动器；Windows 可用 `python tools/note_kit.py <子命令>`（见 [tools/note_kit.py](tools/note_kit.py)）。

## 仓库结构

```
SKILL.md（含 references/）    唯一入口
prompts/                       每一步的输入/输出契约
rubric/                        统一验收标准 + 领域基线
templates/                     示例、主题、改写手册
tools/                         extract / chunk / figures / render / assemble / validate / gate / status / reports / audit
schemas/                       证据账本的 JSON Schema
docs/                          ownership、提示词预算、设计说明
fixtures/                      干净 demo + 故意有错的 fixture
tests/                         单元测试
```

## 开发与回归

```bash
python3 -m unittest discover -s tests -v
./tools/note-kit audit
```

本项目不配置 CI/CD；请本地运行以上命令验证。

## 版本

2.0.0（2026-12-26）。变更见 [CHANGELOG.md](CHANGELOG.md)。许可：[MIT](LICENSE)。
