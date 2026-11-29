# SPDX-License-Identifier: Apache-2.0
"""The smoke proof rejects false successes, using tiny synthetic artifact fixtures."""

import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("consumer", ROOT / "tools/assert_consumer.py")
consumer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(consumer)
SHA = "a" * 40
G1 = "Living-Proof-Labs/livingproof-unitree-g1"
G1_COMMIT = "d554c8243a12849dc7fe8acc1921bb3d4e5239a7"
VERSION = "1.9.5.dev3"
RESULT_VERSION = "1.9.5-dev.3"
CHECKS = ["completeness", "pins", "plan-conformance", "termination", "recording"]
# The passed row each check writes to descriptor.facts (rows.CHECK_LABELS), #88.
ROW_LABELS = [
    "Trial evidence is complete",
    "Runner, world and settings match the lock",
    "Trials match the plan",
    "Trials ended for allowed reasons",
    "Recordings are usable",
]


def card_row(label, state="passed"):
    """One Run Integrity card row as capability-report v3.27.0 renders it."""
    words = {"passed": "Passed", "failed": "Failed"}[state]
    return (
        f"<li class='eval-check is-{state}'><span class='eval-check-icon' aria-hidden='true'>"
        "<svg viewBox='0 0 16 16'></svg></span><div class='eval-check-body'>"
        f"<p class='eval-check-title'><span class='eval-sr'>{words}: </span>{label}</p>"
        "<p class='eval-check-detail'>ok.</p></div></li>"
    )


def page(labels):
    """A report with the card's rows and the raw JSON viewer, which repeats every label."""
    rows = "".join(card_row(label) for label in labels)
    viewer = "".join(f"&quot;label&quot;: &quot;{label}&quot;,\n" for label in ROW_LABELS)
    return (
        f"<h1>Run Integrity</h1><ul class='eval-checklist'>{rows}</ul>"
        f"<details class='raw-json'><pre>{viewer}</pre></details>"
    )


def _write(root, uri, data):
    path = root / uri
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def artifacts(tmp_path):
    line = f"{consumer.REPOSITORY}@{SHA}/livingproof-evaluator.json"
    plan = {
        "evaluators": {"lines": [line]},
        "robot": {
            "repository": G1,
            "ref": G1_COMMIT,
            "callerRepository": consumer.REPOSITORY,
            "callerSha": SHA,
        },
        "definitions": [{"execution": "capability-verifier", "configurations": ["stock"]}],
    }
    evidence = tmp_path / "unitree-g1-stock-mujoco-hallway/stock/evidence"
    inputs = [
        {"role": role, "uri": uri, "sha256": _write(evidence, uri, role.encode())}
        for role, uri in [("manifest", "manifest.json"), ("observations", "trials/trial-01.json")]
    ]
    result = {
        "format": "livingproof-evaluator-result/1.2.0",
        "evaluator": {
            "id": consumer.IDENTITY,
            "kind": "integrity",
            "version": RESULT_VERSION,
        },
        "inputs": inputs,
        "integrity": {
            "run": {"test_system_status": "COMPLETED", "success": True, "percentage": 100.0},
            "checks": [{"id": name, "applicable": True, "success": True} for name in CHECKS],
        },
        "descriptor": {
            "facts": [
                *({"state": "passed", "label": label, "detail": "ok."} for label in ROW_LABELS),
                {"state": "setting", "label": "Stop reasons allowed", "detail": "Goal reached"},
            ]
        },
    }
    report = {
        "source_bundle": {
            "assessment": {
                "integrity_results": {consumer.IDENTITY: result},
                "advisory_results": {},
                "advisory_provenance": {},
            }
        }
    }
    (evidence.parent / "report.html").write_text(page(ROW_LABELS))
    return tmp_path, plan, report


def run(fixture, version=VERSION):
    root, plan, report = fixture
    (root / "plan.json").write_text(json.dumps(plan))
    (root / "unitree-g1-stock-mujoco-hallway/stock/report.json").write_text(json.dumps(report))
    return consumer.verify(root / "plan.json", root, SHA, version)


def assessment(fixture):
    return fixture[2]["source_bundle"]["assessment"]


def result(fixture):
    return assessment(fixture)["integrity_results"][consumer.IDENTITY]


def test_accepts_bound_success(artifacts):
    summary = run(artifacts)
    assert summary["commit"] == SHA
    assert summary["version"] == RESULT_VERSION


def test_accepts_a_release_version(artifacts):
    result(artifacts)["evaluator"]["version"] = "1.9.5"
    assert run(artifacts, "1.9.5")["version"] == "1.9.5"


