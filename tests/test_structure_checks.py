"""Structural checks for chapter/subsection numbering."""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "tools/note-kit"


class StructureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def validate(self, md, status=0, strict=False):
        (self.base / "source.md").write_text(md, encoding="utf-8")
        flags = ["--strict"] if strict else []
        r = subprocess.run(
            [str(KIT), "validate", "source.md", "-o", "report.json", *flags],
            cwd=self.base, text=True, capture_output=True,
        )
        self.assertEqual(r.returncode, status, r.stderr + r.stdout)
        return json.loads((self.base / "report.json").read_text(encoding="utf-8"))

    def test_steps_before_first_numbered_subsection_are_flagged(self):
        md = (
            "# 安装说明\n\n"
            "## 二、安装\n\n"
            "按下面的步骤操作：\n\n"
            "1. 第一步。\n\n   ```bash\n   echo step1\n   ```\n\n"
            "2. 第二步。\n\n   ```bash\n   echo step2\n   ```\n\n"
            "### 2.1 镜像加速\n\n"
            "这是镜像设置说明。\n"
        )
        report = self.validate(md, 1, True)
        self.assertIn("S-NUM-PREAMBLE", report["by_rule"])
        issue = next(i for i in report["issues"] if i["rule"] == "S-NUM-PREAMBLE")
        self.assertEqual(issue["severity"], "P2")
        self.assertIn("2.1 镜像加速", issue["problem"])

    def test_parent_child_number_mismatch_is_flagged(self):
        md = (
            "# 安装说明\n\n"
            "## 2. 安装\n\n"
            "### 3.1 镜像加速\n\n"
            "这是镜像设置说明。\n"
        )
        report = self.validate(md, 1, True)
        self.assertIn("S-NUM-PARENT", report["by_rule"])
        issue = next(i for i in report["issues"] if i["rule"] == "S-NUM-PARENT")
        self.assertEqual(issue["severity"], "P2")

    def test_consistent_numbers_and_short_intro_pass(self):
        md = (
            "# 安装说明\n\n"
            "## 2. 安装\n\n"
            "这是本章用途的简短导语。\n\n"
            "### 2.1 安装步骤\n\n"
            "先准备环境，再执行安装。\n\n"
            "### 2.2 镜像加速\n\n"
            "拉取正常时无需配置。\n"
        )
        report = self.validate(md, 0, True)
        self.assertNotIn("S-NUM-PREAMBLE", report["by_rule"])
        self.assertNotIn("S-NUM-PARENT", report["by_rule"])

    def test_chinese_chapter_number_matches_child_number(self):
        md = (
            "# 安装说明\n\n"
            "## 一、安装\n\n"
            "简短导语。\n\n"
            "### 1.1 安装步骤\n\n"
            "说明。\n\n"
            "## 二、配置\n\n"
            "简短导语。\n\n"
            "### 2.1 基本配置\n\n"
            "说明。\n"
        )
        report = self.validate(md, 0, True)
        self.assertNotIn("S-NUM-PARENT", report["by_rule"])


if __name__ == "__main__":
    unittest.main()
