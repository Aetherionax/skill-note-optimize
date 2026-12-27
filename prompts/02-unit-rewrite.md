# 单元改写

输入 `{{PROFILE}}`、`{{UNIT}}`（含 note_type、tier、邻居摘要）、`{{SLICE}}`、`{{FIGURES}}` 及必要的关联原文。遵守 rubric/gate.md，参考 templates/rewrite-playbook.md 与 templates/unit-template.md。

1. 识别实际任务和读者起点。mixed 按本节任务选择。tier 只描述输入规模。遇到续片先连读相邻部分，不为每片加引言或练习。
2. 核对事实、环境、风险和来源。分清实测、推断与作者经验。纠错记录原文、依据和新写法。证据不足放入 unverified，不猜测、不把推断写成结论。
3. 选择必要的重排、重写、删减或补充。先给结论或操作，再补必要原因和边界；能一句说清的不扩成段，步骤用列表、对照用表格；删去重复铺垫、绕口长句和编辑痕迹。卷首的“目标/目的”与“学完能做什么”只能承担一种功能：范围放读前须知，成果只列一次，不要换标题重列同一清单。保留原文的关键限制、真实问题、链接、完整示例与个人口吻，不为压缩比例删必要前置、安全边界或术语解释。短节可不改。图片占位按清单换成 Markdown 引用，保留说明。高风险操作在执行前写清影响与替代。
4. 自测按学习目标选用，题量可为零。有题时提供答案、评价标准或可到达的链接。不要强加标题数量、开头句式、类比、故障数或压缩比例。
5. 对照读者任务逐项走查，并与原稿核对有无漏项。只输出 JSON。rewritten 为含标题的完整 Markdown，去掉工具生成的切片注释。未改时返回实际原文，不写省略号。

```json
{"unit_id":"u-01-01","note_type":"reference","actions":["rewrite"],
 "fixed_errors":[{"severity":"P0","evidence":"原句","source":"官方文档 URL / 版本 / 日期",
                   "status":"verified","now":"修订后的写法"}],
 "removed":[{"what":"删了什么","why":"为什么删"}],
 "added":[{"what":"补了什么","why":"缺什么导致任务做不成"}],
 "unverified":[{"claim":"未能核实的说法","why":"为什么无法核实"}],
 "rewritten":"## 查看暂存内容\n\n`git diff --cached` 查看准备提交的差异。"}
```

**保存两份文件（必须）：**

- `work/rewrite/<unit_id>.md` ← 只放 `rewritten` 字符串（完整正文，含标题）。
- `work/report/<unit_id>.json` ← 其余字段，**证据账本**；结构见 `schemas/unit-report.schema.json` 与 `templates/unit-report-template.json`。可用 `note-kit reports work` 自检。

`fixed_errors` 每项必须含 `severity`、原句 `evidence`、依据 `source`、修订 `now` 和 `status`：
`verified`（对过来源）/ `observed`（隔离实跑看见）/ `inferred`（推断，未验证）/ `unverified`（无法核实）。
没有来源就不得写 `verified`。`removed` / `added` 用 `{what, why}` 记录实质变化与原因。
不该为了凑满字段编造证据：没有就写 `unverified`。
