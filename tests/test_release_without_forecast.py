# SPDX-License-Identifier: Apache-2.0
"""A normal main push resolves no forecast before `release` (#106).

collaboration-guidelines docs/releases.md (v9.12.0, L174-180): the read-only
version workflow is for pull requests to main and workflow_dispatch replay-tag
retries. On normal main pushes, do not resolve a separate forecast before
`release`; pass the release's outputs downstream instead.
"""

import json
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "verify.yml"
CANDIDATE = "/.github/workflows/semantic-release-candidate.yml@"


def jobs():
    return yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)["jobs"]


def forecast_jobs():
    return {name: job for name, job in jobs().items() if CANDIDATE in job.get("uses", "")}


def test_the_forecast_runs_only_for_pull_requests_and_replay_retries():
    found = forecast_jobs()
    assert found, "no semantic-release-candidate caller"
    for name, job in found.items():
        condition = job.get("if", "")
        assert condition, f"{name} has no if, so it runs on main pushes"
        assert "github.event_name == 'push'" not in condition, name
        assert "github.event_name == 'pull_request'" in condition, name
        assert "github.event_name == 'workflow_dispatch'" in condition, name


def test_the_gate_lets_a_main_push_skip_the_forecast():
    gate = jobs()["verification-gate"]
    allowed = json.loads(gate["env"]["ALLOWED_SKIPS"])
    for name in forecast_jobs():
        assert name in allowed.get("push", []), name


def test_nothing_after_the_release_reads_the_forecast():
    all_jobs = jobs()
    for name in ("release", "manual-release"):
        text = json.dumps(all_jobs[name])
        for forecast in forecast_jobs():
            assert f"needs.{forecast}." not in text, (name, forecast)
