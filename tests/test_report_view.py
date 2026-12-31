# SPDX-License-Identifier: Apache-2.0
"""Report view bundle, step descriptions, run summary, and timeline SVG (#219)."""

from __future__ import annotations

import json
import re
import shutil
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

import contract_validation as base
import recordings as rec
from livingproof_evaluator_run import evaluate, evaluate_evidence
from livingproof_evaluator_run.__main__ import main
from livingproof_evaluator_run.plain import is_plain

ROOT = Path(__file__).resolve().parents[1]
PKG_VIEW = ROOT / "src" / "livingproof_evaluator_run" / "view"
G1 = ROOT / "tests" / "fixtures" / "g1-run-46110994356"

EXPECTED_CSP = (
    '<meta http-equiv="Content-Security-Policy" content="'
    "default-src 'none'; script-src 'self'; style-src 'self'; "
    "img-src 'self' blob: data:; media-src 'self' blob:; font-src 'self'; "
    "connect-src 'none'; frame-src 'none'; form-action 'none'; base-uri 'none'"
    '">'
)
REPORTER_COLOUR_VARS = {
    "--bg",
    "--surface",
    "--text",
    "--muted",
    "--border",
    "--link",
    "--pass",
    "--fail",
    "--inconclusive",
}
SVG_NS = "http://www.w3.org/2000/svg"
VAR_RE = re.compile(r"var\(\s*(--[a-z0-9-]+)\s*(?:,[^)]+)?\)")


def _copy_good(tmp_path: Path) -> tuple[Path, Path]:
    ev = tmp_path / "evidence"
    shutil.copytree(ROOT / "tests" / "fixtures" / "termination" / "good", ev)
    media = tmp_path / "media"
    media.mkdir(parents=True, exist_ok=True)
    return ev, media


def test_entry_point_and_view_bundle_follow_reporter_contract() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    eps = pyproject["project"]["entry-points"]["livingproof.evaluator_views"]
    assert eps["livingproof-run-integrity"] == "livingproof_evaluator_run"

    files = sorted(p.relative_to(PKG_VIEW).as_posix() for p in PKG_VIEW.rglob("*") if p.is_file())
    assert files == ["index.html", "view.css", "view.js"]
    total_bytes = sum((PKG_VIEW / rel).stat().st_size for rel in files)
    assert total_bytes < 5 * 1024 * 1024

    html = (PKG_VIEW / "index.html").read_text(encoding="utf-8")
    csp_at = html.find(EXPECTED_CSP)
    script_at = html.lower().find("<script")
    assert csp_at >= 0
    assert script_at > csp_at

    js = (PKG_VIEW / "view.js").read_text(encoding="utf-8")
    assert "livingproof-view/1" in js
    assert "innerHTML" not in js and "outerHTML" not in js and "eval(" not in js


def test_real_g1_fixture_emits_timeline_svg_and_plain_descriptions(tmp_path: Path) -> None:
    out_dir = tmp_path / "result_dir"
    assert (
        main(
            [
                str(G1 / "evidence" / "manifest.json"),
                "--media",
                str(G1 / "media"),
                "--out",
                str(out_dir),
            ]
        )
        == 0
    )

    result_path = out_dir / "result.json"
    svg_path = out_dir / "recording-timeline.svg"
    assert result_path.is_file()
    assert svg_path.is_file()

    doc = json.loads(result_path.read_text(encoding="utf-8"))
    assert base.validate_document(doc) == []

    run = doc["integrity"]["run"]
    assert is_plain(run["summary"])
    assert "stopped at the exit as planned" in run["summary"]

    by_id = {c["id"]: c for c in doc["integrity"]["checks"]}
    for cid in ("completeness", "termination", "recording", "pins", "plan-conformance"):
        check = by_id[cid]
        assert is_plain(check["title"])
        assert is_plain(check["description"])
        assert is_plain(check["summary"])

    svg_text = svg_path.read_text(encoding="utf-8")
    assert "<script" not in svg_text.lower()
    assert "<style" not in svg_text.lower()
    assert re.search(r"\bon[a-z]+\s*=", svg_text, re.IGNORECASE) is None

    used_vars = set(VAR_RE.findall(svg_text))
    assert used_vars
    assert used_vars <= REPORTER_COLOUR_VARS

    root = ET.fromstring(svg_text)
    assert root.tag == f"{{{SVG_NS}}}svg"
    title = root.find(f"{{{SVG_NS}}}title")
    desc = root.find(f"{{{SVG_NS}}}desc")
    assert title is not None and title.text == "Recording over time"
    assert desc is not None and desc.text and is_plain(desc.text)
    assert "Reached the exit" in svg_text
    assert "/base_pose" in svg_text and "/joint_states" in svg_text


