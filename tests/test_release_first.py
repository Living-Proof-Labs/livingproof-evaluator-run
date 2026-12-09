# SPDX-License-Identifier: Apache-2.0
"""Release-first on main (#106): the Pages manual is built after `release`.

The guidelines' rule: verification gates `release`, `release` tags main first,
and every main job that builds a versioned artifact depends on it and uses its
`version`, `git-tag` and `commit`. Pull requests keep their candidate preview,
and the workflow_dispatch retry keeps rebuilding an existing published tag.
"""

import json
import re
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "verify.yml"
VERIFICATION = {"verify", "smoke-proof", "reports-site"}
DRAFTED_AT_THIS_COMMIT = (
    "needs.release.result == 'success'",
    "needs.release.outputs.draft-created == 'true'",
    "needs.release.outputs.version != ''",
    "needs.release.outputs.git-tag == format('v{0}', needs.release.outputs.version)",
    "needs.release.outputs.commit == github.sha",
)
PUBLISHED_AT_THIS_COMMIT = (*DRAFTED_AT_THIS_COMMIT, "needs.publish-release.result == 'success'")


def jobs():
    return yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)["jobs"]


def needs(job):
    value = job["needs"]
    return {value} if isinstance(value, str) else set(value)


def test_verification_gates_the_release_not_the_manual():
    release = jobs()["release"]
    assert needs(release) == VERIFICATION
    assert release["with"] == {"draft-release": "true"}
    assert "needs.manual" not in json.dumps(release)
    assert "semver-version" not in json.dumps(release)


def test_the_main_manual_is_built_after_the_release_from_its_outputs():
    manual = jobs()["manual-release"]
    assert needs(manual) == {"release", "publish-release"}
    assert manual["uses"] == "./.github/workflows/docs.yml"
    assert manual["with"]["version"] == "${{ needs.release.outputs.version }}"
    assert manual["with"]["source-commit"] == "${{ needs.release.outputs.commit }}"
    assert "needs.version" not in json.dumps(manual)
    assert "github.event_name == 'push' && github.ref == 'refs/heads/main'" in manual["if"]
    for condition in PUBLISHED_AT_THIS_COMMIT:
        assert condition in manual["if"], condition


def test_the_candidate_manual_no_longer_runs_on_a_main_push():
    manual = jobs()["manual"]
    assert "github.event_name == 'push'" not in manual["if"]
    assert "github.event_name == 'pull_request' && github.base_ref == 'main'" in manual["if"]
    assert "github.event_name == 'workflow_dispatch'" in manual["if"]
    assert manual["with"]["version"] == "${{ needs.version.outputs.semver-version }}"


def test_a_main_push_deploys_the_manual_built_after_the_release():
    deploy = jobs()["deploy"]
    assert needs(deploy) == {"manual", "manual-release", "release", "publish-release"}
    push = re.search(r"\(github\.event_name == 'push'.*?\)\s*\|\|", deploy["if"], re.DOTALL)
    assert push, deploy["if"]
    for condition in PUBLISHED_AT_THIS_COMMIT:
        assert condition in push[0], condition
    assert "needs.manual-release.result == 'success'" in push[0]
    assert "needs.manual." not in push[0]
    for name in ("SOURCE_SHA", "MANUAL_VERSION", "PRODUCER_ATTEMPT", "ARTIFACT_NAME"):
        assert deploy["env"][name].startswith("${{ needs.manual-release.outputs."), name
    pages = next(s for s in deploy["steps"] if "actions/deploy-pages@" in s.get("uses", ""))
    assert pages["with"]["artifact_name"].startswith("${{ needs.manual-release.outputs.pages-name")


def test_the_gate_lets_a_main_push_skip_the_candidate_manual():
    gate = jobs()["verification-gate"]
    allowed = json.loads(gate["env"]["ALLOWED_SKIPS"])
    assert allowed["push"] == ["version", "manual"]
    assert "manual-release" not in needs(gate)


