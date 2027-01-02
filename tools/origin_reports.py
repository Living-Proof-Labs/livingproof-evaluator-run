# SPDX-License-Identifier: Apache-2.0
"""Validate freshly assembled origin Run Integrity reports and write publication metadata.

Full contract schema and ``livingproof_results.conformance_problems`` validation run upstream
in ``tools/smoke_proof.py`` before this script checks the assembled viewer, evaluator set,
provenance, replay media, and ``publication.json``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from livingproof_evaluator_run.identity import _PEP440_DEV, _SEMVER, EVALUATOR_ID, semver

ALLOWED_EVALUATORS = {EVALUATOR_ID}
FORBIDDEN_EVALUATORS = {"ai-agent"}
CHECKS = ("completeness", "pins", "plan-conformance", "termination", "recording")
RESULT_2X = re.compile(r"livingproof-evaluator-result/2\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
IMAGE_TAG_VERSION = re.compile(r":(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)(?:@|$)")
RUN_ID_PATTERN = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")
COMMIT_PATTERN = re.compile(r"[0-9a-f]{40}")
PEP440_DEV_LOCAL = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)(?:\.(0|[1-9]\d*))?\.dev(0|[1-9]\d*)\+[0-9A-Za-z.-]+$"
)
WEBM_MAGIC = b"\x1a\x45\xdf\xa3"
VERSIONED_FORMAT = "livingproof-versioned-reports/2"
STABLE_SEMVER = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")


class _ReportIndexParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.scripts: list[str] = []
        self.stylesheets: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        src = attr_map.get("src")
        if tag == "script" and src:
            self.scripts.append(src)
        rel = attr_map.get("rel") or ""
        href = attr_map.get("href")
        if tag == "link" and "stylesheet" in rel.lower().split() and href:
            self.stylesheets.append(href)


def _is_safe_rel(rel: str) -> bool:
    if (
        not rel
        or rel.startswith("/")
        or rel.endswith("/")
        or "\\" in rel
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in rel)
        or any(ch in rel for ch in "?#%")
    ):
        return False
    parts = PurePosixPath(rel).parts
    return bool(parts) and all(part not in {"", ".", ".."} for part in parts)


def _resolve_regular_file(root: Path, rel: str, label: str) -> Path:
    if not _is_safe_rel(rel):
        raise SystemExit(f"Unsafe {label} path {rel!r}")
    root_resolved = root.resolve()
    current = root
    if current.is_symlink():
        raise SystemExit(f"{label} root must not be a symlink: {root}")
    for part in PurePosixPath(rel).parts:
        current = current / part
        if current.is_symlink():
            raise SystemExit(f"Symlink component is not allowed in {label}: {rel!r}")
    if not current.resolve().is_relative_to(root_resolved) or not current.is_file():
        raise SystemExit(f"Missing {label}: {rel!r}")
    return current


def _has_video_header(header: bytes, path: str) -> bool:
    if path.endswith(".webm"):
        return len(header) >= 4 and header.startswith(WEBM_MAGIC)
    if path.endswith(".mp4"):
        return len(header) >= 12 and header[4:8] == b"ftyp"
    return False


def _file_sha256_and_header(path: Path, header_len: int = 12) -> tuple[str, bytes]:
    digest = hashlib.sha256()
    header = bytearray()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            if len(header) < header_len:
                header.extend(chunk[: header_len - len(header)])
            digest.update(chunk)
    return digest.hexdigest(), bytes(header)


def _parse_version(raw: str) -> str:
    if not (
        _SEMVER.fullmatch(raw) or _PEP440_DEV.fullmatch(raw) or PEP440_DEV_LOCAL.fullmatch(raw)
    ):
        raise SystemExit(f"Invalid evaluator version {raw!r}: expected SemVer or PEP 440 dev")
    return semver(raw)


def _expected_image_version(runtime_image: str) -> str | None:
    match = IMAGE_TAG_VERSION.search(runtime_image)
    return match.group(1) if match else None


def _read_json(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise SystemExit(f"Expected JSON object in {path}")
    return value


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _check_statuses(document: dict, run_id: str, rel: str) -> dict[str, str]:
    integrity = document.get("integrity")
    checks = integrity.get("checks") if isinstance(integrity, dict) else None
    if not isinstance(checks, list):
        raise SystemExit(f"Run {run_id} result {rel!r} lists no integrity checks")
    seen: dict[str, str] = {}
    for check in checks:
        if not isinstance(check, dict):
            raise SystemExit(f"Run {run_id} result {rel!r} contains malformed check entry")
        name = check.get("id")
        if not isinstance(name, str) or name in seen:
            raise SystemExit(f"Run {run_id} result {rel!r} has invalid or duplicate check {name!r}")
        applicable = check.get("applicable")
        success = check.get("success")
        if not isinstance(applicable, bool) or not isinstance(success, bool):
            raise SystemExit(f"Run {run_id} check {name!r} has no boolean status")
        if not applicable:
            seen[name] = "not applicable"
        else:
            seen[name] = "passed" if success else "failed"
    missing = [name for name in CHECKS if name not in seen]
    extra = sorted(set(seen) - set(CHECKS))
    if missing or extra:
        raise SystemExit(f"Run {run_id} checks mismatch: missing={missing}, unexpected={extra}")
    return {name: seen[name] for name in CHECKS}


def _validate_asset_refs(reports_dir: Path, index_html_path: Path) -> None:
    parser = _ReportIndexParser()
    parser.feed(index_html_path.read_text(encoding="utf-8"))
    app_scripts = [
        src
        for src in parser.scripts
        if urlsplit(src).path == "app.js" or urlsplit(src).path.endswith("/app.js")
    ]
    if not app_scripts:
        raise SystemExit("Assembled reports index.html does not load app.js")
    if not parser.stylesheets:
        raise SystemExit("Assembled reports index.html does not link a stylesheet")
    for asset_ref in [*parser.scripts, *parser.stylesheets]:
        parsed = urlsplit(asset_ref)
        if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
            raise SystemExit(f"Assembled reports index.html references unsafe asset {asset_ref!r}")
        asset_path = _resolve_regular_file(reports_dir, parsed.path, "report asset")
        if asset_path.stat().st_size == 0:
            raise SystemExit(f"Assembled reports index.html references empty asset {asset_ref!r}")


def _validate_sha256(
    actual_sha: str, declared_sha: object, run_id: str, label: str, rel: str
) -> None:
    if (
        not isinstance(declared_sha, str)
        or SHA256_PATTERN.fullmatch(declared_sha) is None
        or actual_sha != declared_sha
    ):
        raise SystemExit(f"Run {run_id} {label} SHA-256 mismatch: {rel}")


def finalize(
    reports_dir: Path,
    *,
    evaluator_version: str = "",
    release_tag: str = "",
    release_commit: str = "",
    runtime_image: str = "",
    check_only: bool = False,
) -> dict:
    """Validate an assembled origin report directory and write or verify publication.json."""
    if reports_dir.is_symlink() or not reports_dir.is_dir():
        raise SystemExit(f"Missing assembled reports directory: {reports_dir}")
    index_html_path = _resolve_regular_file(reports_dir, "index.html", "report index HTML")
    index_json_path = _resolve_regular_file(reports_dir, "index.json", "report index JSON")
    _validate_asset_refs(reports_dir, index_html_path)

    index = _read_json(index_json_path)
    run_entries = index.get("runs")
    if not isinstance(run_entries, list) or not run_entries:
        raise SystemExit("Assembled report index lists no runs")

    runs_root = reports_dir / "runs"
    if runs_root.is_symlink() or not runs_root.is_dir():
        raise SystemExit(f"Missing runs directory under {reports_dir}")

    if release_commit and COMMIT_PATTERN.fullmatch(release_commit) is None:
        raise SystemExit(f"Invalid release commit {release_commit!r}: expected 40 hex characters")
    detected_version = _parse_version(evaluator_version) if evaluator_version else ""
    expected_image_version = _expected_image_version(runtime_image)
    if runtime_image and not expected_image_version:
        raise SystemExit(f"Could not determine runtime image version from {runtime_image!r}")

    records: list[dict] = []
    seen_run_ids: set[str] = set()

    for entry in run_entries:
        if not isinstance(entry, dict):
            raise SystemExit("Assembled report index contains a non-object run entry")
        run_id = entry.get("id")
        if not isinstance(run_id, str) or RUN_ID_PATTERN.fullmatch(run_id) is None:
            raise SystemExit(f"Assembled report index has unsafe run id {run_id!r}")
        if run_id in seen_run_ids:
            raise SystemExit(f"Assembled report index lists duplicate run id {run_id!r}")
        seen_run_ids.add(run_id)
        entry_manifest = entry.get("manifest")
        if entry_manifest is not None and entry_manifest != f"runs/{run_id}/run.json":
            raise SystemExit(
                f"Assembled report index run {run_id} has unexpected manifest {entry_manifest!r}"
            )

        run_dir = runs_root / run_id
        if run_dir.is_symlink() or not run_dir.resolve().is_relative_to(runs_root.resolve()):
            raise SystemExit(f"Run directory escapes reports root: {run_id!r}")
        if not run_dir.is_dir():
            raise SystemExit(f"Run directory is missing: {run_id!r}")

        manifest = _read_json(_resolve_regular_file(run_dir, "run.json", f"run {run_id} manifest"))
        if manifest.get("id") != run_id:
            raise SystemExit(f"Run {run_id} manifest id {manifest.get('id')!r} disagrees")

        evaluators = manifest.get("evaluators")
        if not isinstance(evaluators, list) or not all(isinstance(e, dict) for e in evaluators):
            raise SystemExit(f"Run {run_id} has malformed evaluators list")
        eval_ids = [e.get("id") for e in evaluators]
        if not all(isinstance(eid, str) and eid for eid in eval_ids):
            raise SystemExit(f"Run {run_id} has evaluator entry with invalid id")
        disallowed = [
            eid
            for eid in eval_ids
            if eid in FORBIDDEN_EVALUATORS or eid.startswith("human-review-")
        ]
        if disallowed:
            raise SystemExit(
                f"Run {run_id} includes disallowed downstream evaluators: {disallowed}"
            )
        unexpected = [eid for eid in eval_ids if eid not in ALLOWED_EVALUATORS]
        if unexpected:
            raise SystemExit(f"Run {run_id} includes unexpected evaluators: {unexpected}")

        integrity_entries = [e for e in evaluators if e.get("id") == EVALUATOR_ID]
        if len(integrity_entries) != 1:
            raise SystemExit(f"Run {run_id} must record exactly one {EVALUATOR_ID} evaluator")
        integrity_entry = integrity_entries[0]
        recorded_version = integrity_entry.get("version")
        if not isinstance(recorded_version, str) or not recorded_version.strip():
            raise SystemExit(f"Run {run_id} is missing {EVALUATOR_ID} version")
        if not detected_version:
            detected_version = recorded_version
        if recorded_version != detected_version:
            raise SystemExit(
                f"Run {run_id} recorded {EVALUATOR_ID} version {recorded_version!r}, "
                f"expected {detected_version!r}"
            )

        provenance = manifest.get("provenance")
        if not isinstance(provenance, dict):
            raise SystemExit(f"Run {run_id} has malformed provenance")
        if release_commit:
            recorded_commit = provenance.get("commit")
            if recorded_commit != release_commit:
                raise SystemExit(
                    f"Run {run_id} recorded commit {recorded_commit!r}, expected {release_commit!r}"
                )
        if expected_image_version:
            image_meta = provenance.get("image")
            recorded_image_version = (
                image_meta.get("version") if isinstance(image_meta, dict) else None
            )
            if (
                not isinstance(recorded_image_version, str)
                or recorded_image_version != expected_image_version
            ):
                raise SystemExit(
                    f"Run {run_id} recorded image version {recorded_image_version!r}, "
                    f"expected {expected_image_version!r}"
                )

        artifacts = manifest.get("artifacts")
        if not isinstance(artifacts, list):
            raise SystemExit(f"Run {run_id} has malformed artifacts list")
        listed_results: dict[str, dict] = {}
        for artifact in artifacts:
            if not isinstance(artifact, dict) or artifact.get("role") != "evaluator-result":
                continue
            owners = {
                owner
                for owner in (artifact.get("producer"), artifact.get("evaluator"))
                if owner is not None
            }
            if owners != {EVALUATOR_ID}:
                raise SystemExit(
                    f"Run {run_id} contains evaluator-result artifact from unexpected producer "
                    f"{sorted(str(o) for o in owners)!r}"
                )
            path = artifact.get("path")
            if not isinstance(path, str) or path in listed_results:
                raise SystemExit(f"Run {run_id} contains invalid or duplicate result artifact path")
            listed_results[path] = artifact
        result_paths = (
            integrity_entry["artifacts"] if "artifacts" in integrity_entry else list(listed_results)
        )
        if not isinstance(result_paths, list) or not result_paths:
            raise SystemExit(f"Run {run_id} has no {EVALUATOR_ID} result artifact")
        if not all(isinstance(p, str) for p in result_paths) or len(set(result_paths)) != len(
            result_paths
        ):
            raise SystemExit(f"Run {run_id} has invalid or duplicate result paths")

        result_summaries: list[dict] = []
        for rel in result_paths:
            artifact = listed_results.get(rel)
            if artifact is None:
                raise SystemExit(
                    f"Run {run_id} result {rel!r} is not listed as an evaluator-result artifact"
                )
            result_path = _resolve_regular_file(run_dir, rel, f"run {run_id} evaluator result")
            actual_sha, _ = _file_sha256_and_header(result_path, header_len=0)
            _validate_sha256(actual_sha, artifact.get("sha256"), run_id, "evaluator result", rel)
            document = json.loads(result_path.read_text(encoding="utf-8"))
            if not isinstance(document, dict) or not RESULT_2X.fullmatch(
                str(document.get("format"))
            ):
                raise SystemExit(
                    f"Run {run_id} result {rel!r} is not a livingproof-evaluator-result/2.x"
                )
            evaluator_meta = document.get("evaluator")
            if (
                not isinstance(evaluator_meta, dict)
                or evaluator_meta.get("id") != EVALUATOR_ID
                or evaluator_meta.get("version") != recorded_version
            ):
                raise SystemExit(f"Run {run_id} {EVALUATOR_ID} result disagrees with manifest")
            integrity_payload = document.get("integrity")
            run_info = integrity_payload.get("run") if isinstance(integrity_payload, dict) else None
            test_system_status = (
                run_info.get("test_system_status") if isinstance(run_info, dict) else None
            )
            if not isinstance(test_system_status, str) or not test_system_status.strip():
                raise SystemExit(f"Run {run_id} result {rel!r} is missing test_system_status")
            result_summaries.append(
                {
                    "path": rel,
                    "test_system_status": test_system_status,
                    "checks": _check_statuses(document, run_id, rel),
                }
            )

        video_artifacts = [
            a
            for a in artifacts
            if isinstance(a, dict)
            and a.get("role") == "video"
            and isinstance(a.get("path"), str)
            and a["path"].endswith((".webm", ".mp4"))
        ]
        if not video_artifacts:
            raise SystemExit(f"Run {run_id} is missing recorded video replay media")
        for artifact in video_artifacts:
            rel = artifact["path"]
            video_path = _resolve_regular_file(run_dir, rel, f"run {run_id} video replay")
            actual_sha, header = _file_sha256_and_header(video_path)
            if not _has_video_header(header, rel):
                raise SystemExit(f"Run {run_id} video replay has invalid container header: {rel}")
            _validate_sha256(actual_sha, artifact.get("sha256"), run_id, "video replay", rel)

        trial = manifest.get("trial")
        trial_name = trial.get("name") if isinstance(trial, dict) else None
        if not isinstance(trial_name, str) or not trial_name.strip():
            raise SystemExit(f"Run {run_id} is missing trial name")
        records.append(
            {
                "id": run_id,
                "trial": trial_name,
                "run_verdict": manifest.get("verdict"),
                "evaluator_version": recorded_version,
                "test_system_status": result_summaries[0]["test_system_status"],
                "checks": result_summaries[0]["checks"],
                "results": result_summaries,
                "revision": manifest.get("revision"),
                "detail": f"index.html#run={run_id}&evaluator={EVALUATOR_ID}",
            }
        )

    extra_runs = sorted(
        entry.name for entry in runs_root.iterdir() if entry.name not in seen_run_ids
    )
    if extra_runs:
        raise SystemExit(f"Assembled reports contain unlisted entries under runs/: {extra_runs}")
    if release_tag and release_tag != f"v{detected_version}":
        raise SystemExit(
            f"Release tag {release_tag!r} does not match evaluator version {detected_version!r}"
        )

    publication = {
        "release_tag": release_tag or None,
        "release_commit": release_commit or None,
        "runtime_image": runtime_image or None,
        "evaluator_id": EVALUATOR_ID,
        "evaluator_version": detected_version,
        "runs": records,
    }
    publication_path = reports_dir / "publication.json"
    if check_only:
        existing_path = _resolve_regular_file(reports_dir, "publication.json", "publication record")
        existing = _read_json(existing_path)
        if existing != publication:
            raise SystemExit("Existing publication.json does not match validated origin reports")
        return existing

    if publication_path.is_symlink():
        raise SystemExit(f"publication.json must not be a symlink: {publication_path}")
    _write_json(publication_path, publication)
    return publication


class _CatalogLinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.hrefs.append(href)


def finalize_root(
    reports_root: Path,
    *,
    report_version: str,
    release_tag: str = "",
    release_commit: str = "",
    runtime_image: str = "",
) -> dict:
    """Validate a versioned origin report catalog and write root publication.json."""
    if (
        not report_version
        or "/" in report_version
        or not _is_safe_rel(report_version)
        or STABLE_SEMVER.fullmatch(report_version) is None
    ):
        raise SystemExit(f"Invalid report version {report_version!r}: expected stable SemVer")
    if release_commit and COMMIT_PATTERN.fullmatch(release_commit) is None:
        raise SystemExit(f"Invalid release commit {release_commit!r}: expected 40 hex characters")
    expected_tag = release_tag or f"v{report_version}"
    if expected_tag != f"v{report_version}":
        raise SystemExit(
            f"Release tag {expected_tag!r} does not match report version {report_version!r}"
        )

    if reports_root.is_symlink() or not reports_root.is_dir():
        raise SystemExit(f"Versioned reports root is missing or unsafe: {reports_root}")
    index_html_path = _resolve_regular_file(reports_root, "index.html", "versioned catalog HTML")
    index_json_path = _resolve_regular_file(reports_root, "index.json", "versioned catalog JSON")

    catalog = _read_json(index_json_path)
    versions = catalog.get("versions")
    if catalog.get("format") != VERSIONED_FORMAT or not isinstance(versions, dict):
        raise SystemExit(f"Reports index.json under {reports_root} is not a versioned catalog")
    if report_version not in versions or not isinstance(versions[report_version], dict):
        raise SystemExit(f"Versioned catalog is missing {report_version!r}")
    catalog_parser = _CatalogLinkParser()
    catalog_parser.feed(index_html_path.read_text(encoding="utf-8"))
    if f"{report_version}/index.html" not in catalog_parser.hrefs:
        raise SystemExit(f"Versioned catalog HTML does not link {report_version}/index.html")

    version_dir = reports_root / report_version
    if (
        version_dir.is_symlink()
        or not version_dir.resolve().is_relative_to(reports_root.resolve())
        or not version_dir.is_dir()
    ):
        raise SystemExit(f"Versioned report directory is missing or unsafe: {version_dir}")

    version_index_html = _resolve_regular_file(
        version_dir, "index.html", f"versioned {report_version} report index HTML"
    )
    _validate_asset_refs(version_dir, version_index_html)
    _resolve_regular_file(
        version_dir, "files.json", f"versioned {report_version} report file manifest"
    )
    version_index = _read_json(
        _resolve_regular_file(
            version_dir, "index.json", f"versioned {report_version} report index JSON"
        )
    )
    version_index_runs = version_index.get("runs")
    if not isinstance(version_index_runs, list) or not version_index_runs:
        raise SystemExit(f"Versioned report {report_version} index.json lists no runs")
    catalog_count = versions[report_version].get("count")
    if catalog_count is not None and (
        isinstance(catalog_count, bool) or catalog_count != len(version_index_runs)
    ):
        raise SystemExit(
            f"Versioned catalog count {catalog_count!r} for {report_version} "
            f"does not match index.json runs ({len(version_index_runs)})"
        )

    version_pub = _read_json(
        _resolve_regular_file(
            version_dir, "publication.json", f"versioned {report_version} publication record"
        )
    )
    if version_pub.get("evaluator_id") != EVALUATOR_ID:
        raise SystemExit(f"Versioned publication evaluator_id must be {EVALUATOR_ID!r}")
    if version_pub.get("evaluator_version") != report_version:
        raise SystemExit(
            f"Versioned publication evaluator_version {version_pub.get('evaluator_version')!r} "
            f"does not match {report_version!r}"
        )
    if version_pub.get("release_tag") != expected_tag:
        raise SystemExit(
            f"Versioned publication release_tag {version_pub.get('release_tag')!r} "
            f"does not match {expected_tag!r}"
        )
    if release_commit and version_pub.get("release_commit") != release_commit:
        raise SystemExit(
            f"Versioned publication release_commit {version_pub.get('release_commit')!r} "
            f"does not match {release_commit!r}"
        )
    recorded_runtime_image = version_pub.get("runtime_image")
    if not isinstance(recorded_runtime_image, str) or not recorded_runtime_image.strip():
        raise SystemExit("Versioned publication record is missing runtime_image")
    if runtime_image and recorded_runtime_image != runtime_image:
        raise SystemExit(
            f"Versioned publication runtime_image {recorded_runtime_image!r} "
            f"does not match {runtime_image!r}"
        )

    runs = version_pub.get("runs")
    if not isinstance(runs, list) or not runs:
        raise SystemExit("Versioned publication record lists no runs")
    seen_run_ids: set[str] = set()
    root_runs: list[dict] = []
    for entry in runs:
        if not isinstance(entry, dict):
            raise SystemExit("Versioned publication record contains a non-object run entry")
        run_id = entry.get("id")
        if not isinstance(run_id, str) or RUN_ID_PATTERN.fullmatch(run_id) is None:
            raise SystemExit(f"Versioned publication record has unsafe run id {run_id!r}")
        if run_id in seen_run_ids:
            raise SystemExit(f"Versioned publication record has duplicate run id {run_id!r}")
        seen_run_ids.add(run_id)
        expected_detail = f"index.html#run={run_id}&evaluator={EVALUATOR_ID}"
        if entry.get("detail") != expected_detail:
            raise SystemExit(
                f"Versioned run {run_id} has unexpected detail link {entry.get('detail')!r}"
            )
        _resolve_regular_file(
            version_dir,
            f"runs/{run_id}/run.json",
            f"versioned {report_version} run {run_id} manifest",
        )
        root_runs.append(
            {
                **entry,
                "detail": f"{report_version}/index.html#run={run_id}&evaluator={EVALUATOR_ID}",
            }
        )

    index_ids: list[str | None] = []
    for entry in version_index_runs:
        if not isinstance(entry, dict):
            raise SystemExit(
                f"Versioned report {report_version} index.json contains a non-object run entry"
            )
        entry_id = entry.get("id")
        entry_manifest = entry.get("manifest")
        if entry_manifest is not None and entry_manifest != f"runs/{entry_id}/run.json":
            raise SystemExit(
                f"Versioned report {report_version} index.json run {entry_id!r} "
                f"has unexpected manifest {entry_manifest!r}"
            )
        index_ids.append(entry_id)
    if set(index_ids) != seen_run_ids or len(index_ids) != len(seen_run_ids):
        raise SystemExit(
            f"Versioned report {report_version} index.json runs differ from publication.json"
        )

    root_pub_path = reports_root / "publication.json"
    if root_pub_path.is_symlink() or root_pub_path.is_dir():
        raise SystemExit(f"publication.json must be a regular file path: {root_pub_path}")
    publication = {
        **version_pub,
        "report_version": report_version,
        "runs": root_runs,
    }
    _write_json(root_pub_path, publication)
    return publication


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports_dir", nargs="?", type=Path, help="Assembled reports directory")
    parser.add_argument(
        "--finalize-root",
        type=Path,
        help="Versioned reports root directory to validate and write root publication.json",
    )
    parser.add_argument(
        "--report-version",
        default="",
        help="Published stable SemVer version for --finalize-root",
    )
    parser.add_argument(
        "--version",
        dest="evaluator_version",
        default=os.environ.get("EVALUATOR_VERSION", ""),
        help="Expected candidate or release distribution version",
    )
    parser.add_argument(
        "--release-tag",
        default=os.environ.get("RELEASE_TAG", ""),
        help="Published release tag (empty for PR previews)",
    )
    parser.add_argument(
        "--commit",
        dest="release_commit",
        default=os.environ.get("RELEASE_COMMIT", ""),
        help="Expected full source commit SHA in run provenance",
    )
    parser.add_argument(
        "--runtime-image",
        default=os.environ.get("RUNTIME_IMAGE", ""),
        help="Digest-pinned Living Proof runtime image reference",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Verify existing publication.json without modifying reports_dir",
    )
    args = parser.parse_args()

    if args.finalize_root is not None:
        if args.reports_dir is not None or args.check_only or args.evaluator_version:
            parser.error(
                "--finalize-root cannot be combined with reports_dir, --check-only, or --version"
            )
        if not args.report_version:
            parser.error("--finalize-root requires --report-version")
        publication = finalize_root(
            args.finalize_root,
            report_version=args.report_version,
            release_tag=args.release_tag,
            release_commit=args.release_commit,
            runtime_image=args.runtime_image,
        )
    else:
        if args.reports_dir is None:
            parser.error("reports_dir is required unless --finalize-root is provided")
        if args.report_version:
            parser.error("--report-version requires --finalize-root")
        publication = finalize(
            args.reports_dir,
            evaluator_version=args.evaluator_version,
            release_tag=args.release_tag,
            release_commit=args.release_commit,
            runtime_image=args.runtime_image,
            check_only=args.check_only,
        )
    print(json.dumps(publication, indent=2))


if __name__ == "__main__":
    main()
