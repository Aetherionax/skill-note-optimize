# 审计报告模板（audit-report）

> 输出到 `notes-v2/audit-report.md`。数字必须来自工具输出，不允许手填估算值。

# 《{{title}}》审计报告

生成时间：{{timestamp}}　|　源文件：{{source_files}}　|　方向：{{domain}}　|　目标读者：{{audience}}

## 1. 总览

| 项 | 数值 |
|---|---|
| 原单元数 / 成品单元数 | {{n_src}} / {{n_out}} |
| 原字符数 / 成品字符数 | {{chars_src}} / {{chars_out}} |
| 图片数（原 / 保留 / 重构 / 删除） | {{f_src}} / {{f_keep}} / {{f_rebuild}} / {{f_drop}} |
| 缺陷：P0 / P1 / P2 | {{p0}} / {{p1}} / {{p2}} |
| 已修复 / 剩余 | {{fixed}} / {{remain}} |
| 校验器结果（validate.py） | P0={{v0}} P1={{v1}} P2={{v2}} |
| 小白测试通过率 | {{novice_pass}}% |

**结论**：{{verdict_line}}（合格 / 需修订 / 阻断）

## 2. 大纲重构对照

| 原位置 | 原标题 | 动作 | 新位置 | 新标题 | 理由 |
|---|---|---|---|---|---|
| 二 | 分支管理 | 后移 | 四 | 分支与合并 | 原第二节讲分支但未讲 commit，前置缺失 |
| 三 | 基本操作 | 前移 | 二 | 基本操作 | 先能提交，才谈分支 |
| — | — | 新增 | 五 | 冲突处理 | 原文完全缺失，属高频必用 |

动作取值：`keep` / `move` / `merge` / `split` / `add` / `delete` / `rename`

## 3. 改动台账（按动作汇总）

不再逐单元打分。这里按**四个改写动作**汇总做了什么，作者可逐条核对。

| 动作 | 涉及单元 | 典型改动 |
|---|---|---|
| 重排 | {{reorder_units}} | 结论前置 N 处；指路补充 N 处 |
| 重写 | {{rewrite_units}} | 长句拆分 N 处；术语补解释 N 处；删铺垫 N 处 |
| 删减 | {{trim_units}} | 元信息 N 处；同义反复 N 处；自我重复 N 处 |
| 补齐 | {{complete_units}} | 预期输出 N 处；报错表 N 处；自测答案 N 处 |

字数变化：{{chars_src}} → {{chars_out}}（{{chars_delta}}）

> 字数不是目标。结论前置会让字数增加，删冗余会让字数减少；
> 两者抵消后略降说明真的删干净了，大幅下降要检查有没有误删信息。

## 4. 缺陷台账

| ID | 等级 | 维度 | 位置 | 问题（含原文引用） | 改法 | 状态 |
|---|---|---|---|---|---|---|
| D-001 | P0 | correctness | u-01-03-03 | "`git reset --hard` 回滚…非常安全方便" —— 该命令丢弃未提交改动且不可恢复 | 改为先讲 `git restore` / `git reset --soft`，hard 单独列为危险操作并给后果 | 已修复 |
| D-002 | P1 | progressive | 全局 | 章节顺序为 二、分支 → 一、Git 是什么 → 三、基本操作 | 按 why→what→install→basic→remote→branch 重排 | 已修复 |

## 5. 事实性复核

| 断言 | 类型 | 复核结果 | 依据 |
|---|---|---|---|
| `git checkout <branch>` 切分支 | version-sensitive | 仍可用但不推荐 | Git 官方文档建议用 `git switch`（https://git-scm.com/docs/git-switch） |
| `git reset --hard` 安全 | stable | **错误** | 手册明确丢弃工作区改动 |

复核结果取值：`confirmed` / `outdated` / `wrong` / `unverifiable`

`unverifiable` 必须写明原因（离线、无权威来源、版本待定）。

## 6. 图文对照

| fig_id | 所属单元 | 问题 | 处置 | 新文件 |
|---|---|---|---|---|
| fig-0001 | u-01-02 | 内容为"前端-网关-后端-数据库"通用架构图，与 Git 无关；无 caption | 删除，改为"Git 三层结构"图 | figures/fig-git-layers.png |
| fig-0003 | u-01-04 | 宽 260px 严重模糊；与 fig-0004 完全重复 | HTML 重绘 | figures/fig-staging.png |
| fig-0005 | u-01-06 | 终端截图，命令不可复制 | 改为代码块 | —（替换为 ```bash 块） |

每张重构图必须附：源 HTML 路径 + 渲染参数 + 门禁结果（clipped/blank/overflow）。

## 7. 覆盖矩阵

| 基线项 | 状态 | 位置 |
|---|---|---|
| P2.4 版本控制本地流程 | covered | 二章 |
| P2.5 远程协作 | partial | 五章，缺冲突解决 |
| P3.2 测试 | missing | 建议补"给脚本写第一个测试" |

状态：`covered` / `partial` / `missing`

## 8. 小白测试记录

| unit_id | 读者水平 | Q1 | Q2 | Q3 | 复述操作 | 卡点 | 结论 |
|---|---|---|---|---|---|---|---|
| u-02-01 | 零基础 | ✓ | ✓ | ✓ | ✓ | 无 | pass |
| u-03-01 | 零基础 | ✓ | ✗ | ✓ | 部分 | 不知道 `-m` 是什么 | fail → 重写 |

## 9. 剩余风险与未验证项

- {{risk_1}}
- {{risk_2}}

未验证项必须列全：PDF 内嵌图未提取、外链未联网核对、图生成为回退方案等。

## 10. 复现命令

```bash
python3 tools/extract.py <源> -o work
python3 tools/chunk.py work --max-chars 3000
python3 tools/figure_metrics.py work --verbose
python3 tools/render_figure.py work/html -o figures
python3 tools/validate.py notes-v2/notes.md --strict
python3 tools/assemble.py work -o notes-v2 --pdf
```
