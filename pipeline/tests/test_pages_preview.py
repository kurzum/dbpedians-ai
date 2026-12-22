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
        self.registry = self.root / "profiles.tsv"
        self.registry.write_text("slug\tprofile_url\tenabled\tcomment\n", encoding="utf-8")
        self.report = self.root / "crawl-report.json"
        self.output = self.root / "site"
        self.revision = "a" * 64
        self.state = "b" * 64

    def build(self, revision=None):
        return subprocess.run(
            [sys.executable, "-m", "dbpedians.pages_preview",
             "--registry", str(self.registry), "--public-report", str(self.report), "--revision", revision or self.revision,
             "--state-revision", self.state, "--run-id", "123", "--output", str(self.output)],
            capture_output=True, text=True,
        )

    def test_reconciles_registered_profiles_with_the_public_snapshot(self):
        names = ["valid", "stale", "missing", "invalid", "changed", "disabled", "http", "secret", "fragment"]
        with self.registry.open("a", encoding="utf-8") as f:
            for name in names:
                url = f"https://example.test/{name}&suffix"
                if name == "http":
                    url = "http://example.test/no-link"
                if name == "secret":
                    url = "https://example.test/profile?token=PRIVATE-TOKEN"
                if name == "fragment":
                    url = "https://example.test/profile#PRIVATE-FRAGMENT"
                f.write(f"{name}\t{url}\t{str(name != 'disabled').lower()}\tPRIVATE-COMMENT\n")
        rows = [
            {"slug": name, "source": f"https://example.test/{name}&suffix",
             "reason": "PRIVATE-ERROR", "resolved_source": "PRIVATE-URL", "status": name,
             "checked_at": "2026-12-22T10:30:00+01:00", "last_validated_at": "2026-12-21T16:00:00+00:00"}
            for name in ["valid", "stale", "missing", "invalid"]
        ]
        rows += [
            {"slug": "changed", "source": "https://example.test/old", "status": "stale",
             "checked_at": "2001-01-01T00:00:00Z"},
            {"slug": "disabled", "source": "https://example.test/disabled&suffix", "status": "valid",
             "checked_at": "2001-01-01T00:00:00Z"},
            {"slug": "PRIVATE-SLUG", "source": "https://example.test/hidden", "status": "stale",
             "raw": "PRIVATE-RAW"},
        ]
        self.report.write_text(json.dumps({"stateful": True, "profiles": rows}), encoding="utf-8")
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual({x.name for x in self.output.iterdir()}, {"index.html", "v", "tests"})
        doc = (self.output / "index.html").read_text(encoding="utf-8")
        self.assertEqual(doc.count('<th scope="row">'), 9)
        self.assertLess(doc.index("<h2>Profile processing"), doc.index("<h2>Resources"))
        self.assertLess(doc.index("<h2>Vocabulary"), doc.index("<h2>Resources"))
        self.assertLess(doc.index("<h2>Resources"), doc.index("<h2>Build and data"))
        for href in ("v/", "v/dbpedians.html", "v/dbpedians.ttl", "v/context.json", "v/shapes.html", "v/shapes.ttl"):
            self.assertIn(f'href="{href}"', doc)
        for marker in (self.revision, self.state, "2026-12-22T09:30:00Z", "2026-12-21T16:00:00Z",
                       "Stale (last-good data)", ">Valid</td>", ">Missing</td>", ">Invalid</td>",
                       ">changed</th><td>Pending</td>", ">disabled</th><td>Disabled</td>",
                       "9 registered profiles", "Temporary development dashboard",
                       "Valid: 1", "Stale (last-good data): 1", "Pending: 4",
                       "Latest source check in this snapshot (UTC)</dt><dd>2026-12-22T09:30:00Z",
                       "Latest successful source retrieval in this snapshot (UTC)</dt><dd>2026-12-21T16:00:00Z",
                       "/releases/latest", "/actions/runs/123", "/valid&amp;suffix"):
            self.assertIn(marker, doc)
        self.assertIn(f'href="https://github.com/kurzum/dbpedians-ai/blob/{self.state}/crawl-report.json"', doc)
        for marker in ("PRIVATE", "example.test/old", "2001-01-01", "http://example.test", "https://example.test/profile?", "data/profiles.ttl"):
            self.assertNotIn(marker, doc)

    def test_empty_snapshot_has_unknown_times(self):
        self.report.write_text('{"stateful":true,"profiles":[]}', encoding="utf-8")
        result = self.build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("0 registered profiles", (self.output / "index.html").read_text())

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


def test_latest_release_only_links_known_uploaded_assets():
    from dbpedians.publish.pages_preview import release_links
    tag = "dbpedians-kg-2026-12-22T081700Z"
    result = release_links({"tag_name": tag, "assets": [
        {"name": "profiles.nt.gz", "state": "uploaded", "browser_download_url": "https://evil.test/PRIVATE"},
        {"name": "profiles-by-source.zip", "state": "new"},
        {"name": "unknown-private", "state": "uploaded"},
        {"name": "dataset-manifest.json", "state": "uploaded"},
    ]})
    assert f"/releases/tag/{tag}" in result
    assert f"/releases/download/{tag}/profiles.nt.gz" in result
    assert f"/releases/download/{tag}/dataset-manifest.json" in result
    assert "profiles-by-source.zip" not in result and "PRIVATE" not in result and "unknown-private" not in result
    assert "/releases/latest" in release_links({"tag_name": "<script>PRIVATE</script>"})
