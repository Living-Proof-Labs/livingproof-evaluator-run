# SPDX-License-Identifier: Apache-2.0
"""The smoke proof (tools/smoke_proof.py) on run folders laid out as verify-action writes them."""

from __future__ import annotations

import hashlib
import importlib.metadata
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

import test_completeness as base
from livingproof_evaluator_run import evaluate_evidence

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("smoke_proof", ROOT / "tools/smoke_proof.py")
proof = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(proof)

VERSION = importlib.metadata.version("livingproof-evaluator-run")
TRIAL = "unitree-g1-stock-mujoco-hallway"
RESULT = f"evaluators/livingproof-run-integrity/{TRIAL}.json"


def _write_run(root: Path, document: dict, *, version: str | None = None) -> Path:
    """A run folder: run.json naming one Run Integrity result, as livingproof-verifier writes."""
    result = root / RESULT
    result.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(document, indent=2) + "\n").encode()
    result.write_bytes(data)
    run = {
        "format": "livingproof-run-result/2.0.0",
        "id": "01a264cb-b948-71bf-94b0-1483bb9ecc91",
        "trial": {"name": TRIAL},
        "verdict": "INCONCLUSIVE",
        "started_at": "2026-12-11T00:00:00Z",
        "provenance": {},
        "evaluators": [
            {
                "id": "livingproof-run-integrity",
                "version": version or document["evaluator"]["version"],
                "grading": "none",
                "verdict": "INCONCLUSIVE",
                "result_format": document.get("format"),
                "artifacts": [RESULT],
            }
        ],
        "artifacts": [
            {
                "id": RESULT,
                "role": "evaluator-result",
                "evaluator": "livingproof-run-integrity",
                "trial": TRIAL,
                "path": RESULT,
                "sha256": hashlib.sha256(data).hexdigest(),
                "media_type": "application/json",
            }
        ],
    }
    (root / "run.json").write_text(json.dumps(run), encoding="utf-8")
    return root / "run.json"


def _result(tmp_path: Path, manifest: Path = base.GOOD) -> dict:
    out = tmp_path / "result.json"
    assert evaluate_evidence(manifest, out) == 0
    return json.loads(out.read_text(encoding="utf-8"))


def _run(tmp_path: Path, document: dict | None = None, **kwargs) -> Path:
    return _write_run(tmp_path / "run", document or _result(tmp_path), **kwargs)


def test_a_real_result_at_the_candidate_version_is_proof(tmp_path: Path) -> None:
    found = proof.prove(_run(tmp_path), VERSION)
    (result,) = found["results"]
    assert list(result["checks"]) == list(proof.CHECKS)
    assert found["version"] == proof.semver(VERSION)


def test_a_check_that_grades_fail_is_still_proof(tmp_path: Path) -> None:
    document = _result(tmp_path, base.MISSING)
    assert document["integrity"]["run"]["test_system_status"] == "ERROR"
    (result,) = proof.prove(_run(tmp_path, document), VERSION)["results"]
    assert result["checks"]["completeness"] == "failed"
    assert result["run"] == "ERROR"


def test_a_not_applicable_check_is_a_status(tmp_path: Path) -> None:
    (result,) = proof.prove(_run(tmp_path), VERSION)["results"]
    assert "not applicable" in result["checks"].values()


def test_a_missing_check_is_refused(tmp_path: Path) -> None:
    document = _result(tmp_path)
    document["integrity"]["checks"] = [
        c for c in document["integrity"]["checks"] if c["id"] != "recording"
    ]
    with pytest.raises(proof.ProofError, match="missing checks: recording"):
        proof.prove(_run(tmp_path, document), VERSION)


def test_a_skipped_check_is_refused(tmp_path: Path) -> None:
    document = _result(tmp_path)
    for name in ("applicable", "success"):
        del document["integrity"]["checks"][1][name]
    with pytest.raises(proof.ProofError):
        proof.prove(_run(tmp_path, document), VERSION)
    with pytest.raises(proof.ProofError, match="no status"):
        proof._statuses(document)


