"""Tests for the governance layer: fingerprints, gate, atomic assembly,
evidence ledger, state and prompt audit."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "tools/note-kit"
CLEAN = ROOT / "fixtures/git-notes-clean/notes.md"


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        shutil.copy(CLEAN, self.base / "notes.md")

    def command(self, *args, status=0):
        r = subprocess.run([str(KIT), *args], cwd=self.base, text=True,
                           capture_output=True)
        self.assertEqual(r.returncode, status, r.stderr + r.stdout)
        return r.stdout + r.stderr

    def read_json(self, rel):
        return json.loads((self.base / rel).read_text(encoding="utf-8"))

    def build(self):
        self.command("extract", "notes.md", "-o", "work")
        self.command("chunk", "work")
        self.command("assemble", "work", "-o", "notes-v2")
        self.command("validate", "notes-v2/notes.md", "-o", "notes-v2/validate.json",
                     "--strict")
        return self.base / "work", self.base / "notes-v2"

    def test_schema_versions_and_fingerprints(self):
        self.command("extract", "notes.md", "-o", "work")
        for f in ("intake.json", "outline.json", "figure_manifest.json"):
            self.assertEqual(self.read_json("work/" + f)["schema_version"], 1, f)
        self.command("chunk", "work")
        self.assertEqual(self.read_json("work/chunk_plan.json")["schema_version"], 1)
        self.command("assemble", "work", "-o", "notes-v2")
        m = self.read_json("notes-v2/manifest.json")
        note = (self.base / "notes-v2/notes.md").read_bytes()
        self.assertEqual(m["schema_version"], 1)
        self.assertEqual(m["notes_sha256"], hashlib.sha256(note).hexdigest())
        self.assertIn("chunk_plan_sha256", m["input_hashes"])
        self.command("validate", "notes-v2/notes.md", "-o", "notes-v2/validate.json",
                     "--strict")
        v = self.read_json("notes-v2/validate.json")
        self.assertEqual(v["schema_version"], 1)
        self.assertEqual(v["target_sha256"], hashlib.sha256(note).hexdigest())
        self.assertEqual(v["strict"], True)
        self.assertTrue(v.get("ruleset_version"))
        self.assertIn("file_sha256", v)

    def test_gate_passes_then_rejects_stale_report_and_changed_file(self):
        _, out = self.build()
        self.command("gate", "notes-v2/notes.md", "--report",
                     "notes-v2/validate.json", "--strict")
        with (out / "notes.md").open("a", encoding="utf-8") as f:
            f.write("\n手工追加的一句。\n")
        r = subprocess.run([str(KIT), "gate", "notes-v2/notes.md", "--report",
                            "notes-v2/validate.json", "--strict"],
                           cwd=self.base, text=True, capture_output=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("指纹", r.stdout)
        # 重跑 validate 会得到新的报告，但 manifest 还是旧的 → gate 仍然拒绝
        self.command("validate", "notes-v2/notes.md", "-o", "notes-v2/validate.json")
        r2 = subprocess.run([str(KIT), "gate", "notes-v2/notes.md", "--report",
                             "notes-v2/validate.json"], cwd=self.base, text=True,
                            capture_output=True)
        self.assertEqual(r2.returncode, 1)
        self.assertIn("manifest", r2.stdout)

    def test_gate_reports_missing_report(self):
        self.build()
        (self.base / "notes-v2/validate.json").unlink()
        r = subprocess.run([str(KIT), "gate", "notes-v2/notes.md"], cwd=self.base,
                           text=True, capture_output=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("缺少校验报告", r.stdout)

    def test_atomic_assembly_keeps_prev_and_survives_failure(self):
        work, out = self.build()
        old = (out / "notes.md").read_bytes()
        self.command("assemble", "work", "-o", "notes-v2")
        self.assertTrue((self.base / "notes-v2.prev/notes.md").exists())
        self.assertEqual((self.base / "notes-v2.prev/notes.md").read_bytes(), old)
        # 坏大纲：装配失败，上一份成品不能被破坏
        (work / "outline_report.json").write_text(json.dumps(
            {"target": [{"unit_id": "no-such-unit", "action": "keep"}]}), encoding="utf-8")
        r = subprocess.run([str(KIT), "assemble", "work", "-o", "notes-v2"],
                           cwd=self.base, text=True, capture_output=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual((out / "notes.md").read_bytes(), old)
        self.assertTrue((self.base / "notes-v2.prev/notes.md").exists())

    def test_reports_evidence_ledger(self):
        _, _ = self.build()
        uid = self.read_json("work/chunk_plan.json")["units"][0]["unit_id"]
        (self.base / "work/rewrite").mkdir(exist_ok=True)
        (self.base / "work/report").mkdir(exist_ok=True)
        (self.base / f"work/rewrite/{uid}.md").write_text("## 改写\n\n正文", encoding="utf-8")
        report = {
            "schema_version": 1, "unit_id": uid, "note_type": "reference",
            "actions": ["rewrite"],
            "fixed_errors": [{"severity": "P0", "evidence": "原句", "source": "https://example.com",
                               "status": "verified", "now": "改后"}],
            "removed": [{"what": "a", "why": "b"}], "added": [],
            "unverified": [{"claim": "c", "why": "d"}],
        }
        (self.base / f"work/report/{uid}.json").write_text(
            json.dumps(report, ensure_ascii=False), encoding="utf-8")
        self.command("reports", "work")
        self.command("reports", "work", "--strict")
        # 去掉 source 之后必须失败
        report["fixed_errors"][0].pop("source")
        (self.base / f"work/report/{uid}.json").write_text(
            json.dumps(report, ensure_ascii=False), encoding="utf-8")
        r = subprocess.run([str(KIT), "reports", "work"], cwd=self.base,
                           text=True, capture_output=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("source", r.stdout)

    def test_status_state_json(self):
        self.command("extract", "notes.md", "-o", "work")
        self.command("chunk", "work")
        out = self.command("status", "work", "--json")
        s = json.loads(out)
        self.assertEqual(s["schema_version"], 1)
        self.assertEqual(s["stages"]["extract"], "done")
        self.assertEqual(s["stages"]["chunk"], "done")
        self.assertTrue(any("assemble" in n for n in s["next"]))
        self.assertTrue((self.base / "work/state.json").exists())

    def test_reports_accepts_unit_added_by_outline(self):
        self.command("extract", "notes.md", "-o", "work")
        self.command("chunk", "work")
        added = "u-extra-01"
        (self.base / "work/rewrite").mkdir(exist_ok=True)
        (self.base / "work/report").mkdir(exist_ok=True)
        (self.base / f"work/rewrite/{added}.md").write_text("## 新增小节\n\n正文", encoding="utf-8")
        report = {
            "schema_version": 1, "unit_id": added, "note_type": "reference",
            "actions": ["rewrite"],
            "fixed_errors": [], "removed": [], "added": [],
            "unverified": [],
        }
        (self.base / f"work/report/{added}.json").write_text(
            json.dumps(report, ensure_ascii=False), encoding="utf-8")
        (self.base / "work/outline_report.json").write_text(
            json.dumps({"target": [{"unit_id": added, "level": 3,
                                     "title": "2.1 新增小节", "action": "add"}]},
                       ensure_ascii=False), encoding="utf-8")
        self.command("reports", "work", "--strict")

    def test_prompt_audit_and_python_launcher(self):
        r = subprocess.run([str(KIT), "audit"], cwd=self.base, text=True,
                           capture_output=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r2 = subprocess.run([sys.executable, str(ROOT / "tools/note_kit.py"), "version"],
                            cwd=self.base, text=True, capture_output=True)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("note-kit 2.0.0", r2.stdout)

    def test_clean_fixture_passes_strict(self):
        self.build()


if __name__ == "__main__":
    unittest.main()