def test_file_out_writes_only_json_without_sidecar_svg(tmp_path: Path) -> None:
    out_file = tmp_path / "result.json"
    assert evaluate_evidence(G1 / "evidence" / "manifest.json", out_file, G1 / "media") == 0
    assert out_file.is_file()
    assert not (tmp_path / "recording-timeline.svg").exists()


def test_no_recording_omits_svg_and_explains_why(tmp_path: Path) -> None:
    out_dir = tmp_path / "result_dir"
    assert evaluate_evidence(G1 / "evidence" / "manifest.json", out_dir, None) == 0
    assert (out_dir / "result.json").is_file()
    assert not (out_dir / "recording-timeline.svg").exists()

    doc = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    assert base.validate_document(doc) == []
    rec_check = next(c for c in doc["integrity"]["checks"] if c["id"] == "recording")
    assert rec_check["applicable"] is False
    assert (
        rec_check["summary"] == "Not checked: no separate recording directory with media.json was "
        "provided to this evaluator, so trial video and observation recording files were not "
        "checked here."
    )
    run_summary = doc["integrity"]["run"]["summary"]
    assert (
        "recording checks were not run because no separate recording directory "
        "with media.json was provided" in run_summary
    )
    assert "no recording was provided" not in run_summary.lower()
    assert "Not checked: recording" not in doc["descriptor"].get("success_copy", "")
    rec_fact = next(f for f in doc["descriptor"]["facts"] if f["label"] == "Recordings are usable")
    assert rec_fact["state"] == "not_checked"
    assert rec_fact["detail"] == (
        "No separate recording directory with media.json was provided to this evaluator, "
        "so trial video and observation recording files were not checked here."
    )
    assert "MCAP" not in rec_fact["detail"]


