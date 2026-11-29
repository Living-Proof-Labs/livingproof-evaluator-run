"""Vera (verification) checks for livingproof-evaluator-run#70, now against facts.

Every case replays the real evidence of verification-reports-action run 46110994356
(tests/fixtures/g1-run-46110994356) through ``evaluate_evidence``. The card text now
lives in ``descriptor.facts``; the duplicate details_copy prose is not written.
"""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

import test_completeness as base

from livingproof_evaluator_run import evaluate_evidence

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "g1-run-46110994356"

CHECK_ORDER = ["completeness", "pins", "plan-conformance", "termination", "recording"]
CHECK_LABEL = {
    "completeness": "Trial evidence is complete",
    "pins": "Runner, world and settings match the lock",
    "plan-conformance": "Trials match the plan",
    "termination": "Trials ended for allowed reasons",
    "recording": "Recordings are usable",
}


def _run(tmp_path: Path, mutate=None, *, media: bool = True) -> dict:
    work = tmp_path / "run"
    shutil.copytree(FIXTURE, work)
    manifest_path = work / "evidence" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if mutate:
        mutate(work, manifest)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    out = tmp_path / "result.json"
    args = (manifest_path, out, work / "media") if media else (manifest_path, out)
    with base.watching_rows() as load:
        assert evaluate_evidence(*args) == 0
        document = load(out)
    assert base._validate(document) == []
    return document


def test_a_passing_run_has_exactly_five_checks_and_a_sentence_for_each(tmp_path: Path) -> None:
    document = _run(tmp_path)
    assert [c["id"] for c in document["integrity"]["checks"]] == CHECK_ORDER
    assert all(c["applicable"] and c["success"] for c in document["integrity"]["checks"])
    facts = base.facts_of(document)
    passed = [row for row in facts if row["state"] == "passed"]
    assert [row["label"] for row in passed] == [CHECK_LABEL[check] for check in CHECK_ORDER]
    assert "details_copy" not in document["descriptor"]


def test_the_gap_in_the_recording_setting_is_the_plans_limit(tmp_path: Path) -> None:
    def mutate(work: Path, manifest: dict) -> None:
        manifest["plan"]["recording"]["max_gap_seconds"] = 0.07

    document = _run(tmp_path, mutate)
    (gap,) = [row for row in base.facts_of(document) if row["label"] == "Longest gap allowed"]
    assert gap["detail"] == "0.07 s"
    usable = next(
        row for row in base.facts_of(document) if row["label"] == CHECK_LABEL["recording"]
    )
    assert "0.05" not in usable["detail"] and "0.07" not in usable["detail"]


def test_stop_reasons_is_a_setting_only_when_the_plan_has_no_usable_list(
    tmp_path: Path,
) -> None:
    def stop(document: dict) -> dict:
        (row,) = [
            item for item in base.facts_of(document) if item["label"] == "Stop reasons allowed"
        ]
        return row

    defaulted = stop(_run(tmp_path))
    assert defaulted.get("default") is True
    assert "simulation-broken is never allowed." in defaulted["detail"]

    def unknown(work: Path, manifest: dict) -> None:
        manifest["plan"]["allowed_stop_reasons"] = ["bogus"]

    assert stop(_run(tmp_path / "unknown", unknown)).get("default") is True

    def declared(work: Path, manifest: dict) -> None:
        manifest["plan"]["allowed_stop_reasons"] = ["time-limit", "mission-done", "left-world"]

    declared_row = stop(_run(tmp_path / "declared", declared))
    assert "default" not in declared_row
    assert "time-limit" in declared_row["detail"]


def test_without_a_lock_the_card_claims_no_match_and_says_what_was_not_checked(
    tmp_path: Path,
) -> None:
    def mutate(work: Path, manifest: dict) -> None:
        manifest.pop("lock")

    document = _run(tmp_path, mutate)
    pins = next(c for c in document["integrity"]["checks"] if c["id"] == "pins")
    assert pins["applicable"] is False
    text = base.facts_text(document)
    assert "match the verification lock" not in text.lower() or "Pins" in text
    # pins did not apply, so it is a not-checked row, not a pass.
    assert CHECK_LABEL["pins"] in base.not_checked_labels(document)
    plan = next(
        row for row in base.facts_of(document) if row["label"] == CHECK_LABEL["plan-conformance"]
    )
    assert plan["state"] == "passed"
    assert "the lock" not in plan["detail"]
    labels = base.not_checked_labels(document)
    assert "Trial count against the lock" in labels
    assert "Command speed against the lock" in labels
    for check in ("completeness", "plan-conformance", "termination", "recording"):
        assert any(
            row["label"] == CHECK_LABEL[check] and row["state"] == "passed"
            for row in base.facts_of(document)
        ), check


def test_a_check_that_was_not_applicable_gets_no_pass_sentence(tmp_path: Path) -> None:
    """Without media the recording check does not apply, so it is not a passed row."""
    document = _run(tmp_path, media=False)
    checks = {c["id"]: c for c in document["integrity"]["checks"]}
    assert checks["recording"]["applicable"] is False
    recording = next(
        row for row in base.facts_of(document) if row["label"] == CHECK_LABEL["recording"]
    )
    assert recording["state"] == "not_checked"
    assert "MCAP" not in recording["detail"]
    for check in ("completeness", "pins", "plan-conformance", "termination"):
        assert any(
            row["label"] == CHECK_LABEL[check] and row["state"] == "passed"
            for row in base.facts_of(document)
        ), check


