# SPDX-License-Identifier: Apache-2.0
"""Tests for preserving published reports when rebuilding a released manual."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "preserve_reports_under_test", ROOT / "tools/preserve_reports.py"
)
preserve = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(preserve)
COMMIT = "a" * 40


def encoded(value):
    return json.dumps(value).encode()


class PreserveReportsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.site = self.root / "live"
        self.reports = self.site / "reports"
        self.reports.mkdir(parents=True)
        (self.reports / "index.html").write_bytes(b"<html>report</html>")
        (self.reports / "index.json").write_bytes(encoded({"runs": []}))
        (self.reports / ".nojekyll").write_bytes(b"")
        (self.reports / "publication.json").write_bytes(
            encoded({"release_tag": "v1.2.3", "release_commit": COMMIT})
        )
        (self.site / "build.json").write_bytes(
            encoded({"version": "1.2.3", "source_commit": COMMIT, "edition": "release"})
        )
        (self.site / "404.html").write_bytes(b"missing version")
        preserve.write_inventory(self.reports)
        self.destination = self.root / "manual" / "reports"

    def fetch(self, relative):
        path = self.site / relative
        if not path.is_file():
            raise FileNotFoundError(relative)
        return path.read_bytes()

    def restore(self, fetch=None):
        preserve.restore(self.destination, "1.2.3", COMMIT, fetch=fetch or self.fetch)

    def test_restores_published_reports_byte_for_byte(self):
        self.restore()
        for path in (self.site / "reports").rglob("*"):
            if path.is_file():
                relative = path.relative_to(self.site / "reports")
                self.assertEqual((self.destination / relative).read_bytes(), path.read_bytes())

    def test_rejects_corrupted_report_without_publishing_partial_files(self):
        (self.reports / "index.html").write_bytes(b"corrupted")
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            self.restore()
        self.assertFalse(self.destination.exists())
        self.assertEqual(list(self.destination.parent.iterdir()), [])

    def test_rejects_reports_from_another_release(self):
        (self.site / "build.json").write_bytes(
            encoded({"version": "1.2.4", "source_commit": COMMIT, "edition": "release"})
        )
        with self.assertRaisesRegex(ValueError, "live site"):
            self.restore()
        self.assertFalse(self.destination.exists())

    def test_rejects_release_change_during_download(self):
        calls = 0

        def fetch(relative):
            nonlocal calls
            if relative == "build.json":
                calls += 1
                if calls > 1:
                    return encoded(
                        {"version": "1.2.4", "source_commit": COMMIT, "edition": "release"}
                    )
            return self.fetch(relative)

        with self.assertRaisesRegex(ValueError, "live site"):
            self.restore(fetch)
        self.assertFalse(self.destination.exists())

    def test_missing_file_fails(self):
        (self.reports / "index.html").unlink()
        with self.assertRaises(FileNotFoundError):
            self.restore()
        self.assertFalse(self.destination.exists())

    def test_rejects_unsafe_inventory_paths(self):
        for name in ("../outside", "/absolute", "a/../../outside", "a//b", "a\\b"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                preserve.entries(encoded({"files": {name: "0" * 64}}))

    def test_restores_versioned_catalog_trees_byte_for_byte(self):
        run_id = "01a264cb-b948-71bf-94b0-1483bb9ecc91"
        for version in ("1.2.2", "1.2.3"):
            vdir = self.reports / version
            (vdir / "runs" / run_id).mkdir(parents=True)
            (vdir / "index.html").write_bytes(f"<html>{version}</html>".encode())
            (vdir / "index.json").write_bytes(encoded({"runs": [{"id": run_id}]}))
            (vdir / "runs" / run_id / "run.json").write_bytes(encoded({"id": run_id}))
            (vdir / "publication.json").write_bytes(
                encoded({"release_tag": f"v{version}", "release_commit": COMMIT})
            )
            (vdir / "files.json").write_bytes(encoded({"files": {}}))
        (self.reports / "index.json").write_bytes(
            encoded(
                {
                    "format": "livingproof-versioned-reports/2",
                    "versions": {"1.2.2": {"count": 1}, "1.2.3": {"count": 1}},
                }
            )
        )
        (self.reports / "publication.json").write_bytes(
            encoded({"report_version": "1.2.3", "release_tag": "v1.2.3", "release_commit": COMMIT})
        )
        (self.site / "404.html").write_bytes(b"<!-- livingproof-versioned-reports-404:begin -->")
        preserve.write_inventory(self.reports)
        self.restore()
        for path in (self.site / "reports").rglob("*"):
            if path.is_file():
                relative = path.relative_to(self.site / "reports")
                self.assertEqual((self.destination / relative).read_bytes(), path.read_bytes())
        self.assertEqual(
            (self.destination.parent / "404.html").read_bytes(),
            (self.site / "404.html").read_bytes(),
        )

    def test_rejects_non_file_error_page_target(self):
        self.destination.parent.mkdir(parents=True)
        real = self.root / "real-404.html"
        real.write_bytes(b"real")
        (self.destination.parent / "404.html").symlink_to(real)
        with self.assertRaisesRegex(ValueError, "non-file 404.html target"):
            self.restore()
        self.assertFalse(self.destination.exists())
        (self.destination.parent / "404.html").unlink()
        (self.destination.parent / "404.html").mkdir()
        with self.assertRaisesRegex(ValueError, "non-file 404.html target"):
            self.restore()
        self.assertFalse(self.destination.exists())

    def test_rejects_symlink_inside_versioned_catalog(self):
        vdir = self.reports / "1.2.3"
        vdir.mkdir()
        target = self.root / "outside.txt"
        target.write_bytes(b"outside")
        (vdir / "link.txt").symlink_to(target)
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            preserve.write_inventory(self.reports)


if __name__ == "__main__":
    unittest.main()
