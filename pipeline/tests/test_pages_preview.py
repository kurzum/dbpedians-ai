import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class TestPagesPreview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.report = self.root / "crawl-report.json"
        self.output = self.root / "site"
        self.revision = "a" * 64
        self.state = "b" * 64

    def build(self, revision=None):
        return subprocess.run(
            [sys.executable, "-m", "dbpedians.pages_preview",
             "--public-report", str(self.report), "--revision", revision or self.revision,
             "--state-revision", self.state, "--run-id", "123", "--output", str(self.output)],
            capture_output=True, text=True,
        )

    def test_build_only_uses_public_aggregates_and_timestamps(self):
        self.report.write_text(json.dumps({"stateful": True, "profiles": [
            {"slug": "PRIVATE-SLUG", "source": "https://example.test/hidden",
             "reason": "PRIVATE-ERROR", "resolved_source": "PRIVATE-URL", "status": "stale",
             "checked_at": "2026-12-22T10:30:00+01:00", "last_validated_at": "2026-12-21T16:00:00+00:00"},
            {"status": "missing", "checked_at": "2026-12-22T08:30:00+00:00"},
            {"status": "valid", "checked_at": "2026-12-22T08:45:00+00:00",
             "last_validated_at": "2026-12-22T08:45:00+00:00", "raw": "PRIVATE-RAW"},
        ]}), encoding="utf-8")
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([x.name for x in self.output.iterdir()], ["index.html"])
        doc = (self.output / "index.html").read_text(encoding="utf-8")
        for marker in (self.revision, self.state, "2026-12-22T09:30:00Z", "2026-12-22T08:45:00Z",
                       "Stale (last-good data): 1", "Valid: 1", "Missing: 1", "3 registry entries",
                       f"/blob/{self.revision}/profiles.tsv", "/releases/latest", "/actions/runs/123"):
            self.assertIn(marker, doc)
        self.assertIn(f'href="https://github.com/kurzum/dbpedians-ai/blob/{self.state}/crawl-report.json"', doc)
        self.assertIn("an earlier registry or code revision", doc)
        for marker in ("PRIVATE", "example.test", "data/profiles.ttl", "profiles.nt.gz"):
            self.assertNotIn(marker, doc)

    def test_empty_snapshot_has_unknown_times(self):
        self.report.write_text('{"stateful":true,"profiles":[]}', encoding="utf-8")
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("0 registry entries", (self.output / "index.html").read_text())

    def test_rejects_bad_input_without_replacing_site(self):
        self.output.mkdir()
        (self.output / "index.html").write_text("last good site", encoding="utf-8")
        self.report.write_text('{"stateful":true,"profiles":[]}', encoding="utf-8")
        self.assertNotEqual(self.build().returncode, 0)
        self.assertEqual((self.output / "index.html").read_text(), "last good site")
        self.output = self.root / "new"
        self.assertNotEqual(self.build(revision="malformed").returncode, 0)
        self.assertFalse(self.output.exists())
        self.report.write_text('{"stateful":false,"profiles":[]}', encoding="utf-8")
        self.assertNotEqual(self.build().returncode, 0)
        self.assertFalse(self.output.exists())
