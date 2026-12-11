# SPDX-License-Identifier: Apache-2.0
"""The evidence manifest's one named trial (livingproof-evaluator-run#191).

These tests fail if a trial count is required again, if plan-conformance compares trial
counts again, or if a result names ``trial-01`` from a planned count. They also fail if a
manifest with no trial name is treated as a pass.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import test_completeness as base

from livingproof_evaluator_run import evaluate_evidence

EVIDENCE = base.FIXTURES.parent / "termination" / "good"
NAME = "hallway"


def _copy(tmp_path: Path) -> Path:
    dest = tmp_path / "evidence"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(EVIDENCE, dest)
    return dest


def _manifest(folder: Path) -> dict:
    return json.loads((folder / "manifest.json").read_text(encoding="utf-8"))


def _write(folder: Path, document: dict) -> None:
    (folder / "manifest.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def _run(folder: Path, tmp_path: Path) -> dict:
    out = tmp_path / "result.json"
    assert evaluate_evidence(folder / "manifest.json", out) == 0
    return json.loads(out.read_text(encoding="utf-8"))


def _check(document: dict, check_id: str) -> dict:
    (found,) = [item for item in document["integrity"]["checks"] if item["id"] == check_id]
    return found


def _text(document: dict) -> str:
    return json.dumps(document)


def test_the_contract_does_not_define_the_checks_by_a_planned_trial_count() -> None:
    text = (Path(__file__).resolve().parents[1] / "docs" / "run-integrity.md").read_text(
        encoding="utf-8"
    )
    assert (
        "| `plan-conformance` | 1.2.0 | The plan and the lock agree on the command speed. "
        "The check does not compare a trial count."
    ) in text
    assert (
        "`completeness` percentage is 100 when the named trial is complete and 0 when it is not."
    ) in text


def test_a_manifest_with_no_count_is_the_named_trial(tmp_path: Path) -> None:
    folder = _copy(tmp_path)
    document = _manifest(folder)
    assert "count" not in json.dumps(document.get("plan", {}))
    assert "trials" not in document
    result = _run(folder, tmp_path)
    assert [item["id"] for item in result["integrity"]["trials"]] == [NAME]
    assert result["integrity"]["run"]["success"] is True
    assert _check(result, "completeness")["findings"] == []
    assert "trial-01" not in _text(result)


def test_a_missing_evidence_file_fails_for_that_name(tmp_path: Path) -> None:
    folder = _copy(tmp_path)
    document = _manifest(folder)
    document["trial"]["path"] = f"trials/{NAME}/missing.json"
    _write(folder, document)
    result = _run(folder, tmp_path)
    finding = _check(result, "completeness")["findings"][0]
    assert finding["category"] == "missing-trial"
    assert finding["trial_id"] == NAME
    assert result["integrity"]["trials"][0]["id"] == NAME
    assert result["integrity"]["trials"][0]["success"] is False
    assert "trial-01" not in _text(result)


def test_a_missing_or_empty_name_is_a_finding_and_not_a_pass(tmp_path: Path) -> None:
    folder = _copy(tmp_path)
    document = _manifest(folder)
    for trial in (None, {}, {"name": ""}, {"name": "   "}, {"path": f"trials/{NAME}/trial.json"}):
        if trial is None:
            document.pop("trial", None)
        else:
            document["trial"] = trial
        _write(folder, document)
        result = _run(folder, tmp_path)
        check = _check(result, "completeness")
        assert check["success"] is False
        assert check["findings"][0]["category"] == "missing-trial-name"
        assert "trial_id" not in check["findings"][0]
        assert result["integrity"]["run"]["test_system_status"] == "ERROR"
        assert result["integrity"]["trials"] == []
        assert "trial-01" not in _text(result)
        assert base._validate(result) == []


def test_counts_do_not_invent_numbered_trials_or_a_count_finding(tmp_path: Path) -> None:
    folder = _copy(tmp_path)
    document = _manifest(folder)
    document["plan"] = {"trials": {"count": 3}, "command_speed": 0.5}
    document["trials"] = {"count": 3, "results": []}
    document["lock"] = {"content": {"plan": {"trials": {"count": 3}, "command_speed": 0.5}}}
    _write(folder, document)
    result = _run(folder, tmp_path)
    assert [item["id"] for item in result["integrity"]["trials"]] == [NAME]
    categories = [item["category"] for item in _check(result, "plan-conformance")["findings"]]
    assert "trial-count-mismatch" not in categories
    assert "index-missing" not in categories
    assert "path-mismatch" not in categories
    rendered = _text(result)
    assert "trial-01" not in rendered
    assert "trial-02" not in rendered
    assert "trial-03" not in rendered


def test_the_digest_and_the_outcome_are_still_checked(tmp_path: Path) -> None:
    folder = _copy(tmp_path / "digest")
    document = _manifest(folder)
    document["trial"]["sha256"] = "0" * 64
    _write(folder, document)
    digest = _run(folder, tmp_path / "digest")
    finding = _check(digest, "completeness")["findings"][0]
    assert finding["category"] == "missing-observations"
    assert finding["trial_id"] == NAME

    folder = _copy(tmp_path / "outcome")
    path = folder / "trials" / NAME / "trial.json"
    observed = json.loads(path.read_text(encoding="utf-8"))
    observed["end"] = "left_hallway"
    path.write_text(json.dumps(observed) + "\n", encoding="utf-8")
    document = _manifest(folder)
    document["trial"]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    document["trial"]["outcome"] = "crossed_exit"
    _write(folder, document)
    outcome = _run(folder, tmp_path / "outcome")
    stop = _check(outcome, "termination")["findings"][0]
    assert stop["category"] == "stop-reason-mismatch"
    assert stop["trial_id"] == NAME
