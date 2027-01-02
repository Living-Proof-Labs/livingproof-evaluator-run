# SPDX-License-Identifier: Apache-2.0
"""Build and verify the manual through the shared manual:setup/build/verify interface."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from preserve_reports import restore

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "artifacts/manual/html"
NATIVE = ROOT / "site"
STABLE = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def identity():
    commit = git("rev-parse", "HEAD")
    supplied = os.environ.get("SOURCE_COMMIT")
    if supplied and supplied != commit:
        raise SystemExit(f"SOURCE_COMMIT {supplied} does not match checked-out commit {commit}")
    return os.environ.get("MANUAL_VERSION", ""), commit


def environment():
    version, commit = identity()
    env = dict(os.environ)
    env.setdefault("DOCS_BRAND_CSS", str(ROOT / "artifacts/manual/brand.css"))
    if version:
        if not STABLE.fullmatch(version):
            raise SystemExit(f"Expected a stable release version, got {version!r}")
        tagged = git("rev-parse", "--verify", f"refs/tags/v{version}^{{commit}}")
        if tagged != commit:
            raise SystemExit(f"Release tag v{version} does not point to {commit}")
    return env


def run(script, env, *args):
    subprocess.run(command(script, args), cwd=ROOT, env=env, check=True)


def command(script, args):
    return [sys.executable, str(ROOT / script), *args]


def build():
    env = environment()
    version, commit = identity()
    run("tools/docs.py", env)
    destination = OUTPUT
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        shutil.rmtree(destination)
    shutil.move(str(NATIVE), str(destination))
    if version:
        restore(destination / "reports", version, commit)


def verify():
    environment()
    version, commit = identity()
    recorded = json.loads((OUTPUT / "build.json").read_text(encoding="utf-8"))
    if (
        recorded.get("source_commit") != commit
        or recorded.get("version") != (version or "development")
        or (version and (recorded.get("edition") != "release" or recorded.get("source_dirty")))
    ):
        raise SystemExit("Built manual does not match the source commit and manual version")
    if version and not (OUTPUT / "reports/publication.json").is_file():
        raise SystemExit("Released manual is missing its published reports")
    print(f"Verified manual {version or 'development'} at {commit}")


def main():
    actions = {"build": build, "verify": verify}
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        raise SystemExit("Usage: shared_manual.py build|verify")
    actions[sys.argv[1]]()


if __name__ == "__main__":
    main()