def test_no_forecast_runs_on_a_main_push():
    # releases.md L176-180: a normal main push resolves no forecast before `release`.
    version = jobs()["version"]
    assert version["if"] == (
        "(github.event_name == 'pull_request' && github.base_ref == 'main') || "
        "(github.ref == 'refs/heads/main' && github.event_name == 'workflow_dispatch')"
    )


def test_release_packages_are_built_once_as_read_only_evidence_for_the_exact_new_tag():
    package = jobs()["package-release"]
    assert needs(package) == {"release"}
    assert "github.event_name == 'push' && github.ref == 'refs/heads/main'" in package["if"]
    for condition in DRAFTED_AT_THIS_COMMIT:
        assert condition in package["if"]
    assert package["permissions"] == {"contents": "read"}
    checkout, _, identity, build, seal, retain = package["steps"]
    assert checkout["with"]["ref"] == "${{ needs.release.outputs.git-tag }}"
    assert checkout["with"]["persist-credentials"] == "false"
    assert "refs/tags/$RELEASE_TAG^{commit}" in identity["run"]
    assert "package-python@" in build["uses"]
    assert '"$RELEASE_VERSION"' in seal["run"]
    assert "tools/check_distributions.sh" in seal["run"]
    assert "verify-sealed" in seal["run"]
    assert "upload-artifact@" in retain["uses"]
    assert "${{ github.sha }}-${{ github.run_attempt }}" in retain["with"]["name"]
    assert retain["with"]["if-no-files-found"] == "error"
    assert package["outputs"] == {
        "artifact-id": "${{ steps.retain.outputs.artifact-id }}",
        "checksum-digest": "${{ steps.seal.outputs.checksum-digest }}",
        "attempt": "${{ github.run_attempt }}",
    }


def test_immutable_attachment_and_pypi_queue_never_gate_pages():
    graph = jobs()
    publisher = graph["publish-release"]
    assert needs(publisher) == {"release", "package-release"}
    assert publisher["permissions"] == {"contents": "write"}
    assert "needs.package-release.outputs.attempt == github.run_attempt" in publisher["if"]
    download, check, publish = publisher["steps"]
    assert download["with"]["artifact-ids"] == "${{ needs.package-release.outputs.artifact-id }}"
    assert check["env"]["CHECKSUM_DIGEST"] == "${{ needs.package-release.outputs.checksum-digest }}"
    assert publish["with"]["asset-policy"] == "strict"
    assert publish["with"]["assets"].splitlines() == [
        "dist/livingproof_evaluator_run-*.whl",
        "dist/livingproof_evaluator_run-*.tar.gz",
        "dist/SHA256SUMS",
    ]
    queue = graph["queue-pypi"]
    assert "publish-release" in needs(queue)
    assert "needs.package-release.outputs.attempt == github.run_attempt" in queue["if"]
    assert queue["steps"][0]["with"]["source-event"] == "push-attempt"
    assert all(
        "queue-pypi" not in needs(graph[key])
        for key in ("release", "publish-release", "manual-release", "deploy", "verification-gate")
    )


def test_required_verify_proves_both_candidate_distributions_before_retaining_results():
    verify = jobs()["verify"]
    steps = verify["steps"]
    candidate = next(
        i for i, step in enumerate(steps) if "check_distributions.sh" in step.get("run", "")
    )
    junit = next(i for i, step in enumerate(steps) if "upload-artifact@" in step.get("uses", ""))
    assert candidate < junit
    assert "verify-sealed" in steps[candidate]["run"]
    assert "continue-on-error" not in steps[candidate]


def test_packaging_dependents_do_not_inherit_the_intentional_forecast_skip():
    graph = jobs()
    # GitHub's default success() can skip descendants even when all direct needs passed.
    # These jobs use a status function but still refuse failed or skipped direct inputs.
    for name in (
        "verify",
        "smoke",
        "smoke-proof",
        "reports-site",
        "release",
        "package-release",
        "publish-release",
        "queue-pypi",
        "manual-release",
    ):
        block = graph[name]
        condition = block["if"].removeprefix("${{").strip()
        assert condition.startswith("!cancelled() &&"), name
        for dependency in needs(block):
            assert f"needs.{dependency}.result == 'success'" in condition, (name, dependency)
