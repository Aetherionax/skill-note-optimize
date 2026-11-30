---
name: note-audit
description: 审核并重构任意方向的学习笔记，使其达到"零基础读者读一块会一块、通读能上手用"的成品标准。当用户给出一份学习笔记（md/docx/pptx/pdf/纯文本/多文件目录）并要求评估内容是否完善、是否符合就业与实操要求、检查知识点遗漏与错误、核对图文是否一致、优化图片与排版、重排大纲顺序时使用。也用于对一个已有笔记做发布前体检。
whenToUse: 用户提供学习笔记并希望"审核/完善/重构/优化/纠错/检查图文/按零基础重写"；或需要对一份笔记做发布门禁与质量报告。
---

# 学习笔记审核与重构

把笔记看成"给陌生读者用的教材"，而不是"作者的备忘"。判定标准只有一条：
**零基础读者读完一个单元能否独立完成该单元描述的事，并说清它是什么、为什么需要。**

## 铁律

1. **原文零改动**。先 `cp -a` 到 `original/` 并记 sha256；所有产物写新目录。用户没要求就地改，就不要动原文件。
2. **不让全文进上下文**。先索引，再逐单元审计。任何"把整份笔记读一遍"的做法都是错的。
3. **每条缺陷必须带原文引用与可执行改法**。"建议补充详细内容"这种输出视为失败。
4. **事实判断不靠记忆**。命令、API、版本行为一律走官方文档核对；核不到就标 `unverifiable`。
5. **图先做确定性检测，再谈语义**。分辨率/空白/重复/缺 caption 这类问题不需要看图就能定。
6. **不合格不放行**。校验器 P0>0 或小白测试不通过时，报告写"阻断"，不要粉饰。

## 流程

### 阶段 0：接手

> **命令怎么调**：本节所有命令用工具包启动器 `note-kit`。它自动定位工具包与 Python，
> 可以在任意目录执行。若 `note-kit` 不在 PATH 里，用绝对路径调用：
> `<KIT>/tools/note-kit`（`<KIT>` = 本工具包根目录，即含 `tools/` 的那一层）
> 先确认环境：`note-kit where`（会检查 Pillow / python-docx / Chrome）。
> 也可以把 `<KIT>/tools` 加入 PATH，之后直接用 `note-kit`。

```bash
cp -a <原文> original/ && (cd original && find . -type f -exec shasum -a 256 {} \; > ../original.sha256)
```

读一遍**大纲**（不是正文）确认：方向、读者、篇幅量级。把这三项写进 `work/profile.json`：

```json
{"title": "...", "audience": "零基础", "domain": "programming",
 "output_formats": ["md"], "toc": true}
```

领域未知时问一次，之后不再打断。

### 阶段 1：索引（不调用模型）

```bash
note-kit extract <原文> -o work
note-kit chunk work --max-chars 3000 --concurrency 8
```

产出 `work/outline.json`、`work/chunk_plan.json`、`work/slices/<unit_id>.md`。
此刻**只读 outline.json**（每单元一行摘要），不要读 slices。

检查 `work/intake.json` 的 `limitations`：PDF 内嵌图、远程图、缺失图都会在这里明说，
这些限制必须原样进报告，不能当作"没问题"。

### 阶段 2：大纲审计（单代理，只见大纲）

读 `work/outline.json` + `rubric/domains/<domain>.md`，输出 `work/outline_report.json`：

```json
{"target": [{"unit_id":"u-01-03","level":2,"title":"基本操作","action":"move","after":"u-01-02"}],
 "gaps": [{"should_add":"冲突处理","after":"u-01-05","why":"..."}],
 "title_fixes": [{"unit_id":"u-01","old":"🚀 Git 学习笔记 ⭐⭐⭐","new":"Git 使用笔记"}],
 "dependency_violations": [{"before":"u-01-01","after":"u-01-03","why":"先讲分支后讲提交"}]}
```

判据（缺一即缺陷）：
- 是否按 **为什么需要 → 是什么 → 装环境 → 最小可用 → 日常操作 → 组合进阶 → 异常回滚** 递进
- 前置依赖是否倒置（先讲 A 但 A 依赖 B）
- 标题：≤24 字、名词短语、无 emoji/★/‖、无句末标点、编号连续
- 跨单元重复与口径冲突（同一概念两个名字）
- 对基线清单的整块缺失

### 阶段 3：分片深度审计（扇出）

每个单元一个子代理，**只给它自己的切片**。用 `workflow` 批量跑：

```js
const plan = args.plan;
return await pipeline(plan.waves.flat(), async (uid, item, i) => {
  const r = await agent(unitPrompt(uid), { schema: unitReportSchema,
                                           label: uid, phase: "unit-audit" });
  return { unit_id: uid, report: r };
});
```

