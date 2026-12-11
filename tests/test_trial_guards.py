# SPDX-License-Identifier: Apache-2.0

"""Three guards in the named-trial path that no test caught (Vera's L2 on PR 192).

Each test fails when its guard is reverted:

* ``FAIL`` is a closed-loop mission failure that ran, not a crash (``ended_in_error``);
* a named trial with no ``path`` is a ``missing-trial`` finding (not a read of a ``None`` path);
* a manifest with no trial name is a failed check even when the run's preconditions were unmet
  (``applicable`` is forced true), because there is no trial to excuse.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import test_completeness as base

from livingproof_evaluator_run import evaluate_evidence

GOOD = base.FIXTURES.parent / "termination" / "good"
UNMET = base.FIXTURES.parent / "plan-conformance" / "preconditions-unmet"


def _result(manifest: dict, tmp_path: Path, trials: Path | None = GOOD) -> dict:
    folder = tmp_path / "evidence"
    if trials is not None:
        shutil.copytree(trials, folder)
    else:
        folder.mkdir(parents=True)
    path = folder / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    out = tmp_path / "result.json"
    assert evaluate_evidence(path, out) == 0
    document = json.loads(out.read_text(encoding="utf-8"))
    assert base._validate(document) == []
    return document


def _check(document: dict, check_id: str) -> dict:
    (found,) = [c for c in document["integrity"]["checks"] if c["id"] == check_id]
    return found


def _manifest(source: Path) -> dict:
    return json.loads((source / "manifest.json").read_text(encoding="utf-8"))


def test_a_fail_trial_is_not_a_crash(tmp_path: Path) -> None:
    manifest = _manifest(GOOD)
    manifest["trial"]["outcome"] = "FAIL"
    document = _result(manifest, tmp_path)
    completeness = _check(document, "completeness")
    assert completeness["findings"] == []
    assert completeness["success"] is True
    termination = _check(document, "termination")
    assert termination["referrals"] == []
    assert termination["applicable"] is True
    assert document["integrity"]["run"]["test_system_status"] == "COMPLETED"


def test_a_named_trial_with_no_path_is_missing_trial(tmp_path: Path) -> None:
    manifest = _manifest(GOOD)
    del manifest["trial"]["path"]
    document = _result(manifest, tmp_path)
    findings = _check(document, "completeness")["findings"]
    assert [(f["category"], f["trial_id"]) for f in findings] == [("missing-trial", "hallway")]
    assert document["integrity"]["run"]["test_system_status"] == "ERROR"


def test_a_missing_name_is_a_failed_check_when_preconditions_are_unmet(tmp_path: Path) -> None:
    manifest = _manifest(UNMET)
    assert manifest["preconditions"][0]["met"] is False
    # With a name, unmet preconditions excuse the trial: the check is not applicable.
    excused = _check(_result(manifest, tmp_path / "named", trials=None), "completeness")
    assert excused["applicable"] is False
    assert excused["findings"] == []
    # With no name there is no trial to excuse.
    del manifest["trial"]["name"]
    document = _result(manifest, tmp_path / "unnamed", trials=None)
    completeness = _check(document, "completeness")
    assert completeness["applicable"] is True
    assert [f["category"] for f in completeness["findings"]] == ["missing-trial-name"]
    assert document["integrity"]["run"]["test_system_status"] == "ERROR"
