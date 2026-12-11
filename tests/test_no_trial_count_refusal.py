# SPDX-License-Identifier: Apache-2.0

"""An evidence manifest with no planned trial count is refused: exit 2, the cause on stderr, no
result and no traceback (Vera's N1 on livingproof-unitree-g1 PR 222).

A verifier run without a simulator records the configured manifest as it is. The G1 one now has
only ``format`` and ``id``, and Run Integrity 1.17.3 stopped on it with a ``ValueError``
traceback and exit 1 instead of the documented refusal.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
G1_CONFIGURED = {
    "format": "livingproof-hallway-evidence/2.0.0",
    "id": "unitree-g1-stock-mujoco-hallway",
}


def _cli(manifest: dict, folder: Path) -> tuple[subprocess.CompletedProcess, Path]:
    source = folder / "manifest.json"
    source.write_text(json.dumps(manifest), encoding="utf-8")
    out = folder / "result.json"
    command = [sys.executable, "-m", "livingproof_evaluator_run", str(source), "--out", str(out)]
    env = {"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin"}
    done = subprocess.run(command, capture_output=True, text=True, env=env, check=False)
    return done, out


@pytest.mark.parametrize(
    "manifest",
    [
        G1_CONFIGURED,
        {**G1_CONFIGURED, "plan": {"trials": {}}, "trials": {"results": []}},
        {**G1_CONFIGURED, "plan": {"trials": {"count": "3"}}, "trials": None},
    ],
    ids=["g1-configured", "empty-plan-and-trials", "count-not-an-integer"],
)
def test_a_manifest_with_no_trial_count_is_refused_with_exit_2(manifest, tmp_path):
    done, out = _cli(manifest, tmp_path)
    assert done.returncode == 2
    assert "Traceback" not in done.stderr
    assert done.stderr == (
        "livingproof-evaluator-run: evidence manifest has no plan.trials.count or "
        "trials.count; no result written\n"
    )
    assert done.stdout == ""
    assert not out.exists()
