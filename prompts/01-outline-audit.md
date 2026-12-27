# 大纲审核

输入 `{{PROFILE}}`、`{{CHUNK_PLAN}}`、`{{OUTLINE_JSON}}` 和可选的 `{{DOMAIN_RUBRIC}}`。依据 rubric/gate.md 按任务审查。

1. 用切片计划中的 ID 建立完整清单，包括 split_from 的续片。摘要只用于定位，怀疑重复、遗漏或矛盾时回读正文。没有正文时列待核实。
2. 教程检查前置依赖，速查检查索引词，排错按症状分支，复盘保留时间线。混合文档允许各章顺序不同。领域清单仅检查范围内目标。
3. 仅在有证据时调整。保留可检索的问题标题、参数和错误码。改标题层级或编号后检查：父章节号与 x.1 子节号一致；有编号子节的章，首个编号子节前的主要操作步骤不能留成无编号正文；同步目录和跨章引用。默认不删节，明确允许删除时说明去向与理由。

输出一个 JSON 到 work/outline_report.json。target 数组顺序就是成品顺序，每个原 ID 恰好出现一次，删除也显式列入。新增用唯一 ID、action=add、对应 gaps 原因和独立改写稿。以下仅演示一份两个单元的完整计划。

```json
{"target":[
  {"unit_id":"u-01","level":1,"title":"Git 速查","action":"keep"},
  {"unit_id":"u-01-01","level":2,"title":"查看暂存内容","action":"rename"}
],"gaps":[],"dependency_violations":[],"unverified":[]}
```
