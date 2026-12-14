# SPDX-License-Identifier: Apache-2.0
"""The smoke image keeps the released Verifier and robot/simulator stack intact."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "tools/smoke/runtime_constraints.py"
_spec = importlib.util.spec_from_file_location("runtime_constraints", HELPER)
helper = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(helper)


@pytest.mark.parametrize("installed_verifier", ["17.0.2", "18.0.0"])
def test_keep_constrains_the_base_image_verifier_and_robot_stack(installed_verifier: str) -> None:
    versions = {
        "livingproof-robot": "4.0.0",
        "livingproof-sim": "5.0.0",
        "livingproof-sim-mujoco": "6.0.0",
        "livingproof-unitree-g1": "5.0.6",
        "livingproof-verifier": installed_verifier,
    }
    assert helper.keep(version=versions.__getitem__) == [
        f"{name}=={version}" for name, version in versions.items()
    ]


def test_the_command_refuses_unknown_use() -> None:
    done = subprocess.run(
        [sys.executable, str(HELPER), "bogus"], capture_output=True, text=True, check=False
    )
    assert done.returncode == 2
    assert done.stderr.startswith("usage:")


def test_candidate_install_uses_constraints_without_reinstalling_the_runtime() -> None:
    dockerfile = (ROOT / "tools/smoke/Dockerfile").read_text(encoding="utf-8")
    assert "python /tmp/smoke/runtime_constraints.py keep > /tmp/smoke/keep.txt" in dockerfile
    assert "pip install --upgrade-strategy only-if-needed -c /tmp/smoke/keep.txt" in dockerfile
    assert "livingproof-verifier==" not in dockerfile
    assert "/tmp/smoke/g1/" not in dockerfile


def test_required_smoke_and_optional_matrix_use_the_same_image_and_config_revision() -> None:
    dockerfile = (ROOT / "tools/smoke/Dockerfile").read_text(encoding="utf-8")
    image = next(
        line.removeprefix("FROM ") for line in dockerfile.splitlines() if line.startswith("FROM ")
    )
    workflow = (ROOT / ".github/workflows/verify.yml").read_text(encoding="utf-8")
    config = json.loads((ROOT / "tools/smoke/verifier.json").read_text(encoding="utf-8"))
    assert f"image-ref: {image}" in workflow
    assert "cp tools/smoke/verifier.json smoke-g1/verifier/run-integrity.json" in workflow
    assert "config: smoke-g1/verifier/run-integrity.json" in workflow
    assert config["format"] == "livingproof-verifier-config/2.0.0"
    assert "evidence_manifest" not in config["trial"]
    assert config["trial"]["name"] == "unitree-g1-stock-mujoco-hallway"
