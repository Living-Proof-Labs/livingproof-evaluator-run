# SPDX-License-Identifier: Apache-2.0

"""trial.outcome must be exactly PASS, FAIL or ERROR (Vera's N1 on PR 192).

An integrity evaluator must not fail open. An absent, unknown or differently cased
``trial.outcome`` says nothing about how the trial ran, so it is not read as PASS. It is a
``completeness`` ``missing-observations`` finding (the contract's completeness categories are a
closed list): a schema-valid ERROR result, exit 0, no traceback. ``termination`` does not judge
the trial.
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
GOOD = base.FIXTURES.parent / "termination" / "good"
ABSENT = object()


def _run(outcome: object, tmp_path: Path) -> tuple[subprocess.CompletedProcess, dict]:
    folder = tmp_path / "evidence"
    shutil.copytree(GOOD, folder)
    path = folder / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if outcome is ABSENT:
        manifest["trial"].pop("outcome", None)
    else:
        manifest["trial"]["outcome"] = outcome
    path.write_text(json.dumps(manifest), encoding="utf-8")
    out = tmp_path / "result.json"
    command = [sys.executable, "-m", "livingproof_evaluator_run", str(path), "--out", str(out)]
    env = {"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin"}
    done = subprocess.run(command, capture_output=True, text=True, env=env, check=False)
    assert done.returncode == 0, done.stderr
    assert "Traceback" not in done.stderr
    return done, json.loads(out.read_text(encoding="utf-8"))


def _check(document: dict, check_id: str) -> dict:
    (found,) = [c for c in document["integrity"]["checks"] if c["id"] == check_id]
    return found


@pytest.mark.parametrize(
    ("outcome", "summary"),
    [
        (ABSENT, "Trial hallway records no outcome, not PASS, FAIL or ERROR."),
        (None, "Trial hallway records no outcome, not PASS, FAIL or ERROR."),
        ("time_limit", "Trial hallway records the outcome time_limit, not PASS, FAIL or ERROR."),
        ("pass", "Trial hallway records the outcome pass, not PASS, FAIL or ERROR."),
        ("Error", "Trial hallway records the outcome Error, not PASS, FAIL or ERROR."),
        ("", "Trial hallway records no outcome, not PASS, FAIL or ERROR."),
        (5, "Trial hallway records the outcome 5, not PASS, FAIL or ERROR."),
    ],
    ids=[
        "absent",
        "null",
        "unknown-time_limit",
        "lowercase-pass",
        "mixed-case-error",
        "empty",
        "number",
    ],
)
def test_an_outcome_that_is_not_pass_fail_or_error_is_a_finding(
    outcome: object, summary: str, tmp_path: Path
) -> None:
    _, document = _run(outcome, tmp_path)
    assert base._validate(document) == []
    run = document["integrity"]["run"]
    assert run["test_system_status"] == "ERROR"
    assert run["success"] is False
    completeness = _check(document, "completeness")
    assert [(f["category"], f["trial_id"], f["summary"]) for f in completeness["findings"]] == [
        ("missing-observations", "hallway", summary)
    ]
    termination = _check(document, "termination")
    assert termination["applicable"] is False
    assert termination["findings"] == []


@pytest.mark.parametrize("outcome", ["PASS", "FAIL"])
def test_pass_and_fail_are_accepted_exactly(outcome: str, tmp_path: Path) -> None:
    _, document = _run(outcome, tmp_path)
    assert base._validate(document) == []
    assert document["integrity"]["run"]["test_system_status"] == "COMPLETED"
    assert _check(document, "completeness")["findings"] == []
