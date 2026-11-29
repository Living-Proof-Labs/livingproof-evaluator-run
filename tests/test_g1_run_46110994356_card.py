"""Replay of verification-reports-action run 46110994356 (livingproof-evaluator-run#70).

The published Unitree G1 hallway report used to show only the stop-reasons note
on the Run Integrity card, because the reporter used details_copy whenever it
was present. The same evidence now emits descriptor.facts, and the duplicate
card prose is no longer written to details_copy.
"""

from __future__ import annotations

import json
from pathlib import Path

import test_completeness as base

from livingproof_evaluator_run import evaluate_evidence

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "g1-run-46110994356"
MANIFEST = FIXTURE / "evidence" / "manifest.json"
MEDIA = FIXTURE / "media"


def test_g1_run_46110994356_emits_facts_for_every_check(tmp_path: Path) -> None:
    out = tmp_path / "result.json"
    assert evaluate_evidence(MANIFEST, out, MEDIA) == 0
    document = json.loads(out.read_text(encoding="utf-8"))
    facts = base.facts_of(document)
    by_label = {row["label"]: row for row in facts}
    assert by_label["Trial evidence is complete"]["state"] == "passed"
    assert by_label["Runner, world and settings match the lock"]["detail"] == (
        "Runner, world and configuration match the verification lock."
    )
    assert by_label["Trials match the plan"]["state"] == "passed"
    assert by_label["Trials ended for allowed reasons"]["state"] == "passed"
    assert by_label["Recordings are usable"]["detail"] == (
        "Every recording read is a usable MCAP file that matches media.json."
    )
    assert by_label["Spec files"]["state"] == "not_checked"
    assert by_label["Verifier"]["state"] == "not_checked"
    assert by_label["Stop reasons allowed"]["default"] is True
    assert by_label["Channels every recording needs"]["default"] is True
    assert by_label["Longest gap allowed"]["detail"] == "0.05 s"
    assert "details_copy" not in document["descriptor"]
    assert base._validate(document) == []
