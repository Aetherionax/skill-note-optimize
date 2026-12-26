# 修复协议（bounded repair）

对应 ppt-master 的 "error block / warning pass / no auto-fix" 与 archify 的 "non-zero exit is
never success + bounded repair"。

## 规则

1. **非零退出永远不是成功。** 不要绕开，不要用“已经尽力”代替通过。
2. **读诊断三件套**：`rule`（规则 ID）、`where`（行号或单元）、`fix`（可执行改法）。
3. **改 owning layer**：正文/图片问题 → 改写稿或图；顺序/缺失问题 → 大纲；
   反复出现同类 warning → 改 prompt/模板，不是改 check 的阈值。
4. **每轮只修一类根因**；改完重跑 `validate`（并重跑 `gate`）。不要盲改多个层。
5. **最多 2 轮**；图片 3 轮。到上限就停，把未解决的 issue 写进 `templates/audit-report-template.md`，
   不要删内容换绿灯。
6. **记录回执**：在报告或 `work/repair.json` 写下每轮挑的 rule、改了什么、before/after sha。

## repair.json 形状

```json
{"schema_version": 1, "round": 1, "gate": "validate", "exit": 1,
 "failures": [{"rule": "R-UNSAFE-CLAIM", "where": "u-01-02:31", "fix": "…"}],
 "action": "rewrote unit u-01-02", "before_sha256": "…", "after_sha256": "…",
 "next": "note-kit validate notes-v2/notes.md -o notes-v2/validate.json"}
```

## 反面清单（错在哪里）

- 为过门禁删掉有意的重复、限定或版本注释。
- 改 checker 的 severity 来“消灭” warning。
- 在没有改任何内容的情况下重跑，期望结果变化。
- 把 P3 当作必须大改；口味类规则（`N-*` 大多是 P3）不阻断，按 `rubric/gate.md` 复核即可。
