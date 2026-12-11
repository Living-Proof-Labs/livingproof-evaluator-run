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
import subprocess
import sys
from pathlib import Path

import pytest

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
    assert "Versions 1.0.0 and 1.1.0 stay valid" not in text
    index = (Path(__file__).resolve().parents[1] / "docs" / "index.md").read_text(encoding="utf-8")
    assert "Only version 1.2.0 is offered." in index
    assert "stay valid and compared trial counts" not in index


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
        assert result["integrity"]["trials"] == [
            {
                "id": "unnamed",
                "test_system_status": "ERROR",
                "success": False,
                "percentage": 0,
            }
        ]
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


def test_the_digest_is_checked_and_the_outcome_is_not_a_stop_reason(tmp_path: Path) -> None:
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
    document["trial"]["outcome"] = "PASS"
    _write(folder, document)
    outcome = _run(folder, tmp_path / "outcome")
    # left_hallway is left-world, which the default allows. PASS is how the trial executed,
    # not a stop reason, so it is not compared with end.
    assert _check(outcome, "termination")["findings"] == []
    assert _check(outcome, "termination")["success"] is True


def _evaluator_result_errors(document: dict) -> list[str]:
    """The action's evaluator-result schema, with this package's integrity shapes.

    The smoke loader pins an envelope whose ``trials`` array must be non-empty. An empty
    array is the refusal ``[] should be non-empty``.
    """
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012

    import contract_validation

    schema = contract_validation.load("evaluator-result.schema.json")
    integrity = contract_validation.load_integrity("integrity/result.schema.json")
    # The smoke loader's envelope requires this even if a local copy relaxes it.
    integrity["properties"]["trials"]["minItems"] = 1
    result_id = contract_validation.SCHEMA_ID + "integrity/result.schema.json"

    def retrieve(uri: str):
        bare = uri.split("#", 1)[0]
        body = integrity if bare == result_id else contract_validation.resolve(bare)
        return Resource.from_contents(body, default_specification=DRAFT202012)

    registry = Registry(retrieve=retrieve)
    return [
        f"{'/'.join(map(str, error.absolute_path)) or '<root>'}: {error.message}"
        for error in Draft202012Validator(schema, registry=registry).iter_errors(document)
    ]


def test_an_old_shape_manifest_is_a_schema_valid_error(tmp_path: Path) -> None:
    """The released pipeline's manifest has no trial name. The CLI still writes an ERROR.

    Restoring the empty trials array makes this fail the evaluator-result schema with
    ``[] should be non-empty``.
    """
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "format": "livingproof-hallway-evidence/2.0.0",
                "run_id": "g1-old-shape",
                "plan": {"trials": {"count": 1}},
                "trials": {
                    "count": 1,
                    "results": [
                        {
                            "index": 1,
                            "path": "trials/trial-01.json",
                            "sha256": "ab" * 32,
                            "outcome": "crossed_exit",
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "result.json"
    proc = subprocess.run(
        [sys.executable, "-m", "livingproof_evaluator_run", str(manifest), "--out", str(out)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    document = json.loads(out.read_text(encoding="utf-8"))
    assert document["format"].startswith("livingproof-evaluator-result/")
    assert document["integrity"]["run"]["test_system_status"] == "ERROR"
    assert document["integrity"]["run"]["success"] is False
    finding = _check(document, "completeness")["findings"][0]
    assert finding["category"] == "missing-trial-name"
    assert "trial_id" not in finding
    assert "trial-01" not in _text(document)
    assert "trial-count-mismatch" not in _text(document)
    assert _evaluator_result_errors(document) == []
    assert document["integrity"]["trials"][0]["success"] is False
    schema = json.loads(
        (
            Path(__file__).resolve().parents[1]
            / "src/livingproof_evaluator_run/contract/schema/integrity/result.schema.json"
        ).read_text(encoding="utf-8")
    )
    assert schema["properties"]["trials"]["minItems"] == 1


def test_an_old_plan_conformance_version_cannot_be_selected_and_counts_are_not_read() -> None:
    """Selecting 1.0.0 or 1.1.0 is not a plan-conformance argument, and a count is not read.

    Restoring the dual-shape branch makes ``from_evidence(..., "1.0.0")`` return a count
    finding instead of raising, so this test fails.
    """
    from livingproof_evaluator_run import plan_conformance
    from livingproof_evaluator_run.contract import integrity_rules
    from livingproof_evaluator_run.rows import item_row

    assert plan_conformance.PREVIOUS_VERSIONS == ()
    manifest = {
        "plan": {"trials": {"count": 3}, "command_speed": 0.5},
        "trials": {
            "count": 9,
            "results": [{"index": 7, "path": "trials/trial-07.json"}],
        },
        "lock": {"content": {"plan": {"trials": {"count": 1}, "command_speed": 0.5}}},
    }
    request_evidence = {
        "plan": {"trial_count": 3, "command_speed": 0.5},
        "trials": {"count": 9, "results": [{"index": 7, "path": "trials/trial-07.json"}]},
        "lock": {"plan": {"trial_count": 1, "command_speed": 0.5}},
    }
    payload = {"evidence": {"plan-conformance": request_evidence}}
    for version in ("1.0.0", "1.1.0"):
        with pytest.raises(TypeError):
            plan_conformance.from_evidence(manifest, version)  # type: ignore[call-arg]
        with pytest.raises(TypeError):
            plan_conformance.from_request(payload, version)  # type: ignore[call-arg]
        with pytest.raises(TypeError):
            integrity_rules.plan_conformance(payload, version)  # type: ignore[call-arg]
    outcome = plan_conformance.from_evidence(manifest)
    assert outcome.version == "1.2.0"
    assert outcome.findings == []
    assert outcome.applicable is True
    rule = integrity_rules.plan_conformance(payload)
    assert rule is not None
    assert rule["findings"] == []
    rendered = json.dumps(item_row({"subject": "lock-trial-count", "reason": "not-declared"}))
    assert "Trial count against the lock" not in rendered
    root = Path(__file__).resolve().parents[1] / "src"
    banned = ("plan.trials.count", "trials.count", "trials.results", "trial-{index:02d}")
    hits = [
        f"{path.relative_to(root)}: {needle}"
        for path in root.rglob("*")
        if path.is_file() and path.suffix in {".py", ".json", ".md"}
        for needle in banned
        if needle in path.read_text(encoding="utf-8")
    ]
    assert hits == []
    for relative in (
        "completeness-preconditions-unmet/result.json",
        "all-not-applicable/result.json",
    ):
        document = json.loads((base.EXAMPLES_ROOT / relative).read_text(encoding="utf-8"))
        assert _check(document, "plan-conformance")["version"] == "1.2.0"
        assert base._validate(document) == []
