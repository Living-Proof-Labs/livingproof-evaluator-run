"""The result is a ``livingproof-evaluator-result/2.x`` envelope with no ``evaluator.kind``.

livingproof-evaluator 4.x refuses a 1.x envelope and any ``evaluator.kind``. Every document this
package writes, and every example request it ships, is checked against the installed schema.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import contract_validation
import test_completeness as base
import test_inconclusive_run as inconclusive

RESULT_2X = re.compile(r"livingproof-evaluator-result/2\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
REQUEST_2X = re.compile(r"livingproof-evaluator-request/2\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")


def _envelope_errors(document: dict) -> list[str]:
    schema = contract_validation.load("evaluator-result.schema.json")
    return contract_validation.schema_errors(schema, document)


def _assert_2x_without_kind(document: dict) -> None:
    assert RESULT_2X.fullmatch(document["format"]), document["format"]
    assert "kind" not in document["evaluator"]
    assert _envelope_errors(document) == []
    assert base._validate(document) == []


def test_an_evidence_manifest_run_writes_a_2x_envelope_with_no_kind(tmp_path: Path) -> None:
    out = tmp_path / "result.json"
    assert base._evaluate(base.GOOD, out) == 0
    _assert_2x_without_kind(json.loads(out.read_text(encoding="utf-8")))


def test_every_example_request_gives_a_2x_envelope_with_no_kind(tmp_path: Path) -> None:
    names = inconclusive._names()
    assert names
    for name in names:
        document = inconclusive._run(name, tmp_path)
        _assert_2x_without_kind(document)


def test_the_installed_envelope_refuses_what_this_package_no_longer_writes(
    tmp_path: Path,
) -> None:
    out = tmp_path / "result.json"
    assert base._evaluate(base.GOOD, out) == 0
    document = json.loads(out.read_text(encoding="utf-8"))
    assert _envelope_errors({**document, "evaluator": {**document["evaluator"], "kind": "x"}})
    assert _envelope_errors({**document, "format": "livingproof-evaluator-result/1.2.0"})


def test_every_published_example_is_2x_and_has_no_kind() -> None:
    results = sorted(base.EXAMPLES_ROOT.rglob("result.json"))
    requests = sorted(base.EXAMPLES_ROOT.rglob("request.json"))
    assert results and requests
    for path in results:
        document = json.loads(path.read_text(encoding="utf-8"))
        assert RESULT_2X.fullmatch(document["format"]), path
        assert "kind" not in document["evaluator"], path
        assert _envelope_errors(document) == [], path
    for path in requests:
        document = json.loads(path.read_text(encoding="utf-8"))
        assert REQUEST_2X.fullmatch(document["format"]), path
        assert "kind" not in document["evaluator"], path
        schema = contract_validation.load("evaluator-request.schema.json")
        assert contract_validation.schema_errors(schema, document) == [], path


def test_the_command_line_writes_a_2x_envelope_with_no_kind(tmp_path: Path) -> None:
    out = tmp_path / "result.json"
    proc = subprocess.run(
        [sys.executable, "-m", "livingproof_evaluator_run", str(base.GOOD), "--out", str(out)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    _assert_2x_without_kind(json.loads(out.read_text(encoding="utf-8")))
