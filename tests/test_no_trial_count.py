# SPDX-License-Identifier: Apache-2.0

"""An evidence manifest with no trial count (livingproof-verifier 13, livingproof-unitree-g1 4.0.4).

livingproof-verifier 13 records the trial as ``trial: {name, path, sha256, outcome}`` and drops
the planned and recorded trial counts. Run Integrity reads the named trial, so a manifest with no
count is judged, not refused. A manifest that names no trial (a verifier run without a simulator
records the configured manifest as it is) is the contract's ``missing-trial-name``: exit 0, a
schema-valid ERROR result and no traceback. Before named-trial reading both were refused with
exit 2 (evaluator-run#193), and before that the evaluator stopped on a ``ValueError`` traceback.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import test_completeness as base

SRC = Path(__file__).resolve().parents[1] / "src"
NAMED = base.FIXTURES.parent / "termination" / "good"
G1_CONFIGURED = {
    "format": "livingproof-hallway-evidence/2.0.0",
    "id": "unitree-g1-stock-mujoco-hallway",
}


def _cli(source: Path, folder: Path) -> tuple[subprocess.CompletedProcess, Path]:
    out = folder / "result.json"
    command = [sys.executable, "-m", "livingproof_evaluator_run", str(source), "--out", str(out)]
    env = {"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin"}
    done = subprocess.run(command, capture_output=True, text=True, env=env, check=False)
    return done, out


def _check(document: dict, check_id: str) -> dict:
    (found,) = [c for c in document["integrity"]["checks"] if c["id"] == check_id]
    return found


def test_a_named_trial_with_no_trial_count_is_judged(tmp_path: Path) -> None:
    folder = tmp_path / "evidence"
    shutil.copytree(NAMED, folder)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert "trials" not in manifest and "plan" not in manifest
    done, out = _cli(folder / "manifest.json", tmp_path)
    assert done.returncode == 0, done.stderr
    assert done.stderr == ""
    document = json.loads(out.read_text(encoding="utf-8"))
    assert base._validate(document) == []
    run = document["integrity"]["run"]
    assert run["test_system_status"] == "COMPLETED"
    assert run["success"] is True
    assert _check(document, "completeness")["success"] is True
    assert _check(document, "termination")["success"] is True


@pytest.mark.parametrize(
    "manifest",
    [
        G1_CONFIGURED,
        {**G1_CONFIGURED, "plan": {"trials": {}}, "trials": {"results": []}},
        {**G1_CONFIGURED, "plan": {"trials": {"count": "3"}}, "trials": None},
    ],
    ids=["g1-configured", "empty-plan-and-trials", "count-not-an-integer"],
)
def test_no_trial_and_no_count_is_missing_trial_name(manifest: dict, tmp_path: Path) -> None:
    source = tmp_path / "manifest.json"
    source.write_text(json.dumps(manifest), encoding="utf-8")
    done, out = _cli(source, tmp_path)
    assert done.returncode == 0, done.stderr
    assert "Traceback" not in done.stderr
    document = json.loads(out.read_text(encoding="utf-8"))
    assert base._validate(document) == []
    assert document["integrity"]["run"]["test_system_status"] == "ERROR"
    assert [f["category"] for f in _check(document, "completeness")["findings"]] == [
        "missing-trial-name"
    ]
