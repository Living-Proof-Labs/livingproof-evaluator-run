# SPDX-License-Identifier: Apache-2.0
"""The published manual includes the Run Integrity smoke reports from the Verify run."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sys
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from reports_section import (  # noqa: E402
    RESET_REQUIRED_JOBS,
    add_reports,
    choose_reset_report,
    choose_run,
    fetch_reset_report,
    place_thresholds,
)

DOCS = (ROOT / ".github/workflows/docs.yml").read_text()
VERIFY = (ROOT / ".github/workflows/verify.yml").read_text()
INDEX = (ROOT / "docs/index.md").read_text()
VERIFICATION = (ROOT / "docs/verification.md").read_text()
MKDOCS = (ROOT / "mkdocs.yml").read_text()
REPORTS_URL = "https://docs.livingprooflabs.com/livingproof-evaluator-run/reports/"
ACTION_REPO = "Living-Proof-Labs/verification-reports-action"
REPOSITORY = "Living-Proof-Labs/livingproof-evaluator-run"
COMMIT = "a" * 40
ARTIFACT_URL = re.compile(r"actions/runs/|actions/artifacts|githubusercontent.com")


def job(text, name):
    body = text.split(f"\n  {name}:\n", 1)[1]
    return re.split(r"^  (?=[\w-]+:\s*$)", body, flags=re.MULTILINE)[0]


def good_run(**changes):
    run = {
        "id": 4242,
        "name": "Verify",
        "path": ".github/workflows/verify.yml",
        "head_sha": COMMIT,
        "head_branch": "main",
        "event": "push",
        "status": "completed",
        "conclusion": "success",
        "repository": {"full_name": REPOSITORY},
        "head_repository": {"full_name": REPOSITORY},
    }
    run.update(changes)
    return run


def fake_api(run, listed=None):
    calls = []

    def api(path):
        calls.append(path)
        if "/runs?" in path:
            return {"workflow_runs": listed if listed is not None else [{"id": run["id"]}]}
        return run

    api.calls = calls
    return api


def reports_tree(parent):
    reports = parent / "reports-site" / "reports"
    (reports / "example-scenario" / "stock" / "runs" / "1").mkdir(parents=True)
    (reports / "index.html").write_text("<!doctype html><title>Reports</title>")
    (reports / "site.json").write_text("{}")
    (reports / "example-scenario" / "stock" / "runs" / "1" / "report.html").write_text("<p>run</p>")
    return reports


def site_html(parent):
    html = parent / "site"
    html.mkdir(parents=True)
    (html / "index.html").write_text("<h1>manual</h1>")
    return html


class TestChooseRun:
    def test_event_run_is_read_and_checked(self):
        api = fake_api(good_run())
        assert choose_run(api, REPOSITORY, COMMIT, "4242") == "4242"
        assert api.calls == [f"repos/{REPOSITORY}/actions/runs/4242"]

    def test_without_an_event_run_the_push_run_for_the_commit_is_looked_up(self):
        api = fake_api(good_run())
        assert choose_run(api, REPOSITORY, COMMIT, "") == "4242"
        assert api.calls == [
            f"repos/{REPOSITORY}/actions/workflows/verify.yml/runs"
            f"?head_sha={COMMIT}&event=push&branch=main&status=success&per_page=1",
            f"repos/{REPOSITORY}/actions/runs/4242",
        ]

    def test_no_run_found_is_refused(self):
        with pytest.raises(ValueError, match="No successful Verify run"):
            choose_run(fake_api(good_run(), listed=[]), REPOSITORY, COMMIT, "")

    def test_a_run_that_is_not_the_published_push_to_main_is_refused(self):
        wrong = {
            "name": "Docs",
            "path": ".github/workflows/docs.yml",
            "head_sha": "b" * 40,
            "head_branch": "feature",
            "event": "pull_request",
            "status": "in_progress",
            "conclusion": "failure",
            "repository": {"full_name": "someone/else"},
            "head_repository": {"full_name": "someone/fork"},
        }
        for key, value in wrong.items():
            with pytest.raises(ValueError, match="expected"):
                choose_run(fake_api(good_run(**{key: value})), REPOSITORY, COMMIT, "4242")

    def test_a_missing_field_is_refused_not_ignored(self):
        for key in ("name", "path", "head_sha", "head_branch", "event", "status", "conclusion"):
            run = good_run()
            del run[key]
            with pytest.raises(ValueError, match="expected"):
                choose_run(fake_api(run), REPOSITORY, COMMIT, "4242")

    @pytest.mark.parametrize("bad", ["0", "01", "4242/../1", "4242?x=1", "abc", "-1", " 4242"])
    def test_the_event_run_must_be_a_plain_number(self, bad):
        with pytest.raises(ValueError, match="run id"):
            choose_run(fake_api(good_run()), REPOSITORY, COMMIT, bad)

    def test_the_commit_must_be_a_full_sha(self):
        with pytest.raises(ValueError, match="commit"):
            choose_run(fake_api(good_run()), REPOSITORY, "main", "")


def reset_responses():
    root = f"repos/{REPOSITORY}/actions"
    paths = [
        f"{root}/workflows/verify.yml/runs"
        f"?head_sha={COMMIT}&event=push&branch=main&status=completed&per_page=2",
        f"{root}/runs/4242",
        f"{root}/runs/4242/attempts/1/jobs?per_page=100",
        f"{root}/runs/4242/artifacts?per_page=100",
    ]
    required = dict.fromkeys(RESET_REQUIRED_JOBS, "success")
    required["manual-release / build"] = "failure"
    required["manual-release / verify-pages-artifact"] = "skipped"
    required["deploy"] = "skipped"
    shared = dict(status="completed", run_id=4242, run_attempt=1, head_sha=COMMIT)
    jobs = [dict(shared, name=name, conclusion=value) for name, value in sorted(required.items())]
    artifact = {
        "id": 5151,
        "name": "run-integrity-smoke-report",
        "expired": False,
        "digest": "sha256:" + "1" * 64,
        "workflow_run": {"id": 4242, "head_sha": COMMIT},
    }
    responses = [
        {"workflow_runs": [{"id": 4242}]},
        good_run(conclusion="failure", run_attempt=1),
        {"jobs": jobs, "total_count": len(jobs)},
        {"total_count": 1, "artifacts": [artifact]},
    ]
    return dict(zip(paths, responses, strict=True))


def test_only_the_exact_verified_failed_manual_producer_can_be_used_for_reset():
    payload = reset_responses()
    chosen = choose_reset_report(payload.__getitem__, REPOSITORY, COMMIT, "1.12.11")
    assert chosen == ("4242", "5151", "sha256:" + "1" * 64)
    with pytest.raises(ValueError, match="stable release version"):
        choose_reset_report(payload.__getitem__, REPOSITORY, COMMIT, "1.12.11.dev1")
    run, jobs, artifacts = list(payload.values())[1:]
    by_name = {job["name"]: job for job in jobs["jobs"]}
    for option, name, bad_value in [
        (run, "run_attempt", 2),
        (run, "head_branch", "feature"),
        (by_name["Repository verification gate"], "conclusion", "failure"),
        (by_name["Run Integrity smoke provenance"], "head_sha", "b" * 40),
        (artifacts["artifacts"][0], "expired", True),
        (artifacts["artifacts"][0]["workflow_run"], "id", 4243),
    ]:
        good_value = option[name]
        option[name] = bad_value
        with pytest.raises(ValueError, match="reset|head_branch"):
            choose_reset_report(payload.__getitem__, REPOSITORY, COMMIT, "1.12.11")
        option[name] = good_value


def test_reset_is_default_off_and_guarded_at_the_only_pages_writer():
    assert re.search(r"reset_history:\n(?:        .*\n){3}        default: false", VERIFY)
    assert "reset-history:" not in job(VERIFY, "manual-release")
    deploy = job(VERIFY, "deploy")
    assert "group: github-pages" in deploy
    assert "cancel-in-progress: false" in deploy
    guard_at = deploy.index("Require the exact prior live Pages deployment")
    assert guard_at < deploy.index("actions/deploy-pages@")
    assert ".immutable == true" in deploy
    assert "EXPECTED_LIVE:" in deploy
    assert 'test "$prior_commit" != "$SOURCE_SHA"' in deploy
    reset_digest = "RESET_ARTIFACT_DIGEST: ${{ steps.report-run.outputs.artifact-digest }}"
    assert reset_digest in job(DOCS, "build")


class TestAddReports:
    def test_the_tree_is_copied_into_the_manual_under_reports(self, tmp_path):
        html = site_html(tmp_path)
        count = add_reports(html, reports_tree(tmp_path), required=True)
        assert count == 3
        assert (
            html / "reports/example-scenario/stock/runs/1/report.html"
        ).read_text() == "<p>run</p>"
        assert (html / "reports/index.html").is_file()

    def test_a_published_build_without_reports_is_refused(self, tmp_path):
        html = site_html(tmp_path)
        for reports in (None, tmp_path / "absent"):
            with pytest.raises(ValueError, match="published"):
                add_reports(html, reports, required=True)
        assert not (html / "reports").exists()

    def test_a_preview_build_may_leave_the_reports_out(self, tmp_path):
        html = site_html(tmp_path)
        assert add_reports(html, None, required=False) == 0
        assert not (html / "reports").exists()

    def test_a_tree_without_its_index_or_marker_is_refused(self, tmp_path):
        html = site_html(tmp_path)
        for name in ("index.html", "site.json"):
            reports = reports_tree(tmp_path)
            (reports / name).unlink()
            with pytest.raises(ValueError, match=name):
                add_reports(html, reports, required=True)
            assert not (html / "reports").exists()
            for path in sorted(reports.rglob("*"), reverse=True):
                path.unlink() if path.is_file() else path.rmdir()

    def test_a_symlink_in_the_tree_is_refused(self, tmp_path):
        html = site_html(tmp_path)
        reports = reports_tree(tmp_path)
        os.symlink("/etc/passwd", reports / "link.html")
        with pytest.raises(ValueError, match="symlink"):
            add_reports(html, reports, required=True)
        assert not (html / "reports").exists()

    def test_a_manual_page_cannot_be_overwritten(self, tmp_path):
        html = site_html(tmp_path)
        (html / "reports").mkdir()
        with pytest.raises(ValueError, match="already"):
            add_reports(html, reports_tree(tmp_path), required=True)

    def test_reverting_add_reports_from_a_required_publish_fails(self, tmp_path):
        html = site_html(tmp_path)
        reports = reports_tree(tmp_path)
        assert add_reports(html, reports, required=True) > 0
        # Dropping the copy leaves a published build without its reports page.
        import shutil

        shutil.rmtree(html / "reports")
        with pytest.raises(ValueError, match="published"):
            add_reports(html, None, required=True)


THRESHOLDS = b'{"limits": {"time_limit": 27.0}}\n'


def run_folder(parent, uri, thresholds=THRESHOLDS, cited=None):
    run = parent / "first" / "stock"
    run.mkdir(parents=True)
    if thresholds is not None:
        (run / "thresholds.json").write_bytes(thresholds)
    digest = cited or hashlib.sha256(THRESHOLDS).hexdigest()
    cites = [
        {"role": "manifest", "uri": "manifest.json", "sha256": "0" * 64},
        {"role": "thresholds", "uri": uri, "sha256": digest},
    ]
    (run / "report.json").write_text(json.dumps({"groups": [{"evaluator": {"files": cites}}]}))
    return run


def smoke_bundle(parent, *, bad_path=None):
    original = parent / "original"
    run_folder(original, "media/thresholds.json")
    archive = parent / "original.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        for path in sorted(original.rglob("*")):
            if path.is_file():
                zipped.write(path, path.relative_to(original))
        if bad_path:
            zipped.writestr(bad_path, b"invalid")
    return archive.read_bytes()


def test_exact_zip_is_read_once_and_the_existing_builder_sees_the_flat_report(tmp_path):
    payload = smoke_bundle(tmp_path)
    digest = hashlib.sha256(payload).hexdigest()
    calls = []

    def download(url, token, path):
        calls.append((url, token))
        path.write_bytes(payload)
        return digest

    path = tmp_path / "artifacts" / "smoke-report"
    fetch_reset_report(download, REPOSITORY, "test-token", "5151", f"sha256:{digest}", path)
    url = f"https://api.github.com/repos/{REPOSITORY}/actions/artifacts/5151/zip"
    assert calls == [(url, "test-token")]
    assert (path / "first/stock/report.json").is_file()
    assert place_thresholds(path) == [path / "first/stock/media/thresholds.json"]


@pytest.mark.parametrize(
    ("bad_path", "wrong_digest", "expected"),
    [(None, True, "SHA-256 mismatch"), ("../escaped", False, "Unsafe or duplicate")],
)
def test_wrong_zip_bytes_or_unsafe_members_never_create_a_report(
    tmp_path, bad_path, wrong_digest, expected
):
    payload = smoke_bundle(tmp_path, bad_path=bad_path)
    digest = hashlib.sha256(payload).hexdigest()

    def download(url, token, path):
        path.write_bytes(payload)
        return digest

    path = tmp_path / "smoke-report"
    expected_digest = "a" * 64 if wrong_digest else digest
    with pytest.raises(ValueError, match=expected):
        expected_digest = f"sha256:{expected_digest}"
        fetch_reset_report(download, REPOSITORY, "test-token", "5151", expected_digest, path)
    assert not path.exists()
    assert not (tmp_path / "escaped").exists()


class TestPlaceThresholds:
    def test_the_media_citation_is_met_with_the_checked_file(self, tmp_path):
        run = run_folder(tmp_path, "media/thresholds.json")
        assert place_thresholds(tmp_path) == [run / "media/thresholds.json"]
        assert (run / "media/thresholds.json").read_bytes() == THRESHOLDS
        assert (run / "thresholds.json").read_bytes() == THRESHOLDS

    def test_a_root_citation_changes_nothing(self, tmp_path):
        run = run_folder(tmp_path, "thresholds.json")
        assert place_thresholds(tmp_path) == []
        assert not (run / "media").exists()

    def test_a_file_that_is_not_the_cited_bytes_is_refused(self, tmp_path):
        run_folder(tmp_path, "media/thresholds.json", cited="f" * 64)
        with pytest.raises(ValueError, match="does not match"):
            place_thresholds(tmp_path)

    def test_a_missing_file_is_refused(self, tmp_path):
        run_folder(tmp_path, "media/thresholds.json", thresholds=None)
        with pytest.raises(ValueError, match="has no thresholds.json"):
            place_thresholds(tmp_path)

    def test_a_cited_file_that_is_already_there_is_left_alone(self, tmp_path):
        run = run_folder(tmp_path, "media/thresholds.json")
        (run / "media").mkdir()
        (run / "media/thresholds.json").write_bytes(b"other")
        assert place_thresholds(tmp_path) == []
        assert (run / "media/thresholds.json").read_bytes() == b"other"

    def test_a_citation_that_leaves_the_run_folder_is_ignored(self, tmp_path):
        run = run_folder(tmp_path, "../thresholds.json")
        assert place_thresholds(tmp_path) == []
        assert not (run.parent / "thresholds.json").exists()


def test_home_page_and_nav_link_to_the_live_reports_not_an_artifact():
    assert "## Latest reports" in INDEX
    assert f"]({REPORTS_URL})" in INDEX
    assert REPORTS_URL in MKDOCS
    assert REPORTS_URL in VERIFICATION
    for text in (INDEX, MKDOCS, VERIFICATION):
        assert not ARTIFACT_URL.search(text)


def test_published_manual_waits_for_the_smoke_and_looks_up_a_retry():
    manual = job(VERIFY, "manual")
    assert "needs: [version, smoke-proof]" in manual
    assert "needs.smoke-proof.result == 'success'" in manual
    assert "github.event_name == 'workflow_dispatch'" in manual
    assert "github.event_name == 'pull_request'" in manual
    # A failed smoke on push must not publish a manual without reports.
    assert "always()" in manual
    docs_build = job(DOCS, "build")
    assert "python3 tools/reports_section.py select-run" in docs_build
    assert "if: github.event_name == 'workflow_dispatch'" in docs_build
    assert "PUBLISH_COMMIT: ${{ inputs.source-commit }}" in docs_build
    assert "run-id: ${{ steps.report-run.outputs.id }}" in docs_build
    assert "github-token: ${{ github.token }}" in docs_build
    assert "name: run-integrity-smoke-report" in docs_build
    assert "python3 tools/reports_section.py add-reports site" in docs_build
    assert "contents: read" in docs_build
    assert "actions: read" in docs_build
    assert "pages: write" not in docs_build


def test_the_site_step_keeps_history_and_lands_outside_the_wiped_site_directory():
    build = job(DOCS, "build")
    verify_at = build.index("python tools/docs.py")
    add_at = build.index("python3 tools/reports_section.py add-reports site")
    package_at = build.index("Package Pages from the verified source")
    assert verify_at < add_at < package_at
    match = re.search(
        rf"uses: {re.escape(ACTION_REPO)}/site@([0-9a-f]{{40}}) # (v\d+\.\d+\.\d+)",
        build,
    )
    assert match, "docs.yml must pin verification-reports-action/site by SHA and tag"
    assert (
        "restore-history: 'false'"
        not in job(DOCS, "build")
        .split("Build the reports section")[1]
        .split("Add the reports section")[0]
    )
    assert "output-dir: artifacts/reports-site/reports" in build
    assert "site-url: https://docs.livingprooflabs.com/livingproof-evaluator-run/" in build
    assert "upload-artifact: 'false'" in build
    assert "REPORTS_DIR: ${{ steps.reports.outputs.reports-dir }}" in build


def test_docs_and_verify_use_the_same_action_release():
    smoke = job(VERIFY, "smoke")
    site_job = job(VERIFY, "reports-site")
    docs_build = job(DOCS, "build")
    pins = re.findall(
        rf"{re.escape(ACTION_REPO)}(?:/[\w./-]+)?@([0-9a-f]{{40}}) # (v\d+\.\d+\.\d+)",
        "\n".join((smoke, site_job, docs_build)),
    )
    assert pins
    assert len({pin[0] for pin in pins}) == 1
    assert len({pin[1] for pin in pins}) == 1


def test_reports_site_job_proves_the_smoke_can_be_published():
    site_job = job(VERIFY, "reports-site")
    assert "needs: smoke-proof" in site_job
    assert "name: run-integrity-smoke-report" in site_job
    assert "python3 tools/reports_section.py place-thresholds artifacts/smoke-report" in site_job
    assert "restore-history: 'false'" in site_job or "restore-history: false" in site_job
    assert f"{ACTION_REPO}/site@" in site_job
    assert "site-url: https://docs.livingprooflabs.com/livingproof-evaluator-run/" in site_job


def test_both_site_steps_place_the_thresholds_just_before_building():
    for text, name in ((DOCS, "build"), (VERIFY, "reports-site")):
        block = job(text, name)
        placed = "python3 tools/reports_section.py place-thresholds "
        assert placed in block
        # The place step is immediately before the site action, after the download.
        place_at = block.index(placed)
        site_at = block.index(f"{ACTION_REPO}/site@")
        assert place_at < site_at
        assert "download-artifact@" in block[:place_at]
