# SPDX-License-Identifier: Apache-2.0
"""Edges of the descriptor.facts emit (#88) that the example and G1 cases do not reach.

Every example request and the G1 replay produce at least one row, so the "no rows, no
field" rule and the smoke proof's copy of the check labels were not exercised. Added in
review (Vera).
"""

from __future__ import annotations

import importlib
import importlib.util
import json
from pathlib import Path

import pytest
import test_completeness as base

from livingproof_evaluator_run import evaluate, rows

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = base.CONTRACT / "examples" / "integrity"
writer = importlib.import_module("livingproof_evaluator_run.evaluate")
spec = importlib.util.spec_from_file_location("consumer", ROOT / "tools/assert_consumer.py")
consumer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(consumer)


def _clean_result(tmp_path: Path) -> dict:
    request = EXAMPLES / "clean" / "request.json"
    assert request.is_file(), request
    out = tmp_path / "result.json"
    assert evaluate(request, out) == 0
    return json.loads(out.read_text(encoding="utf-8"))


def test_no_rows_leaves_descriptor_facts_out_not_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(writer.rows, "collect", lambda reports: [])
    document = _clean_result(tmp_path)
    assert "facts" not in document["descriptor"]
    assert base._validate(document) == []


def test_rows_are_written_unchanged_and_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict = {}
    real = rows.collect

    def spy(reports):
        seen["rows"] = real(reports)
        return seen["rows"]

    monkeypatch.setattr(writer.rows, "collect", spy)
    document = _clean_result(tmp_path)
    assert seen["rows"], "the clean example builds rows"
    assert document["descriptor"]["facts"] == seen["rows"]


def test_the_smoke_proof_labels_are_the_labels_the_evaluator_writes() -> None:
    assert set(consumer.CHECKS) == set(rows.CHECK_LABELS)
    assert consumer.ROW_LABELS == rows.CHECK_LABELS
