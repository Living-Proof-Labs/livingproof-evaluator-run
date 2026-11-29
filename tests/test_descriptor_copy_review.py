"""The descriptor card after recording 1.0.0 (livingproof-evaluator-run#8, PR 16).

The 400-character success_copy used to have to hold every check sentence plus the
not-checked and settings notes. Those notes now live on descriptor.facts, so the
pass sentences stay on success_copy and the notes are not repeated as details_copy.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import test_completeness as base

from livingproof_evaluator_run import evaluate_evidence

PINS_GOOD = base.FIXTURES.parent / "pins" / "good"
TERMINATION_SENTENCE = "Every trial that ended on its own stopped for a reason the plan allows."
PINS_SENTENCE = "verification lock"
PLAN_SENTENCE = "agree on the trial count"
REAL_MEDIA = base.FIXTURES.parent / "recording" / "real"


def test_a_real_lock_run_without_media_keeps_the_termination_sentence(tmp_path: Path) -> None:
    """A run that matches its lock and has no media still reports that termination passed."""
    folder = tmp_path / "evidence"
    shutil.copytree(PINS_GOOD, folder)
    out = tmp_path / "result.json"
    with base.watching_rows() as load:
        assert evaluate_evidence(folder / "manifest.json", out, None) == 0
        document = load(out)
    copy = document["descriptor"]["success_copy"]
    assert len(copy) <= 400
    assert PINS_SENTENCE in copy
    assert TERMINATION_SENTENCE in copy
    assert "Recordings are usable" in base.not_checked_labels(document)
    assert "details_copy" not in document["descriptor"]
    assert base._validate(document) == []


def test_a_real_lock_run_with_media_but_no_gap_limit_keeps_the_pass_sentences(
    tmp_path: Path,
) -> None:
    """Recording is not applicable without a gap limit; the other pass sentences stay."""
    folder = tmp_path / "evidence"
    shutil.copytree(PINS_GOOD, folder)
    media = tmp_path / "media"
    shutil.copytree(REAL_MEDIA, media)
    out = tmp_path / "result.json"
    with base.watching_rows() as load:
        assert evaluate_evidence(folder / "manifest.json", out, media) == 0
        document = load(out)
    copy = document["descriptor"]["success_copy"]
    assert len(copy) <= 400
    assert PINS_SENTENCE in copy
    assert PLAN_SENTENCE in copy
    assert TERMINATION_SENTENCE in copy
    text = base.facts_text(document)
    assert "max_gap_seconds" in text and "no default" in text
    settings = [row for row in base.facts_of(document) if row["label"] == "Stop reasons allowed"]
    assert settings and settings[0].get("default") is True
    assert "details_copy" not in document["descriptor"]
    termination = next(c for c in document["integrity"]["checks"] if c["id"] == "termination")
    assert "notes" not in termination
    recording = next(c for c in document["integrity"]["checks"] if c["id"] == "recording")
    assert recording["applicable"] is False
    assert recording["not_checked"] == []
    assert base._validate(document) == []


def test_a_real_lock_run_without_media_still_carries_the_stop_reasons_note(
    tmp_path: Path,
) -> None:
    """The default stop-reasons setting is a facts row, not a success_copy note."""
    folder = tmp_path / "evidence"
    shutil.copytree(PINS_GOOD, folder)
    out = tmp_path / "result.json"
    with base.watching_rows() as load:
        assert evaluate_evidence(folder / "manifest.json", out, None) == 0
        document = load(out)
    copy = document["descriptor"]["success_copy"]
    assert len(copy) <= 400
    assert TERMINATION_SENTENCE in copy
    assert PINS_SENTENCE in copy
    assert "Stop reasons:" not in copy
    settings = [row for row in base.facts_of(document) if row["label"] == "Stop reasons allowed"]
    assert settings and settings[0].get("default") is True
    assert "details_copy" not in document["descriptor"]
    assert base._validate(document) == []