def test_success_copy_holds_the_check_sentences_and_not_the_notes(tmp_path: Path) -> None:
    document = _run(tmp_path)
    descriptor = document["descriptor"]
    summary = descriptor["success_copy"]
    assert len(summary) <= 400
    assert "details_copy" not in descriptor
    assert "Every planned trial has its observation file." in summary
    assert "verification lock" in summary
    assert "agree on the trial count" in summary
    assert "stopped for a reason the plan allows" in summary
    assert "Stop reasons:" not in summary
    assert "Not checked:" not in summary
    # The recordings pass line without the gap lives on the facts row; success_copy
    # may still carry the check's own sentence, which names the gap.
    usable = next(
        row for row in base.facts_of(document) if row["label"] == CHECK_LABEL["recording"]
    )
    assert "gap" not in usable["detail"]


def test_notes_are_not_cut_off_a_passing_card_with_many_unrecorded_trials(
    tmp_path: Path,
) -> None:
    def mutate(work: Path, manifest: dict) -> None:
        template = work / "evidence" / "trials" / "trial-01.json"
        rows = [manifest["trials"]["results"][0]]
        for index in range(2, 31):
            shutil.copy(template, work / "evidence" / "trials" / f"trial-{index:02d}.json")
            row = copy.deepcopy(rows[0])
            row.update(index=index, path=f"trials/trial-{index:02d}.json")
            rows.append(row)
        manifest["trials"].update(results=rows, count=30)
        manifest["plan"]["trials"]["count"] = 30
        manifest["lock"]["content"]["plan"]["trials"]["count"] = 30

    document = _run(tmp_path, mutate)
    labels = base.not_checked_labels(document)
    for index in range(2, 31):
        assert f"Recording of trial-{index:02d}" in labels
    assert "Spec files" in labels and "Verifier" in labels
    for check in CHECK_ORDER:
        assert any(row["label"] == CHECK_LABEL[check] for row in base.facts_of(document)), check
    assert "details_copy" not in document["descriptor"]
    assert len(base.facts_of(document)) <= 50


def test_a_failing_run_keeps_its_findings_and_has_no_summary(tmp_path: Path) -> None:
    def mutate(work: Path, manifest: dict) -> None:
        manifest["lock"]["content"]["plan"]["trials"]["count"] = 2

    document = _run(tmp_path, mutate)
    descriptor = document["descriptor"]
    assert document["integrity"]["run"]["test_system_status"] == "ERROR"
    assert "success_copy" not in descriptor
    assert "details_copy" not in descriptor
    findings = descriptor["findings"]
    assert findings
    assert findings[0]["text"].startswith(
        "The plan has 1 trials and the lock's plan trial count is 2."
    )
    failed = [row for row in base.facts_of(document) if row["state"] == "failed"]
    assert failed
    assert "The plan has 1 trials and the lock's plan trial count is 2." in failed[0]["detail"]


def test_success_copy_on_the_real_run_is_the_check_sentences(tmp_path: Path) -> None:
    """success_copy is only the check sentences; settings and not-checked live in facts."""
    document = _run(tmp_path)
    expected = (
        "Every planned trial has its observation file. "
        "Runner, world and configuration match the verification lock. "
        "The plan, the trials and the lock agree on the trial count. "
        "Every trial that ended on its own stopped for a reason the plan allows. "
        "Every recording read is a usable MCAP file that matches media.json, "
        "with no gap over 0.05 s."
    )
    assert document["descriptor"]["success_copy"] == expected
    assert "details_copy" not in document["descriptor"]
    facts = {row["label"]: row for row in base.facts_of(document)}
    assert facts["Spec files"]["state"] == "not_checked"
    assert facts["Stop reasons allowed"].get("default") is True


def test_a_passing_run_with_long_notes_is_still_written(tmp_path: Path) -> None:
    """Notes used to be packed into details_copy and cut at 1000 characters.
    They are no longer on the card, so a long note must not refuse the result."""
    from livingproof_evaluator_run.evaluate import Report, _write_result

    long_note = "Recording: " + "x" * 900 + "."
    reports = [
        Report(
            {
                "id": check,
                "version": "1.0.0",
                "applicable": True,
                "success": True,
                "percentage": 100,
                "findings": [],
            },
            success_copy=f"Sentence for {check}.",
            notes=[long_note] if check == "recording" else [],
        )
        for check in CHECK_ORDER
    ]
    out = tmp_path / "result.json"
    assert _write_result(out, run_id="r", inputs=[], trials=[], reports=reports) == 0
    document = json.loads(out.read_text(encoding="utf-8"))
    assert "details_copy" not in document["descriptor"]
    summary = document["descriptor"]["success_copy"]
    assert summary.startswith("Sentence for completeness. Sentence for pins.")
