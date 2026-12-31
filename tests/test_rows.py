"""Run Integrity rows: state, label and detail (livingproof-evaluator-run#77 and #78).

Art's wording contract (livingproof-capability-report#166): every row has a ``state`` that is one
of ``passed``, ``failed``, ``not_checked`` or ``setting`` (the display words are Passed, Failed,
Not checked and Setting), a short plain ``label`` that leads the row, and a ``detail`` line. A
``not_checked`` row's detail is the reason (#78). A ``setting`` row's detail is the value (#77).
An optional ``default`` field is true only on a setting row that uses a default; the value itself
stays in ``detail``.

livingproof-evaluator v1.12.0 defines descriptor.facts. The released Reports Action (v4.1.1, with
capability-verifier v4.2.1) accepts the field, so the evaluator writes the rows it builds there
(livingproof-evaluator-run#88).
"""

from __future__ import annotations

import copy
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
EXAMPLES = base.EXAMPLES_ROOT
FOUR = {"passed", "failed", "not_checked", "setting"}
KEYS = {"state", "label", "detail"}
ORDER = {"failed": 0, "passed": 1, "not_checked": 2, "setting": 3}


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


def _keys(row: dict) -> set[str]:
    """The fields a well-formed row may have, given its state and default flag."""
    return KEYS | ({"default"} if row.get("default") is True else set())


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
        assert set(row) == _keys(row), (name, row)
        assert row["state"] in FOUR, (name, row)
        assert isinstance(row["label"], str) and row["label"].strip(), (name, row)
        assert isinstance(row["detail"], str) and row["detail"].strip(), (name, row)
        if "default" in row:
            assert row["state"] == "setting" and row["default"] is True, (name, row)
    assert rows.validate(found) == []


def test_every_row_of_the_g1_run_has_one_of_four_states_and_a_label_and_a_detail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found, _ = _g1(tmp_path, monkeypatch)
    assert found
    for row in found:
        assert set(row) == _keys(row)
        assert row["state"] in FOUR
        assert row["label"].strip() and row["detail"].strip()
        if "default" in row:
            assert row["state"] == "setting" and row["default"] is True
    assert rows.validate(found) == []


def test_validate_names_every_way_a_row_can_be_wrong() -> None:
    good = {"state": "passed", "label": "A", "detail": "B"}
    setting = {"state": "setting", "label": "A", "detail": "B", "default": True}
    assert rows.validate([good]) == []
    assert rows.validate([setting]) == []
    assert rows.validate([{**setting, "default": False}]) == []
    assert rows.validate([{"state": "setting", "label": "A", "detail": "B"}]) == []
    bad = [
        {**good, "state": "pass"},
        {**good, "state": "info"},
        {**good, "label": ""},
        {**good, "detail": "   "},
        {**good, "label": None},
        {"state": "passed", "label": "A"},
        {**good, "colour": "green"},
        {**good, "label": "<b>A</b>"},
        {**good, "default": True},
        {**good, "default": False},
        {**setting, "default": "yes"},
        {**setting, "default": None},
        {**good, "label": "x" * 81},
        {**good, "detail": "x" * 281},
        {**good, "detail": "a > b"},
        "not a row",
    ]
    for row in bad:
        assert rows.validate([row]), row
    assert rows.validate([{**good, "label": "x" * 80}]) == []
    assert rows.validate([{**good, "detail": "x" * 280}]) == []


def test_a_row_carries_no_colour_or_icon_field() -> None:
    assert "colour" not in rows.FIELDS and "icon" not in rows.FIELDS
    assert set(rows.FIELDS) == {"state", "label", "detail", "default"}


def test_the_g1_run_is_five_passes_two_not_checked_and_three_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found, _ = _g1(tmp_path, monkeypatch)
    assert [row["state"] for row in found] == (
        ["passed"] * 5 + ["not_checked"] * 2 + ["setting"] * 3
    )


