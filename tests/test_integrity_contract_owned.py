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

import json
import os
import shutil
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

from livingproof_evaluator_run.contract import EXAMPLES_ROOT, SCHEMA_ROOT, integrity_rules

ROOT = Path(__file__).resolve().parents[1]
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
    shutil.rmtree(copy / "schema" / "integrity")
    shutil.rmtree(copy / "examples" / "integrity")
    (copy / "integrity_rules.py").unlink()
    return copy.parent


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
            "import livingproof_evaluator_schema as m; print(m.__file__);"
            "assert not (m.SCHEMA_ROOT / 'integrity').is_dir()",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert shadow.returncode == 0, shadow.stderr
    assert shadow.stdout.startswith(str(site))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *READERS],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-2000:]
