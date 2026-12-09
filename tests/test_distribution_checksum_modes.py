# SPDX-License-Identifier: Apache-2.0
"""Protect the separate checksum proofs of the producer and the PyPI receiver."""

import hashlib
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "tools/check_distributions.sh"


def test_pypi_receiver_authenticates_before_checking_two_staged_archives():
    workflow = ROOT / ".github/workflows/publish-pypi.yml"
    steps = yaml.load(workflow.read_text(), Loader=yaml.BaseLoader)["jobs"]["prepare"]["steps"]
    (stage,) = (step for step in steps if step.get("id") == "stage")
    (verify,) = (step for step in steps if "tools/check_distributions.sh" in step.get("run", ""))
    assert "tools/prepare_pypi.py" in stage["run"]
    assert "verify-only" in verify["run"]
    assert steps.index(stage) < steps.index(verify)
    assert verify.get("continue-on-error", "false") == "false"


@pytest.mark.parametrize(
    ("mode", "manifest", "error"),
    [
        ("verify-only", "absent", "BadZipFile"),
        ("verify-sealed", "valid", "BadZipFile"),
        ("verify-sealed", "absent", "Expected a regular SHA256SUMS"),
        ("verify-sealed", "partial", "SHA256SUMS does not seal"),
        ("verify-sealed", "wrong-digest", "SHA256SUMS does not seal"),
    ],
)
def test_distribution_check_requires_the_manifest_only_for_producers(
    tmp_path, mode, manifest, error
):
    # Deliberately invalid archives mark when the checker reaches metadata validation.
    # A checksum failure must stop earlier, so these cases never install or fetch.
    version = "1.2.3"
    wheel = tmp_path / f"livingproof_evaluator_run-{version}-py3-none-any.whl"
    sdist = tmp_path / f"livingproof_evaluator_run-{version}.tar.gz"
    wheel.write_bytes(b"wheel marker")
    sdist.write_bytes(b"source marker")
    rows = [
        f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in (wheel, sdist)
    ]
    if manifest == "partial":
        rows.pop()
    if manifest == "wrong-digest":
        rows[-1] = f"{'0' * 64}  {sdist.name}\n"
    if manifest != "absent":
        (tmp_path / "SHA256SUMS").write_text("".join(rows), encoding="ascii")
    result = subprocess.run(
        ["bash", str(CHECK), str(tmp_path), version, mode],
        capture_output=True,
        check=False,
        text=True,
    )
    assert result.returncode != 0
    assert error in result.stderr
    if error != "BadZipFile":
        assert "BadZipFile" not in result.stderr