@pytest.mark.parametrize(
    "line",
    [
        f"{'Living-Proof-Labs/livingproof-evaluator-run'}@v1.9.4/livingproof-evaluator.json",
        f"Living-Proof-Labs/livingproof-evaluator-run@{'b' * 40}/livingproof-evaluator.json",
        f"Living-Proof-Labs/livingproof-evaluator-health@{SHA}/livingproof-evaluator.json",
    ],
)
def test_rejects_a_declaration_for_another_commit_or_evaluator(artifacts, line):
    artifacts[1]["evaluators"]["lines"] = [line]
    with pytest.raises(ValueError):
        run(artifacts)


@pytest.mark.parametrize("kind", ["extra", "none", "fixture", "two", "config", "self", "tag"])
def test_rejects_the_wrong_plan(artifacts, kind):
    plan = artifacts[1]
    if kind == "extra":
        plan["evaluators"]["lines"].append("another evaluator")
    elif kind == "none":
        plan["evaluators"]["lines"] = []
    elif kind == "fixture":
        plan["definitions"][0]["execution"] = "fixture"
    elif kind == "two":
        plan["definitions"].append(dict(plan["definitions"][0]))
    elif kind == "self":
        plan["robot"] = {**plan["robot"], "repository": consumer.REPOSITORY, "ref": SHA}
    elif kind == "tag":
        plan["robot"]["ref"] = "v2.3.34"
    else:
        plan["definitions"][0]["configurations"] = ["stock", "playground"]
    with pytest.raises(ValueError):
        run(artifacts)


@pytest.mark.parametrize(
    "kind",
    [
        "not-run",
        "missing",
        "extra-integrity",
        "advisory",
        "advisory-provenance",
        "kind",
        "failed",
        "status",
        "version",
        "check-missing",
        "check-skipped",
        "check-failed",
        "tamper",
        "missing-input",
        "unsafe",
        "no-html",
        "two-reports",
    ],
)
def test_rejects_false_proof(artifacts, kind):
    root = artifacts[0]
    state = assessment(artifacts)
    outcome = result(artifacts)
    if kind == "not-run":
        state["integrity_not_run"] = {"evaluator": "x", "job_result": "failure", "reason": "r"}
    elif kind == "missing":
        state["integrity_results"] = {}
    elif kind == "extra-integrity":
        state["integrity_results"]["other"] = {}
    elif kind == "advisory":
        state["advisory_results"] = {"livingproof-health": {}}
    elif kind == "advisory-provenance":
        state["advisory_provenance"] = {"livingproof-health": {}}
    elif kind == "kind":
        outcome["evaluator"]["kind"] = "advisory"
    elif kind == "failed":
        outcome["integrity"]["run"]["success"] = False
    elif kind == "status":
        outcome["integrity"]["run"]["test_system_status"] = "ERROR"
    elif kind == "version":
        outcome["evaluator"]["version"] = "1.9.4"
    elif kind == "check-missing":
        outcome["integrity"]["checks"] = outcome["integrity"]["checks"][:-1]
    elif kind == "check-skipped":
        outcome["integrity"]["checks"][-1]["applicable"] = False
    elif kind == "check-failed":
        outcome["integrity"]["checks"][0]["success"] = False
    elif kind == "tamper":
        (root / "unitree-g1-stock-mujoco-hallway/stock/evidence/manifest.json").write_bytes(b"x")
    elif kind == "missing-input":
        (root / "unitree-g1-stock-mujoco-hallway/stock/evidence/manifest.json").unlink()
    elif kind == "unsafe":
        outcome["inputs"][0]["uri"] = "../report.html"
    elif kind == "no-html":
        (root / "unitree-g1-stock-mujoco-hallway/stock/report.html").unlink()
    else:
        other = root / "second"
        other.mkdir()
        (other / "report.json").write_text("{}")
    with pytest.raises((ValueError, OSError)):
        run(artifacts)


def test_rejects_a_report_with_a_scenario_card(artifacts):
    # Reports Action v4 (capability-verifier v4) adds no Scenario card unless one is declared.
    root, plan, report = artifacts
    report["source_bundle"]["results"] = [
        {"evaluator_results": [{"evaluator": {"id": "livingproof-scenario", "kind": "scenario"}}]}
    ]
    with pytest.raises(ValueError, match="Scenario card"):
        run((root, plan, report))


