# SPDX-License-Identifier: Apache-2.0
"""The smoke image keeps the released Verifier and robot/simulator stack intact."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "tools/smoke/runtime_constraints.py"
_spec = importlib.util.spec_from_file_location("runtime_constraints", HELPER)
helper = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(helper)


@pytest.mark.parametrize("installed_verifier", ["17.0.2", "18.0.0"])
def test_keep_constrains_the_base_image_verifier_and_robot_stack(installed_verifier: str) -> None:
    versions = {
        "livingproof-robot": "4.0.0",
        "livingproof-sim": "5.0.0",
        "livingproof-sim-mujoco": "6.0.0",
        "livingproof-unitree-g1": "5.0.6",
        "livingproof-verifier": installed_verifier,
    }
    assert helper.keep(version=versions.__getitem__) == [
        f"{name}=={version}" for name, version in versions.items()
    ]


def test_the_command_refuses_unknown_use() -> None:
    done = subprocess.run(
        [sys.executable, str(HELPER), "bogus"], capture_output=True, text=True, check=False
    )
    assert done.returncode == 2
    assert done.stderr.startswith("usage:")


def test_candidate_install_uses_system_test_overlay_without_dockerfile() -> None:
    assert not (ROOT / "tools/smoke/Dockerfile").exists()
    workflow = (ROOT / ".github/workflows/verify.yml").read_text(encoding="utf-8")
    assert "Dockerfile" not in workflow
    assert "docker build" not in workflow
    assert "step: prepare-image" in workflow
    assert "wheel-dir: smoke-image/candidate" in workflow
    assert "post-install: pip check" in workflow
    assert "sha256sum --strict --ignore-missing -c SHA256SUMS" in workflow
    assert "runtime_constraints.py keep" in workflow
    assert "image: ${{ steps.image.outputs.image }}" in workflow


def test_optional_matrix_and_jobs_share_the_livingproof_pin() -> None:
    workflow = (ROOT / ".github/workflows/verify.yml").read_text(encoding="utf-8")
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    base = helper.image_ref(workflow)
    base_match = re.fullmatch(
        r"ghcr\.io/living-proof-labs/livingproof:(\d+\.\d+\.\d+)@sha256:[0-9a-f]{64}",
        base,
    )
    assert base_match
    version = base_match.group(1)

    assert "image-ref: ${{ needs.package-candidate.outputs.smoke-image-ref }}" in workflow
    assert "smoke-image-ref: ${{ steps.smoke-image.outputs.ref }}" in workflow
    assert "runtime_constraints.py image-ref .github/workflows/verify.yml" in workflow

    dev_pins = re.findall(
        r"ghcr\.io/living-proof-labs/livingproof:(\d+\.\d+\.\d+)-development@sha256:[0-9a-f]{64}",
        workflow + "\n" + compose,
    )
    assert len(dev_pins) == 3
    assert set(dev_pins) == {version}

    action_tags = re.findall(
        r"Living-Proof-Labs/livingproof/\.github/(?:actions/system-test|workflows/system-test\.yml)@[0-9a-f]{40} # v(\d+\.\d+\.\d+)",
        workflow,
    )
    assert len(action_tags) == 3
    assert set(action_tags) == {version}


@pytest.mark.parametrize("version", ["16.0.0", "16.0.1"])
def test_image_ref_follows_workflow_pin_changes(version: str) -> None:
    image = f"ghcr.io/living-proof-labs/livingproof:{version}@sha256:{'a' * 64}"
    assert (
        helper.image_ref(f"          step: prepare-image\n          base-image: {image}\n") == image
    )


@pytest.mark.parametrize(
    "workflow",
    [
        "          base-image: ghcr.io/living-proof-labs/livingproof:16.0.0",
        f"          base-image: ghcr.io/living-proof-labs/livingproof:16.0.0-development@sha256:{'a' * 64}",
        f"          base-image: ghcr.io/living-proof-labs/livingproof:16.0.0@sha256:{'a' * 64}\n          base-image: other:latest",
    ],
)
def test_image_ref_refuses_unpinned_development_or_ambiguous_bases(workflow: str) -> None:
    with pytest.raises(ValueError, match="one digest-pinned Living Proof runtime base-image"):
        helper.image_ref(workflow)


def test_renovate_tracks_overlay_base_image_alongside_container_and_action() -> None:
    workflow = (ROOT / ".github/workflows/verify.yml").read_text(encoding="utf-8")
    renovate = json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"))
    assert "custom.regex" in renovate["enabledManagers"]
    base = helper.image_ref(workflow)
    expected_version, expected_digest = base.split(":", 1)[1].split("@", 1)

    matched = []
    for manager in renovate.get("customManagers", []):
        file_patterns = [re.compile(p.strip("/")) for p in manager.get("managerFilePatterns", [])]
        if not any(p.search(".github/workflows/verify.yml") for p in file_patterns):
            continue
        for pattern in manager.get("matchStrings", []):
            py_pattern = pattern.replace("(?<", "(?P<")
            for m in re.finditer(py_pattern, workflow):
                matched.append((manager, m.groupdict()))

    assert len(matched) == 1
    manager, groups = matched[0]
    assert manager["depNameTemplate"] == "ghcr.io/living-proof-labs/livingproof"
    assert manager["datasourceTemplate"] == "docker"
    assert groups["currentValue"] == expected_version
    assert groups["currentDigest"] == expected_digest


def test_required_smoke_keeps_its_named_config_and_exact_candidate_evidence() -> None:
    workflow = (ROOT / ".github/workflows/verify.yml").read_text(encoding="utf-8")
    docs = (ROOT / ".github/workflows/docs.yml").read_text(encoding="utf-8")
    config = json.loads((ROOT / "tools/smoke/verifier.json").read_text(encoding="utf-8"))
    world = json.loads((ROOT / "tools/smoke/hallway-open.json").read_text(encoding="utf-8"))
    assert "livingproof-unitree-g1" not in workflow
    assert "livingproof-unitree-g1" not in docs
    assert "config: tools/smoke/verifier.json" in workflow
    assert "config: tools/smoke/verifier.json" in docs
    assert config["format"] == "livingproof-verifier-config/2.0.0"
    assert "evidence_manifest" not in config["trial"]
    assert config["trial"]["name"] == "unitree-g1-stock-mujoco-hallway"
    assert config["trial"]["world"]["document"] == "hallway-open.json"
    assert world["id"] == config["trial"]["world"]["id"]
    assert world["content_version"] == config["trial"]["world"]["version"]
    assert "artifact-ids: ${{ needs.package-candidate.outputs.artifact-id }}" in workflow
    assert "VERSION: ${{ needs.package-candidate.outputs.version }}" in workflow
    assert 'tools/smoke_proof.py --run-json "$RUN_JSON" --version "$VERSION"' in workflow
    assert "Living-Proof-Labs/report-action@" in workflow
    assert "Living-Proof-Labs/report-action@" in docs
    assert "tools/origin_reports.py" in workflow
    assert "tools/origin_reports.py" in docs
    for prefix in (
        "Living-Proof-Labs/livingproof/.github/actions/system-test@",
        "Living-Proof-Labs/verify-action@",
        "Living-Proof-Labs/report-action@",
    ):
        verify_pins = set(
            re.findall(re.escape(prefix) + r"([0-9a-f]{40} # v\d+\.\d+\.\d+)", workflow)
        )
        docs_pins = set(re.findall(re.escape(prefix) + r"([0-9a-f]{40} # v\d+\.\d+\.\d+)", docs))
        assert len(verify_pins) == 1
        assert docs_pins == verify_pins
