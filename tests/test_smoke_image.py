# SPDX-License-Identifier: Apache-2.0
"""The smoke image's G1 runtime helper (tools/smoke/refresh_g1_runtime.py)."""

from __future__ import annotations

import importlib.util
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "tools/smoke/refresh_g1_runtime.py"
_spec = importlib.util.spec_from_file_location("refresh_g1_runtime", HELPER)
helper = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(helper)


def test_refresh_overwrites_bundled_files_and_keeps_fetched_assets(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    (bundle / "configurations").mkdir(parents=True)
    (bundle / "robot.json").write_text("new")
    (bundle / "configurations" / "stock.json").write_text("stock")
    root = tmp_path / "root"
    (root / ".cache" / "playground").mkdir(parents=True)
    (root / ".cache" / "playground" / "g1.xml").write_text("fetched")
    (root / "robot.json").write_text("old")
    copied = helper.refresh(bundle, root)
    assert sorted(p.relative_to(root).as_posix() for p in copied) == [
        "configurations/stock.json",
        "robot.json",
    ]
    assert (root / "robot.json").read_text() == "new"
    assert (root / ".cache" / "playground" / "g1.xml").read_text() == "fetched"
    mode = (root / ".cache" / "g1-model").stat().st_mode
    assert stat.S_IMODE(mode) == 0o1777


def test_refresh_refuses_a_wheel_with_no_bundled_data(tmp_path: Path) -> None:
    (tmp_path / "bundle").mkdir()
    with pytest.raises(SystemExit, match="no bundled runtime data"):
        helper.refresh(tmp_path / "bundle", tmp_path / "root")


def test_keep_pins_each_named_distribution_at_its_installed_version() -> None:
    versions = {"livingproof-robot": "1.4.2", "livingproof-sim": "1.5.1"}
    assert helper.keep(tuple(versions), versions.__getitem__) == [
        "livingproof-robot==1.4.2",
        "livingproof-sim==1.5.1",
    ]


def test_the_command_refuses_unknown_use() -> None:
    done = subprocess.run(
        [sys.executable, str(HELPER), "bogus"], capture_output=True, text=True, check=False
    )
    assert done.returncode == 2
    assert done.stderr.startswith("usage:")


def test_smoke_dockerfile_uses_image_verifier() -> None:
    dockerfile = (ROOT / "tools/smoke/Dockerfile").read_text(encoding="utf-8")
    assert "livingproof-verifier" not in dockerfile
