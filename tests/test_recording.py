"""recording 1.0.0 (livingproof-evaluator-run#8).

Fail-first coverage for the fifth Run Integrity check: each recording that is present is a usable
MCAP file that agrees with ``media.json`` and with the run evidence. The contract is
livingproof-evaluator v1.1.0 (``schema/integrity/checks/recording.schema.json``,
``docs/run-integrity.md``); its reference rules (``livingproof_evaluator_run.contract.integrity_rules``) are run against ours.

Where the evidence comes from (livingproof-sim-mujoco ``media.py``, capability-verifier
``scenario.yml``): the ``media`` job writes ``mcap/trial-NN.mcap`` for every trial and a
``media.json`` (``livingproof-hallway-media/2.0.0``) and uploads them as ``<prefix>mcap-<config>``.
The evidence manifest records neither. The evaluator therefore takes the media directory as
``--media DIR``; without it there is no media and the check is not applicable.

The gap limit is never defaulted in code: it comes from the evidence (``plan.recording.
max_gap_seconds`` on a manifest, ``evidence.recording.max_gap_seconds`` on a request). The limits
used below are test values, not a proposal.

Evidence folders are the synthetic ``tests/fixtures/termination/good`` run; the media is written
by ``tests/recordings.py`` per test, and ``tests/fixtures/recording/real`` is a real recording.
"""

from __future__ import annotations

import ast
import hashlib
import importlib
import inspect
import json
import random
import shutil
from pathlib import Path

import pytest

import recordings as rec
import test_completeness as base
from livingproof_evaluator_run import evaluate, evaluate_evidence
from livingproof_evaluator_run.__main__ import main

SRC = Path(__file__).resolve().parent.parent / "src" / "livingproof_evaluator_run"
EVIDENCE = base.FIXTURES.parent / "termination" / "good"
REAL = base.FIXTURES.parent / "recording" / "real"
EXAMPLES = base.EXAMPLES_ROOT / "recording"
SCHEMA = base.INTEGRITY_SCHEMA_ROOT / "integrity" / "checks" / "recording.schema.json"
CHECK = "recording"
CATEGORIES = [
    "mcap-incomplete",
    "missing-channel",
    "timestamps-backwards",
    "message-gap-exceeded",
    "media-file-mismatch",
    "observation-link-mismatch",
    "recording-over-limit",
]
LIMIT = 0.05  # a test value
OVER_LIMITS = ["chunk-bytes", "total-bytes", "records", "chunks"]


def module():
    return importlib.import_module("livingproof_evaluator_run.recording")


def _evidence(tmp_path: Path, *, gap: object = LIMIT, channels: object = None) -> Path:
    folder = tmp_path / "evidence"
    shutil.copytree(EVIDENCE, folder)
    _declare(folder, gap=gap, channels=channels)
    return folder


def _declare(folder: Path, *, gap: object = LIMIT, channels: object = None, where="plan") -> None:
    path = folder / "manifest.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    declaration: dict = {}
    if gap is not None:
        declaration["max_gap_seconds"] = gap
    if channels is not None:
        declaration["required_channels"] = channels
    if where == "plan":
        document.setdefault("plan", {})["recording"] = declaration
    else:
        document["lock"] = {"content": {"plan": {"recording": declaration}}}
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def _run(folder: Path, tmp_path: Path, media: Path | None) -> dict:
    out = tmp_path / "result.json"
    with base.watching_rows() as load:
        assert evaluate_evidence(folder / "manifest.json", out, media) == 0
        return load(out)


def _checks(document: dict) -> list[dict]:
    return document["integrity"]["checks"]


def _check(document: dict, check_id: str = CHECK) -> dict:
    (found,) = [c for c in _checks(document) if c["id"] == check_id]
    return found


def _categories(check: dict) -> list[str]:
    return [item["category"] for item in check["findings"]]


def _media(tmp_path: Path, folder: Path, **kwargs) -> Path:
    out = tmp_path / "media"
    rec.build_media(out, folder, **kwargs)
    return out


def _doctored(tmp_path: Path, *, gap: object = LIMIT, declared: object = None, **kwargs):
    """A run with media. ``declared`` is the plan's required channels; ``channels`` (in kwargs)
    is what the recordings hold."""
    folder = _evidence(tmp_path, gap=gap, channels=declared)
    media = _media(tmp_path, folder, **kwargs)
    document = _run(folder, tmp_path, media)
    return document, _check(document)


def _conforming_error(document: dict) -> None:
    run = document["integrity"]["run"]
    assert run["test_system_status"] == "ERROR"
    assert run["conclusion"] == "INCONCLUSIVE"
    assert run["success"] is False
    assert "verdict" not in document and "grade" not in document
    assert base._validate(document) == []


def _gap_at(position: int, gap_ns: int) -> dict[int, dict[str, list[int]]]:
    """Trial 2 with a hole of ``gap_ns`` in /base_pose after message ``position``."""
    times = rec.steps(position + 1)
    times += rec.steps(30, start=times[-1] + gap_ns)
    return {2: {rec.POSE: times, rec.JOINTS: rec.steps(position + 31)}}


# A clean run, and no media.


def test_a_clean_run_with_media_passes(tmp_path: Path) -> None:
    document, check = _doctored(tmp_path)
    assert check == {
        "id": "recording",
        "version": "1.2.0",
        "applicable": True,
        "success": True,
        "percentage": 100,
        "limits": {"max_gap_seconds": LIMIT},
        "findings": [],
        "not_checked": [],
        "title": "Recordings are usable",
        "description": (
            "Checks that every required channel recorded messages without gaps over the limit "
            "or backwards timestamps."
        ),
        "summary": (
            "Every recording read is a usable MCAP file that matches media.json,"
            f" with no gap over {LIMIT} s."
        ),
    }
    assert document["integrity"]["run"]["success"] is True
    assert base._validate(document) == []


