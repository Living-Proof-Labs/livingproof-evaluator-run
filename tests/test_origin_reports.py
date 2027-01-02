# SPDX-License-Identifier: Apache-2.0
"""Tests for tools/origin_reports.py origin Run Integrity report validation."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("origin_reports", ROOT / "tools/origin_reports.py")
origin_reports = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(origin_reports)

RUN_ID = "01a264cb-b948-71bf-94b0-1483bb9ecc91"
COMMIT = "a" * 40
IMAGE_VERSION = "17.9.39"
RUNTIME_IMAGE = f"ghcr.io/living-proof-labs/livingproof:{IMAGE_VERSION}@sha256:{'b' * 64}"
TRIAL = "unitree-g1-stock-mujoco-hallway"
RESULT_REL = f"evaluators/livingproof-run-integrity/{TRIAL}.json"
VIDEO_REL = f"video/{TRIAL}.webm"
WEBM_BYTES = b"\x1a\x45\xdf\xa3" + b"webm-fixture"
MP4_BYTES = b"\x00\x00\x00\x18ftypisom" + b"mp4-fixture"


def _make_result(version: str = "3.2.17", evaluator_id: str = "livingproof-run-integrity") -> dict:
    return {
        "format": "livingproof-evaluator-result/2.0.0",
        "evaluator": {"id": evaluator_id, "version": version},
        "integrity": {
            "run": {"test_system_status": "OK"},
            "checks": [
                {"id": "completeness", "applicable": True, "success": True},
                {"id": "pins", "applicable": False, "success": False},
                {"id": "plan-conformance", "applicable": False, "success": False},
                {"id": "termination", "applicable": True, "success": True},
                {"id": "recording", "applicable": False, "success": False},
            ],
        },
    }


def _make_reports(
    tmp_path: Path,
    *,
    version: str = "3.2.17",
    commit: str = COMMIT,
    image_version: str | None = IMAGE_VERSION,
    video_rel: str | None = VIDEO_REL,
    video_bytes: bytes = WEBM_BYTES,
    video_role: str = "video",
    extra_evaluators: list[dict] | None = None,
    extra_artifacts: list[dict] | None = None,
    result_doc: dict | None = None,
    result_paths: list[str] | None = None,
    index_manifest: str | None = None,
) -> Path:
    reports = tmp_path / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "index.html").write_text(
        '<!doctype html><html><head><link rel="stylesheet" href="assets/style.css">'
        '<script src="run-files.js" defer></script>'
        '<script type="module" src="./app.js"></script></head><body></body></html>\n',
        encoding="utf-8",
    )
    (reports / "run-files.js").write_text("window.runFiles = {};\n", encoding="utf-8")
    (reports / "app.js").write_text("console.log('ok');\n", encoding="utf-8")
    (reports / "assets").mkdir()
    (reports / "assets/style.css").write_text("body {}\n", encoding="utf-8")
    run_entry: dict = {"id": RUN_ID}
    if index_manifest is not None:
        run_entry["manifest"] = index_manifest
    (reports / "index.json").write_text(json.dumps({"runs": [run_entry]}), encoding="utf-8")

    run_dir = reports / "runs" / RUN_ID
    result_path = run_dir / RESULT_REL
    result_path.parent.mkdir(parents=True, exist_ok=True)
    raw_result = json.dumps(result_doc or _make_result(version=version)).encode("utf-8")
    result_path.write_bytes(raw_result)

    artifacts = [
        {
            "role": "evaluator-result",
            "path": RESULT_REL,
            "producer": "livingproof-run-integrity",
            "sha256": hashlib.sha256(raw_result).hexdigest(),
            "media_type": "application/json",
        }
    ]
    if video_rel is not None:
        video_path = run_dir / video_rel
        video_path.parent.mkdir(parents=True, exist_ok=True)
        video_path.write_bytes(video_bytes)
        artifacts.append(
            {
                "role": video_role,
                "path": video_rel,
                "sha256": hashlib.sha256(video_bytes).hexdigest(),
                "media_type": "video/mp4" if video_rel.endswith(".mp4") else "video/webm",
            }
        )
    if extra_artifacts:
        artifacts.extend(extra_artifacts)

    provenance: dict = {"commit": commit}
    if image_version is not None:
        provenance["image"] = {"version": image_version}

    evaluators = [
        {
            "id": "livingproof-run-integrity",
            "version": version,
            "artifacts": [RESULT_REL] if result_paths is None else result_paths,
        }
    ]
    if extra_evaluators:
        evaluators.extend(extra_evaluators)

    manifest = {
        "id": RUN_ID,
        "trial": {"name": TRIAL},
        "verdict": "INCONCLUSIVE",
        "revision": "rev-1",
        "provenance": provenance,
        "evaluators": evaluators,
        "artifacts": artifacts,
    }
    (run_dir / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
    return reports


def test_finalize_writes_publication_and_check_only_verifies(tmp_path: Path) -> None:
    reports = _make_reports(tmp_path, index_manifest=f"runs/{RUN_ID}/run.json")
    publication = origin_reports.finalize(
        reports,
        evaluator_version="3.2.17",
        release_tag="v3.2.17",
        release_commit=COMMIT,
        runtime_image=RUNTIME_IMAGE,
    )
    assert publication["evaluator_id"] == "livingproof-run-integrity"
    assert publication["evaluator_version"] == "3.2.17"
    assert publication["release_tag"] == "v3.2.17"
    assert publication["release_commit"] == COMMIT
    assert publication["runtime_image"] == RUNTIME_IMAGE
    (run,) = publication["runs"]
    assert run["detail"] == f"index.html#run={RUN_ID}&evaluator=livingproof-run-integrity"
    assert run["test_system_status"] == "OK"
    assert run["checks"]["completeness"] == "passed"
    assert run["checks"]["recording"] == "not applicable"
    assert json.loads((reports / "publication.json").read_text(encoding="utf-8")) == publication

    checked = origin_reports.finalize(
        reports,
        evaluator_version="3.2.17",
        release_tag="v3.2.17",
        release_commit=COMMIT,
        runtime_image=RUNTIME_IMAGE,
        check_only=True,
    )
    assert checked == publication

    tampered = dict(publication, release_tag="v9.9.9")
    (reports / "publication.json").write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(SystemExit, match="does not match"):
        origin_reports.finalize(
            reports,
            evaluator_version="3.2.17",
            release_tag="v3.2.17",
            release_commit=COMMIT,
            runtime_image=RUNTIME_IMAGE,
            check_only=True,
        )


def test_finalize_accepts_pep440_dev_version_and_mp4(tmp_path: Path) -> None:
    reports = _make_reports(
        tmp_path,
        version="3.2.18-dev.4",
        video_rel=f"video/{TRIAL}.mp4",
        video_bytes=MP4_BYTES,
    )
    publication = origin_reports.finalize(
        reports,
        evaluator_version="3.2.18.dev4",
        release_commit=COMMIT,
        runtime_image=RUNTIME_IMAGE,
    )
    assert publication["evaluator_version"] == "3.2.18-dev.4"
    assert publication["release_tag"] is None


@pytest.mark.parametrize(
    "extra",
    [
        [{"id": "ai-agent", "version": "1.0.0"}],
        [{"id": "human-review-abc123", "version": "1.0.0"}],
        [{"id": "livingproof-health", "version": "1.0.0"}],
    ],
    ids=["ai-agent", "human-review", "unexpected"],
)
def test_finalize_rejects_disallowed_or_unexpected_evaluators(
    tmp_path: Path, extra: list[dict]
) -> None:
    reports = _make_reports(tmp_path, extra_evaluators=extra)
    with pytest.raises(SystemExit, match="disallowed|unexpected"):
        origin_reports.finalize(reports)


def test_finalize_rejects_missing_empty_or_unsafe_assets(tmp_path: Path) -> None:
    reports = _make_reports(tmp_path)
    (reports / "app.js").unlink()
    with pytest.raises(SystemExit, match="Missing report asset"):
        origin_reports.finalize(reports)

    reports_helper = _make_reports(tmp_path / "helper")
    (reports_helper / "run-files.js").unlink()
    with pytest.raises(SystemExit, match="Missing report asset"):
        origin_reports.finalize(reports_helper)

    reports_empty = _make_reports(tmp_path / "empty")
    (reports_empty / "run-files.js").write_text("", encoding="utf-8")
    with pytest.raises(SystemExit, match="empty asset"):
        origin_reports.finalize(reports_empty)

    reports2 = _make_reports(tmp_path / "second")
    (reports2 / "index.html").write_text(
        '<script src="https://example.invalid/app.js"></script>'
        '<link rel="stylesheet" href="assets/style.css">',
        encoding="utf-8",
    )
    with pytest.raises(SystemExit, match="unsafe asset"):
        origin_reports.finalize(reports2)


def test_finalize_rejects_provenance_version_and_cli_mismatches(tmp_path: Path) -> None:
    reports = _make_reports(tmp_path, commit="c" * 40)
    with pytest.raises(SystemExit, match="recorded commit"):
        origin_reports.finalize(reports, release_commit=COMMIT)
    with pytest.raises(SystemExit, match="Invalid release commit"):
        origin_reports.finalize(reports, release_commit="not-a-sha")

    reports2 = _make_reports(tmp_path / "img", image_version="16.0.0")
    with pytest.raises(SystemExit, match="recorded image version"):
        origin_reports.finalize(reports2, runtime_image=RUNTIME_IMAGE)

    reports3 = _make_reports(tmp_path / "ver", version="3.2.17")
    with pytest.raises(SystemExit, match="recorded livingproof-run-integrity version"):
        origin_reports.finalize(reports3, evaluator_version="3.2.18")
    with pytest.raises(SystemExit, match="Invalid evaluator version"):
        origin_reports.finalize(reports3, evaluator_version="v3.2.17")
    with pytest.raises(SystemExit, match="Release tag"):
        origin_reports.finalize(reports3, evaluator_version="3.2.17", release_tag="v9.9.9")


def test_finalize_rejects_extra_result_artifacts_duplicates_and_runs(tmp_path: Path) -> None:
    reports_extra = _make_reports(
        tmp_path / "extra",
        extra_artifacts=[
            {
                "role": "evaluator-result",
                "path": "evaluators/ai-agent/result.json",
                "producer": "ai-agent",
                "sha256": "0" * 64,
            }
        ],
    )
    with pytest.raises(SystemExit, match="unexpected producer"):
        origin_reports.finalize(reports_extra)

    reports_dev_local = _make_reports(tmp_path / "dev_local", version="0.1.0")
    pub_dev_local = origin_reports.finalize(
        reports_dev_local,
        evaluator_version="3.3.0.dev44+gha.53118130218.1",
        release_commit=COMMIT,
        runtime_image=RUNTIME_IMAGE,
    )
    assert pub_dev_local["evaluator_version"] == "0.1.0"
    assert pub_dev_local["release_tag"] is None

    reports_conflict = _make_reports(
        tmp_path / "conflict",
        extra_artifacts=[
            {
                "role": "evaluator-result",
                "path": "evaluators/other/result.json",
                "producer": "livingproof-run-integrity",
                "evaluator": "ai-agent",
                "sha256": "0" * 64,
            }
        ],
    )
    with pytest.raises(SystemExit, match="unexpected producer"):
        origin_reports.finalize(reports_conflict)

    reports_dup = _make_reports(tmp_path / "dup", result_paths=[RESULT_REL, RESULT_REL])
    with pytest.raises(SystemExit, match="duplicate result paths"):
        origin_reports.finalize(reports_dup)

    reports_manifest = _make_reports(tmp_path / "manifest", index_manifest="runs/other/run.json")
    with pytest.raises(SystemExit, match="unexpected manifest"):
        origin_reports.finalize(reports_manifest)

    reports_unlisted = _make_reports(tmp_path / "unlisted")
    (reports_unlisted / "runs" / "stray").mkdir()
    with pytest.raises(SystemExit, match="unlisted entries under runs/"):
        origin_reports.finalize(reports_unlisted)


def test_finalize_rejects_tampered_result_or_bad_check(tmp_path: Path) -> None:
    reports = _make_reports(tmp_path)
    result_path = reports / "runs" / RUN_ID / RESULT_REL
    result_path.write_text(result_path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(SystemExit, match="evaluator result SHA-256 mismatch"):
        origin_reports.finalize(reports)

    bad_doc = _make_result()
    del bad_doc["integrity"]["checks"][0]["success"]
    reports2 = _make_reports(tmp_path / "bad_check", result_doc=bad_doc)
    with pytest.raises(SystemExit, match="no boolean status"):
        origin_reports.finalize(reports2)


def test_finalize_rejects_missing_wrong_role_corrupt_or_symlink_video(tmp_path: Path) -> None:
    reports_missing = _make_reports(tmp_path / "missing", video_rel=None)
    with pytest.raises(SystemExit, match="missing recorded video replay media"):
        origin_reports.finalize(reports_missing)

    reports_role = _make_reports(tmp_path / "role", video_role="other")
    with pytest.raises(SystemExit, match="missing recorded video replay media"):
        origin_reports.finalize(reports_role)

    reports_bad = _make_reports(tmp_path / "bad", video_bytes=b"not-a-video")
    with pytest.raises(SystemExit, match="invalid container header"):
        origin_reports.finalize(reports_bad)

    reports_sha = _make_reports(tmp_path / "sha")
    video_path = reports_sha / "runs" / RUN_ID / VIDEO_REL
    video_path.write_bytes(WEBM_BYTES + b"tampered")
    with pytest.raises(SystemExit, match="video replay SHA-256 mismatch"):
        origin_reports.finalize(reports_sha)

    reports_sym = _make_reports(tmp_path / "sym")
    sym_video = reports_sym / "runs" / RUN_ID / VIDEO_REL
    copy = reports_sym / "runs" / RUN_ID / "copy.webm"
    copy.write_bytes(sym_video.read_bytes())
    sym_video.unlink()
    sym_video.symlink_to(copy)
    with pytest.raises(SystemExit, match="Symlink component"):
        origin_reports.finalize(reports_sym)


def _make_versioned_catalog(
    tmp_path: Path,
    *,
    version: str = "3.3.6",
    release_tag: str = "v3.3.6",
    release_commit: str = COMMIT,
    catalog_format: str = "livingproof-versioned-reports/2",
    versions: dict | None = None,
    catalog_html: str | None = None,
    version_pub_overrides: dict | None = None,
    version_index_runs: list | None = None,
    include_files_json: bool = True,
) -> Path:
    catalog_root = tmp_path / "catalog"
    viewer = _make_reports(tmp_path / "viewer_stage", version=version, commit=release_commit)
    pub = origin_reports.finalize(
        viewer,
        evaluator_version=version,
        release_tag=release_tag,
        release_commit=release_commit,
        runtime_image=RUNTIME_IMAGE,
    )
    if version_pub_overrides:
        pub = {**pub, **version_pub_overrides}
        (viewer / "publication.json").write_text(json.dumps(pub), encoding="utf-8")
    if version_index_runs is not None:
        (viewer / "index.json").write_text(
            json.dumps({"runs": version_index_runs}), encoding="utf-8"
        )
    if include_files_json:
        (viewer / "files.json").write_text(json.dumps({"files": {}}), encoding="utf-8")
    catalog_root.mkdir(parents=True, exist_ok=True)
    target = catalog_root / version
    viewer.rename(target)
    (catalog_root / "index.json").write_text(
        json.dumps(
            {
                "format": catalog_format,
                "versions": {version: {"count": 1}} if versions is None else versions,
            }
        ),
        encoding="utf-8",
    )
    html = (
        f'<!doctype html><html><body><a href="{version}/index.html">{version}</a></body></html>\n'
        if catalog_html is None
        else catalog_html
    )
    (catalog_root / "index.html").write_text(html, encoding="utf-8")
    return catalog_root


def test_finalize_root_writes_versioned_publication(tmp_path: Path) -> None:
    catalog = _make_versioned_catalog(tmp_path)
    publication = origin_reports.finalize_root(
        catalog,
        report_version="3.3.6",
        release_tag="v3.3.6",
        release_commit=COMMIT,
        runtime_image=RUNTIME_IMAGE,
    )
    assert publication["report_version"] == "3.3.6"
    assert publication["release_tag"] == "v3.3.6"
    assert publication["release_commit"] == COMMIT
    assert publication["evaluator_version"] == "3.3.6"
    assert publication["runtime_image"] == RUNTIME_IMAGE
    (run,) = publication["runs"]
    assert run["detail"] == f"3.3.6/index.html#run={RUN_ID}&evaluator=livingproof-run-integrity"
    assert json.loads((catalog / "publication.json").read_text(encoding="utf-8")) == publication
    # Versioned snapshot publication.json keeps its relative detail link untouched.
    snap_pub = json.loads((catalog / "3.3.6/publication.json").read_text(encoding="utf-8"))
    assert snap_pub["runs"][0]["detail"] == (
        f"index.html#run={RUN_ID}&evaluator=livingproof-run-integrity"
    )
    assert "report_version" not in snap_pub


def test_finalize_root_rejects_invalid_catalog_and_inputs(tmp_path: Path) -> None:
    good = _make_versioned_catalog(tmp_path / "good")
    with pytest.raises(SystemExit, match="Invalid report version"):
        origin_reports.finalize_root(good, report_version="../3.3.6")
    with pytest.raises(SystemExit, match="Invalid report version"):
        origin_reports.finalize_root(good, report_version="3.3.6-dev.1")
    with pytest.raises(SystemExit, match="Release tag"):
        origin_reports.finalize_root(good, report_version="3.3.6", release_tag="v9.9.9")
    with pytest.raises(SystemExit, match="Invalid release commit"):
        origin_reports.finalize_root(good, report_version="3.3.6", release_commit="bad")
    with pytest.raises(SystemExit, match="runtime_image"):
        origin_reports.finalize_root(
            good, report_version="3.3.6", runtime_image="ghcr.io/example/other:1.0.0"
        )

    not_v2 = _make_versioned_catalog(tmp_path / "not_v2", catalog_format="other/1")
    with pytest.raises(SystemExit, match="not a versioned catalog"):
        origin_reports.finalize_root(not_v2, report_version="3.3.6")

    missing_ver = _make_versioned_catalog(tmp_path / "missing_ver", versions={})
    with pytest.raises(SystemExit, match="missing '3.3.6'"):
        origin_reports.finalize_root(missing_ver, report_version="3.3.6")

    bad_count = _make_versioned_catalog(tmp_path / "bad_count", versions={"3.3.6": {"count": 2}})
    with pytest.raises(SystemExit, match="catalog count"):
        origin_reports.finalize_root(bad_count, report_version="3.3.6")

    bool_count = _make_versioned_catalog(
        tmp_path / "bool_count", versions={"3.3.6": {"count": True}}
    )
    with pytest.raises(SystemExit, match="catalog count"):
        origin_reports.finalize_root(bool_count, report_version="3.3.6")

    comment_link = _make_versioned_catalog(
        tmp_path / "comment_link", catalog_html='<!-- href="3.3.6/index.html" -->'
    )
    with pytest.raises(SystemExit, match="does not link 3.3.6/index.html"):
        origin_reports.finalize_root(comment_link, report_version="3.3.6")

    missing_files_json = _make_versioned_catalog(
        tmp_path / "missing_files_json", include_files_json=False
    )
    with pytest.raises(SystemExit, match="file manifest"):
        origin_reports.finalize_root(missing_files_json, report_version="3.3.6")

    bad_eval_id = _make_versioned_catalog(
        tmp_path / "bad_eval_id", version_pub_overrides={"evaluator_id": "other"}
    )
    with pytest.raises(SystemExit, match="evaluator_id"):
        origin_reports.finalize_root(bad_eval_id, report_version="3.3.6")

    bad_eval = _make_versioned_catalog(
        tmp_path / "bad_eval", version_pub_overrides={"evaluator_version": "3.3.5"}
    )
    with pytest.raises(SystemExit, match="evaluator_version"):
        origin_reports.finalize_root(bad_eval, report_version="3.3.6")

    null_tag = _make_versioned_catalog(
        tmp_path / "null_tag", version_pub_overrides={"release_tag": None}
    )
    with pytest.raises(SystemExit, match="release_tag"):
        origin_reports.finalize_root(null_tag, report_version="3.3.6")

    bad_tag = _make_versioned_catalog(
        tmp_path / "bad_tag", version_pub_overrides={"release_tag": "v3.3.5"}
    )
    with pytest.raises(SystemExit, match="release_tag"):
        origin_reports.finalize_root(bad_tag, report_version="3.3.6", release_tag="v3.3.6")

    bad_commit = _make_versioned_catalog(
        tmp_path / "bad_commit", version_pub_overrides={"release_commit": "c" * 40}
    )
    with pytest.raises(SystemExit, match="release_commit"):
        origin_reports.finalize_root(bad_commit, report_version="3.3.6", release_commit=COMMIT)

    missing_img = _make_versioned_catalog(
        tmp_path / "missing_img", version_pub_overrides={"runtime_image": ""}
    )
    with pytest.raises(SystemExit, match="missing runtime_image"):
        origin_reports.finalize_root(missing_img, report_version="3.3.6")

    bad_runs_type = _make_versioned_catalog(
        tmp_path / "bad_runs_type", version_pub_overrides={"runs": "not-a-list"}
    )
    with pytest.raises(SystemExit, match="lists no runs"):
        origin_reports.finalize_root(bad_runs_type, report_version="3.3.6")

    dup_runs = _make_versioned_catalog(
        tmp_path / "dup_runs",
        version_pub_overrides={
            "runs": [
                {
                    "id": RUN_ID,
                    "detail": f"index.html#run={RUN_ID}&evaluator=livingproof-run-integrity",
                },
                {
                    "id": RUN_ID,
                    "detail": f"index.html#run={RUN_ID}&evaluator=livingproof-run-integrity",
                },
            ]
        },
    )
    with pytest.raises(SystemExit, match="duplicate run id"):
        origin_reports.finalize_root(dup_runs, report_version="3.3.6")

    bad_detail = _make_versioned_catalog(
        tmp_path / "bad_detail",
        version_pub_overrides={"runs": [{"id": RUN_ID, "detail": "wrong.html"}]},
    )
    with pytest.raises(SystemExit, match="unexpected detail link"):
        origin_reports.finalize_root(bad_detail, report_version="3.3.6")

    missing_run_manifest = _make_versioned_catalog(tmp_path / "missing_run_manifest")
    (missing_run_manifest / "3.3.6" / "runs" / RUN_ID / "run.json").unlink()
    with pytest.raises(SystemExit, match="Missing versioned 3.3.6 run"):
        origin_reports.finalize_root(missing_run_manifest, report_version="3.3.6")

    bad_manifest = _make_versioned_catalog(
        tmp_path / "bad_manifest",
        version_index_runs=[{"id": RUN_ID, "manifest": "runs/other/run.json"}],
    )
    with pytest.raises(SystemExit, match="unexpected manifest"):
        origin_reports.finalize_root(bad_manifest, report_version="3.3.6")

    bad_index = _make_versioned_catalog(
        tmp_path / "bad_index",
        version_index_runs=[{"id": "01a264cb-b948-71bf-94b0-1483bb9ecc92"}],
    )
    with pytest.raises(SystemExit, match="differ from publication.json"):
        origin_reports.finalize_root(bad_index, report_version="3.3.6")

    non_dict_index = _make_versioned_catalog(
        tmp_path / "non_dict_index", version_index_runs=["bad-entry"]
    )
    with pytest.raises(SystemExit, match="non-object run entry"):
        origin_reports.finalize_root(non_dict_index, report_version="3.3.6")

    dir_pub = _make_versioned_catalog(tmp_path / "dir_pub")
    (dir_pub / "publication.json").mkdir()
    with pytest.raises(SystemExit, match="regular file path"):
        origin_reports.finalize_root(dir_pub, report_version="3.3.6")

    sym_pub = _make_versioned_catalog(tmp_path / "sym_pub")
    target = sym_pub / "target.json"
    target.write_text("{}", encoding="utf-8")
    (sym_pub / "publication.json").symlink_to(target)
    with pytest.raises(SystemExit, match="regular file path"):
        origin_reports.finalize_root(sym_pub, report_version="3.3.6")

    sym_ver = _make_versioned_catalog(tmp_path / "sym_ver")
    moved = tmp_path / "moved_ver"
    (sym_ver / "3.3.6").rename(moved)
    (sym_ver / "3.3.6").symlink_to(moved)
    with pytest.raises(SystemExit, match="missing or unsafe"):
        origin_reports.finalize_root(sym_ver, report_version="3.3.6")


def test_main_finalize_root_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    catalog = _make_versioned_catalog(tmp_path / "cli")
    monkeypatch.delenv("EVALUATOR_VERSION", raising=False)
    monkeypatch.delenv("RELEASE_TAG", raising=False)
    monkeypatch.delenv("RELEASE_COMMIT", raising=False)
    monkeypatch.delenv("RUNTIME_IMAGE", raising=False)
    monkeypatch.setattr(
        "sys.argv",
        [
            "origin_reports.py",
            "--finalize-root",
            str(catalog),
            "--report-version",
            "3.3.6",
            "--release-tag",
            "v3.3.6",
            "--commit",
            COMMIT,
            "--runtime-image",
            RUNTIME_IMAGE,
        ],
    )
    origin_reports.main()
    out = json.loads(capsys.readouterr().out)
    assert out["report_version"] == "3.3.6"

    monkeypatch.setattr(
        "sys.argv",
        [
            "origin_reports.py",
            "--finalize-root",
            str(catalog),
            "--report-version",
            "3.3.6",
            "--version",
            "3.3.6",
        ],
    )
    with pytest.raises(SystemExit) as exc:
        origin_reports.main()
    assert exc.value.code == 2

    monkeypatch.setattr(
        "sys.argv",
        ["origin_reports.py", str(catalog), "--report-version", "3.3.6"],
    )
    with pytest.raises(SystemExit) as exc2:
        origin_reports.main()
    assert exc2.value.code == 2
