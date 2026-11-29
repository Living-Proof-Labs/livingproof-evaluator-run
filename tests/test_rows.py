"""Run Integrity rows: state, label and detail (livingproof-evaluator-run#77 and #78).

Art's wording contract (livingproof-capability-report#166): every row has a ``state`` that is one
of ``passed``, ``failed``, ``not_checked`` or ``setting`` (the display words are Passed, Failed,
Not checked and Setting), a short plain ``label`` that leads the row, and a ``detail`` line. A
``not_checked`` row's detail is the reason (#78). A ``setting`` row's detail is the value (#77).

The contract has no field to carry rows yet (livingproof-evaluator#86 is not released), so these
tests read the rows the evaluator builds and not the result document.
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest
import test_completeness as base

from livingproof_evaluator_run import evaluate, evaluate_evidence, rows

# The package exports the function ``evaluate``; the module holds the writer the tests watch.
writer = importlib.import_module("livingproof_evaluator_run.evaluate")

ROOT = Path(__file__).resolve().parents[1]
G1 = ROOT / "tests" / "fixtures" / "g1-run-46110994356"
EXAMPLES = base.CONTRACT / "examples" / "integrity"
FOUR = {"passed", "failed", "not_checked", "setting"}


def _capture(monkeypatch: pytest.MonkeyPatch) -> dict:
    """Run the real writer and keep the reports it was given."""
    seen: dict = {}
    real = writer._write_result

    def spy(out: Path, **kwargs: object) -> int:
        seen["reports"] = kwargs["reports"]
        return real(out, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(writer, "_write_result", spy)
    return seen


def _g1(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[list[dict], dict]:
    seen = _capture(monkeypatch)
    out = tmp_path / "result.json"
    assert evaluate_evidence(G1 / "evidence" / "manifest.json", out, G1 / "media") == 0
    return rows.collect(seen["reports"]), json.loads(out.read_text(encoding="utf-8"))


def _example(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edit=None
) -> tuple[list[dict], dict]:
    seen = _capture(monkeypatch)
    request = json.loads((EXAMPLES / name / "request.json").read_text(encoding="utf-8"))
    if edit:
        edit(request)
    source = tmp_path / "request.json"
    source.write_text(json.dumps(request), encoding="utf-8")
    out = tmp_path / "result.json"
    assert evaluate(source, out) == 0
    return rows.collect(seen["reports"]), json.loads(out.read_text(encoding="utf-8"))


def _names() -> list[str]:
    """Every example request the evaluator accepts, as a path under the examples."""
    # recording/findings is a request the evaluator refuses as malformed, so it has no result.
    return sorted(
        str(p.parent.relative_to(EXAMPLES))
        for p in EXAMPLES.rglob("request.json")
        if p.parent.relative_to(EXAMPLES).as_posix() != "recording/findings"
    )


def test_there_are_exactly_four_states_and_their_display_words() -> None:
    assert rows.STATES == ("passed", "failed", "not_checked", "setting")
    assert rows.DISPLAY == {
        "passed": "Passed",
        "failed": "Failed",
        "not_checked": "Not checked",
        "setting": "Setting",
    }


@pytest.mark.parametrize("name", _names())
def test_every_row_has_one_of_four_states_and_a_label_and_a_detail(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found, _ = _example(name, tmp_path, monkeypatch)
    assert found, name
    for row in found:
        assert set(row) == {"state", "label", "detail"}, (name, row)
        assert row["state"] in FOUR, (name, row)
        assert isinstance(row["label"], str) and row["label"].strip(), (name, row)
        assert isinstance(row["detail"], str) and row["detail"].strip(), (name, row)
    assert rows.validate(found) == []


def test_every_row_of_the_g1_run_has_one_of_four_states_and_a_label_and_a_detail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found, _ = _g1(tmp_path, monkeypatch)
    assert found
    for row in found:
        assert set(row) == {"state", "label", "detail"}
        assert row["state"] in FOUR
        assert row["label"].strip() and row["detail"].strip()
    assert rows.validate(found) == []


def test_validate_names_every_way_a_row_can_be_wrong() -> None:
    good = {"state": "passed", "label": "A", "detail": "B"}
    assert rows.validate([good]) == []
    bad = [
        {**good, "state": "pass"},
        {**good, "state": "info"},
        {**good, "label": ""},
        {**good, "detail": "   "},
        {**good, "label": None},
        {"state": "passed", "label": "A"},
        {**good, "colour": "green"},
        {**good, "label": "<b>A</b>"},
        "not a row",
    ]
    for row in bad:
        assert rows.validate([row]), row


def test_a_row_carries_no_colour_or_icon_field() -> None:
    assert rows.FIELDS == ("state", "label", "detail")


def test_the_g1_run_is_five_passes_two_not_checked_and_three_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found, _ = _g1(tmp_path, monkeypatch)
    assert [row["state"] for row in found] == (
        ["passed"] * 5 + ["not_checked"] * 2 + ["setting"] * 3
    )


def test_not_checked_rows_hold_the_reason_and_are_never_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found, document = _g1(tmp_path, monkeypatch)
    pins = next(c for c in document["integrity"]["checks"] if c["id"] == "pins")
    items = pins["not_checked"]
    assert {item["subject"] for item in items} == {"specs", "verifier"}
    unchecked = [row for row in found if row["state"] == "not_checked"]
    assert [row["label"] for row in unchecked] == ["Spec files", "Verifier"]
    for row, item in zip(unchecked, items, strict=True):
        assert item["reason"] in ("not-recorded", "not-declared")
        assert "record" in row["detail"] or "declare" in row["detail"]
        assert "lock" in row["detail"]
    passed = " ".join(
        row["label"] + " " + row["detail"] for row in found if row["state"] == "passed"
    )
    assert "Spec files" not in passed and "Verifier" not in passed


def test_the_reason_follows_not_recorded_and_not_declared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = {
        (row["label"], row["detail"])
        for name in ("pins-not-checked", "pins-partial", "pins-none-checked")
        for row in _example(name, tmp_path, monkeypatch)[0]
        if row["state"] == "not_checked"
    }
    details = {detail for _, detail in got}
    assert any("did not record" in detail for detail in details), details
    assert any("does not declare" in detail for detail in details), details


def test_a_check_that_did_not_apply_is_a_not_checked_row_with_its_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found, document = _example("all-not-applicable", tmp_path, monkeypatch)
    checks = document["integrity"]["checks"]
    skipped = [c["id"] for c in checks if not c["applicable"]]
    assert skipped
    labels = [row["label"] for row in found if row["state"] == "not_checked"]
    assert len(labels) >= len(skipped)
    for check_id in skipped:
        assert rows.CHECK_LABELS[check_id] in labels


@pytest.mark.parametrize("name", _names())
def test_there_is_a_not_checked_row_for_each_item_and_each_check_that_did_not_apply(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty list gives no rows, and a check that did not apply is never counted as a pass."""
    found, document = _example(name, tmp_path, monkeypatch)
    checks = document["integrity"]["checks"]
    items = sum(len(c.get("not_checked") or []) for c in checks)
    skipped = sum(1 for c in checks if not c["applicable"])
    assert sum(1 for row in found if row["state"] == "not_checked") == items + skipped, name
    assert sum(1 for row in found if row["state"] == "passed") == sum(
        1 for c in checks if c["applicable"] and c["success"]
    ), name