@pytest.mark.parametrize(
    ("raw_end", "expected_label"),
    [
        ("crossed_exit", "Reached the exit"),
        ("left_hallway", "Left the hallway"),
        ("time_limit", "Time limit"),
    ],
)
def test_timeline_marks_stop_reason_gaps_backwards_and_missing_channels(
    tmp_path: Path, raw_end: str, expected_label: str
) -> None:
    import hashlib

    ev, media = _copy_good(tmp_path)
    manifest_path = ev / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    trial_path = ev / manifest["trial"]["path"]
    trial_doc = json.loads(trial_path.read_text(encoding="utf-8"))
    trial_doc["end"] = raw_end
    trial_bytes = json.dumps(trial_doc).encode("utf-8")
    trial_path.write_bytes(trial_bytes)

    obs_sha = hashlib.sha256(trial_bytes).hexdigest()
    manifest["trial"]["sha256"] = obs_sha
    manifest.setdefault("plan", {})["recording"] = {
        "max_gap_seconds": 0.05,
        "required_channels": [rec.POSE, rec.JOINTS, "/missing_topic"],
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    # Swap two timestamps (backwards step) and insert a 0.25s gap on /base_pose.
    pose_times = rec.steps(40)
    pose_times[5], pose_times[6] = pose_times[6], pose_times[5]
    pose_times[20:] = [t + 250_000_000 for t in pose_times[20:]]
    rec.build_media(media, ev, channels={1: {rec.POSE: pose_times, rec.JOINTS: rec.steps(55)}})

    out_dir = tmp_path / "out_dir"
    assert evaluate(manifest_path, out_dir, media) == 0
    doc = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    assert base.validate_document(doc) == []
    svg_text = (out_dir / "recording-timeline.svg").read_text(encoding="utf-8")
    assert expected_label in svg_text
    assert "Timestamp went backwards" in svg_text
    assert "Gap of " in svg_text
    assert "No messages recorded" in svg_text

    root = ET.fromstring(svg_text)
    desc = root.find(f"{{{SVG_NS}}}desc")
    assert desc is not None and desc.text
    assert expected_label in desc.text
    assert "/missing_topic: 0 messages recorded" in desc.text
    assert "went backwards" in desc.text
    assert "gap" in desc.text.lower()


@pytest.mark.parametrize("bad_path", ["a\x00b", "../outside.json"], ids=["nul", "dotdot"])
def test_bad_trial_path_fails_cleanly_in_directory_output(tmp_path: Path, bad_path: str) -> None:
    ev, _ = _copy_good(tmp_path)
    (tmp_path / "outside.json").write_text('{"end": "crossed_exit"}\n', encoding="utf-8")
    manifest_path = ev / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["trial"]["path"] = bad_path
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    out_dir = tmp_path / "out_dir"
    assert evaluate_evidence(manifest_path, out_dir) == 0
    doc = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    assert base.validate_document(doc) == []
    comp = next(c for c in doc["integrity"]["checks"] if c["id"] == "completeness")
    assert [f["category"] for f in comp["findings"]] == ["missing-trial"]


def test_short_topic_does_not_split_escape_sequences() -> None:
    from livingproof_evaluator_run import timeline

    short = timeline._short_topic("/a/" + "<" * 40)
    assert is_plain(short)
    assert "u003c" not in short.replace("\\u003c", "")


def test_dense_gaps_are_coalesced_to_bounded_svg() -> None:
    from livingproof_evaluator_run import timeline

    gaps = [
        timeline._Gap(i * 100_000_000, i * 100_000_000 + 80_000_000, 0.08) for i in range(10_000)
    ]
    ch = timeline._ChannelTimeline(
        topic="/base_pose", ordered_times=[0, 1_000_000_000_000], gaps=gaps, backwards=[]
    )
    desc = timeline._describe([ch], 1000.0, 0.05, "Reached the exit")
    svg = timeline._render_svg([ch], 0, 1_000_000_000_000, 0.05, "Reached the exit", "--pass", desc)
    assert len(svg.encode("utf-8")) < 150_000
    assert "10000 gaps" in desc
    root = ET.fromstring(svg)
    rects = root.findall(f".//{{{SVG_NS}}}rect")
    assert len(rects) <= timeline._MAX_GAP_BUCKETS + 10


def test_stale_svg_is_removed_when_reused_dir_has_no_media(tmp_path: Path) -> None:
    out_dir = tmp_path / "out_dir"
    out_dir.mkdir()
    stale = out_dir / "recording-timeline.svg"
    stale.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>\n", encoding="utf-8")
    assert evaluate_evidence(G1 / "evidence" / "manifest.json", out_dir, None) == 0
    assert (out_dir / "result.json").is_file()
    assert not stale.exists()


def test_empty_channel_mcap_still_renders_timeline(tmp_path: Path) -> None:
    ev, media = _copy_good(tmp_path)
    manifest_path = ev / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.setdefault("plan", {})["recording"] = {
        "max_gap_seconds": 0.05,
        "required_channels": [rec.POSE],
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    rec.build_media(media, ev, channels={1: {rec.POSE: []}})
    out_dir = tmp_path / "out_dir"
    assert evaluate(manifest_path, out_dir, media) == 0
    svg_path = out_dir / "recording-timeline.svg"
    assert svg_path.is_file()
    assert "0 msgs" in svg_path.read_text(encoding="utf-8")