子代理提示词见 `prompts/02-unit-audit.md`，输出必须符合该文件的 JSON schema。
并发 8，单单元失败不阻塞其他单元。

只对 `claims[].type == "version-sensitive"` 的断言做事实复核（`web_fetch` 官方文档），
其余断言用 rubric 判断即可。

### 阶段 4：图片

```bash
note-kit figures work --verbose
```

先看确定性结论，再决定要不要看图：
- `keep` → 不动
- `relabel` → 补 caption/alt/引导语
- `rebuild-code` → 写 HTML 重画（默认手段）
- `manual-review` → 这时才 `read_image` 看图做语义判断
- `drop` → 与内容无关，删

重画：

```bash
# 1. 在 work/html/ 写 fig-xxx.html，外链 ../themes/base.css + 对应 archetype
# 2. 渲染（自适应高度、2x）
note-kit render work/html/fig-xxx.html -o work/figures
# 3. 门禁：clipped=false, blank=false, text_overflow=false
```

媒介选择表：

| 信息类型 | 用什么 | 不要用 |
|---|---|---|
| 组成/层级/包含关系 | concept.css（stack / parts） | 长段文字 |
| 有先后的步骤、数据流 | flow.css（flow-h / flow-v） | 并列卡片 |
| 方案取舍、命令对比、改前改后 | compare.css（cmp / beforeafter） | 两张独立图 |
| 参数、排错对照 | 表格 | 图 |
| 命令与输出 | 代码块 | 截图 |
| 纯概念 | 文字 + 类比 | 装饰性配图 |

### 阶段 5：重写与装配

按 `templates/unit-template.md` 逐单元产出 `work/rewrite/<unit_id>.md`。

**骨架随体量走，不要每个单元套同一套小标题**：

| 单元体量 | 写什么 |
|---|---|
| < 400 字 | 定义 + 边界 + 一个例子，**不设小标题** |
| 400–1200 字 | 定义 / 怎么做（含预期输出）/ 常见坑 |
| > 1200 字 | 才值得分节展开 |

自测只在**章节末尾**出现一次，不要每小节三道题。

**绝对不要写进正文**（`validate.py` 的 N 组规则会判 P1）：

- `> 面向：零基础读者｜方向：programming` — 读者知道自己是谁
- `**约定一/二/三**` 这类全局约定 — 在首次出现处一行注释即可
- `本文/本笔记将带你…` — 自我介绍
- `## 0. 阅读路线` 整章 — 目录已经干过这件事
- `下面我们来看…` — 说话式过渡
- 每节固定加 `> 一句话：` 前缀 — 结论直接写成正文第一句

自检口径：**把这句话删掉，读者会不会少学到东西？** 不会 → 删。

```bash
note-kit assemble work -o notes-v2 --pdf
note-kit validate notes-v2/notes.md --strict -o notes-v2/validate.json
```

### 阶段 6：小白测试

起**全新子代理**（没有任何领域上下文），只给成品单元，要求：
① 答单元自测三题　② 复述操作步骤　③ 指出没看懂的地方。

不通过 → 退回阶段 5 重写该单元，最多 2 轮，仍不过则在报告标 `fail` 并说明卡点。
测试用 `prompts/04-novice-test.md`。

### 阶段 7：报告

按 `templates/audit-report-template.md` 填 `notes-v2/audit-report.md`。
数字全部来自工具有输出，不手填。

## 通过标准

| 项 | 阈值 |
|---|---|
| 十维评分 | 每维 ≥2 |
| P0 缺陷 | 0 |
| 图 | 100% 有 caption+alt；0 个失效引用；门禁全绿 |
| 大纲 | 0 处前置倒置；0 处标题规范违规；编号连续 |
| 校验器 | `validate.py --strict` P0=P1=0 |
| 小白测试 | ≥85% 单元 pass |

## 规模参考

| 笔记规模 | 单元数 | 波次 | 建议 |
|---|---|---|---|
| <2 万字 | <15 | 1–2 | 直接全量扇出 |
| 2–10 万字 | 15–60 | 2–8 | 全量扇出，并发 8 |
| >10 万字 | >60 | >8 | 先抽 10% 校准评分口径，再全量 |
| >50 万字 | >300 | — | 分册：按一级章节切分成多个独立作业 |

## 反模式（出现即返工）

- 把全文读进上下文再"通读评估"
- 缺陷写成"建议优化""可以更详细"
- 用 `git checkout` 这类过时写法不标注
- 危险命令（`reset --hard`、`push -f`、`clean -fd`）不标后果
- 用截图承载命令
- 图无 caption、正文不引用图
- 标题带 emoji、★、"！！"
- 为凑格式把短单元灌水到 3000 字
