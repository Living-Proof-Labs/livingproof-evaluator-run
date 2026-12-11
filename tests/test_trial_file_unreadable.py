# SPDX-License-Identifier: Apache-2.0

"""A trial file that exists but cannot be read is ``missing-trial`` (Vera's N2 on PR 207).

Mode 000, a ``PermissionError`` or any other ``OSError`` on open or read must not crash the
evaluator with exit 1: completeness reports ``missing-trial``, the result is a schema-valid ERROR,
and the exit code is 0. CI may run as root, where mode 000 is still readable, so the guard is
exercised by making the read itself raise; the real chmod case runs only when not root.
"""

from __future__ import annotations

import errno
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import test_completeness as base
from livingproof_evaluator_run import evaluate_evidence

GOOD = base.FIXTURES.parent / "termination" / "good"
TRIAL = Path("trials") / "hallway" / "trial.json"


def _evidence(tmp_path: Path) -> Path:
    folder = tmp_path / "evidence"
    shutil.copytree(GOOD, folder)
    return folder


def _check(document: dict) -> None:
    assert base._validate(document) == []
    (check,) = [c for c in document["integrity"]["checks"] if c["id"] == "completeness"]
    assert [(f["category"], f["trial_id"], f["summary"]) for f in check["findings"]] == [
        ("missing-trial", "hallway", "Trial hallway has a trial file that cannot be read.")
    ]
    assert document["integrity"]["run"]["test_system_status"] == "ERROR"


@pytest.mark.parametrize(
    "error",
    [
        PermissionError(errno.EACCES, "Permission denied"),
        OSError(errno.EIO, "Input/output error"),
    ],
    ids=["permission-denied", "io-error"],
)
def test_a_trial_file_that_cannot_be_read_is_missing_trial(
    error: OSError, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = _evidence(tmp_path)
    trial_file = (folder / TRIAL).resolve()
    real = Path.read_bytes
    raised: list[Path] = []

    def read_bytes(self: Path) -> bytes:
        if self.resolve() == trial_file:
            raised.append(self)
            raise error
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    out = tmp_path / "result.json"
    assert evaluate_evidence(folder / "manifest.json", out) == 0
    assert raised, "the guarded read of the trial file was not reached"
    _check(json.loads(out.read_text(encoding="utf-8")))


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="root can read a mode 000 file; the monkeypatched cases cover the guard",
)
def test_a_mode_000_trial_file_is_missing_trial_with_exit_0(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    (folder / TRIAL).chmod(0)
    out = tmp_path / "result.json"
    command = [
        sys.executable,
        "-m",
        "livingproof_evaluator_run",
        str(folder / "manifest.json"),
        "--out",
        str(out),
    ]
    try:
        done = subprocess.run(command, capture_output=True, text=True, check=False)
    finally:
        (folder / TRIAL).chmod(0o644)
    assert done.returncode == 0, done.stderr
    assert "Traceback" not in done.stderr
    _check(json.loads(out.read_text(encoding="utf-8")))
