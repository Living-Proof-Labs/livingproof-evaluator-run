# SPDX-License-Identifier: Apache-2.0

"""``trial.path`` is confined to the manifest's folder (Vera's N2 on PR 192).

The path comes from the manifest, so a ``..`` segment, an absolute path or a symlink that
resolves outside the folder must not be read. It is a ``missing-trial`` completeness finding (the
contract's category for trial evidence that is not there to judge): a schema-valid ERROR result,
exit 0, no traceback. The outside file is never opened, even when it exists and its digest is
declared.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import test_completeness as base
from livingproof_evaluator_run import evaluate_evidence

GOOD = base.FIXTURES.parent / "termination" / "good"
OUTSIDE = "outside-secret.json"
OUTSIDE_BODY = '{"end": "crossed_exit"}\n'


def _evidence(tmp_path: Path) -> tuple[Path, Path]:
    """A copy of the good evidence in ``tmp_path/folder`` and a real file beside it."""
    folder = tmp_path / "folder"
    shutil.copytree(GOOD, folder)
    outside = tmp_path / OUTSIDE
    outside.write_text(OUTSIDE_BODY, encoding="utf-8")
    return folder, outside


def _point(folder: Path, path: str, content: bytes) -> Path:
    """Set trial.path and a matching digest, so only the location can be wrong."""
    manifest_path = folder / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["trial"]["path"] = path
    manifest["trial"]["sha256"] = hashlib.sha256(content).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest_path


def _result(manifest_path: Path, tmp_path: Path) -> dict:
    out = tmp_path / "result.json"
    assert evaluate_evidence(manifest_path, out) == 0
    document = json.loads(out.read_text(encoding="utf-8"))
    assert base._validate(document) == []
    return document


def _assert_refused(document: dict) -> None:
    (check,) = [c for c in document["integrity"]["checks"] if c["id"] == "completeness"]
    assert [(f["category"], f["trial_id"], f["summary"]) for f in check["findings"]] == [
        (
            "missing-trial",
            "hallway",
            "Trial hallway names a trial file outside the evidence folder.",
        )
    ]
    assert document["integrity"]["run"]["test_system_status"] == "ERROR"
    (term,) = [c for c in document["integrity"]["checks"] if c["id"] == "termination"]
    assert term["applicable"] is False
    assert term["findings"] == []
    # The outside file was not an input, so nothing read it into the result.
    assert OUTSIDE not in json.dumps(document["integrity"]["run"]) + json.dumps(
        document.get("inputs", [])
    )


def test_a_dotdot_path_is_not_read(tmp_path: Path) -> None:
    folder, outside = _evidence(tmp_path)
    manifest = _point(folder, f"../{OUTSIDE}", outside.read_bytes())
    _assert_refused(_result(manifest, tmp_path))


def test_a_dotdot_path_that_comes_back_in_is_read(tmp_path: Path) -> None:
    folder, _ = _evidence(tmp_path)
    content = (folder / "trials" / "hallway" / "trial.json").read_bytes()
    manifest = _point(folder, "trials/../trials/hallway/trial.json", content)
    document = _result(manifest, tmp_path)
    assert document["integrity"]["run"]["test_system_status"] == "COMPLETED"


def test_an_absolute_path_is_not_read(tmp_path: Path) -> None:
    folder, outside = _evidence(tmp_path)
    manifest = _point(folder, str(outside), outside.read_bytes())
    _assert_refused(_result(manifest, tmp_path))


def test_an_absolute_path_to_a_file_inside_the_folder_is_read(tmp_path: Path) -> None:
    folder, _ = _evidence(tmp_path)
    own = folder / "trials" / "hallway" / "trial.json"
    manifest = _point(folder, str(own), own.read_bytes())
    # Inside the folder, so it is the same file: an absolute path alone is not an escape.
    document = _result(manifest, tmp_path)
    assert document["integrity"]["run"]["test_system_status"] == "COMPLETED"


def test_a_symlink_that_leaves_the_folder_is_not_read(tmp_path: Path) -> None:
    folder, outside = _evidence(tmp_path)
    link = folder / "trials" / "hallway" / "link.json"
    link.symlink_to(outside)
    manifest = _point(folder, "trials/hallway/link.json", outside.read_bytes())
    _assert_refused(_result(manifest, tmp_path))


def test_a_symlinked_directory_that_leaves_the_folder_is_not_read(tmp_path: Path) -> None:
    folder, outside = _evidence(tmp_path)
    (folder / "escape").symlink_to(tmp_path, target_is_directory=True)
    manifest = _point(folder, f"escape/{OUTSIDE}", outside.read_bytes())
    _assert_refused(_result(manifest, tmp_path))


def test_a_sibling_folder_sharing_the_prefix_is_not_read(tmp_path: Path) -> None:
    """L5: ``folder-x`` starts with the string ``folder`` but is outside it."""
    folder, _ = _evidence(tmp_path)
    sibling = tmp_path / f"{folder.name}-x"
    sibling.mkdir()
    trial = sibling / "trial.json"
    trial.write_text(OUTSIDE_BODY, encoding="utf-8")
    manifest = _point(folder, f"../{sibling.name}/trial.json", trial.read_bytes())
    _assert_refused(_result(manifest, tmp_path))


def test_a_symlink_that_stays_inside_the_folder_is_read(tmp_path: Path) -> None:
    folder, _ = _evidence(tmp_path)
    real = folder / "trials" / "hallway" / "trial.json"
    (folder / "alias.json").symlink_to(real)
    manifest = _point(folder, "alias.json", real.read_bytes())
    assert _result(manifest, tmp_path)["integrity"]["run"]["test_system_status"] == "COMPLETED"


@pytest.mark.parametrize("path", ["a\x00b", "../" * 40 + "etc/passwd"], ids=["nul", "deep-dotdot"])
def test_an_unresolvable_or_far_escaping_path_is_a_finding(path: str, tmp_path: Path) -> None:
    folder, outside = _evidence(tmp_path)
    manifest = _point(folder, path, outside.read_bytes())
    _assert_refused(_result(manifest, tmp_path))


@pytest.mark.parametrize(
    "path",
    ["x" * 300 + "/trial.json", "trials/" + "y" * 256 + ".json"],
    ids=["long-directory", "long-file-name"],
)
def test_a_path_component_over_the_name_limit_is_missing_trial(path: str, tmp_path: Path) -> None:
    """A component over 255 bytes makes ``stat`` raise ENAMETOOLONG: missing-trial, exit 0."""
    folder, outside = _evidence(tmp_path)
    manifest = _point(folder, path, outside.read_bytes())
    out = tmp_path / "result.json"
    command = [sys.executable, "-m", "livingproof_evaluator_run", str(manifest), "--out", str(out)]
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    assert "Traceback" not in done.stderr
    document = json.loads(out.read_text(encoding="utf-8"))
    assert base._validate(document) == []
    (check,) = [c for c in document["integrity"]["checks"] if c["id"] == "completeness"]
    assert [(f["category"], f["trial_id"], f["summary"]) for f in check["findings"]] == [
        ("missing-trial", "hallway", "Trial hallway has no trial evidence.")
    ]
    assert document["integrity"]["run"]["test_system_status"] == "ERROR"