def test_accepts_results_with_no_scenario_card(artifacts):
    root, plan, report = artifacts
    report["source_bundle"]["results"] = [{"evaluator_results": []}]
    assert run((root, plan, report))["version"] == RESULT_VERSION


def test_reports_the_rows_the_result_wrote(artifacts):
    """The proof says how many descriptor.facts rows reached the released report (#88)."""
    assert run(artifacts)["facts"] == len(ROW_LABELS) + 1


@pytest.mark.parametrize(
    "kind",
    ["no-descriptor", "no-facts", "empty-facts", "row-missing", "row-not-passed", "row-not-shown"],
)
def test_rejects_a_result_without_its_rows(artifacts, kind):
    """Run Integrity rows must be written as descriptor.facts and shown in the report (#88)."""
    outcome = result(artifacts)
    facts = outcome["descriptor"]["facts"]
    if kind == "no-descriptor":
        del outcome["descriptor"]
    elif kind == "no-facts":
        del outcome["descriptor"]["facts"]
    elif kind == "empty-facts":
        outcome["descriptor"]["facts"] = []
    elif kind == "row-missing":
        outcome["descriptor"]["facts"] = facts[1:]
    elif kind == "row-not-passed":
        facts[2]["state"] = "not_checked"
    else:
        html = artifacts[0] / "unitree-g1-stock-mujoco-hallway/stock/report.html"
        html.write_text(html.read_text().replace(ROW_LABELS[-1], "Recordings"))
    with pytest.raises(ValueError):
        run(artifacts)


@pytest.mark.parametrize("kind", ["card-copy-removed", "not-a-card-row", "card-row-failed"])
def test_rejects_a_row_missing_from_the_card_while_the_json_viewer_has_it(artifacts, kind):
    """Only the card's li.eval-check row counts, not the raw JSON viewer's copy (#97)."""
    label = ROW_LABELS[2]
    html = artifacts[0] / "unitree-g1-stock-mujoco-hallway/stock/report.html"
    text = html.read_text()
    if kind == "card-copy-removed":
        text = text.replace(card_row(label), "")
    elif kind == "not-a-card-row":
        text = text.replace(card_row(label), f"<li>{label}</li>")
    else:
        text = text.replace(card_row(label), card_row(label, "failed"))
    assert f"&quot;{label}&quot;" in text
    html.write_text(text)
    with pytest.raises(ValueError, match="report omits the row"):
        run(artifacts)


def test_finds_a_row_label_the_report_escaped(artifacts):
    """The report escapes plain text, so the proof looks for the escaped label."""
    label = "Runner & world match"
    result(artifacts)["descriptor"]["facts"][1]["label"] = label
    html = artifacts[0] / "unitree-g1-stock-mujoco-hallway/stock/report.html"
    html.write_text(html.read_text().replace(ROW_LABELS[1], "Runner &amp; world match"))
    consumer.ROW_LABELS = {**consumer.ROW_LABELS, "pins": label}
    try:
        assert run(artifacts)["facts"] == len(ROW_LABELS) + 1
    finally:
        consumer.ROW_LABELS = {**consumer.ROW_LABELS, "pins": ROW_LABELS[1]}


def test_rejects_a_report_that_does_not_name_run_integrity(artifacts):
    (artifacts[0] / "unitree-g1-stock-mujoco-hallway/stock/report.html").write_text("<h1>x</h1>")
    with pytest.raises(ValueError):
        run(artifacts)


@pytest.mark.parametrize("commit", ["", "v1.9.4", "a" * 39, "A" * 40])
def test_rejects_a_commit_that_is_not_a_full_sha(artifacts, commit):
    root, plan, report = artifacts
    (root / "plan.json").write_text(json.dumps(plan))
    (root / "unitree-g1-stock-mujoco-hallway/stock/report.json").write_text(json.dumps(report))
    with pytest.raises(ValueError):
        consumer.verify(root / "plan.json", root, commit, VERSION)


WORKFLOW = (ROOT / ".github/workflows/verify.yml").read_text()
# The released report.yml, pinned by full SHA with its release tag as the comment. Renovate
# bumps both together; test_reports_section checks that every Reports Action pin agrees.
REPORT_WORKFLOW = "Living-Proof-Labs/verification-reports-action/.github/workflows/report.yml"
REPORT_PIN = re.compile(r"report\.yml@([0-9a-f]{40}) # (v\d+\.\d+\.\d+)\s*$", re.MULTILINE)


def job(name):
    body = WORKFLOW.split(f"\n  {name}:\n", 1)[1]
    return re.split(r"^  (?=[\w-]+:\s*$)", body, flags=re.MULTILINE)[0]