def test_a_check_reported_twice_is_refused() -> None:
    document = {
        "integrity": {
            "checks": [
                {"id": n, "applicable": True, "success": True} for n in (*proof.CHECKS, "pins")
            ]
        }
    }
    with pytest.raises(proof.ProofError, match="twice"):
        proof._statuses(document)


def test_the_wrong_version_is_refused(tmp_path: Path) -> None:
    with pytest.raises(proof.ProofError, match="not 9.9.9"):
        proof.prove(_run(tmp_path), "9.9.9")


def test_a_result_version_that_differs_from_run_json_is_refused(tmp_path: Path) -> None:
    document = _result(tmp_path)
    expected = document["evaluator"]["version"]
    document["evaluator"]["version"] = "0.0.1"
    with pytest.raises(proof.ProofError, match="not livingproof-run-integrity"):
        proof.prove(_run(tmp_path, document, version=expected), VERSION)


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["evaluator"].update(kind="integrity"),
        lambda d: d.update(format="livingproof-evaluator-result/1.2.0"),
        lambda d: d.pop("inputs"),
        lambda d: d["integrity"]["run"].update(verdict="PASS"),
        lambda d: d["integrity"]["checks"][0].update(version="0.0.0-bogus"),
    ],
    ids=["kind", "format-1x", "no-inputs", "payload-verdict", "check-schema"],
)
def test_an_invalid_envelope_is_refused(tmp_path: Path, change) -> None:
    document = _result(tmp_path)
    change(document)
    with pytest.raises(proof.ProofError, match="contract|2.x"):
        proof.prove(_run(tmp_path, document), VERSION)


def test_a_tampered_result_is_refused(tmp_path: Path) -> None:
    run_json = _run(tmp_path)
    (run_json.parent / RESULT).write_text("{}", encoding="utf-8")
    with pytest.raises(proof.ProofError, match="sha256"):
        proof.prove(run_json, VERSION)


def test_a_run_json_that_breaks_the_run_contract_is_refused(tmp_path: Path) -> None:
    run_json = _run(tmp_path)
    run = json.loads(run_json.read_text(encoding="utf-8"))
    del run["started_at"]
    run_json.write_text(json.dumps(run), encoding="utf-8")
    with pytest.raises(proof.ProofError, match="does not conform.*started_at"):
        proof.prove(run_json, VERSION)


def test_a_run_without_run_integrity_is_refused(tmp_path: Path) -> None:
    run_json = _run(tmp_path)
    run = json.loads(run_json.read_text(encoding="utf-8"))
    run["evaluators"] = []
    run_json.write_text(json.dumps(run), encoding="utf-8")
    with pytest.raises(proof.ProofError, match="0 times"):
        proof.prove(run_json, VERSION)


def test_a_result_outside_the_run_folder_is_refused(tmp_path: Path) -> None:
    run_json = _run(tmp_path)
    run = json.loads(run_json.read_text(encoding="utf-8"))
    run["evaluators"][0]["artifacts"] = ["../result.json"]
    run["artifacts"][0]["path"] = "../result.json"
    run_json.write_text(json.dumps(run), encoding="utf-8")
    with pytest.raises(proof.ProofError, match=r"does not conform.*artifacts/0/path"):
        proof.prove(run_json, VERSION)


def test_an_extra_check_id_is_refused() -> None:
    document = {
        "integrity": {
            "checks": [
                {"id": n, "applicable": True, "success": True} for n in (*proof.CHECKS, "bogus")
            ]
        }
    }
    with pytest.raises(proof.ProofError, match="unexpected checks: bogus"):
        proof._statuses(document)


