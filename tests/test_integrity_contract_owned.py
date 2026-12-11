# SPDX-License-Identifier: Apache-2.0
"""The integrity contract ships with this package, not with livingproof-evaluator (#165).

livingproof-evaluator will drop ``schema/integrity/**``, ``examples/integrity/**`` and
``integrity_rules`` (livingproof-evaluator#185). The tests that read integrity shapes are run
against a copy of the installed livingproof-evaluator with exactly those removed, so they
pass only when every integrity shape comes from ``livingproof_evaluator_run.contract`` and
the generic evaluator-request and evaluator-result schemas still come from
livingproof-evaluator.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

import contract_validation
from livingproof_evaluator_run.contract import EXAMPLES_ROOT, SCHEMA_ROOT, integrity_rules

ROOT = Path(__file__).resolve().parents[1]
RUN_SCHEMA_ID = "https://github.com/Living-Proof-Labs/livingproof-evaluator-run/schema/"
OLD_INTEGRITY_ID = "https://github.com/Living-Proof-Labs/livingproof-evaluator/schema/integrity/"
# Every test module that reads an integrity schema, example or reference rule.
READERS = [
    "tests/test_adopt_contract_1_2_0.py",
    "tests/test_completeness.py",
    "tests/test_completeness_review.py",
    "tests/test_contract_from_package.py",
    "tests/test_pins.py",
    "tests/test_plan_conformance.py",
    "tests/test_recording.py",
    "tests/test_recording_over_limit.py",
    "tests/test_rows.py",
    "tests/test_termination.py",
]


def _generic_contract_only(tmp_path: Path) -> Path:
    """A copy of the installed livingproof-evaluator with its integrity shapes removed."""
    package = Path(str(files("livingproof_evaluator_schema")))
    copy = tmp_path / "site" / "livingproof_evaluator_schema"
    shutil.copytree(package, copy, ignore=shutil.ignore_patterns("__pycache__"))
    # Each may already be gone: livingproof-evaluator#185 removes them from the contract.
    shutil.rmtree(copy / "schema" / "integrity", ignore_errors=True)
    shutil.rmtree(copy / "examples" / "integrity", ignore_errors=True)
    (copy / "integrity_rules.py").unlink(missing_ok=True)
    return copy.parent


def test_the_generic_copy_works_once_the_contract_has_no_integrity_shapes(
    tmp_path: Path, monkeypatch
) -> None:
    """The helper still runs against a contract that no longer ships the integrity shapes."""
    generic = tmp_path / "installed" / "livingproof_evaluator_schema"
    (generic / "schema").mkdir(parents=True)
    (generic / "examples").mkdir()
    (generic / "__init__.py").write_text("")
    (generic / "schema" / "evaluator-result.schema.json").write_text("{}")
    monkeypatch.setitem(globals(), "files", lambda name: generic)
    site = _generic_contract_only(tmp_path / "work")
    copy = site / "livingproof_evaluator_schema"
    assert (copy / "schema" / "evaluator-result.schema.json").is_file()
    assert not (copy / "schema" / "integrity").exists()
    assert not (copy / "integrity_rules.py").exists()


def test_the_package_carries_the_integrity_contract() -> None:
    registry = json.loads((SCHEMA_ROOT / "integrity/checks/registry.json").read_text())
    for entry in registry["checks"]:
        assert (SCHEMA_ROOT / entry["schema"].removeprefix("schema/")).is_file(), entry["id"]
    assert (SCHEMA_ROOT / "integrity/request.schema.json").is_file()
    assert (SCHEMA_ROOT / "integrity/result.schema.json").is_file()
    assert any((EXAMPLES_ROOT / "integrity").iterdir())
    assert callable(integrity_rules.run_summary)


def test_integrity_tests_pass_without_the_evaluators_integrity_shapes(tmp_path: Path) -> None:
    site = _generic_contract_only(tmp_path)
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(filter(None, [str(site), os.environ.get("PYTHONPATH")])),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    shadow = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import livingproof_evaluator_schema as m; print(m.__file__);"
                "assert not (m.SCHEMA_ROOT / 'integrity').is_dir()"
            ),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert shadow.returncode == 0, shadow.stderr
    assert shadow.stdout.startswith(str(site))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *READERS],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-2000:]


def _refs(node: object) -> list[str]:
    if isinstance(node, dict):
        own = [node["$ref"]] if isinstance(node.get("$ref"), str) else []
        return own + [ref for value in node.values() for ref in _refs(value)]
    if isinstance(node, list):
        return [ref for value in node for ref in _refs(value)]
    return []


def test_the_integrity_schemas_live_in_this_repositorys_namespace() -> None:
    schemas = sorted(Path(str(SCHEMA_ROOT)).rglob("*.schema.json"))
    assert len(schemas) == 10
    for path in schemas:
        schema = json.loads(path.read_text())
        relative = path.relative_to(Path(str(SCHEMA_ROOT))).as_posix()
        assert schema["$id"] == RUN_SCHEMA_ID + relative
        assert not [ref for ref in _refs(schema) if ref.startswith(OLD_INTEGRITY_ID)], relative


def test_the_payload_is_validated_by_the_packaged_schema() -> None:
    for name in ("request", "result"):
        document = json.loads((EXAMPLES_ROOT / "integrity/clean" / f"{name}.json").read_text())
        assert contract_validation.validate_document(document) == []
        broken = copy.deepcopy(document)
        broken["integrity"]["verdict"] = "PASS"
        # The locked generic envelope leaves the payload open; only our schema refuses it.
        envelope = "evaluator-request" if name == "request" else "evaluator-result"
        shared = contract_validation.load(f"{envelope}.schema.json")
        assert contract_validation.schema_errors(shared, broken) == []
        errors = contract_validation.validate_document(broken)
        assert errors and all(error.startswith("integrity/") for error in errors), errors