def check_report_pin(smoke):
    """Fail unless the smoke job calls the released report.yml pinned by SHA and tag."""
    uses = re.findall(r"^\s*uses: (.*)$", smoke, flags=re.MULTILINE)
    assert len(uses) == 1
    assert uses[0].startswith(REPORT_WORKFLOW + "@"), uses[0]
    assert REPORT_PIN.search(uses[0]), uses[0]


def test_smoke_job_uses_the_released_workflow_pinned_by_sha():
    smoke = job("smoke")
    check_report_pin(smoke)
    assert "needs: verify" in smoke
    assert "definitions: tests/consumer/*.toml" in smoke
    assert "artifact-name: run-integrity-smoke-report" in smoke
    assert "media: true" in smoke
    assert "comment: false" in smoke


CURRENT_PIN = re.compile(r"report\.yml@\S+ # \S+")
OTHER_RELEASE = "report.yml@0123456789abcdef0123456789abcdef01234567 # v3.13.3"


def _with_pin(smoke, pin):
    swapped, count = CURRENT_PIN.subn(pin, smoke)
    assert count == 1
    return swapped


@pytest.mark.parametrize(
    "pin",
    [
        OTHER_RELEASE,
        "report.yml@" + "f" * 40 + " # v4.0.0",
        "report.yml@" + "0" * 40 + " # v10.20.30",
    ],
)
def test_smoke_job_accepts_any_release_pinned_by_full_sha(pin):
    # Renovate bumps the SHA and the tag together; the test must not hold the value (#87).
    check_report_pin(_with_pin(job("smoke"), pin))


@pytest.mark.parametrize(
    "pin",
    [
        "report.yml@v3.13.3",
        "report.yml@v3.13.3 # v3.13.3",
        "report.yml@main # v3.13.3",
        "report.yml@" + "a" * 39 + " # v3.13.3",
        "report.yml@" + "a" * 41 + " # v3.13.3",
        "report.yml@" + "A" * 40 + " # v3.13.3",
        "report.yml@" + "a" * 40,
        "report.yml@" + "a" * 40 + " # 3.13.3",
        "report.yml@" + "a" * 40 + " # v3.13",
        "report.yml@" + "a" * 40 + " # main",
        "report.yml@" + "a" * 40 + " # v3.13.3-rc.1",
    ],
)
def test_smoke_job_refuses_a_pin_that_is_not_a_full_sha_and_release_tag(pin):
    swapped = _with_pin(job("smoke"), pin)
    with pytest.raises(AssertionError):
        check_report_pin(swapped)


def _second_uses(smoke):
    line = next(x for x in smoke.splitlines() if x.strip().startswith("uses: "))
    return smoke.replace(line, line + "\n" + line, 1)


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s.replace(
            "Living-Proof-Labs/verification-reports-action/",
            "Someone-Else/verification-reports-action/",
        ),
        lambda s: s.replace("/verification-reports-action/", "/verification-reports-action-fork/"),
        lambda s: s.replace("/workflows/report.yml@", "/workflows/other-report.yml@"),
        lambda s: s.replace("/workflows/report.yml@", "/workflows/x/report.yml@"),
        _second_uses,
    ],
    ids=["other-owner", "other-repo", "other-workflow", "nested-path", "second-uses"],
)
def test_smoke_job_refuses_another_workflow_or_a_second_uses(change):
    # The pin must name the released report.yml of the Reports Action, called once.
    smoke = job("smoke")
    changed = change(smoke)
    assert changed != smoke
    with pytest.raises(AssertionError):
        check_report_pin(changed)


def test_smoke_grades_the_pinned_g1_not_the_evaluator_repository():
    smoke = job("smoke")
    assert "repository: Living-Proof-Labs/livingproof-unitree-g1" in smoke
    assert "ref: d554c8243a12849dc7fe8acc1921bb3d4e5239a7" in smoke


def test_smoke_declares_only_run_integrity_at_the_commit_under_test():
    smoke = job("smoke")
    declared = re.findall(r"^\s+evaluators: (.*)$", smoke, flags=re.MULTILINE)
    assert declared == [
        "Living-Proof-Labs/livingproof-evaluator-run@"
        "${{ github.event.pull_request.head.sha || github.sha }}/livingproof-evaluator.json"
    ]


def test_smoke_runs_on_same_repository_pull_requests_and_never_on_forks():
    smoke = job("smoke")
    assert "github.event.pull_request.head.repo.full_name == github.repository" in smoke
    assert "pull_request_target" not in WORKFLOW
    assert "secrets: inherit" not in WORKFLOW


