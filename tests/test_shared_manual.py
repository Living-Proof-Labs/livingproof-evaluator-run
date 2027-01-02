# SPDX-License-Identifier: Apache-2.0
"""Tests for tools/shared_manual.py release tag verification."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_shared_manual(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    spec = importlib.util.spec_from_file_location(
        "shared_manual_under_test", ROOT / "tools/shared_manual.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["shared_manual_under_test"] = module
    spec.loader.exec_module(module)
    return module


def test_environment_peels_release_tag_to_head_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    subprocess.run(["git", "tag", "-a", "v1.2.3", "-m", "release"], cwd=repo, check=True)

    module = _load_shared_manual(monkeypatch)
    monkeypatch.setattr(module, "ROOT", repo)
    monkeypatch.setenv("MANUAL_VERSION", "1.2.3")
    monkeypatch.setenv("SOURCE_COMMIT", commit)

    env = module.environment()
    assert env["MANUAL_VERSION"] == "1.2.3"
    assert env["DOCS_BRAND_CSS"] == str(repo / "artifacts/manual/brand.css")

    subprocess.run(["git", "tag", "-f", "v1.2.4", "HEAD~0"], cwd=repo, check=True)
    (repo / "README.md").write_text("next\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "next"], cwd=repo, check=True)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    monkeypatch.setenv("MANUAL_VERSION", "1.2.4")
    monkeypatch.setenv("SOURCE_COMMIT", head)
    with pytest.raises(SystemExit, match="does not point to"):
        module.environment()
