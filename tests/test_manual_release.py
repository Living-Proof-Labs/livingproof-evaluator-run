"""Check the release-to-manual contract without running Actions or publishing."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def workflow(name):
    return yaml.load((WORKFLOWS / name).read_text(), Loader=yaml.BaseLoader)


def verify_step(job, name):
    return next(step for step in job["steps"] if step.get("name") == name)


def test_ordinary_checks_and_verified_manual_precede_exact_release():
    workflow_config = workflow("verify.yml")
    jobs = workflow_config["jobs"]
    assert "release_tag" in workflow_config["on"]["workflow_dispatch"]["inputs"]
    assert jobs["version"]["permissions"] == {"contents": "read"}
    assert set(jobs["manual"]["needs"]) == {"version", "package-candidate", "smoke"}
    assert jobs["manual"]["with"]["version"] == "${{ needs.version.outputs.semver-version }}"
    assert jobs["manual"]["with"]["source-commit"] == "${{ needs.version.outputs.commit }}"
    assert jobs["manual"]["with"]["report-artifact-id"] == (
        "${{ needs.smoke.outputs.report-artifact-id }}"
    )
    assert "pytest -q --junitxml=artifacts/tests.xml" in " ".join(
        step.get("run", "") for step in jobs["verify"]["steps"]
    )
    writer = jobs["release"]
    # Release-first (#106): verification gates the release; the manual follows it.
    assert set(writer["needs"]) == {"verify", "smoke"}
    assert "github.event_name == 'push' && github.ref == 'refs/heads/main'" in writer["if"]
    assert writer["with"] == {"draft-release": "true"}
    after = jobs["manual-release"]
    assert set(after["needs"]) == {"release", "package-release", "publish-release"}
    assert after["with"]["version"] == "${{ needs.release.outputs.version }}"
    assert after["with"]["source-commit"] == "${{ needs.release.outputs.commit }}"
    assert after["with"]["release-wheel-artifact-id"] == (
        "${{ needs.package-release.outputs.artifact-id }}"
    )


def test_verified_tar_is_attempt_scoped_and_deploy_uses_producer_name():
    docs = workflow("docs.yml")
    assert set(docs["on"]) == {"pull_request", "workflow_call"}
    assert docs["permissions"] == {"contents": "read"}
    assert docs["jobs"]["verify-pages-artifact"]["permissions"] == {"actions": "read"}
    assert set(docs["jobs"]) == {"build", "verify-pages-artifact"}
    build = docs["jobs"]["build"]
    uploads = [
        step for step in build["steps"] if "actions/upload-artifact@" in step.get("uses", "")
    ]
    assert uploads[0]["with"]["name"] == "evaluator-documentation-review-${{ github.run_attempt }}"
    assert uploads[1]["with"]["name"] == "pr-preview-site"
    assert uploads[2]["with"]["name"] == "${{ steps.package.outputs.name }}"
    proof = docs["jobs"]["verify-pages-artifact"]
    assert proof["needs"] == "build"
    download = next(
        step for step in proof["steps"] if "actions/download-artifact@" in step.get("uses", "")
    )
    assert download["with"]["artifact-ids"] == "${{ needs.build.outputs.pages-id }}"
    assert "github-token" not in download["with"]
    readback = verify_step(proof, "Verify the exact deployment tar and source identity")
    assert readback["env"]["PRODUCER_ATTEMPT"] == "${{ needs.build.outputs.pages-attempt }}"
    assert readback["env"]["EXPECTED_DIGEST"] == "${{ needs.build.outputs.pages-tar-sha256 }}"
    for key in ("version", "source_commit", "source_dirty", "run_id", "run_attempt"):
        assert repr(key) in readback["run"]
    deploy = workflow("verify.yml")["jobs"]["deploy"]
    assert set(deploy["needs"]) == {"manual", "manual-release", "release", "publish-release"}
    assert (
        deploy["steps"][1]["with"]["artifact-ids"]
        == "${{ needs.manual-release.outputs.pages-id || needs.manual.outputs.pages-id }}"
    )
    assert deploy["permissions"] == {"actions": "read", "pages": "write", "id-token": "write"}


def test_no_pr_deploy_and_replay_requires_existing_published_current_main():
    deploy = workflow("verify.yml")["jobs"]["deploy"]
    conditional = deploy["if"]
    assert "github.ref == 'refs/heads/main'" in conditional
    assert "github.event_name == 'push'" in conditional
    assert "needs.release.outputs.draft-created == 'true'" in conditional
    assert "needs.publish-release.result == 'success'" in conditional
    assert "github.event_name == 'workflow_dispatch'" in conditional
    assert "needs.release.result == 'skipped'" in conditional
    assert "pull_request" not in conditional
    assert deploy["concurrency"]["group"] == "repository-manual-pages"
    preflight = deploy["steps"][0]["run"]
    for binding in (
        'test "$RELEASE_TAG" = "v$MANUAL_VERSION"',
        'test "$SOURCE_SHA" = "$GITHUB_SHA"',
        'test "$ARTIFACT_NAME" = "github-pages-${RELEASE_TAG}-${SOURCE_SHA}-${GITHUB_RUN_ID}-${PRODUCER_ATTEMPT}"',
        ".draft == false and .prerelease == false",
        "refs/heads/main",
    ):
        assert binding in preflight


def test_release_read_is_authenticated_bounded_and_fails_closed():
    """The deploy release read is authenticated, bounded, and fails closed."""
    deploy = workflow("verify.yml")["jobs"]["deploy"]
    assert deploy["permissions"] == {"actions": "read", "pages": "write", "id-token": "write"}
    step = verify_step(
        deploy,
        "Require a published stable release at current main inside the deployment lock",
    )
    assert step["env"]["GH_TOKEN"] == "${{ github.token }}"
    text = step["run"]
    script = (ROOT / "scripts" / "read-release.sh").read_text()
    assert script in text
    assert "bash scripts/read-release.sh" in text
    assert "Authorization: Bearer $GH_TOKEN" in text
    assert "sleep 5" in text
    assert "-le 3" in text
    retry = next(
        line for line in text.splitlines() if "403" in line and "429" in line and "5xx" in line
    )
    assert "404" not in retry
    assert ".tag_name == $tag and .draft == false and .prerelease == false" in text
    assert '(.published_at | type == "string" and length > 0)' in text
    assert "x-ratelimit-remaining" in text
    assert "release read failed: HTTP" in text
    assert "set +x" in script
    assert "set -x" not in script


def test_pr_preview_and_release_bundle_contracts():
    docs_py = (ROOT / "tools/docs.py").read_text()
    assert 'identity["edition"]' in docs_py
    docs_yml = (WORKFLOWS / "docs.yml").read_text()
    assert "pr-preview.tar" in docs_yml
    assert "retention-days: 90" in docs_yml
    assert (
        "github-pages-v${MANUAL_VERSION}-${SOURCE_SHA}-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
        in docs_yml
    )
    verify_yml = (WORKFLOWS / "verify.yml").read_text()
    expected_name = "github-pages-${{ github.run_attempt }}"
    assert "uses: actions/deploy-pages@" not in verify_yml
    assert f"artifact-name: {expected_name}" in verify_yml
    assert f"artifact_name: {expected_name}" in verify_yml
    assert "preview-workflow: verify.yml" in verify_yml
    assert "steps.assemble.outputs.published == 'true'" in verify_yml
    previews_yml = (WORKFLOWS / "manual-previews.yml").read_text()
    assert "uses: actions/deploy-pages@" not in previews_yml
    assert f"artifact-name: {expected_name}" in previews_yml
    assert f"artifact_name: {expected_name}" in previews_yml
    assert "preview-workflow: verify.yml" in previews_yml
    assert "main-dir: artifacts/manual/html" in previews_yml
    assert "release-workflow:" not in previews_yml
    assert "steps.assemble.outputs.published == 'true'" in previews_yml


def test_preview_and_release_use_one_immutable_publisher_pin():
    publisher = "Living-Proof-Labs/living-proof-labs.github.io/.github/actions/"
    expected = {
        "verify.yml": {"publish-pr-previews", "deploy-pages"},
        "manual-previews.yml": {
            "resolve-latest-release",
            "build-manual",
            "publish-pr-previews",
            "deploy-pages",
        },
    }
    pins = set()
    for name, actions in expected.items():
        steps = (step for job in workflow(name)["jobs"].values() for step in job.get("steps", []))
        matches = [
            step["uses"].removeprefix(publisher).split("@", 1)
            for step in steps
            if step.get("uses", "").startswith(publisher)
        ]
        assert {action for action, _ in matches} == actions
        assert len(matches) == len(actions)
        for _, pin in matches:
            assert re.fullmatch(r"[0-9a-f]{40}", pin)
            pins.add(pin)
    assert len(pins) == 1


def test_release_reports_publish_versioned_catalog_without_changing_pr_previews():
    docs = workflow("docs.yml")
    build = docs["jobs"]["build"]
    assemble = verify_step(build, "Assemble the released origin Run Integrity report")
    validate = verify_step(build, "Validate the released origin Run Integrity report")
    publish = verify_step(build, "Publish versioned release Run Integrity reports")
    finalize_step = verify_step(build, "Finalize the versioned origin reports catalog")

    assert assemble["if"] == "inputs.report-artifact-id == ''"
    assert assemble["with"]["output"] == "${{ runner.temp }}/origin-viewer"
    assert assemble["with"]["upload-artifact"] == "false"
    assert '"${RUNNER_TEMP}/origin-viewer"' in validate["run"]
    assert publish["if"] == "inputs.report-artifact-id == ''"
    assert publish["uses"].startswith(
        "Living-Proof-Labs/report-action@bee93e61ff1f8eb0a525e8a2f519211911741d9e"
    )
    assert publish["with"]["viewer-dir"] == "${{ runner.temp }}/origin-viewer"
    assert publish["with"]["report-version"] == "${{ inputs.version }}"
    assert publish["with"]["output"] == "${{ github.workspace }}/site/reports"
    assert publish["with"]["image"] == "${{ steps.runtime-image.outputs.ref }}"
    assert publish["with"]["upload-artifact"] == "false"
    assert "--finalize-root site/reports" in finalize_step["run"]
    assert '--report-version "$MANUAL_VERSION"' in finalize_step["run"]

    # PR preview path continues validating the rolling viewer at site/reports.
    preview_validate = verify_step(build, "Verify the downloaded PR origin Run Integrity report")
    assert preview_validate["if"] == "inputs.report-artifact-id != ''"
    assert "site/reports" in preview_validate["run"]
    assert "--check-only" in preview_validate["run"]

    readback = verify_step(
        docs["jobs"]["verify-pages-artifact"],
        "Verify the exact deployment tar and source identity",
    )
    assert "livingproof-versioned-reports/2" in readback["run"]
    assert "report-files.json" in readback["run"]
    assert "report_version" in readback["run"]
