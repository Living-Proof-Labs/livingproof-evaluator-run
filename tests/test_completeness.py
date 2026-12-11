"""completeness 1.1.0 (livingproof-evaluator-run#3, adopted at 1.1.0 in #18).

Fail-first fixtures: one good evidence run, and one doctored missing-trial
run. Results must be livingproof-evaluator-result/1.1.0 documents that pass
the livingproof-evaluator v1.1.0 conformance kit.
"""

from __future__ import annotations

import importlib
import json
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import contract_validation

from livingproof_evaluator_run import rows
from livingproof_evaluator_run.contract import EXAMPLES_ROOT as _PACKAGE_EXAMPLES

_writer = importlib.import_module("livingproof_evaluator_run.evaluate")
_ROWS: dict[int, list[dict]] = {}

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "completeness"
GOOD = FIXTURES / "good" / "manifest.json"
MISSING = FIXTURES / "missing-trial" / "manifest.json"
# The integrity schemas, example requests and results, and reference rules are this package's
# own contract (#165). SCHEMA_ROOT is the generic contract from livingproof-evaluator.
EXAMPLES_ROOT = Path(str(_PACKAGE_EXAMPLES / "integrity"))
SCHEMA_ROOT = contract_validation.SCHEMA_ROOT
INTEGRITY_SCHEMA_ROOT = contract_validation.INTEGRITY_SCHEMA_ROOT


def _evaluate(manifest: Path, out: Path) -> int:
    from livingproof_evaluator_run import evaluate_evidence

    return evaluate_evidence(manifest, out)


def _validate(document: dict) -> list[str]:
    return contract_validation.validate_document(document)


@contextmanager
def watching_rows() -> Iterator[Callable[[Path], dict]]:
    """Load a result written inside the block, bound to the rows collect() built for it."""
    seen: dict[str, Any] = {}
    real = _writer._write_result

    def spy(out: Path, **kwargs: Any) -> int:
        seen["reports"] = kwargs["reports"]
        return real(out, **kwargs)

    _writer._write_result = spy  # type: ignore[method-assign]
    try:

        def load(out: Path) -> dict:
            document = json.loads(out.read_text(encoding="utf-8"))
            reports = seen.get("reports")
            if reports is not None:
                _ROWS[id(document)] = rows.collect(reports)
            return document

        yield load
    finally:
        _writer._write_result = real  # type: ignore[method-assign]


def facts_of(source: dict | list) -> list[dict]:
    """Collected rows for a result, whether or not they were written as descriptor.facts."""
    if isinstance(source, list):
        return list(source)
    bound = _ROWS.get(id(source))
    if bound is not None:
        return list(bound)
    return list((source.get("descriptor") or {}).get("facts") or [])


def facts_text(document: dict) -> str:
    """Labels, details and a Default marker, for tests that used to read the card prose."""
    parts: list[str] = []
    for row in facts_of(document):
        parts.append(f"{row.get('label', '')} {row.get('detail', '')}")
        if row.get("default") is True:
            parts.append("default")
    return " ".join(parts)


def not_checked_labels(document: dict) -> list[str]:
    return [row["label"] for row in facts_of(document) if row["state"] == "not_checked"]


def test_good_fixture_completes_with_a_conforming_result(tmp_path: Path) -> None:
    out = tmp_path / "result.json"
    code = _evaluate(GOOD, out)
    assert code == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["format"] == "livingproof-evaluator-result/1.2.0"
    assert result["evaluator"]["id"] == "livingproof-run-integrity"
    assert result["evaluator"]["kind"] == "integrity"
    assert result["evaluator"]["display_name"] == "Run Integrity"
    assert result["evaluator"]["publisher"] == "Living Proof Labs"
    assert result["descriptor"]["title"] == "Run Integrity"
    assert result["descriptor"]["tier"] == "test_system_status"
    run = result["integrity"]["run"]
    assert run["test_system_status"] == "COMPLETED"
    assert run["success"] is True
    assert run["percentage"] == 100
    assert "conclusion" not in run
    check = result["integrity"]["checks"][0]
    assert check["id"] == "completeness"
    assert check["version"] == "1.1.0"
    assert check["success"] is True
    assert check["findings"] == []
    assert _validate(result) == []


def test_missing_trial_fixture_is_error_and_inconclusive(tmp_path: Path) -> None:
    out = tmp_path / "result.json"
    code = _evaluate(MISSING, out)
    assert code == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["format"] == "livingproof-evaluator-result/1.2.0"
    run = result["integrity"]["run"]
    assert run["test_system_status"] == "ERROR"
    assert run["conclusion"] == "INCONCLUSIVE"
    assert run["success"] is False
    check = result["integrity"]["checks"][0]
    assert check["id"] == "completeness"
    assert check["success"] is False
    categories = {finding["category"] for finding in check["findings"]}
    assert "missing-trial" in categories
    assert all(finding["classification"] == "test_system" for finding in check["findings"])
    # The evaluator invalidates the run; it does not grade the robot.
    assert "verdict" not in result
    assert "grade" not in result
    assert "verdict" not in result["integrity"]
    assert _validate(result) == []


def test_mismatched_observation_digest_is_missing_observations(tmp_path: Path) -> None:
    dest = tmp_path / "evidence"
    import shutil

    shutil.copytree(GOOD.parent, dest)
    manifest_path = dest / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["trial"]["sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    out = tmp_path / "result.json"
    assert _evaluate(manifest_path, out) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    categories = {f["category"] for f in result["integrity"]["checks"][0]["findings"]}
    assert categories == {"missing-observations"}
    assert result["integrity"]["run"]["conclusion"] == "INCONCLUSIVE"
    assert _validate(result) == []


def test_cli_writes_the_good_fixture_result(tmp_path: Path) -> None:
    import subprocess

    out = tmp_path / "result.json"
    done = subprocess.run(
        [sys.executable, "-m", "livingproof_evaluator_run", str(GOOD), "--out", str(out)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["integrity"]["run"]["success"] is True
    assert _validate(result) == []
