# SPDX-License-Identifier: Apache-2.0
"""Choose the Verify run a manual publishes reports from, and add them to the site.

    python tools/reports_section.py select-run
    python tools/reports_section.py place-thresholds artifacts/smoke-report
    python tools/reports_section.py add-reports site

A published manual includes Run Integrity's reports at <site>/reports/. They come from
the `run-integrity-smoke-report` artifact of the `Verify` run for the exact commit,
never from a run chosen by an operator input. `choose_run` refuses anything but
the successful push to main of this repository for that exact commit.
`add_reports` copies the section the site step built into the rendered manual
after the page checks, so the published bytes include every report.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import sys
import tempfile
import urllib.request
import zipfile

WORKFLOW_PATH = ".github/workflows/verify.yml"
WORKFLOW_NAME = "Verify"
COMMIT = re.compile(r"[0-9a-f]{40}")
RUN_ID = re.compile(r"[1-9][0-9]*")
REQUIRED = ("index.html", "site.json")


def _expect(what, found, expected):
    if found != expected:
        raise ValueError(f"Verify run {what}: expected {expected!r}, found {found!r}")


RESET_REQUIRED_JOBS = {
    "verify",
    "Released Reports Action / Run Integrity only / collect",
    "Run Integrity smoke provenance",
    "Reports section",
    "Repository verification gate",
    "release / release",
}


def _check_run(run, repository, commit, conclusion="success"):
    _expect("name", run.get("name"), WORKFLOW_NAME)
    _expect("path", (run.get("path") or "").split("@")[0], WORKFLOW_PATH)
    _expect("head_sha", run.get("head_sha"), commit)
    _expect("repository", (run.get("repository") or {}).get("full_name"), repository)
    _expect("head repository", (run.get("head_repository") or {}).get("full_name"), repository)
    _expect("event", run.get("event"), "push")
    _expect("head_branch", run.get("head_branch"), "main")
    _expect("status", run.get("status"), "completed")
    _expect("conclusion", run.get("conclusion"), conclusion)


def choose_run(api, repository, commit, event_run=""):
    """The id of the Verify run whose smoke-report artifact this manual publishes."""
    if not COMMIT.fullmatch(commit):
        raise ValueError(f"The published commit must be a full SHA, found {commit!r}")
    if event_run:
        if not RUN_ID.fullmatch(event_run):
            raise ValueError(f"The event run id must be a plain number, found {event_run!r}")
        run_id = event_run
    else:
        listed = api(
            f"repos/{repository}/actions/workflows/verify.yml/runs"
            f"?head_sha={commit}&event=push&branch=main&status=success&per_page=1"
        )
        runs = listed.get("workflow_runs") or []
        if not runs:
            raise ValueError(
                f"No successful Verify run for {commit} on main in {repository}. "
                "The manual publishes the reports that run wrote."
            )
        run_id = str(runs[0]["id"])
    run = api(f"repos/{repository}/actions/runs/{run_id}")
    _check_run(run, repository, commit)
    return run_id


def choose_reset_report(api, repository, commit, version):
    """Accept only the original fully verified release whose downstream manual failed."""
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version):
        raise ValueError("Reset requires a stable release version")
    if not COMMIT.fullmatch(commit):
        raise ValueError("Reset requires a full published commit SHA")
    root = f"repos/{repository}/actions"
    query = f"head_sha={commit}&event=push&branch=main&status=completed&per_page=2"
    result = api(f"{root}/workflows/verify.yml/runs?{query}")
    runs = result.get("workflow_runs", [])
    if len(runs) != 1 or not RUN_ID.fullmatch(str(runs[0].get("id", ""))):
        raise ValueError("Reset requires one completed Verify push for the published commit")
    run_id = runs[0]["id"]
    run = api(f"{root}/runs/{run_id}")
    _check_run(run, repository, commit, conclusion="failure")
    _expect("reset run ID", run.get("id"), run_id)
    _expect("reset producer attempt", run.get("run_attempt"), 1)
    result = api(f"{root}/runs/{run_id}/attempts/1/jobs?per_page=100")
    jobs = result.get("jobs", [])
    _expect("complete reset producer jobs", len(jobs), result.get("total_count"))
    names = {job["name"]: job for job in jobs}
    _expect("unique reset producer jobs", len(names), len(jobs))
    required = dict.fromkeys(RESET_REQUIRED_JOBS, "success")
    required["manual-release / build"] = "failure"
    required["manual-release / verify-pages-artifact"] = "skipped"
    required["deploy"] = "skipped"
    for name, conclusion in sorted(required.items()):
        job = names.get(name, {})
        _expect(f"reset job {name!r} conclusion", job.get("conclusion"), conclusion)
        _expect(f"reset job {name!r} run", job.get("run_id"), run_id)
        _expect(f"reset job {name!r} attempt", job.get("run_attempt", 1), 1)
        _expect(f"reset job {name!r} commit", job.get("head_sha"), commit)
    failed = {job["name"] for job in jobs if job.get("conclusion") == "failure"}
    terminal = {"success", "skipped", "failure"}
    incomplete = any(job.get("status") != "completed" for job in jobs)
    unexpected = any(job.get("conclusion") not in terminal for job in jobs)
    if failed != {"manual-release / build"} or incomplete or unexpected:
        raise ValueError("Reset refuses unrelated failed jobs")
    result = api(f"{root}/runs/{run_id}/artifacts?per_page=100")
    artifacts = result.get("artifacts", [])
    _expect("complete reset producer artifacts", len(artifacts), result.get("total_count"))
    report = [a for a in artifacts if a.get("name") == "run-integrity-smoke-report"]
    if len(report) != 1:
        raise ValueError("Reset requires the unique original Run Integrity smoke report")
    artifact = report[0]
    _expect("reset artifact expired", artifact.get("expired"), False)
    artifact_run = artifact.get("workflow_run") or {}
    _expect("reset artifact run", artifact_run.get("id"), run_id)
    _expect("reset artifact commit", artifact_run.get("head_sha"), commit)
    artifact_id = str(artifact.get("id", ""))
    digest = artifact.get("digest", "")
    if not RUN_ID.fullmatch(artifact_id) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("Reset smoke report lacks a valid artifact ID or digest")
    return str(run_id), artifact_id, digest


def fetch_reset_report(download, repository, token, artifact_id, digest, destination):
    """Fetch one exact authentic ZIP; stage flat at the report tree's original root."""
    if (
        not token
        or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository)
        or not RUN_ID.fullmatch(artifact_id)
        or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
    ):
        raise ValueError("Reset smoke archive needs an authenticated repository, ID and digest")
    destination = Path(destination)
    if destination.exists():
        raise ValueError("Reset smoke destination already exists")
    destination.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://api.github.com/repos/{repository}/actions/artifacts/{artifact_id}/zip"
    with tempfile.TemporaryDirectory(prefix=".smoke-reset-", dir=destination.parent) as work:
        bundle = Path(work) / "artifact.zip"
        if f"sha256:{download(url, token, bundle)}" != digest:
            raise ValueError("Reset smoke archive SHA-256 mismatch")
        staging = Path(work) / "staging"
        staging.mkdir()
        with zipfile.ZipFile(bundle) as archive:
            entries = archive.infolist()
            if len(entries) > 10_000 or sum(item.file_size for item in entries) > 128 * 1024**2:
                raise ValueError("Reset smoke archive exceeds extraction bounds")
            seen = set()
            for item in entries:
                name = item.orig_filename.removesuffix("/")
                relative = PurePosixPath(name)
                mode = stat.S_IFMT(item.external_attr >> 16)
                expected_mode = stat.S_IFDIR if item.is_dir() else stat.S_IFREG
                if (
                    item.orig_filename != item.filename
                    or not relative.parts
                    or relative.is_absolute()
                    or ".." in relative.parts
                    or str(relative) != name
                    or re.search(r"[\\:\x00-\x1f\x7f]", name)
                    or mode not in (0, expected_mode)
                    or relative in seen
                ):
                    raise ValueError("Unsafe or duplicate reset smoke archive path")
                seen.add(relative)
                target = staging / relative
                if item.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(item) as source, target.open("xb") as output:
                        shutil.copyfileobj(source, output, 64 * 1024)
        if not any(staging.rglob("report.json")):
            raise ValueError("Verified smoke archive has no report tree")
        staging.rename(destination)