def test_a_result_that_is_a_symlink_is_refused(tmp_path: Path) -> None:
    run_json = _run(tmp_path)
    result = run_json.parent / RESULT
    copy = run_json.parent / "copy.json"
    copy.write_bytes(result.read_bytes())
    result.unlink()
    result.symlink_to(copy)
    assert result.is_symlink()
    with pytest.raises(proof.ProofError, match="does not conform.*is a symlink"):
        proof.prove(run_json, VERSION)


def test_two_run_integrity_entries_are_refused(tmp_path: Path) -> None:
    run_json = _run(tmp_path)
    run = json.loads(run_json.read_text(encoding="utf-8"))
    run["evaluators"].append(dict(run["evaluators"][0]))
    run_json.write_text(json.dumps(run), encoding="utf-8")
    with pytest.raises(proof.ProofError, match="2 times"):
        proof.prove(run_json, VERSION)


def test_a_result_from_another_evaluator_is_refused(tmp_path: Path) -> None:
    document = _result(tmp_path)
    document["evaluator"]["id"] = "livingproof-other-evaluator"
    with pytest.raises(proof.ProofError, match="is from livingproof-other-evaluator"):
        proof.prove(_run(tmp_path, document), VERSION)


def test_an_entry_with_no_artifacts_is_refused(tmp_path: Path) -> None:
    run_json = _run(tmp_path)
    run = json.loads(run_json.read_text(encoding="utf-8"))
    run["evaluators"][0]["artifacts"] = []
    run_json.write_text(json.dumps(run), encoding="utf-8")
    with pytest.raises(proof.ProofError, match="wrote no result"):
        proof.prove(run_json, VERSION)


def test_the_command_exits_non_zero_on_a_refused_proof(tmp_path: Path) -> None:
    run_json = _run(tmp_path)
    ok = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/smoke_proof.py"),
            "--run-json",
            str(run_json),
            "--version",
            VERSION,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok.returncode == 0, ok.stderr
    assert json.loads(ok.stdout)["results"]
    bad = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/smoke_proof.py"),
            "--run-json",
            str(run_json),
            "--version",
            "9.9.9",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 1
    assert bad.stderr.startswith("Run Integrity smoke proof failed:")


def test_results_4x_producer_schema_with_svg_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Results 4.x moves artifact ownership onto artifacts[*].producer and drops entry.artifacts."""
    run_json = _run(tmp_path)
    run = json.loads(run_json.read_text(encoding="utf-8"))
    run["format"] = "livingproof-run-result/2.0.0"
    del run["evaluators"][0]["artifacts"]
    result_artifact = dict(run["artifacts"][0])
    result_artifact["producer"] = result_artifact.pop("evaluator")
    result_artifact["media_type"] = "application/json"
    result_artifact["title"] = "Run Integrity result"
    result_artifact["description"] = "Raw integrity result document."
    result_artifact.pop("id", None)
    result_artifact.pop("trial", None)
    svg_path = tmp_path / "evaluators/livingproof-run-integrity/output/recording-timeline.svg"
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    svg_path.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>\n", encoding="utf-8")
    svg_rel = svg_path.relative_to(tmp_path).as_posix()
    run["artifacts"] = [
        result_artifact,
        {
            "path": svg_rel,
            "sha256": "0" * 64,
            "media_type": "image/svg+xml",
            "size_bytes": svg_path.stat().st_size,
            "title": "Recording over time",
            "description": "Recording timeline across trial time.",
            "role": "evaluator-output",
            "producer": "livingproof-run-integrity",
        },
    ]
    run_json.write_text(json.dumps(run), encoding="utf-8")
    monkeypatch.setattr(proof, "conformance_problems", lambda root: [])
    proved = proof.prove(run_json, VERSION)
    assert len(proved["results"]) == 1
    assert proved["results"][0]["checks"] == {
        "completeness": "passed",
        "pins": "not applicable",
        "plan-conformance": "not applicable",
        "termination": "passed",
        "recording": "not applicable",
    }
