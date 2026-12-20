# SPDX-License-Identifier: Apache-2.0
"""Tests for verdict-settled stop reason and ended-early completeness (verifier#138)."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from contract_validation import INTEGRITY_SCHEMA_ROOT, load_integrity, schema_errors
from livingproof_evaluator_run import termination, timeline
from livingproof_evaluator_run.contract import integrity_rules
from livingproof_evaluator_run.evaluate import evaluate, evaluate_evidence


def _write_manifest(tmp_path: Path, end_value: str, *, allowed: list[str] | None = None) -> Path:
    trials_dir = tmp_path / "trials" / "hallway"
    trials_dir.mkdir(parents=True)
    trial_path = trials_dir / "trial.json"
    trial_bytes = json.dumps(
        {
            "end": end_value,
            "records": [{"step": 1, "time_s": 0.02, "values": {"x": 0.1}}],
        }
    ).encode("utf-8")
    trial_path.write_bytes(trial_bytes)
    manifest: dict = {
        "format": "livingproof-hallway-evidence/2.0.0",
        "run_id": "run-verdict-settled",
        "trial": {
            "name": "hallway",
            "path": "trials/hallway/trial.json",
            "sha256": hashlib.sha256(trial_bytes).hexdigest(),
            "outcome": "FAIL",
        },
    }
    if allowed is not None:
        manifest["plan"] = {"allowed_stop_reasons": allowed}
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest_path


@pytest.mark.parametrize("end_value", ["verdict-settled", "verdict_settled"])
def test_verdict_settled_accepted_by_default_on_evidence_manifest(
    tmp_path: Path, end_value: str
) -> None:
    manifest_path = _write_manifest(tmp_path, end_value)
    out = tmp_path / "result.json"
    assert evaluate_evidence(manifest_path, out) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    by_id = {c["id"]: c for c in result["integrity"]["checks"]}
    assert by_id["completeness"]["success"] is True
    assert by_id["completeness"]["percentage"] == 100
    assert by_id["termination"]["success"] is True
    assert by_id["termination"]["percentage"] == 100
    assert by_id["termination"]["findings"] == []


def test_verdict_settled_disallowed_when_plan_omits_it(tmp_path: Path) -> None:
    manifest_path = _write_manifest(
        tmp_path,
        "verdict-settled",
        allowed=["time-limit", "mission-done", "left-world"],
    )
    out = tmp_path / "result.json"
    assert evaluate_evidence(manifest_path, out) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    by_id = {c["id"]: c for c in result["integrity"]["checks"]}
    assert by_id["completeness"]["success"] is True
    assert by_id["termination"]["success"] is False
    assert [f["category"] for f in by_id["termination"]["findings"]] == ["disallowed-stop-reason"]


def test_ended_early_request_is_complete_and_judged_cleanly(tmp_path: Path) -> None:
    example = (
        INTEGRITY_SCHEMA_ROOT.parent
        / "examples"
        / "integrity"
        / "termination"
        / "clean"
        / "request.json"
    )
    request = copy.deepcopy(json.loads(example.read_text(encoding="utf-8")))
    trial = request["integrity"]["trials"][0]
    trial["termination"] = "ended-early"
    trial["outcome"] = "FAIL"
    term_ev = request["integrity"]["evidence"]["termination"]
    term_ev["allowed_stop_reasons"] = list(termination.DEFAULT_ALLOWED_STOP_REASONS)
    term_ev["trials"][0]["stop_reason"] = "verdict-settled"
    term_ev["trials"][0]["manifest_stop_reason"] = "verdict-settled"

    assert (
        schema_errors(load_integrity("integrity/request.schema.json"), request["integrity"]) == []
    )
    assert "verdict-settled" in termination.STOP_REASONS
    assert "verdict-settled" in termination.DEFAULT_ALLOWED_STOP_REASONS

    req_path = tmp_path / "request.json"
    req_path.write_text(json.dumps(request), encoding="utf-8")
    out = tmp_path / "result.json"
    assert evaluate(req_path, out) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    by_id = {c["id"]: c for c in result["integrity"]["checks"]}
    assert by_id["completeness"]["success"] is True
    assert by_id["completeness"]["percentage"] == 100
    assert by_id["completeness"]["findings"] == []
    assert by_id["termination"]["success"] is True
    assert by_id["termination"]["percentage"] == 100
    assert by_id["termination"]["findings"] == []
    assert by_id["termination"]["referrals"] == []

    ref = integrity_rules.termination(request["integrity"], set(termination.STOP_REASONS))
    assert ref is not None
    assert ref["applicable"] is True
    assert ref["percentage"] == 100
    assert ref["findings"] == []
    assert ref["referrals"] == []


def test_timeline_stop_reason_label_for_verdict_settled() -> None:
    assert timeline.stop_reason_label("verdict-settled", "ended-early") == (
        "Verdict settled",
        "--inconclusive",
    )
    assert timeline.stop_reason_label("verdict_settled", "ended-early") == (
        "Verdict settled",
        "--inconclusive",
    )