def test_the_pins_check_is_labelled_without_the_word_pins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found, _ = _g1(tmp_path, monkeypatch)
    assert rows.CHECK_LABELS["pins"] == "Runner, world and settings match the lock"
    assert "Pins match the lock" not in [row["label"] for row in found]
    assert any(row["label"] == "Runner, world and settings match the lock" for row in found)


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


def test_a_plural_not_checked_item_uses_they_and_a_singular_item_uses_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found, _ = _g1(tmp_path, monkeypatch)
    by_label = {row["label"]: row["detail"] for row in found if row["state"] == "not_checked"}
    assert by_label["Spec files"] == (
        "The run did not record its spec files, so they could not be compared with the lock."
    )
    assert by_label["Verifier"] == (
        "The run did not record its verifier, so it could not be compared with the lock."
    )


def test_every_known_subject_uses_a_pronoun_that_agrees_with_the_item() -> None:
    """Plural items take they, singular items take it, in both not-recorded and not-declared."""
    expected = {
        "specs": ("Spec files", "they"),
        "runner": ("Runner", "it"),
        "verifier": ("Verifier", "it"),
        "world": ("World", "it"),
        "configuration": ("Configuration", "it"),
    }
    assert {key: (label, pronoun) for key, (label, _, pronoun) in rows.SUBJECTS.items()} == expected
    for subject, (label, _what, pronoun) in rows.SUBJECTS.items():
        recorded = rows.item_row({"subject": subject, "reason": "not-recorded"})
        assert recorded["label"] == label
        assert recorded["detail"].endswith(f"so {pronoun} could not be compared with the lock."), (
            recorded
        )
        declared = rows.item_row({"subject": subject, "reason": "not-declared"})
        assert declared["label"] == label
        assert (
            declared["detail"].endswith(f"so {pronoun} could not be compared with the lock.")
            or "nothing to compare" in declared["detail"]
        ), declared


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
    settings = [row for row in found if row["state"] == "setting"]
    by_label = {row["label"]: row for row in settings}
    assert by_label["Stop reasons allowed"]["detail"] == (
        "time-limit, mission-done, left-world, adapter-or-scenario-done, verdict-settled."
        " simulation-broken is never allowed."
    )
    assert by_label["Stop reasons allowed"]["default"] is True
    assert by_label["Channels every recording needs"]["detail"] == "/base_pose, /joint_states"
    assert by_label["Channels every recording needs"]["default"] is True
    recording = next(c for c in document["integrity"]["checks"] if c["id"] == "recording")
    assert (
        by_label["Longest gap allowed"]["detail"] == f"{recording['limits']['max_gap_seconds']} s"
    )
    assert "default" not in by_label["Longest gap allowed"]
    for row in settings:
        assert "Default" not in row["detail"]
        assert "(Default)" not in row["detail"]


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

    def stop_reasons(edit) -> dict:
        found, _ = _example("termination/clean", tmp_path, monkeypatch, edit)
        (row,) = [r for r in found if r["label"] == "Stop reasons allowed"]
        assert row["state"] == "setting"
        return row

    declared = stop_reasons(declare)
    assert declared["detail"] == "time-limit, mission-done. simulation-broken is never allowed."
    assert "default" not in declared
    assert "Default" not in declared["detail"]
    for edit in (drop, junk):
        row = stop_reasons(edit)
        assert row["default"] is True
        assert "Default" not in row["detail"]
        assert row["detail"].startswith("time-limit, mission-done, left-world")


def test_an_empty_allowed_list_does_not_leave_a_leading_period() -> None:
    """If judge strips the list down to nothing, the detail must still read cleanly."""
    row = rows.stop_reasons_setting([], default=True)
    assert row["detail"] == "simulation-broken is never allowed."
    assert not row["detail"].startswith(".")