def test_no_media_is_not_applicable(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    document = _run(folder, tmp_path, None)
    assert _check(document) == {
        "id": "recording",
        "version": "1.2.0",
        "applicable": False,
        "success": True,
        "findings": [],
        "not_checked": [],
        "title": "Recordings are usable",
        "description": (
            "Checks that every required channel recorded messages without gaps over the limit "
            "or backwards timestamps."
        ),
        "summary": (
            "Not checked: no separate recording directory with media.json was provided to this "
            "evaluator, so trial video and observation recording files were not checked here."
        ),
    }
    assert document["integrity"]["run"]["percentage"] == 100
    # No media directory at all is not a finding about the run, so the card carries no note.
    assert "Not checked: recording" not in document["descriptor"]["success_copy"]
    assert base._validate(document) == []


def test_not_applicable_never_carries_limits_or_a_percentage(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    check = _check(_run(folder, tmp_path, None))
    assert "limits" not in check and "percentage" not in check


def test_a_run_without_media_is_otherwise_unchanged(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    document = _run(folder, tmp_path, None)
    assert [c["id"] for c in _checks(document)] == [
        "completeness",
        "pins",
        "plan-conformance",
        "termination",
        "recording",
    ]
    assert all(c["success"] for c in _checks(document))


def test_a_nonexistent_media_directory_is_not_applicable(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    document = _run(folder, tmp_path, tmp_path / "nowhere")
    check = _check(document)
    assert check["applicable"] is False and check["findings"] == []
    assert "media.json" in base.facts_text(document)


def test_a_media_directory_without_media_json_is_not_applicable(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    media = tmp_path / "media"
    rec.write_mcap(media / "mcap" / "recording.mcap")
    check = _check(_run(folder, tmp_path, media))
    assert check["applicable"] is False and check["findings"] == []


# The gap limit comes from the evidence, with no default.


@pytest.mark.parametrize("limit", [0.05, 0.5, 1, 2.5, 0.0999, 3])
def test_limits_equal_the_evidence_value(limit: object, tmp_path: Path) -> None:
    _, check = _doctored(tmp_path, gap=limit)
    assert check["applicable"] is True
    assert check["limits"] == {"max_gap_seconds": limit}
    assert type(check["limits"]["max_gap_seconds"]) is type(limit)


def test_no_declared_limit_means_not_applicable_even_with_media(tmp_path: Path) -> None:
    folder = _evidence(tmp_path, gap=None)
    media = _media(tmp_path, folder, edit=lambda i, p: rec.truncate(p) if i == 1 else None)
    document = _run(folder, tmp_path, media)
    check = _check(document)
    assert check["applicable"] is False
    assert check["findings"] == [] and "limits" not in check
    assert check["not_checked"] == []
    # The truncated trial is completeness's. Recording did not apply because there is no gap limit.
    text = base.facts_text(document)
    assert "max_gap_seconds" in text and "no default" in text
    assert "Recording of trial-" not in text


def test_a_manifest_with_no_recording_declaration_at_all(tmp_path: Path) -> None:
    folder = tmp_path / "evidence"
    shutil.copytree(EVIDENCE, folder)
    media = _media(tmp_path, folder)
    check = _check(_run(folder, tmp_path, media))
    assert check["applicable"] is False


@pytest.mark.parametrize("bad", [0, -1, -0.5, "0.1", True, False, None, [], {}, float("nan")])
def test_an_unusable_limit_is_not_used(bad: object, tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    path = folder / "manifest.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["plan"]["recording"]["max_gap_seconds"] = bad
    path.write_text(json.dumps(document), encoding="utf-8")
    media = _media(tmp_path, folder)
    check = _check(_run(folder, tmp_path, media))
    assert check["applicable"] is False and "limits" not in check


def test_infinity_is_not_a_limit(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    path = folder / "manifest.json"
    text = path.read_text(encoding="utf-8").replace(f"{LIMIT}", "Infinity")
    path.write_text(text, encoding="utf-8")
    media = _media(tmp_path, folder)
    assert _check(_run(folder, tmp_path, media))["applicable"] is False


def test_the_lock_plan_is_the_fallback_and_the_manifest_plan_wins(tmp_path: Path) -> None:
    folder = _evidence(tmp_path, gap=None)
    _declare(folder, gap=0.4, where="lock")
    media = _media(tmp_path, folder)
    assert _check(_run(folder, tmp_path, media))["limits"] == {"max_gap_seconds": 0.4}
    _declare(folder, gap=0.4, where="lock")
    path = folder / "manifest.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["plan"] = {**document["plan"], "recording": {"max_gap_seconds": 0.7}}
    path.write_text(json.dumps(document), encoding="utf-8")
    assert _check(_run(folder, tmp_path, media))["limits"] == {"max_gap_seconds": 0.7}


def test_an_unusable_manifest_limit_falls_back_to_the_lock_plan(tmp_path: Path) -> None:
    folder = _evidence(tmp_path, gap=0)
    path = folder / "manifest.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["lock"] = {"content": {"plan": {"recording": {"max_gap_seconds": 0.4}}}}
    path.write_text(json.dumps(document), encoding="utf-8")
    media = _media(tmp_path, folder)
    assert _check(_run(folder, tmp_path, media))["limits"] == {"max_gap_seconds": 0.4}


def test_the_code_has_no_default_gap_limit() -> None:
    recording = module()
    assert inspect.signature(recording.judge).parameters["max_gap_seconds"].default is (
        inspect.Parameter.empty
    )
    for name in dir(recording):
        value = getattr(recording, name)
        if "GAP" in name.upper() or "LIMIT" in name.upper():
            assert not isinstance(value, (int, float)) or isinstance(value, bool), name
    for path in (SRC / "recording.py", SRC / "mcap_reader.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, float):
                assert node.value not in (0.1, 0.02, 0.05, 0.5), (path.name, node.lineno)


def test_the_limit_in_the_result_is_the_evidence_value_on_the_request_path(tmp_path: Path) -> None:
    request = _request("clean")
    request["integrity"]["evidence"]["recording"]["max_gap_seconds"] = 0.37
    check = _run_request(request, tmp_path)
    assert _check(check)["limits"] == {"max_gap_seconds": 0.37}


# Required channels.


def test_required_channels_default_to_the_two_the_runner_records(tmp_path: Path) -> None:
    assert list(module().DEFAULT_REQUIRED_CHANNELS) == ["/base_pose", "/joint_states"]
    only_pose = {i: {rec.POSE: rec.steps(50)} for i in (1, 2, 3)}
    _, check = _doctored(tmp_path, channels=only_pose)
    assert _categories(check) == ["missing-channel"]
    assert "/joint_states" in check["findings"][0]["summary"]


def test_declared_channels_replace_the_default(tmp_path: Path) -> None:
    only_pose = {i: {rec.POSE: rec.steps(50)} for i in (1, 2, 3)}
    folder = _evidence(tmp_path, channels=["/base_pose"])
    media = _media(tmp_path, folder, channels=only_pose)
    check = _check(_run(folder, tmp_path, media))
    assert check["success"] is True and check["findings"] == []


@pytest.mark.parametrize("bad", [[], "/base_pose", ["base_pose"], [1], ["/"], None, {"a": 1}])
def test_an_unusable_channel_declaration_is_not_used(bad: object, tmp_path: Path) -> None:
    only_pose = {i: {rec.POSE: rec.steps(50)} for i in (1, 2, 3)}
    folder = _evidence(tmp_path, channels=bad)
    media = _media(tmp_path, folder, channels=only_pose)
    check = _check(_run(folder, tmp_path, media))
    assert _categories(check) == ["missing-channel"]


def test_the_summary_says_the_default_channels_were_used(tmp_path: Path) -> None:
    document, _ = _doctored(tmp_path)
    text = base.facts_text(document)
    assert "/base_pose" in text and "/joint_states" in text and "default" in text


# Each category.


def _completeness(document: dict) -> dict[str, str]:
    return {i["trial_id"]: i["category"] for i in _check(document, "completeness")["findings"]}


def _not_checked(check: dict) -> list[tuple[str, str]]:
    return [(i["trial_id"], i["reason"]) for i in check["not_checked"]]


def test_a_truncated_recording_is_completeness_s_and_recording_does_not_judge_it(
    tmp_path: Path,
) -> None:
    """recording 1.1.0: a file with no valid footer is truncated. completeness reports it and the
    run is incomplete; recording lists the trial as not-present and judges nothing about it, so
    it is reported once and never as mcap-incomplete (livingproof-evaluator#34, PR 37)."""
    document, check = _doctored(tmp_path, edit=lambda i, p: rec.truncate(p) if i == 2 else None)
    assert check["findings"] == []
    assert check["applicable"] is False
    assert "percentage" not in check
    assert _not_checked(check) == [("hallway", "not-present")]
    assert _completeness(document) == {"hallway": "truncated-recording"}
    summary = _check(document, "completeness")["findings"][0]["summary"]
    assert summary == "Trial hallway has a truncated recording."
    _conforming_error(document)


def test_a_truncated_recording_is_one_report_not_a_missing_channel_per_channel(
    tmp_path: Path,
) -> None:
    """The cause reads clearly (livingproof-evaluator#34): one report of the truncated trial, by
    completeness, and nothing from recording, not even a missing-channel per required channel."""
    document, check = _doctored(tmp_path, edit=lambda i, p: rec.truncate(p) if i == 2 else None)
    reported = [
        (c["id"], i["trial_id"], i["category"]) for c in _checks(document) for i in c["findings"]
    ]
    assert reported == [("completeness", "hallway", "truncated-recording")]
    assert check["applicable"] is False


def test_a_truncated_recording_that_also_differs_from_media_json_is_still_only_completeness(
    tmp_path: Path,
) -> None:
    folder = _evidence(tmp_path)
    media = _media(tmp_path, folder)
    rec.truncate(media / "mcap" / "recording.mcap")
    document = _run(folder, tmp_path, media)
    assert _check(document)["findings"] == []
    assert _completeness(document) == {"hallway": "truncated-recording"}


def test_a_recording_that_is_not_an_mcap_is_truncated_and_not_a_missing_channel(
    tmp_path: Path,
) -> None:
    def edit(index: int, path: Path) -> None:
        if index == 1:
            path.write_bytes(b"this is not a recording")

    document, check = _doctored(tmp_path, edit=edit)
    assert check["findings"] == []
    assert _not_checked(check) == [("hallway", "not-present")]
    assert _completeness(document) == {"hallway": "truncated-recording"}


def test_an_empty_recording_is_completeness_s_empty_recording(tmp_path: Path) -> None:
    document, check = _doctored(tmp_path, edit=lambda i, p: p.write_bytes(b"") if i == 3 else None)
    assert check["findings"] == []
    assert _not_checked(check) == [("hallway", "not-present")]
    assert _completeness(document) == {"hallway": "empty-recording"}
    summary = _check(document, "completeness")["findings"][0]["summary"]
    assert summary == "Trial hallway has an empty recording."


def test_a_1_1_0_recording_check_never_reports_mcap_incomplete(tmp_path: Path) -> None:
    edits = (
        lambda i, p: rec.truncate(p) if i == 1 else None,
        lambda i, p: rec.without_summary(p) if i == 2 else None,
        lambda i, p: p.write_bytes(b"x") if i == 3 else None,
    )
    for number, edit in enumerate(edits):
        (tmp_path / str(number)).mkdir()
        document, check = _doctored(tmp_path / str(number), edit=edit)
        assert "mcap-incomplete" not in _categories(check)
        assert check["version"] == "1.2.0"
        found = [f["category"] for c in _checks(document) for f in c["findings"]]
        assert "mcap-incomplete" not in found


def test_version_1_0_0_still_judges_a_file_with_no_valid_footer_as_the_contract_published() -> None:
    """1.0.0 stays selectable: it judges the file, reports mcap-incomplete and a missing-channel
    for each required channel, as the contract's 1.0.0 rule does."""
    recording = module()
    trial = recording.Trial("t", False, 10, "a" * 64, [], 10, "a" * 64, "b" * 64, "b" * 64)
    outcome = recording.judge(["/base_pose", "/joint_states"], 0.1, [trial], "1.0.0")
    assert [f["category"] for f in outcome.findings] == [
        "mcap-incomplete",
        "missing-channel",
        "missing-channel",
    ]
    assert outcome.version == "1.0.0" and outcome.not_checked is None


def test_version_1_0_0_from_evidence_reports_a_truncated_file_once(tmp_path: Path) -> None:
    """On the evidence path, 1.0.0 still reports a file the reader could not read as a single
    mcap-incomplete, with no missing-channel (PR 16's truncation-once). The request path and
    judge() without the flag keep the contract's extra missing-channel findings."""
    folder = _evidence(tmp_path, channels=["/base_pose", "/joint_states"])
    media = _media(tmp_path, folder, edit=lambda i, p: rec.truncate(p) if i == 2 else None)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    outcome = module().from_evidence(manifest, media, manifest["trial"], "1.0.0")
    assert [f["category"] for f in outcome.findings] == ["mcap-incomplete"]
    assert outcome.findings[0]["trial_id"] == manifest["trial"]["name"]
    assert "size limit" not in outcome.findings[0]["summary"]  # footer-less, not over-cap
    assert outcome.version == "1.0.0" and outcome.not_checked is None


def test_version_1_0_0_from_evidence_reports_an_over_cap_file_once(tmp_path: Path) -> None:
    """The same truncation-once rule covers a file the reader refused for size: one
    mcap-incomplete, no missing-channel. Rivet's PR 19 rule for selectable 1.0.0."""
    import bombs

    def swap(index: int, path: Path) -> None:
        if index == 2:
            path.write_bytes(bombs.mcap_with_chunk(bombs.zeros_zstd(1 << 28)))

    folder = _evidence(tmp_path, channels=["/base_pose", "/joint_states"])
    media = _media(tmp_path, folder, edit=swap)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    outcome = module().from_evidence(manifest, media, manifest["trial"], "1.0.0")
    assert [f["category"] for f in outcome.findings] == ["mcap-incomplete"]
    assert outcome.findings[0]["trial_id"] == manifest["trial"]["name"]
    assert "size limit" in outcome.findings[0]["summary"]
    assert outcome.version == "1.0.0" and outcome.not_checked is None


def test_a_complete_recording_with_a_missing_channel_is_still_a_missing_channel(
    tmp_path: Path,
) -> None:
    only_pose = {1: {rec.POSE: rec.steps(50)}}
    _, check = _doctored(tmp_path, channels=only_pose)
    assert _categories(check) == ["missing-channel"]


def test_swapped_messages_are_a_backwards_timestamp_and_not_a_gap(tmp_path: Path) -> None:
    """Gaps are measured in log-time order (livingproof-evaluator#34). Swapping two messages makes
    a step back, and in file order a step of two periods; in log time every step is one period, so
    a limit between one and two periods is met."""
    channels = rec.default_channels(50)
    pose = channels[rec.POSE]
    pose[20], pose[21] = pose[21], pose[20]
    _, check = _doctored(tmp_path, gap=0.03, channels={2: channels})
    assert _categories(check) == ["timestamps-backwards"]
    assert check["findings"][0]["trial_id"] == "hallway"


def test_a_real_hole_is_still_a_gap_when_messages_are_written_out_of_order(tmp_path: Path) -> None:
    channels = rec.default_channels(50)
    pose = channels[rec.POSE]
    pose[20], pose[21] = pose[21], pose[20]
    pose[30:] = [t + 100_000_000 for t in pose[30:]]
    _, check = _doctored(tmp_path, gap=0.05, channels={2: channels})
    assert _categories(check) == ["timestamps-backwards", "message-gap-exceeded"]


def test_a_recording_without_a_summary_is_truncated(tmp_path: Path) -> None:
    document, check = _doctored(
        tmp_path, edit=lambda i, p: rec.without_summary(p) if i == 3 else None
    )
    assert check["findings"] == []
    assert _not_checked(check) == [("hallway", "not-present")]
    assert _completeness(document) == {"hallway": "truncated-recording"}


def test_a_missing_channel_is_a_finding_for_that_trial(tmp_path: Path) -> None:
    _, check = _doctored(tmp_path, channels={2: {rec.POSE: rec.steps(40)}})
    assert [(i["category"], i["trial_id"]) for i in check["findings"]] == [
        ("missing-channel", "hallway")
    ]
    assert check["findings"][0]["summary"] == (
        "The required channel /joint_states is absent or has no messages."
    )


def test_a_required_channel_with_no_messages_is_missing(tmp_path: Path) -> None:
    def edit(index: int, path: Path) -> None:
        if index == 3:
            rec.write_empty_channel(path, rec.JOINTS, others={rec.POSE: rec.steps(40)})

    _, check = _doctored(tmp_path, edit=edit)
    assert [(i["category"], i["trial_id"]) for i in check["findings"]] == [
        ("missing-channel", "hallway")
    ]


def test_timestamps_that_go_backwards_are_counted(tmp_path: Path) -> None:
    times = rec.steps(40)
    times[10], times[11], times[25], times[26] = times[11], times[10], times[26], times[25]
    _, check = _doctored(tmp_path, channels={1: {rec.POSE: times, rec.JOINTS: rec.steps(40)}})
    (finding,) = check["findings"]
    assert finding["category"] == "timestamps-backwards"
    assert finding["trial_id"] == "hallway"
    assert finding["summary"] == "Channel /base_pose has 2 timestamps that go backwards."


def test_a_gap_over_the_limit_is_a_finding(tmp_path: Path) -> None:
    gap_ns = 80_000_000
    _, check = _doctored(tmp_path, channels=_gap_at(10, gap_ns))
    (finding,) = check["findings"]
    assert finding["category"] == "message-gap-exceeded"
    assert finding["trial_id"] == "hallway"
    assert finding["summary"] == "Channel /base_pose has a gap of 0.08 s, over the limit of 0.05 s."


@pytest.mark.parametrize("limit", [0.05, 0.1, 0.3, 0.07, 1.5, 0.123456789])
def test_a_gap_equal_to_the_limit_is_not_a_finding(limit: float, tmp_path: Path) -> None:
    gap_ns = round(limit * 1e9)
    _, check = _doctored(tmp_path, gap=limit, channels=_gap_at(10, gap_ns))
    assert check["findings"] == []
    assert check["success"] is True and check["percentage"] == 100


@pytest.mark.parametrize("limit", [0.05, 0.1, 0.3, 0.07, 1.5])
def test_a_gap_one_nanosecond_over_the_limit_is_a_finding(limit: float, tmp_path: Path) -> None:
    gap_ns = round(limit * 1e9) + 1
    _, check = _doctored(tmp_path, gap=limit, channels=_gap_at(10, gap_ns))
    assert _categories(check) == ["message-gap-exceeded"]


def test_a_gap_one_nanosecond_under_the_limit_is_not_a_finding(tmp_path: Path) -> None:
    gap_ns = round(0.1 * 1e9) - 1
    _, check = _doctored(tmp_path, gap=0.1, channels=_gap_at(10, gap_ns))
    assert check["findings"] == []


def test_a_recording_that_differs_from_media_json_is_a_file_mismatch(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    media = _media(tmp_path, folder)
    rec.edit_media(media, lambda d: d["trials"][0]["mcap"].update(sha256="0" * 64))
    check = _check(_run(folder, tmp_path, media))
    (finding,) = check["findings"]
    assert finding["category"] == "media-file-mismatch"
    assert finding["trial_id"] == "hallway"
    assert finding["summary"] == "The recording's size or sha256 differs from media.json."


def test_a_size_that_differs_from_media_json_is_a_file_mismatch(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    media = _media(tmp_path, folder)
    rec.edit_media(media, lambda d: d["trials"][0]["mcap"].update(bytes=1))
    check = _check(_run(folder, tmp_path, media))
    assert [(i["category"], i["trial_id"]) for i in check["findings"]] == [
        ("media-file-mismatch", "hallway")
    ]


def test_a_media_json_without_the_digest_is_a_file_mismatch(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    media = _media(tmp_path, folder)
    rec.edit_media(media, lambda d: d["trials"][0]["mcap"].pop("sha256"))
    assert _categories(_check(_run(folder, tmp_path, media))) == ["media-file-mismatch"]


def test_an_observation_that_differs_from_the_evidence_is_a_link_mismatch(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    media = _media(tmp_path, folder)
    rec.edit_media(media, lambda d: d["trials"][0].update(observation_sha256="f" * 64))
    check = _check(_run(folder, tmp_path, media))
    (finding,) = check["findings"]
    assert finding["category"] == "observation-link-mismatch"
    assert finding["trial_id"] == "hallway"
    assert (
        finding["summary"] == "The observation_sha256 in media.json differs from the run evidence."
    )


def test_a_media_json_without_the_observation_digest_is_a_link_mismatch(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    media = _media(tmp_path, folder)
    rec.edit_media(media, lambda d: d["trials"][0].pop("observation_sha256"))
    assert _categories(_check(_run(folder, tmp_path, media))) == ["observation-link-mismatch"]


def test_every_category_is_reachable_and_in_the_contract() -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    enum = schema["properties"]["findings"]["items"]["properties"]["category"]["enum"]
    assert list(module().CATEGORIES) == CATEGORIES == enum


# Percentage, ordering and what is not recording's business.


def test_percentage_is_the_share_of_judged_recordings_without_a_finding(tmp_path: Path) -> None:
    document, check = _doctored(tmp_path, channels=_gap_at(10, 200_000_000))
    assert check["percentage"] == pytest.approx(0)
    assert document["integrity"]["run"]["percentage"] == pytest.approx(0)
    _conforming_error(document)


def test_one_trial_with_two_findings_counts_once(tmp_path: Path) -> None:
    times = rec.steps(40)
    times[10], times[11] = times[11], times[10]
    channels = {1: {rec.POSE: times}}
    _, check = _doctored(tmp_path, channels=channels)
    assert sorted(_categories(check)) == ["missing-channel", "timestamps-backwards"]
    assert check["percentage"] == pytest.approx(0)


def test_findings_follow_the_trial_order_and_the_contract_order_within_a_trial(
    tmp_path: Path,
) -> None:
    times = rec.steps(40)
    times[10], times[11] = times[11], times[10]
    folder = _evidence(tmp_path)

    def edit(index: int, path: Path) -> None:
        if index == 2:
            rec.write_mcap(path, {rec.POSE: times})

    media = _media(tmp_path, folder, edit=edit)
    rec.edit_media(media, lambda d: d["trials"][0].update(observation_sha256="e" * 64))
    check = _check(_run(folder, tmp_path, media))
    assert _categories(check) == [
        "missing-channel",
        "timestamps-backwards",
        "observation-link-mismatch",
    ]


def test_the_checks_are_reported_in_order(tmp_path: Path) -> None:
    document, _ = _doctored(tmp_path)
    assert [c["id"] for c in _checks(document)] == [
        "completeness",
        "pins",
        "plan-conformance",
        "termination",
        "recording",
    ]


def test_recording_findings_leave_the_trial_statuses_to_completeness(tmp_path: Path) -> None:
    document, check = _doctored(tmp_path, channels=_gap_at(10, 200_000_000))
    assert check["findings"]
    assert [t["test_system_status"] for t in document["integrity"]["trials"]] == ["COMPLETED"]
    assert _check(document, "completeness")["findings"] == []


def test_a_recording_is_judged_only_when_its_file_is_present(tmp_path: Path) -> None:
    """A listed recording whose file is missing is not judged and is not a clean one: recording
    lists it as not-present and completeness reports missing-recording, so the run reads ERROR
    where it used to read COMPLETED and 100 (livingproof-evaluator-run#18)."""
    folder = _evidence(tmp_path)
    media = _media(tmp_path, folder)
    (media / "mcap" / "recording.mcap").unlink()
    document = _run(folder, tmp_path, media)
    check = _check(document)
    assert check["applicable"] is False and check["findings"] == []
    assert "percentage" not in check
    assert _not_checked(check) == [("hallway", "not-present")]
    assert _completeness(document) == {"hallway": "missing-recording"}
    completeness = _check(document, "completeness")
    assert completeness["percentage"] == pytest.approx(0)
    run = document["integrity"]["run"]
    assert (run["test_system_status"], run["conclusion"]) == ("ERROR", "INCONCLUSIVE")
    assert "Recording of hallway" in base.not_checked_labels(document)
    _conforming_error(document)


def test_a_trial_media_json_does_not_list_is_not_recorded_and_completeness_stays_clean(
    tmp_path: Path,
) -> None:
    folder = _evidence(tmp_path)
    media = _media(tmp_path, folder)

    def other(document: dict) -> None:
        document["trials"][0]["observation_sha256"] = "ab" * 32
        document["trials"].append(
            {
                "observation_sha256": "cd" * 32,
                "mcap": {"path": "mcap/other.mcap", "bytes": 1, "sha256": "0" * 64},
            }
        )

    rec.edit_media(media, other)
    document = _run(folder, tmp_path, media)
    check = _check(document)
    assert check["findings"] == [] and check["applicable"] is False
    assert _not_checked(check) == [("hallway", "not-recorded")]
    assert _check(document, "completeness")["findings"] == []
    assert document["integrity"]["run"]["success"] is True
    assert "Recording of hallway" in base.not_checked_labels(document)
    assert base._validate(document) == []


def test_a_missing_recording_is_not_a_recording_finding(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    media = _media(tmp_path, folder, edit=lambda i, p: rec.truncate(p) if i == 2 else None)
    (media / "mcap" / "recording.mcap").unlink()
    document = _run(folder, tmp_path, media)
    check = _check(document)
    assert check["findings"] == []
    assert _not_checked(check) == [("hallway", "not-present")]
    assert check["applicable"] is False
    assert _completeness(document) == {"hallway": "missing-recording"}


def test_with_no_recording_present_nothing_is_judged_and_completeness_says_why(
    tmp_path: Path,
) -> None:
    folder = _evidence(tmp_path)
    media = _media(tmp_path, folder)
    for path in (media / "mcap").iterdir():
        path.unlink()
    document = _run(folder, tmp_path, media)
    check = _check(document)
    assert check["applicable"] is False and check["findings"] == [] and "limits" not in check
    assert _not_checked(check) == [("hallway", "not-present")]
    assert _completeness(document) == {"hallway": "missing-recording"}
    assert document["integrity"]["run"]["percentage"] == 0
    assert base._validate(document) == []


def test_a_recording_for_a_trial_the_plan_does_not_have_is_not_judged(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    media = _media(
        tmp_path,
        folder,
        indexes=(1, 2, 3, 4),
        edit=lambda i, p: rec.truncate(p) if i == 4 else None,
    )
    check = _check(_run(folder, tmp_path, media))
    assert check["findings"] == [] and check["percentage"] == 100


@pytest.mark.parametrize("path", ["../outside.mcap", "/etc/hostname", "", None, 7, "mcap/"])
def test_a_recording_path_that_leaves_the_media_directory_is_not_read(
    path: object, tmp_path: Path
) -> None:
    folder = _evidence(tmp_path)
    media = _media(tmp_path, folder)
    (tmp_path / "outside.mcap").write_bytes(b"x")
    rec.edit_media(media, lambda d: d["trials"][0]["mcap"].update(path=path))
    document = _run(folder, tmp_path, media)
    check = _check(document)
    assert "hallway" not in {i["trial_id"] for i in check["findings"]}
    assert check["applicable"] is False
    assert _not_checked(check) == [("hallway", "not-present")]
    assert _completeness(document) == {"hallway": "missing-recording"}


def test_a_media_json_with_a_malformed_trial_list_is_refused(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    media = _media(tmp_path, folder)
    rec.edit_media(media, lambda d: d.update(trials="nope"))
    check = _check(_run(folder, tmp_path, media))
    assert check["applicable"] is True and check["success"] is False
    assert _categories(check) == ["media-file-mismatch"]


def test_text_from_evidence_is_shown_escaped(tmp_path: Path) -> None:
    folder = _evidence(tmp_path, channels=["/a<b>\u2028x"])
    media = _media(tmp_path, folder)
    document = _run(folder, tmp_path, media)
    assert base._validate(document) == []
    text = json.dumps({**document["descriptor"], "icon": ""})
    assert "<" not in text and ">" not in text
    assert "\\u003c" in text


def test_the_descriptor_keeps_what_was_not_checked_when_the_summary_is_long(
    tmp_path: Path,
) -> None:
    """A not-checked recording is its own facts row, even when many other rows are present."""
    folder = _evidence(tmp_path)
    media = _media(tmp_path, folder)
    rec.edit_media(
        media,
        lambda d: (
            d["trials"][0].update(observation_sha256="ab" * 32),
            d["trials"].append(
                {
                    "observation_sha256": "cd" * 32,
                    "mcap": {"path": "mcap/other.mcap", "bytes": 1, "sha256": "0" * 64},
                }
            ),
        ),
    )
    document = _run(folder, tmp_path, media)
    assert "Recording of hallway" in base.not_checked_labels(document)
    assert base._validate(document) == []


def test_the_command_line_takes_the_media_directory(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    media = _media(tmp_path, folder, edit=lambda i, p: rec.truncate(p) if i == 1 else None)
    out = tmp_path / "result.json"
    assert main([str(folder / "manifest.json"), "--media", str(media), "--out", str(out)]) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    assert _categories(_check(result)) == []
    assert _completeness(result) == {"hallway": "truncated-recording"}
    out2 = tmp_path / "result2.json"
    assert main([str(folder / "manifest.json"), "--out", str(out2)]) == 0
    assert _check(json.loads(out2.read_text(encoding="utf-8")))["applicable"] is False


def test_the_media_directory_is_not_an_input_of_a_request(tmp_path: Path) -> None:
    source = tmp_path / "request.json"
    source.write_text(json.dumps(_request("clean")), encoding="utf-8")
    out = tmp_path / "result.json"
    assert evaluate(source, out, tmp_path / "media") == 0
    assert _check(json.loads(out.read_text(encoding="utf-8")))["applicable"] is True


# A real recording.


def _real_media(tmp_path: Path) -> Path:
    """The real media.json, with the three identical Go1 recordings of that run."""
    media = tmp_path / "real-media"
    shutil.copytree(REAL, media)
    document = json.loads((media / "media.json").read_text(encoding="utf-8"))
    source = media / "mcap" / "trial-01.mcap"
    for entry in document["trials"]:
        target = media / entry["mcap"]["path"]
        if not target.exists():
            shutil.copy(source, target)
        assert hashlib.sha256(target.read_bytes()).hexdigest() == entry["mcap"]["sha256"]
    return media


def _real_outcome(media: Path, gap: object):
    document = json.loads((media / "media.json").read_text(encoding="utf-8"))
    observation = document["trials"][0]["observation_sha256"]
    manifest = {
        "plan": {"recording": {"max_gap_seconds": gap}},
        "trial": {
            "name": "hallway",
            "path": "trials/hallway/trial.json",
            "sha256": observation,
            "outcome": "PASS",
        },
    }
    return module().from_evidence(manifest, media, manifest["trial"])


def test_the_real_run_media_passes(tmp_path: Path) -> None:
    outcome = _real_outcome(_real_media(tmp_path), 0.05)
    assert outcome.applicable and outcome.findings == []
    assert outcome.judged == 1 and outcome.percentage == 100
    assert outcome.limits == {"max_gap_seconds": 0.05}


def test_the_real_gap_equal_to_the_limit_is_not_a_finding(tmp_path: Path) -> None:
    outcome = _real_outcome(_real_media(tmp_path), 0.02)
    assert outcome.findings == []


def test_the_real_gap_over_a_tighter_limit_is_a_finding(tmp_path: Path) -> None:
    outcome = _real_outcome(_real_media(tmp_path), 0.0199)
    assert {i["category"] for i in outcome.findings} == {"message-gap-exceeded"}
    assert len(outcome.findings) == 2  # the one trial, two channels
    assert outcome.findings[0]["summary"] == (
        "Channel /base_pose has a gap of 0.02 s, over the limit of 0.0199 s."
    )


def test_the_real_media_json_names_what_the_check_reads() -> None:
    document = json.loads((REAL / "media.json").read_text(encoding="utf-8"))
    assert document["format"] == "livingproof-hallway-media/2.0.0"
    entry = document["trials"][0]
    assert set(entry) >= {"index", "observation_sha256", "mcap"}
    assert set(entry["mcap"]) == {"path", "bytes", "sha256"}


# The request path: evidence['recording'] and each trial's recording.


def _request(name: str) -> dict:
    return json.loads((EXAMPLES / name / "request.json").read_text(encoding="utf-8"))


def _run_request(request: dict, tmp_path: Path) -> dict:
    source = tmp_path / "request.json"
    source.write_text(json.dumps(request), encoding="utf-8")
    out = tmp_path / "result.json"
    with base.watching_rows() as load:
        assert evaluate(source, out) == 0
        return load(out)


def _as_1_1_0(check: dict, request: dict) -> dict:
    """The contract keeps its earlier examples as published. A 1.0.0 or 1.1.0 check read as 1.2.0
    changes its version and, from 1.0.0, gains the ``not_checked`` the reference rule derives."""
    if check["version"] == "1.2.0":
        return check
    if check["id"] != "recording":
        return check
    if check["version"] == "1.1.0":
        return {**check, "version": "1.2.0"}
    from livingproof_evaluator_run.contract import integrity_rules

    rule = integrity_rules.recording(request["integrity"], "1.2.0")
    return {**check, "version": "1.2.0", "not_checked": rule["not_checked"]}


@pytest.mark.parametrize("name", ["clean", "no-media", "not-checked", "none-judged"])
def test_the_contract_examples_give_the_contract_checks(name: str, tmp_path: Path) -> None:
    request = _request(name)
    document = _run_request(request, tmp_path)
    expected = json.loads((EXAMPLES / name / "result.json").read_text(encoding="utf-8"))
    for check in _checks(expected):
        got = _check(document, check["id"])
        assert isinstance(got.get("title"), str) and got["title"]
        assert isinstance(got.get("description"), str) and got["description"]
        assert isinstance(got.get("summary"), str) and got["summary"]
        stripped = {k: v for k, v in got.items() if k not in {"title", "description", "summary"}}
        assert stripped == _as_1_1_0(check, request)
    assert document["integrity"]["trials"] == expected["integrity"]["trials"]
    run = document["integrity"]["run"]
    assert isinstance(run.get("summary"), str) and run["summary"]
    assert {k: v for k, v in run.items() if k != "summary"} == expected["integrity"]["run"]
    assert base._validate(document) == []


def test_a_1_1_0_request_with_a_present_recording_the_evidence_calls_incomplete_is_malformed(
    tmp_path: Path,
) -> None:
    """The published 1.0.0 ``recording/findings`` request has a present trial whose evidence says
    incomplete. At 1.1.0 that is inconsistent: the evaluator exits 2 and writes no result
    (livingproof-evaluator-run#18, decision 14)."""
    request = _request("findings")
    source = tmp_path / "request.json"
    source.write_text(json.dumps(request), encoding="utf-8")
    out = tmp_path / "result.json"
    assert evaluate(source, out) == 2
    assert not out.exists()
    assert main([str(source), "--out", str(out)]) == 2
    assert not out.exists()


def test_the_published_1_0_0_findings_request_is_still_judged_at_1_0_0() -> None:
    request = _request("findings")
    expected = json.loads((EXAMPLES / "findings" / "result.json").read_text(encoding="utf-8"))
    want = _check(expected)
    assert want["version"] == "1.0.0"
    outcome = module().from_request(request["integrity"], "1.0.0")
    assert outcome.version == "1.0.0" and outcome.not_checked is None
    assert outcome.findings == want["findings"]
    assert outcome.percentage == pytest.approx(want["percentage"])
    assert outcome.limits == want["limits"]
    with pytest.raises(module().MalformedRequest):
        module().from_request(request["integrity"])


def test_only_recordings_completeness_reports_as_present_are_judged(tmp_path: Path) -> None:
    request = _request("findings")
    outcome = module().from_request(request["integrity"], "1.0.0")
    judged = {i["trial_id"] for i in outcome.findings}
    assert "trial-absent-file" not in judged
    present = [
        t["id"] for t in request["integrity"]["trials"] if t["recording"]["state"] == "present"
    ]
    assert len(present) == 7
    assert outcome.percentage == pytest.approx(100 * 1 / 7)


def test_a_missing_recording_with_findings_in_the_evidence_is_still_not_judged(
    tmp_path: Path,
) -> None:
    request = _request("clean")
    request["integrity"]["trials"][0]["recording"] = {"state": "missing"}
    evidence = request["integrity"]["evidence"]["recording"]["trials"][0]
    evidence["mcap"]["state"] = "incomplete"
    document = _run_request(request, tmp_path)
    check = _check(document)
    assert check["findings"] == [] and check["percentage"] == 100
    assert _not_checked(check) == [(request["integrity"]["trials"][0]["id"], "not-present")]
    assert _completeness(document) == {request["integrity"]["trials"][0]["id"]: "missing-recording"}


def test_a_request_without_recording_evidence_is_not_applicable(tmp_path: Path) -> None:
    request = _request("clean")
    del request["integrity"]["evidence"]["recording"]
    check = _check(_run_request(request, tmp_path))
    assert check == {
        "id": "recording",
        "version": "1.2.0",
        "applicable": False,
        "success": True,
        "findings": [],
        "not_checked": [],
        "title": "Recordings are usable",
        "description": (
            "Checks that every required channel recorded messages without gaps over the limit "
            "or backwards timestamps."
        ),
        "summary": "Not checked: the request carries no recording evidence.",
    }


@pytest.mark.parametrize("key", ["max_gap_seconds", "required_channels"])
def test_a_request_that_omits_what_the_contract_requires_is_not_applicable(
    key: str, tmp_path: Path
) -> None:
    request = _request("clean")
    del request["integrity"]["evidence"]["recording"][key]
    check = _check(_run_request(request, tmp_path))
    assert check["applicable"] is False and "limits" not in check and check["findings"] == []


def test_a_request_with_no_trial_in_the_evidence_is_not_applicable(tmp_path: Path) -> None:
    request = _request("clean")
    request["integrity"]["evidence"]["recording"]["trials"] = []
    assert _check(_run_request(request, tmp_path))["applicable"] is False


# The contract's reference rules, against ours.


def _random_request(rng: random.Random) -> dict:
    n = rng.randint(0, 6)
    limit = rng.choice([0.05, 0.1, 0.5, 1, 2.5])
    required = rng.sample(["/base_pose", "/joint_states", "/contacts"], rng.randint(1, 3))
    topics = ["/base_pose", "/joint_states", "/contacts", "/extra"]
    sha = lambda: rng.choice(["a" * 64, "b" * 64])
    trials, entries = [], []
    for i in range(n):
        trial_id = f"t{i}"
        state = rng.choice(["present"] * 4 + ["missing", "truncated", "empty"])
        trials.append({"id": trial_id, "recording": {"state": state}})
        if rng.random() < 0.1:
            continue
        mcap_sha, mcap_bytes = sha(), rng.choice([100, 200])
        channels = []
        for topic in rng.sample(topics, rng.randint(0, 4)):
            channels.append(
                {
                    "topic": topic,
                    "message_count": rng.choice([0, 5, 500]),
                    "backward_steps": rng.choice([0, 0, 0, 1, 3]),
                    "max_gap_seconds": rng.choice([0.02, 0.05, 0.1, 0.1, 0.5, 1, 2.5, 3]),
                }
            )
        link = sha()
        over = rng.random() < 0.1  # recording 1.2.0 only; the earlier rules ignore it
        entries.append(
            {
                **(
                    {"over_limit": {"limit": rng.choice(OVER_LIMITS), "value": rng.randint(1, 99)}}
                    if over
                    else {}
                ),
                "id": trial_id,
                "mcap": {
                    "state": rng.choice(["complete"] * 4 + ["incomplete"]),
                    "bytes": mcap_bytes,
                    "sha256": mcap_sha,
                    "channels": channels,
                },
                "media": {
                    "mcap_bytes": rng.choice([mcap_bytes] * 4 + [mcap_bytes + 1]),
                    "mcap_sha256": rng.choice([mcap_sha] * 4 + [sha()]),
                    "observation_sha256": link,
                },
                "evidence_observation_sha256": rng.choice([link] * 4 + [sha()]),
            }
        )
    evidence: dict = {"media_available": rng.random() < 0.9}
    if evidence["media_available"]:
        evidence.update(required_channels=required, max_gap_seconds=limit, trials=entries)
    else:
        evidence["trials"] = []
    return {"trials": trials, "evidence": {"recording": evidence}}


def _reference(integrity_rules, request: dict, version: str):
    try:
        return integrity_rules.recording(request, version)
    except integrity_rules.MalformedRequest:
        return None


@pytest.mark.parametrize("version", ["1.2.0", "1.1.0", "1.0.0"])
def test_ours_equal_the_contract_reference_rules(version: str) -> None:
    """Each version against the reference rule of that version (the reference defaults to
    1.1.0, so the version is always passed). At 1.1.0 an inconsistent request is rejected by
    both, and only by both."""
    from livingproof_evaluator_run.contract import integrity_rules

    recording = module()
    rng = random.Random(8)
    seen: set[str] = set()
    not_applicable = rejected = 0
    reasons: set[str] = set()
    for _ in range(900):
        request = _random_request(rng)
        expected = _reference(integrity_rules, request, version)
        if expected is None:
            with pytest.raises(recording.MalformedRequest):
                recording.from_request(request, version)
            rejected += 1
            continue
        outcome = recording.from_request(request, version)
        assert outcome.version == version
        assert outcome.applicable is expected["applicable"], request
        assert outcome.findings == expected["findings"], request
        assert outcome.not_checked == expected.get("not_checked"), request
        if expected["applicable"]:
            assert outcome.percentage == pytest.approx(expected["percentage"]), request
            assert outcome.limits == expected["limits"], request
        else:
            assert outcome.limits is None
            not_applicable += 1
        seen.update(item["category"] for item in expected["findings"])
        reasons.update(item["reason"] for item in expected.get("not_checked", []))
    if version == "1.0.0":
        assert seen == set(CATEGORIES) - {"recording-over-limit"}
        assert rejected == 0 and not reasons
    else:
        gone = {"mcap-incomplete"} | ({"recording-over-limit"} if version == "1.1.0" else set())
        assert seen == set(CATEGORIES) - gone
        assert rejected > 20
        assert reasons == {"not-present", "not-recorded"}
    assert not_applicable > 20


def test_the_default_version_is_the_current_one_and_is_the_references_default() -> None:
    from livingproof_evaluator_run.contract import integrity_rules

    recording = module()
    rng = random.Random(9)
    assert recording.RECORDING_VERSION == "1.2.0"
    compared = 0
    for _ in range(200):
        request = _random_request(rng)
        try:
            expected = integrity_rules.recording(request)
        except integrity_rules.MalformedRequest:
            with pytest.raises(recording.MalformedRequest):
                recording.from_request(request)
            continue
        assert recording.from_request(request).not_checked == expected["not_checked"]
        compared += 1
    assert compared > 50


# Cases the first pass left open (found by mutating the code).


def test_a_recording_that_is_a_link_out_of_the_media_directory_is_not_read(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    media = _media(tmp_path, folder)
    outside = tmp_path / "outside.mcap"
    rec.write_mcap(outside)
    target = media / "mcap" / "recording.mcap"
    target.unlink()
    target.symlink_to(outside)
    document = _run(folder, tmp_path, media)
    assert "hallway" not in {i["trial_id"] for i in _check(document)["findings"]}
    assert _not_checked(_check(document)) == [("hallway", "not-present")]
    assert _completeness(document) == {"hallway": "missing-recording"}
    assert "Recording of hallway" in base.not_checked_labels(document)


@pytest.mark.parametrize("bad", [0, -1, -0.5, "0.1", True, None, float("nan"), float("inf")])
def test_a_request_with_an_unusable_limit_is_not_applicable(bad: object, tmp_path: Path) -> None:
    request = _request("clean")
    request["integrity"]["evidence"]["recording"]["max_gap_seconds"] = bad
    check = _check(_run_request(request, tmp_path))
    assert check["applicable"] is False and "limits" not in check and check["findings"] == []


@pytest.mark.parametrize("flag", [1, "true", "yes", None, [True]])
def test_media_available_must_be_true_itself(flag: object, tmp_path: Path) -> None:
    request = _request("clean")
    request["integrity"]["evidence"]["recording"]["media_available"] = flag
    assert _check(_run_request(request, tmp_path))["applicable"] is False


def test_a_recording_for_a_trial_with_no_result_row_is_not_judged(tmp_path: Path) -> None:
    folder = _evidence(tmp_path)
    media = _media(tmp_path, folder)
    path = folder / "manifest.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["trial"]["path"] = "trials/hallway/missing.json"
    document["trial"]["sha256"] = "0" * 64
    path.write_text(json.dumps(document), encoding="utf-8")
    rec.edit_media(
        media,
        lambda d: d["trials"].append(
            {
                "observation_sha256": "cd" * 32,
                "mcap": {"path": "mcap/other.mcap", "bytes": 1, "sha256": "0" * 64},
            }
        ),
    )
    result = _run(folder, tmp_path, media)
    check = _check(result)
    assert check["applicable"] is False and check["findings"] == []
    assert [i["category"] for i in _check(result, "completeness")["findings"]] == ["missing-trial"]
