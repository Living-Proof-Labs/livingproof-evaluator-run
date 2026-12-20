# SPDX-License-Identifier: Apache-2.0
"""Tests for verdict-settled stop reason and ended-early completeness (verifier#138)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from contract_validation import load_integrity, schema_errors
from livingproof_evaluator_run import evaluate, termination, timeline
from livingproof_evaluator_run.contract import integrity_rules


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
    assert evaluate.evaluate_evidence(manifest_path, out) == 0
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
    assert evaluate.evaluate_evidence(manifest_path, out) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    by_id = {c["id"]: c for c in result["integrity"]["checks"]}
    assert by_id["completeness"]["success"] is True
    assert by_id["termination"]["success"] is False
    assert [f["category"] for f in by_id["termination"]["findings"]] == ["disallowed-stop-reason"]


def test_ended_early_request_is_complete_and_judged_cleanly(tmp_path: Path) -> None:
    request = {
        "format": "livingproof-evaluator-request/1.0.0",
        "inputs": [],
        "integrity": {
            "manifest": {
                "id": "run-early",
                "planned_trials": [{"id": "trial-early"}],
            },
            "trials": [
                {
                    "id": "trial-early",
                    "input_sha256": "0" * 64,
                    "recording": {"state": "present"},
                    "observations": {"state": "present"},
                    "termination": "ended-early",
                    "outcome": "FAIL",
                }
            ],
            "evidence": {
                "termination": {
                    "allowed_stop_reasons": list(termination.DEFAULT_ALLOWED_STOP_REASONS),
                    "trials": [
                        {
                            "id": "trial-early",
                            "stop_reason": "verdict-settled",
                            "manifest_stop_reason": "verdict-settled",
                        }
                    ],
                }
            },
        },
    }
    # Validate against the shipped request schema and termination stop_reason enum.
    assert (
        schema_errors(load_integrity("integrity/request.schema.json"), request["integrity"]) == []
    )
    assert "verdict-settled" in termination.STOP_REASONS
    assert "verdict-settled" in termination.DEFAULT_ALLOWED_STOP_REASONS

    req_path = tmp_path / "request.json"
    req_path.write_text(json.dumps(request), encoding="utf-8")
    out = tmp_path / "result.json"
    assert evaluate.evaluate(req_path, out) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    by_id = {c["id"]: c for c in result["integrity"]["checks"]}
    assert by_id["completeness"]["success"] is True
    assert by_id["completeness"]["percentage"] == 100
    assert by_id["completeness"]["findings"] == []
    assert by_id["termination"]["success"] is True
    assert by_id["termination"]["percentage"] == 100
    assert by_id["termination"]["findings"] == []
    assert by_id["termination"]["referrals"] == []

    # Reference rule agrees on ended-early + verdict-settled.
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
