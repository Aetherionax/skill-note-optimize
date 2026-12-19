---
name: note-verify
description: 校验成品笔记的完整性、链接、图片与代码，按读者任务验收，记录实测、模拟阅读和未核实范围。
---

# 交付检查

1. 按工具包 `rubric/gate.md` 确定读者任务。对比原始文件、intake.json、chunk_plan.json、目标大纲和 manifest.json。每个删改都可追溯。检查续片、代码、图注、附件和原始报错，特别注意格式转换丢失的信息。
2. 运行 `tools/note-kit validate notes-v2/notes.md -o notes-v2/validate.json`。默认 P0/P1 失败，--strict 加查 P2，P3 仅供参考。校验失败先看规则、行号、原句。保留误报证据，不为消除提示而删去必要条件。
3. 对关键命令核实原始资料。在隔离环境实跑可安全运行的示例，记录环境、输入和观察结果。不能运行时说明原因，检查风险边界，不捏造输出。脚本不会验证外链可达性、技术正确性和图片语义。
4. 按 `prompts/04-novice-test.md` 做任务抽查。先隔离答案。没有题目时按用途设计独立任务。模型模拟与真实反馈分开记录。
5. 修订后回归失败项、相邻受影响章节、目录和导出物。按 `templates/audit-report-template.md` 报告范围、证据及未验证项。
