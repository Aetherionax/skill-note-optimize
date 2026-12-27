# 规则所有权与加载集（Ownership）

> 上面一条规则只能有一个 owner。其它文件需要它时，引用 owner 的文件与章节，不做近义复述。
> 这条规则来自 ppt-master 的 `prompt-layers.md` / `ownership.md`，我们用它来防止 5 个旧 Skill 的规则漂移。

## 1. 唯一 owner 表

| 规则/标准 | 唯一 owner | 其它文件怎么做 |
|---|---|---|
| 验收任务、严重度 P0–P3、七条每次修改都检查、自测与读者反馈 | `rubric/gate.md` | 只引用，不复述 |
| 领域基线（programming / planning / career / general） | `rubric/domains/<domain>.md` | 按需读取 |
| 路由、加载顺序、阶段门禁、命令顺序 | `SKILL.md` | README 指向它 |
| 定位、深度轴、非目标、准入 5 问 | `POSITIONING.md` | 其它地方引用 |
| 输入格式、提取限制、切分规则 | `references/intake.md` | SKILL 路由后加载 |
| 读者测试与交付检查 | `references/verify.md`、`prompts/04-novice-test.md` | 各自职责见下 |
| 零基础逐页可读性审查与目标任务测试的流程 | `prompts/04-novice-test.md` | `gate.md`/`verify.md` 只写顺序与阻断条件，报告模板只给记录字段，不复述登记表 |
| 图文审核、媒介选择、重画 HTML | `references/figure.md`、`prompts/03-figure-review.md` | 规则阈值在 figure.md |
| 改写方法与示例 | `templates/rewrite-playbook.md`、`templates/unit-template.md` | 示例只做示例 |
| 每一步的输入/输出 JSON 契约 | `prompts/0X-*.md` + `schemas/*.json` | 各自步骤加载 | 
| 确定性检查 | `tools/validate.py`（规则 ID） | prompt 只写修法，不重述规则 |
| 证据账本 | `schemas/unit-report.schema.json` + `tools/reports.py` | prompt 02 指向它 |
| 工具源码内部细节、CLI 参数 | `tools/*.py --help` / 代码注释 | 不复制进 prompt |
| 理由、设计取舍（不用于运行时判断） | `docs/` | 不属于提示词 load set |

## 2. 加载集（load sets）

按需加载，不要把全部读进上下文。

| load set | 文件 | 什么时候加载 |
|---|---|---|
| boot | `SKILL.md`、`rubric/gate.md` | 每次开始 |
| audit | `references/audit.md`、`references/rubric.md` | 走 audit / full 路线 |
| intake | `references/intake.md` | 长文、多文件、HTML/DOCX/PPTX/PDF/图片 |
| figure | `references/figure.md`、`prompts/03-figure-review.md` | 有图时 |
| verify | `references/verify.md`、`prompts/04-novice-test.md` | 验收 |
| prompt-01 | `prompts/01-outline-audit.md` | 大纲审核 |
| prompt-02 | `prompts/02-unit-rewrite.md` | 单元改写 |
| prompt-00 | `prompts/00-all-in-one.md` | 单窗口直接使用（不需要安装的路径） |
| examples | `templates/<...>.md` | 需要示例时 |

`docs/prompt-budget.json` 给每个 prompt 文件设估算 token 预算，**超过就失败**（`note-kit audit`）。预算不是目标字数，是防止无意识膨胀的天花板；超了就该拆文件或移出 prompt 层。

## 3. 三层内容（什么可以写进 prompt）

| 层 | 例子 | 放哪 |
|---|---|---|
| **Craft** 判断 | 怎样判断读者起点、怎样选择媒介 | references / prompts 的“判断”段 |
| **Contract** 最小形状 | `unit-report.json` 字段、`validate` 报告字段 | schemas、prompt 的 JSON 示例 |
| **Procedure** 步骤 | 先 extract 再 chunk；运行 `note-kit gate` | SKILL.md 与 prompts |
| **Tool documentation** | 参数细节、内部规则 | `tools/*.py --help`、代码注释，不进 prompt |

**强度只有三档**：`硬门禁`（客观失败、可检查，例如 `R-UNSAFE-CLAIM` 的 P1 阻断）、
`默认建议`（可覆盖）、`参考`（口味，永不阻断）。
没有客观失败判据的话，不要写成「必须」；`--strict` 下 P2 失败的那些味道类规则（N-*）只说明“复核”，
不要为了消灭提示而改坏内容。

## 4. 改动一个规则时

1. 在 owner 文件改。
2. `grep` 全仓库找近义复述——有就改成指针。
3. 跑 `note-kit audit`（断链/预算/重复行）。
4. 跑 `python3 -m unittest discover -s tests -v`。
5. CHANGELOG 记一条「改了什么 + 为什么」。

相关：[POSITIONING.md](../POSITIONING.md) · [README](../README.md) · [prompt-budget.json](prompt-budget.json)