def test_a_plan_that_only_allows_simulation_broken_has_a_clean_stop_reasons_detail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def only_broken(request: dict) -> None:
        request["integrity"]["evidence"]["termination"]["allowed_stop_reasons"] = [
            "simulation-broken"
        ]

    found, _ = _example("termination/clean", tmp_path, monkeypatch, only_broken)
    (row,) = [item for item in found if item["label"] == "Stop reasons allowed"]
    assert row["detail"] == "simulation-broken is never allowed."
    assert not row["detail"].startswith(".")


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
    assert "default" not in gap


def test_the_recordings_are_usable_detail_does_not_repeat_the_gap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gap lives on the settings row; the check's pass line does not say it again."""
    found, document = _g1(tmp_path, monkeypatch)
    (usable,) = [row for row in found if row["label"] == "Recordings are usable"]
    assert usable["state"] == "passed"
    assert "gap" not in usable["detail"]
    assert "0.05" not in usable["detail"]
    (gap,) = [row for row in found if row["label"] == "Longest gap allowed"]
    assert "0.05" in gap["detail"]
    # The gap lives on the settings row and is not repeated as details_copy prose.
    assert "details_copy" not in document["descriptor"]
    assert "gap" not in usable["detail"]


@pytest.mark.parametrize("name", _names())
def test_rows_are_failed_then_passed_then_not_checked_then_settings(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found, _ = _example(name, tmp_path, monkeypatch)
    states = [row["state"] for row in found]
    assert states == sorted(states, key=lambda state: ORDER[state]), name


def test_a_failed_check_is_listed_before_a_passed_one_even_when_it_comes_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """termination is after completeness and pins, but a failure still leads the rows."""
    found, document = _example("termination/findings", tmp_path, monkeypatch)
    checks = {c["id"]: c for c in document["integrity"]["checks"]}
    assert checks["completeness"]["applicable"] and checks["completeness"]["success"]
    assert checks["termination"]["applicable"] and not checks["termination"]["success"]
    states = [row["state"] for row in found]
    assert "failed" in states and "passed" in states
    assert states.index("failed") < states.index("passed")
    assert found[0]["label"] == rows.CHECK_LABELS["termination"]
    assert found[0]["state"] == "failed"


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


def test_validate_enforces_label_80_and_detail_280_and_rejects_angle_brackets() -> None:
    """livingproof-evaluator PR 89: label max 80, detail max 280, no < or >."""
    good = {"state": "passed", "label": "A", "detail": "B"}
    assert rows.LIMITS == {"label": 80, "detail": 280}
    assert rows.validate([{**good, "label": "x" * 80, "detail": "y" * 280}]) == []
    assert rows.validate([{**good, "label": "x" * 81}])
    assert rows.validate([{**good, "detail": "y" * 281}])
    assert rows.validate([{**good, "label": "a < b"}])
    assert rows.validate([{**good, "detail": "a > b"}])


def _failing(count: int):
    """One completeness report with ``count`` failed finding rows and nothing else."""
    return writer.Report(
        check={"id": "completeness", "applicable": True, "success": False},
        shown=[{"text": f"Finding {index}."} for index in range(count)],
    )


def _passing(count: int) -> list:
    """``count`` passed check rows, as separate reports so no extra not-checked items."""
    return [
        writer.Report(
            check={"id": "completeness", "applicable": True, "success": True},
            success_copy=f"Passed check {index}.",
        )
        for index in range(count)
    ]


def _not_checked_items(count: int):
    """``count`` not-checked item rows and no check row of their own.

    The pins check is applicable and passing, so collect would also add a passed
    row. The tests that need a pure not-checked group attach these items to a
    report whose check row is already counted elsewhere, or they use
    ``_pins_not_checked``.
    """
    return writer.Report(
        check={
            "id": "pins",
            "applicable": False,
            "success": True,
            "not_checked": [
                {"subject": "verifier", "reason": "not-recorded"} for _ in range(count)
            ],
        },
        notes=["Not checked: pins, nothing could be compared."],
    )


def _settings_on_a_pass(count: int, detail: str = "Passed with settings."):
    """One passed check row plus ``count`` settings."""
    return writer.Report(
        check={"id": "recording", "applicable": True, "success": True},
        success_copy=detail,
        settings=[rows.setting(f"Setting {index}", f"value {index}") for index in range(count)],
    )


def test_the_contract_allows_at_most_fifty_rows() -> None:
    assert rows.MAX_ROWS == 50
    assert rows.MAX_FAILED == 40


def test_more_than_forty_failed_rows_are_summarised() -> None:
    found = rows.collect([_failing(41)])
    assert len(found) == 40
    assert all(row["state"] == "failed" for row in found)
    assert found[-1]["label"] == "More findings"
    assert "showing 39" in found[-1]["detail"]
    assert rows.validate(found) == []


def test_fifty_rows_are_kept_in_full_without_a_summary() -> None:
    # 20 failed + 14 passed reports + 1 recording pass + 10 not-checked items
    # from an inapplicable pins check (plus its 1 not-checked check row) + 4
    # settings = 20+14+1+10+1+4 = 50.
    found = rows.collect(
        [_failing(20), *_passing(14), _not_checked_items(10), _settings_on_a_pass(4)]
    )
    assert len(found) == 50
    assert [row["state"] for row in found] == (
        ["failed"] * 20 + ["passed"] * 15 + ["not_checked"] * 11 + ["setting"] * 4
    )
    assert "More rows" not in [row["label"] for row in found]
    assert "More findings" not in [row["label"] for row in found]
    assert rows.validate(found) == []


def test_more_than_fifty_rows_keep_failed_first_and_summarise_the_rest() -> None:
    # 20 failed + 15 passed + 1 recording pass + 10 not-checked items + 1
    # not-checked pins check + 10 settings = 20+15+1+10+1+10 = 57.
    found = rows.collect(
        [_failing(20), *_passing(15), _not_checked_items(10), _settings_on_a_pass(10)]
    )
    assert len(found) == 50
    assert [row["state"] for row in found[:20]] == ["failed"] * 20
    # Drop from the back: keep 49 original rows and one summary. Original 57,
    # so 8 are dropped, all settings, and the summary is a setting row.
    assert [row["state"] for row in found] == (
        ["failed"] * 20 + ["passed"] * 16 + ["not_checked"] * 11 + ["setting"] * 3
    )
    assert found[-1]["state"] == "setting"
    assert found[-1]["label"] == "More rows"
    assert found[-1]["detail"] == "And 8 more (showing 49 of 57)."
    assert "default" not in found[-1]
    assert rows.validate(found) == []


def test_failed_rows_are_not_dropped_to_make_room_for_later_ones() -> None:
    # 40 failed (already at the failed cap) + 5 completeness passes + 1
    # recording pass + 10 not-checked items + 1 not-checked pins check +
    # 5 settings = 62.
    found = rows.collect(
        [_failing(40), *_passing(5), _not_checked_items(10), _settings_on_a_pass(5)]
    )
    assert len(found) == 50
    assert [row["state"] for row in found[:40]] == ["failed"] * 40
    assert "More findings" not in [row["label"] for row in found]
    # Keep 40 failed + 9 later original rows + 1 summary. The 9 are all 6
    # passed and 3 not-checked; 8 not-checked and 5 settings are dropped.
    assert [row["state"] for row in found] == (
        ["failed"] * 40 + ["passed"] * 6 + ["not_checked"] * 3 + ["not_checked"] * 1
    )
    assert found[-1]["label"] == "More rows"
    assert found[-1]["state"] == "not_checked"
    assert found[-1]["detail"] == "And 13 more (showing 49 of 62)."
    assert rows.validate(found) == []


def test_validate_rejects_more_than_fifty_rows() -> None:
    good = {"state": "passed", "label": "A", "detail": "B"}
    assert rows.validate([good] * 50) == []
    assert rows.validate([good] * 51)


def test_forty_nine_fifty_one_sixty_failed_and_one_hundred_rows_follow_the_caps() -> None:
    """49 stays in full; 51 and 100 become 50 with an accurate More rows count.

    More than 50 failed rows are summarised by the 40-failed cap (39 findings
    plus a More findings row), so the list never exceeds 50 and the first 39
    findings stay in order. The 50-row cap is not what drops them.
    """
    forty_nine = rows.collect(
        [_failing(10), *_passing(14), _not_checked_items(10), _settings_on_a_pass(13)]
    )
    assert len(forty_nine) == 49
    assert "More rows" not in [row["label"] for row in forty_nine]
    assert "More findings" not in [row["label"] for row in forty_nine]
    assert rows.validate(forty_nine) == []

    # 20 failed + 14 passed + 1 recording pass + 10 not-checked items + 1
    # not-checked pins check + 5 settings = 51.
    fifty_one = rows.collect(
        [_failing(20), *_passing(14), _not_checked_items(10), _settings_on_a_pass(5)]
    )
    assert len(fifty_one) == 50
    assert fifty_one[-1]["label"] == "More rows"
    assert fifty_one[-1]["detail"] == "And 2 more (showing 49 of 51)."
    assert rows.validate(fifty_one) == []

    sixty_failed = rows.collect([_failing(60)])
    assert len(sixty_failed) == 40
    assert all(row["state"] == "failed" for row in sixty_failed)
    assert sixty_failed[-1]["label"] == "More findings"
    assert sixty_failed[-1]["detail"] == "And 21 more (showing 39)."
    assert "More rows" not in [row["label"] for row in sixty_failed]
    assert [row["detail"] for row in sixty_failed[:-1]] == [
        f"Finding {index}." for index in range(39)
    ]
    assert rows.validate(sixty_failed) == []

    # 20 failed + 30 passed + 1 recording pass + 20 not-checked items + 1
    # not-checked pins check + 28 settings = 100.
    hundred = rows.collect(
        [_failing(20), *_passing(30), _not_checked_items(20), _settings_on_a_pass(28)]
    )
    assert len(hundred) == 50
    assert [row["state"] for row in hundred[:20]] == ["failed"] * 20
    assert hundred[-1]["label"] == "More rows"
    assert hundred[-1]["detail"] == "And 51 more (showing 49 of 100)."
    assert rows.validate(hundred) == []


def test_collected_rows_with_many_not_checked_are_capped_at_fifty_and_pass_the_v1_12_0_validator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lots of not_checked plus failed rows must cap at 50 before they could be emitted.

    Vera found that collect could keep 40 failed rows and then an uncapped
    not_checked list, which would overflow descriptor.facts (maxItems 50). The
    collected rows must have at most 50 entries, keep every failed row, and pass
    the v1.12.0 strict validator. The written result carries exactly those rows
    as descriptor.facts.
    """
    seen = _capture(monkeypatch)
    _g1(tmp_path, monkeypatch)
    reports = seen["reports"]
    completeness = reports[0]
    completeness.check["success"] = False
    completeness.shown = [{"text": f"Finding {index}."} for index in range(12)]
    completeness.check["findings"] = [
        {
            "category": "missing-trial",
            "classification": "test_system",
            "summary": f"Finding {index}.",
            "trial_id": f"trial-{index:02d}",
        }
        for index in range(12)
    ]
    recording = next(report for report in reports if report.check["id"] == "recording")
    recording.check["not_checked"] = [
        *(recording.check.get("not_checked") or []),
        *[
            {"trial_id": f"trial-extra-{index:02d}", "reason": "not-recorded"}
            for index in range(60)
        ],
    ]
    out = tmp_path / "capped.json"
    first = json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))
    assert (
        writer._write_result(
            out,
            run_id=first["integrity"]["run"]["id"],
            inputs=first["inputs"],
            trials=first["integrity"]["trials"],
            reports=reports,
        )
        == 0
    )
    document = json.loads(out.read_text(encoding="utf-8"))
    facts = rows.collect(reports)
    assert document["descriptor"]["facts"] == facts
    assert len(facts) <= 50
    assert len(facts) == 50
    assert [row["state"] for row in facts[:12]] == ["failed"] * 12
    assert "More findings" not in [row["label"] for row in facts]
    assert facts[-1]["label"] == "More rows"
    assert any(row["state"] == "not_checked" for row in facts)
    assert base._validate(document) == []
    candidate = copy.deepcopy(document)
    candidate["descriptor"]["facts"] = facts
    assert base._validate(candidate) == []


def test_the_g1_run_builds_rows_and_drops_the_duplicate_details_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found, document = _g1(tmp_path, monkeypatch)
    assert document["descriptor"]["facts"] == found
    assert len(found) == 10
    assert found[1]["label"] == "Runner, world and settings match the lock"
    assert found[1]["detail"] == ("Runner, world and settings match the verification lock.")
    details = document["descriptor"].get("details_copy", "")
    assert "Stop reasons:" not in details
    assert "Not checked:" not in details
    assert "required channels are the default" not in details
    assert "Matched the verification lock" not in details
    assert "with no gap over 0.05 s" not in details
    assert base._validate(document) == []
    candidate = copy.deepcopy(document)
    candidate["descriptor"]["facts"] = found
    assert base._validate(candidate) == []


@pytest.mark.parametrize(
    ("matched", "expected"),
    [
        (["specs"], "Spec files match the verification lock."),
        (["runner"], "Runner matches the verification lock."),
        (["verifier"], "Verifier matches the verification lock."),
        (["world"], "World matches the verification lock."),
        (["configuration"], "Settings match the verification lock."),
        (["runner", "world"], "Runner and world match the verification lock."),
        (["specs", "runner"], "Spec files and runner match the verification lock."),
        (
            ["runner", "verifier", "world"],
            "Runner, verifier and world match the verification lock.",
        ),
        ([], "Nothing matched the verification lock."),
    ],
)
def test_the_pins_pass_sentence_agrees_with_every_subject(
    matched: list[str], expected: str
) -> None:
    """Every known subject uses a verb that agrees with it, including plural spec files."""
    assert writer._matched_lock_sentence(matched) == expected


def test_the_pins_pass_detail_uses_settings_to_match_the_label(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check label says settings; the detail must use the same word, not configuration."""
    found, _ = _g1(tmp_path, monkeypatch)
    (row,) = [
        item for item in found if item["label"] == "Runner, world and settings match the lock"
    ]
    assert row["detail"] == "Runner, world and settings match the verification lock."


@pytest.mark.parametrize("name", _names())
def test_every_example_result_writes_its_rows_as_descriptor_facts(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The result carries the rows collect() built, unchanged, and still passes the contract."""
    found, document = _example(name, tmp_path, monkeypatch)
    if found:
        assert document["descriptor"]["facts"] == found
    else:
        assert "facts" not in document["descriptor"]
    assert len(document["descriptor"]["facts"]) <= rows.MAX_ROWS
    assert base._validate(document) == []


def test_why_prefers_not_applicable_reason_and_ignores_blank_or_punctuation_only() -> None:
    report = writer.Report(
        check={"id": "recording", "applicable": False, "success": True},
        notes=["Not checked: recording, fallback note reason."],
        not_applicable_reason="explicit reason...",
    )
    assert rows._why(report) == "Explicit reason."

    empty = writer.Report(
        check={"id": "recording", "applicable": False, "success": True},
        notes=["Not checked: recording, note reason."],
        not_applicable_reason=" ... ",
    )
    assert rows._why(empty) == "Note reason."
    empty.notes = []
    assert rows._why(empty) == "Nothing in this run applied to it."
