"""Regression tests for the two-layer novice readability review.

The validator only emits P3 advisory candidates from explicitly tagged config /
CLI code blocks. These tests lock in that it catches keys/options/variables
without hard-coding a domain, explains them when prose does, and ignores normal
programming-language source.
"""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "tools/note-kit"
FIXTURES = ROOT / "fixtures/novice-readability"


class NoviceReadabilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def validate_fixture(self, name, *extra):
        out = self.base / f"{name}.json"
        result = subprocess.run(
            [str(KIT), "validate", str(FIXTURES / name), "-o", str(out), *extra],
            cwd=self.base, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return json.loads(out.read_text(encoding="utf-8"))

    def candidates(self, report):
        issues = [i for i in report["issues"] if i["rule"] == "C-CODE-TERM-REVIEW"]
        return issues, "\n".join(i["problem"] for i in issues)

    def test_compose_top_level_only_is_flagged_as_candidates(self):
        report = self.validate_fixture("compose-unexplained.md", "--strict")
        issues, problems = self.candidates(report)
        self.assertTrue(issues)
        for token in (
            "image", "environment", "ports", "healthcheck", "test", "interval",
            "timeout", "retries", "depends_on", "condition", "service_healthy",
            "default", "CMD-SHELL", "APP_MODE", "$$",
        ):
            self.assertIn(f"`{token}`", problems, token)
        # Already explained prose stays covered; the rule is not a flat grep for YAML.
        self.assertNotIn("`services`", problems)
        self.assertNotIn("`networks`", problems)
        self.assertIn("C-CODE-TERM-REVIEW", json.dumps(issues, ensure_ascii=False))

    def test_generic_config_and_cli_are_checked_without_hard_coding(self):
        report = self.validate_fixture("generic-config-cli-unexplained.md", "--strict")
        issues, problems = self.candidates(report)
        self.assertTrue(issues)
        for token in (
            "listen", "tls", "enabled", "host", "pool_size", "cache", "backend",
            "ttl_seconds", "--target", "--dry-run", "--registry",
            "$DEPLOY_REGISTRY", "DEPLOY_REGISTRY", "RELEASE_CHANNEL",
        ):
            self.assertIn(f"`{token}`", problems, token)
        self.assertNotIn("`Docker`", problems)

    def test_full_prose_explanations_clear_the_candidate_check(self):
        report = self.validate_fixture("explained.md", "--strict")
        issues, problems = self.candidates(report)
        self.assertEqual(issues, [], problems)

    def test_plain_programming_language_source_is_not_scanned(self):
        report = self.validate_fixture("source-only.md", "--strict")
        issues, problems = self.candidates(report)
        self.assertEqual(issues, [], problems)


if __name__ == "__main__":
    unittest.main()