def add_reports(html, reports, required=False):
    """Copy the built reports section to html/reports. Returns the number of files copied."""
    html = Path(html)
    if reports is None or not Path(reports).is_dir():
        if required:
            raise ValueError("A published manual includes the reports section, and none was built")
        return 0
    reports = Path(reports)
    for name in REQUIRED:
        if not (reports / name).is_file():
            raise ValueError(f"The reports section has no {name}")
    if any(path.is_symlink() for path in reports.rglob("*")):
        raise ValueError("The reports section must not contain a symlink")
    target = html / "reports"
    if target.exists():
        raise ValueError("The manual already has a reports path")
    shutil.copytree(reports, target, symlinks=False)
    return sum(1 for path in target.rglob("*") if path.is_file())


def _api(token):
    def call(path):
        request = urllib.request.Request(
            f"https://api.github.com/{path}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)

    return call


def _cited(node):
    """Every thresholds citation in a report: its uri and the digest it names."""
    if isinstance(node, dict):
        if node.get("role") == "thresholds" and isinstance(node.get("uri"), str):
            yield node["uri"], node.get("sha256")
        for value in node.values():
            yield from _cited(value)
    elif isinstance(node, list):
        for value in node:
            yield from _cited(value)


def place_thresholds(runs):
    """Put the thresholds a report cites under media/ where the cited path expects them.

    One evaluator route cites `media/thresholds.json`. The Action's collect step writes the
    file at the run folder root, where the other route cites it, and the reporter's site
    command refuses a citation it cannot find. The root file is copied
    only when its bytes are the cited digest. Nothing else is moved, an existing file is
    left alone, and a citation that leaves the run folder is ignored.
    """
    placed = []
    for report in sorted(Path(runs).glob("*/*/report.json")):
        folder = report.parent
        for uri, digest in sorted(set(_cited(json.loads(report.read_text())))):
            parts = Path(uri).parts
            if uri == "thresholds.json" or len(parts) != 2 or parts[0] != "media":
                continue
            if parts[1] != "thresholds.json":
                continue
            target = folder / uri
            if target.exists():
                continue
            source = folder / "thresholds.json"
            if not source.is_file():
                raise ValueError(f"{folder}: cites {uri} but has no thresholds.json")
            if hashlib.sha256(source.read_bytes()).hexdigest() != digest:
                raise ValueError(f"{folder}: thresholds.json does not match the digest of {uri}")
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(source, target)
            placed.append(target)
    return placed


def main(argv):
    if len(argv) == 2 and argv[0] == "fetch-reset-report":
        # The workflow loads this exact module from an immutable shared release.
        from reports_backup import download
        from reports_restore import SiteError

        env = os.environ
        _expect("reset event", env.get("GITHUB_EVENT_NAME"), "workflow_dispatch")
        _expect("reset branch", env.get("GITHUB_REF"), "refs/heads/main")
        try:
            fetch_reset_report(
                download,
                env["GITHUB_REPOSITORY"],
                env["GITHUB_TOKEN"],
                env["RESET_ARTIFACT_ID"],
                env["RESET_ARTIFACT_DIGEST"],
                argv[1],
            )
        except (OSError, ValueError, zipfile.BadZipFile, SiteError) as error:
            raise SystemExit(str(error)) from None
        return
    if len(argv) == 2 and argv[0] == "place-thresholds":
        try:
            for target in place_thresholds(argv[1]):
                print(f"Placed {target}")
        except ValueError as error:
            raise SystemExit(str(error)) from None
        return
    if len(argv) == 2 and argv[0] == "add-reports":
        try:
            count = add_reports(
                argv[1],
                os.environ.get("REPORTS_DIR") or None,
                required=True,
            )
        except ValueError as error:
            raise SystemExit(str(error)) from None
        print(f"Reports section: {count} files published under reports/")
        return
    if argv != ["select-run"]:
        raise SystemExit(
            "usage: reports_section.py select-run | place-thresholds RUNS_DIR | "
            "add-reports SITE_DIR | fetch-reset-report DESTINATION"
        )
    env = os.environ
    try:
        api = _api(env["GITHUB_TOKEN"])
        repository, commit = env["GITHUB_REPOSITORY"], env["PUBLISH_COMMIT"]
        artifact_id, digest = None, None
        if env.get("RESET_HISTORY") == "true":
            _expect("reset event", env.get("GITHUB_EVENT_NAME"), "workflow_dispatch")
            _expect("reset branch", env.get("GITHUB_REF"), "refs/heads/main")
            version = env["PUBLISH_VERSION"]
            run_id, artifact_id, digest = choose_reset_report(api, repository, commit, version)
        else:
            run_id = choose_run(api, repository, commit, env.get("EVENT_RUN", ""))
    except ValueError as error:
        raise SystemExit(str(error)) from None
    with open(env["GITHUB_OUTPUT"], "a") as output:
        output.write(f"id={run_id}\n")
        if artifact_id:
            output.write(f"artifact-id={artifact_id}\nartifact-digest={digest}\n")
    print(f"Publishing the reports of Verify run {run_id}")


if __name__ == "__main__":
    main(sys.argv[1:])
