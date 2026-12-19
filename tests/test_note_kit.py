"""Exercise the public launcher on isolated files, without a model or network."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "tools/note-kit"
FIXTURE = ROOT / "fixtures/git-notes-broken/notes.md"


class NoteKitTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def command(self, *args, status=0):
        result = subprocess.run([KIT, *args], cwd=self.base, text=True, capture_output=True)
        self.assertEqual(result.returncode, status, result.stderr + result.stdout)
        return result.stdout + result.stderr

    def write(self, name, text):
        (self.base / name).write_text(text, encoding="utf-8")

    def read(self, name):
        return (self.base / name).read_text(encoding="utf-8")

    def validate(self, md, status=0, strict=False):
        self.write("source.md", md)
        flags = ["--strict"] if strict else []
        self.command("validate", "source.md", "-o", "report.json", *flags, status=status)
        return json.loads(self.read("report.json"))["by_rule"]

    def plan(self, md, profile=None, flags=()):
        self.write("source.md", md)
        self.command("extract", "source.md", "-o", "work")
        if profile:
            self.write("work/profile.json", json.dumps(profile))
        self.command("chunk", "work", *flags)
        return json.loads(self.read("work/chunk_plan.json"))["units"]

    def test_reference_and_retrospective(self):
        md = ("# 我为什么保留 v2.1 版本？\n命令与输出基于 Git 2.40\n"
              "建议先读版本约定。\n## C++ 速查\n|名称|命令|\n|---|---|\n|版本|`git version`|\n"
              "## 示例\n```python\n" + "print(42)\n" * 45 + "```\n")
        self.assertEqual(self.validate(md, strict=True), {"C-CODE-LONG": 1})

    def test_optional_exercise_and_strict(self):
        md = "# 原理\n## 自测\n如何验证？\n"
        self.assertIn("N-SELFTEST-NO-ANSWER", self.validate(md))
        self.validate(md, 1, True)
        for key in ("验收标准：结果一致", "## 参考答案\n结果一致",
                    "<details>\n<summary>答案</summary>\n结果一致\n</details>"):
            self.validate(md + key, strict=True)

    def test_fenced_examples_and_unclosed_block(self):
        md = "# 示例\n~~~~md\n## 练习\n[示例](missing.md)\n```\n~~~~\n"
        self.validate(md, strict=True)
        self.assertIn("C-UNCLOSED", self.validate(md.rstrip("~\n"), 1))

    def test_risk_and_counterexample(self):
        md = "# 恢复\n`git reset --hard HEAD~1` 非常安全。"
        self.assertIn("R-UNSAFE-CLAIM", self.validate(md, 1))
        self.validate(md.replace("非常安全", "并不安全，会丢失改动"), strict=True)

    def test_integrity(self):
        for md, rule in [("# 标题", "S-EMPTY"), ("# A\n![图](lost.png)", "F-MISSING"),
                         ("# A\n[链接](lost.md)", "L-BROKEN"),
                         ("# A\n正文\n## B", "S-EMPTY-SECTION"),
                         ("# A\n- [目录](#gone)", "X-TOC-BROKEN")]:
            with self.subTest(rule=rule):
                self.assertIn(rule, self.validate(md, 1))
        self.validate("# A\n## B\n### C\n正文", strict=True)
        self.validate("`git status`", strict=True)
        self.validate("# 示例\n`![示例](lost.png)` 与 `[说明](lost.md)`", strict=True)

    def test_profile_and_roundtrip(self):
        md = "# 开发笔记\n## C++ 与 C#\n版本 2.4\n## --dry-run 有什么用？\n我先试运行。\n"
        units = self.plan(md, {"type": "mixed", "unit_types": {"u-01-01": "reference"}})
        self.assertEqual([u["note_type"] for u in units], ["mixed", "reference", "mixed"])
        self.command("assemble", "work")
        doc = self.read("notes-v2/notes.md")
        for line in md.splitlines():
            self.assertIn(line, doc)
        self.command("validate", "notes-v2/notes.md", "--strict")

    def test_no_heading(self):
        self.plan("```bash\ngit status\n```\n", flags=("--type", "reference"))
        self.command("assemble", "work")
        self.assertIn("git status", self.read("notes-v2/notes.md"))

    def test_outline_must_account_for_sources(self):
        units = self.plan("# 标题\n## 环境\n版本 2.4")
        for target in (units[:1], units + units[:1], units + [{"unit_id": "new", "action": "add"}]):
            self.write("work/outline_report.json", json.dumps({"target": target}))
            self.command("assemble", "work", status=2)
        self.assertFalse((self.base / "notes-v2/notes.md").exists())

    def test_rewrite_keeps_subheading(self):
        self.plan("# 标题\n## 环境\n旧环境")
        (self.base / "work/rewrite").mkdir()
        self.write("work/rewrite/u-01-01.md", "## 环境\n### 版本\nPython 3.11")
        self.command("assemble", "work")
        self.assertIn("### 版本", self.read("notes-v2/notes.md"))

    def test_broken_fixture(self):
        self.command("extract", FIXTURE, "-o", "work")
        self.command("chunk", "work")
        self.command("figures", "work")
        self.command("assemble", "work")
        self.assertIn("图 3-1 回滚流程", self.read("notes-v2/notes.md"))
        report = self.command("validate", "notes-v2/notes.md", status=1)
        self.assertIn("R-UNSAFE-CLAIM", report)
        self.assertNotIn("F-MISSING", report)

    def test_long_section_reassembled_once(self):
        units = self.plan("# A\n## 记录\n" + ("这里保留第一次观察的日志。\n\n" * 10),
                          flags=("--max-chars", "32"))
        self.assertGreater(len(units), 2)
        self.command("assemble", "work")
        md = self.read("notes-v2/notes.md")
        self.assertEqual(md.count("## 记录"), 1)
        self.assertEqual(md.count("第一次观察"), 10)

    def test_multiple_files(self):
        (self.base / "input").mkdir()
        for name in ("A", "B"):
            self.write(f"input/{name}.md", f"# {name}\n## {name}记录\n1. 观察\n2. 核对\n")
        self.command("extract", "input", "-o", "work")
        self.command("chunk", "work")
        self.command("assemble", "work")
        md = self.read("notes-v2/notes.md")
        self.assertIn("## A\n", md)
        self.assertIn("### B记录", md)
        self.assertEqual(md.count("2. 核对"), 2)

    def test_figure_paths_and_code(self):
        self.plan("# 图片\n![远程](https://example.org/example.png)\n\n![缺图](lost.png)\n\n"
                  "```md\n![示例](img/raw.png)\n图 7-1 示例\n```")
        self.command("assemble", "work")
        md = self.read("notes-v2/notes.md")
        self.command("figures", "work", status=1)
        verdicts = json.loads(self.read("work/figure_verdicts.json"))
        self.assertEqual(verdicts["severity"]["P0"], 1)
        self.assertEqual(verdicts["figures"][0]["verdict"], "manual-review")
        self.assertIn("https://example.org/example.png", md)
        self.assertIn("![示例](img/raw.png)\n图 7-1 示例", md)
        self.assertIn("F-MISSING", self.validate(md, 1))

    def test_type_selection_and_unknown_override(self):
        self.plan("# 工作笔记\n保留现场", {"type": "mixed"})
        for kind in ("concept", "howto", "theory", "compare", "troubleshoot",
                     "reference", "project", "retrospective"):
            self.command("chunk", "work", "--type", kind)
            self.assertEqual(json.loads(self.read("work/chunk_plan.json"))["units"][0]["note_type"], kind)
        self.write("work/profile.json", '{"unit_types":{"u-99":"project"}}')
        self.command("chunk", "work", status=2)

    def test_explicit_outline_changes(self):
        units = self.plan("# 日志\n## 环境\nPython 3.11\n## 重复\n这行要移除")
        target = [dict(units[0], action="keep"), dict(units[1], action="rename", title="依赖"),
                  dict(units[2], action="delete"),
                  {"unit_id": "new", "action": "add", "title": "验证", "level": 2}]
        self.write("work/outline_report.json", json.dumps({"target": target}))
        (self.base / "work/rewrite").mkdir()
        self.write("work/rewrite/new.md", "## 验证\n核对解释器版本")
        self.command("assemble", "work")
        md = self.read("notes-v2/notes.md")
        self.assertIn("## 依赖", md)
        self.assertIn("核对解释器版本", md)
        self.assertNotIn("这行要移除", md)