def test_a_failure_is_a_failed_row_with_the_finding_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found, document = _example("completeness", tmp_path, monkeypatch)
    check = next(c for c in document["integrity"]["checks"] if c["id"] == "completeness")
    assert check["findings"]
    failed = [row for row in found if row["state"] == "failed"]
    assert len(failed) == len(check["findings"])
    for row, finding in zip(failed, check["findings"], strict=True):
        assert row["label"] == rows.CHECK_LABELS["completeness"]
        assert finding["summary"] in row["detail"]
    assert "completeness" not in " ".join(r["label"] for r in found if r["state"] == "passed")


def test_the_g1_settings_are_defaults_the_plan_declared_none_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found, document = _g1(tmp_path, monkeypatch)
    settings = {row["label"]: row["detail"] for row in found if row["state"] == "setting"}
    assert settings == {
        "Stop reasons allowed": (
            "time-limit, mission-done, left-world, adapter-or-scenario-done (Default)."
            " simulation-broken is never allowed."
        ),
        "Channels every recording needs": "/base_pose, /joint_states (Default)",
        "Longest gap allowed": "0.05 s",
    }
    recording = next(c for c in document["integrity"]["checks"] if c["id"] == "recording")
    assert settings["Longest gap allowed"] == f"{recording['limits']['max_gap_seconds']} s"


def test_a_declared_stop_reason_list_is_not_marked_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def declare(request: dict) -> None:
        request["integrity"]["evidence"]["termination"]["allowed_stop_reasons"] = [
            "mission-done",
            "time-limit",
        ]

    def drop(request: dict) -> None:
        request["integrity"]["evidence"]["termination"].pop("allowed_stop_reasons", None)

    def junk(request: dict) -> None:
        request["integrity"]["evidence"]["termination"]["allowed_stop_reasons"] = ["nonsense"]

    def stop_reasons(edit) -> str:
        found, _ = _example("termination/clean", tmp_path, monkeypatch, edit)
        (row,) = [r for r in found if r["label"] == "Stop reasons allowed"]
        assert row["state"] == "setting"
        return row["detail"]

    declared = stop_reasons(declare)
    assert declared == "time-limit, mission-done. simulation-broken is never allowed."
    assert "Default" not in declared
    assert "(Default)" in stop_reasons(drop)
    assert "(Default)" in stop_reasons(junk)


def test_the_gap_is_a_setting_only_when_the_recording_check_used_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found, document = _example("all-not-applicable", tmp_path, monkeypatch)
    recording = next(c for c in document["integrity"]["checks"] if c["id"] == "recording")
    assert not recording["applicable"]
    assert "Longest gap allowed" not in [r["label"] for r in found]
    found, document = _example("recording/clean", tmp_path, monkeypatch)
    recording = next(c for c in document["integrity"]["checks"] if c["id"] == "recording")
    (gap,) = [r for r in found if r["label"] == "Longest gap allowed"]
    assert gap["detail"] == f"{recording['limits']['max_gap_seconds']} s"


@pytest.mark.parametrize("name", _names())
def test_settings_come_last_and_a_check_row_comes_before_its_not_checked_items(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found, document = _example(name, tmp_path, monkeypatch)
    states = [row["state"] for row in found]
    assert states == [s for s in states if s != "setting"] + [s for s in states if s == "setting"]
    checks = len(document["integrity"]["checks"])
    # The first rows are the checks: a pass, a not-checked row or the failed rows of a check.
    assert not [s for s in states[:checks] if s == "setting"], name


def test_text_copied_from_evidence_is_escaped_in_a_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def hostile(request: dict) -> None:
        request["integrity"]["trials"][0]["id"] = "trial-<b>x</b>"
        request["integrity"]["manifest"]["planned_trials"][0]["id"] = "trial-<b>x</b>"

    found, _ = _example("completeness", tmp_path, monkeypatch, hostile)
    for row in found:
        assert "<" not in row["label"] + row["detail"]
    assert rows.validate(found) == []