def test_smoke_permissions_are_job_scoped():
    assert re.search(r"^permissions:\n  contents: read\n", WORKFLOW, flags=re.MULTILINE)
    smoke = job("smoke")
    assert "contents: read\n      pull-requests: write" in smoke
    proof = job("smoke-proof")
    assert "pull-requests" not in proof
    assert "needs: smoke" in proof


def test_smoke_proof_checks_out_the_commit_under_test_and_uploads_nothing_unpinned():
    proof = job("smoke-proof")
    assert "ref: ${{ github.event.pull_request.head.sha || github.sha }}" in proof
    assert "fetch-depth: 0" in proof
    assert "persist-credentials: false" in proof
    assert "tools/assert_consumer.py" in proof
    assert "GITHUB_STEP_SUMMARY" in proof
    assert "run-integrity-smoke-report" in proof
    for line in re.findall(r"^\s+- uses: (\S+)(?: #.*)?$", proof, flags=re.MULTILINE):
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", line), line


def test_definition_and_lock_are_the_one_trial_smoke():
    folder = ROOT / "tests/consumer"
    lock = json.loads((folder / "unitree-g1-stock-mujoco-hallway.lock.json").read_bytes())
    definition = folder / lock["definition"]["path"]
    assert hashlib.sha256(definition.read_bytes()).hexdigest() == lock["definition"]["sha256"]
    assert "evaluators" not in lock
    assert lock["plan"]["trials"]["count"] == 1
    assert lock["robot"]["configurations"] == ["stock"]


def test_smoke_proof_cannot_be_masked_by_a_pipe():
    """GitHub's default `bash -e` has no pipefail, so `check | tee` would hide a failed check."""
    proof = job("smoke-proof")
    step = proof.split("- name: Require this commit's successful Run Integrity result")[1]
    assert "set -euo pipefail" in step
    assert not re.search(r"assert_consumer\.py[^\n]*\|", step)


def _cli(plan, reports, commit, version=VERSION, args=None):
    command = [
        sys.executable,
        str(ROOT / "tools/assert_consumer.py"),
        "--plan",
        str(plan),
        "--reports",
        str(reports),
        "--commit",
        commit,
        "--installed-version",
        version,
    ]
    if args:
        command = [sys.executable, str(ROOT / "tools/assert_consumer.py"), *args]
    return subprocess.run(command, capture_output=True, text=True, check=False)


def _write_artifacts(fixture):
    root, plan, report = fixture
    (root / "plan.json").write_text(json.dumps(plan))
    (root / "unitree-g1-stock-mujoco-hallway/stock/report.json").write_text(json.dumps(report))
    return root / "plan.json", root


def test_cli_accepts_bound_success(artifacts):
    """The gate runs the tool as a process, so a bound success must exit 0 with JSON."""
    plan, reports = _write_artifacts(artifacts)
    done = _cli(plan, reports, SHA)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["commit"] == SHA
    assert done.stderr == ""


@pytest.mark.parametrize(
    "kind",
    [
        "wrong-commit",
        "short-commit",
        "empty-plan",
        "malformed-plan",
        "missing-plan",
        "missing-fields",
        "empty-reports",
        "wrong-version",
        "empty-version",
        "missing-argument",
    ],
)
def test_cli_rejects_false_or_unreadable_input(artifacts, kind):
    """A failed check must exit non-zero so `set -euo pipefail` fails the smoke-proof step."""
    plan, reports = _write_artifacts(artifacts)
    commit, version, args = SHA, VERSION, None
    if kind == "wrong-commit":
        commit = "b" * 40
    elif kind == "short-commit":
        commit = SHA[:7]
    elif kind == "empty-plan":
        plan.write_text("")
    elif kind == "malformed-plan":
        plan.write_text("{not json")
    elif kind == "missing-plan":
        plan.unlink()
    elif kind == "missing-fields":
        plan.write_text("{}")
    elif kind == "empty-reports":
        reports = artifacts[0] / "empty-reports"
        reports.mkdir()
    elif kind == "wrong-version":
        version = "1.9.4"
    elif kind == "empty-version":
        version = ""
    else:
        args = ["--plan", str(plan), "--reports", str(reports), "--commit", SHA]
    done = _cli(plan, reports, commit, version, args=args)
    assert done.returncode != 0
    assert done.stdout == ""
    if kind == "missing-argument":
        assert "installed-version" in done.stderr
    else:
        assert done.stderr.startswith("Run Integrity smoke proof failed:")
