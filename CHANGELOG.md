# Changelog

## Unreleased — 2026-12-27

- **修复卷首目标重复漏检**：`validate` 新增 `N-DUP-OVERVIEW`（P2），比较卷首“目标/目的”
  与“学完能做什么/读完能做什么”等清单的内容关键词，重复声明同一组目标时提示合并；不把
  “读前须知”或范围说明误判为目标重复。`rubric/gate.md`、单元改写、改写手册、读者测试、
  验证 reference 和报告模板同步要求检查卷首两套目标/成果清单。ruleset 更新为 `2026-12-27.3`。
  新增正向/反向测试。
- **修复小白读者测试缺口**：把 `prompts/04-novice-test.md` 拆成“零基础逐页可读性审查”和
  “目标任务测试”两层，明确顺序阅读、禁止用领域既有知识补全、逐项登记未解释的术语/配置键/
  领域变量名/CLI 选项/DSL 符号，区分“材料直接解释”与“凭既有知识”。命中有经验模型做对题
  不能反推可读性通过；模型模拟与真实读者反馈仍分开。
- `rubric/gate.md`、`references/verify.md`、`templates/audit-report-template.md` 与
  `SKILL.md`/README 同步：关键前置未解释可阻断核心操作时按 P1 处理，报告分列两层读者证据。
- `validate` 新增 `C-CODE-TERM-REVIEW`（P3 候选提示）：只从显式标记的
  配置/命令行代码块通用提取配置键、CLI 选项、领域变量、枚举和 `$$`/占位符，正文未出现则提示
  人工逐项确认；不硬编码 Docker，不扫描 Java/Python 等普通源码。增加跨领域 fixtures 与测试。
- 按两层读者流程与精简复核的必要内容同步更新 `docs/prompt-budget.json` 的防膨胀上限。
- 新增通用结构校验 `S-NUM-PARENT`/`S-NUM-PREAMBLE`（P2）：检查父章节号与直接子节编号是否一致，
  以及章标题到首个编号子节之间是否漏了操作步骤的编号（如“二、Docker 安装”直接接 `2.1 镜像加速`）。
- 补“简洁易懂”标准：`rubric/gate.md` 的适度项要求短段、列表/表格和同一要点只讲一次；
  `prompts/02-unit-rewrite.md`、`templates/rewrite-playbook.md` 增加精简与通俗方法；
  `prompts/04-novice-test.md`、`references/verify.md` 与报告模板要求把冗长重复和可压缩段落纳入
  可读性审查并逐条复核。ruleset 更新为 `2026-12-27.2`。
- `reports` 校验接受 `outline_report` 中显式 `action=add` 的新增单元，不再把合法新增子节的
  证据账本误报为“不在 chunk_plan 里”。
- 图示规则补“整体性、通俗性与实际例子”：状态/循环图必须是一张完整可追踪图，标题声称的
  状态/步骤要全部出现并画出主要转移；入门图先给具体主线，不把无关主题、底层阈值或术语
  堆进一张图。图检提示词、验收门槛、读者测试和报告模板同步增加检查项。
- 移除 GitHub Actions CI（删除 `.github/workflows/tests.yml`）；本项目不配置 CI/CD，
  `python3 -m unittest discover -s tests -v` 与 `./tools/note-kit audit` 仍在本地运行。

## 2.0.0 — 2026-12-26

对齐「可衡量的定位 → 类型化契约 → 硬门禁 → 带指纹的交付」这套工程纪律。

### 定位与入口
- 新增 `POSITIONING.md`：一句话北极星、深度轴、五条原则、非目标、不适用场景、新能力准入 5 问。
- 5 个并列 Skill（note-audit / note-intake / note-rubric / note-figure / note-verify）收为
  **单一入口** `SKILL.md` + `references/`；避免宿主 skill 路由竞争。
- README 重写；加入 clean 的 30 秒 demo 与 broken fixture 两个入口。

### 门禁与契约
- `validate` 报告加入 `schema_version`、`ruleset_version`、`target_sha256`、`file_sha256`、`generated_at`、`strict`。
- 新增 `note-kit gate`：验证报告属于当前 `notes.md`、ruleset 一致、manifest 指纹一致、严重度达标。
  旧报告 / 指纹不符 / 缺 manifest 都直接失败。
- `assemble` 改为**原子装配**：先写临时目录，成功后再整体换名；保留 `notes-v2.prev/`。
  manifest 加 `schema_version`、`notes_sha256`、`input_hashes`、`built_at`。
- 新增 `schema_version: 1` 到 extract / chunk / figures / render / manifest / validate 输出。

### 证据账本
- 改写现在要求 `work/report/<unit_id>.json`：`fixed_errors` 需含
  `severity / evidence / source / now / status`，其中 `status ∈ observed|verified|inferred|unverified`。
- 新增 `schemas/unit-report.schema.json`、`templates/unit-report-template.json`、
  `tools/reports.py`（`note-kit reports work [--strict]`）。
- 更新 `prompts/02-unit-rewrite.md` 的保存与自检要求。

### 提示词治理
- 新增 `docs/ownership.md`：规则 → 唯一 owner → 加载集；三层内容与强度约定。
- 新增 `tools/prompt_audit.py` 与 `docs/prompt-budget.json`：预算、断链、重复长行；
  `note-kit audit` 可在本地运行。
- 去掉 references 的非标准 frontmatter 与重复的“命令怎么调”块。

### 状态、跨平台、运维
- 新增 `note-kit status work [--out notes-v2]`：从磁盘事实推导进度，写 `work/state.json`。
- 新增 Python 启动器 `tools/note_kit.py`（Windows 可用）。
- 新增 `.claude-plugin` manifests、`CONTRIBUTING.md`、`README_EN.md`
  （曾新增 GitHub Actions CI，后已按项目决定移除）。
- 新增 clean fixture `fixtures/git-notes-clean/notes.md`（30 秒 demo 用）。
- README 的 `profile.json` 增加任务契约字段：`reader_prereq`、`task`、`success_criteria`、
  `must_keep`、`out_of_scope`。

### 测试
- 新增 `tests/test_governance.py`：指纹、过期报告、gate、原子装配、证据账本、状态、
  prompt audit、schema_version。
- 全部测试在本地通过（见 `python3 -m unittest discover -s tests -v`）。
