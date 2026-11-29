# SPDX-License-Identifier: Apache-2.0
"""The consumer lock names the verifier and reporter the pinned Reports Action pins (#90).

The Action's plan refuses a lock whose verifier tag does not peel to the commit the Action
release pins ("workflow pin mismatch"). Renovate bumps only the Action's `uses:` lines, so a
bump left alone fails in the smoke's plan job (#83). These tests catch the mismatch here:

- every Reports Action pin in this repository is the same full SHA and `# vX.Y.Z` tag;
- the lock's `releases.verifier` and `releases.reporter` equal the ones in the Action's own
  `tests/smoke/g1` lock at that SHA, which this lock is copied from, and the verifier tag is
  the Action's `VERIFIER_WORKFLOW_TAG` at that SHA.

The remote half reads raw files at the pinned commit, so it is immutable. Set
LIVINGPROOF_OFFLINE=1 to skip it locally; CI refuses that.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "tests/consumer/unitree-g1-stock-mujoco-hallway.lock.json"
ACTION = "Living-Proof-Labs/verification-reports-action"
ACTION_LOCK = "tests/smoke/g1/unitree-g1-stock-mujoco-hallway.lock.json"
USES = re.compile(
    r"^\s*(?:-\s+)?uses:\s+" + re.escape(ACTION) + r"/(\S+)@(\S+)(?:\s+#\s+(\S+))?\s*$",
    re.MULTILINE,
)
SHA = re.compile(r"[0-9a-f]{40}")
TAG = re.compile(r"v\d+\.\d+\.\d+")
VERIFIER_TAG = re.compile(r"^export const VERIFIER_WORKFLOW_TAG = '([^']+)';$", re.MULTILINE)


def action_pins() -> list[tuple[str, str, str]]:
    found = []
    for name in ("verify.yml", "docs.yml"):
        text = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
        found += [(name, ref, tag or "") for _path, ref, tag in USES.findall(text)]
    return found


def the_action_pin(pins: list[tuple[str, str, str]]) -> tuple[str, str]:
    """The one (SHA, tag) every Reports Action `uses:` line names, or AssertionError."""
    assert pins, "no Reports Action pin found"
    for name, ref, tag in pins:
        assert SHA.fullmatch(ref), f"{name}: {ref} is not a full commit SHA"
        assert TAG.fullmatch(tag), f"{name}: {ref} has no # vX.Y.Z comment"
    distinct = {(ref, tag) for _name, ref, tag in pins}
    assert len(distinct) == 1, f"Reports Action pins disagree: {sorted(distinct)}"
    return distinct.pop()


def check_lock(lock: dict, action_lock: dict, verifier_tag: str) -> None:
    """Fail unless the lock's verifier and reporter are the pinned Action's."""
    ours, theirs = lock["releases"], action_lock["releases"]
    assert ours["verifier"] == theirs["verifier"], (
        f"consumer lock verifier {ours['verifier']} is not the Action's {theirs['verifier']}"
    )
    assert ours["verifier"]["tag"] == verifier_tag, (
        f"consumer lock verifier tag {ours['verifier']['tag']} is not the Action's "
        f"VERIFIER_WORKFLOW_TAG {verifier_tag}"
    )
    assert ours["reporter"] == theirs["reporter"], (
        f"consumer lock reporter {ours['reporter']} is not the Action's {theirs['reporter']}"
    )


def _in_ci() -> bool:
    return any(
        os.environ.get(name, "").strip().lower() in {"1", "true", "yes"}
        for name in ("CI", "GITHUB_ACTIONS")
    )


def _raw(sha: str, path: str) -> bytes:
    url = f"https://raw.githubusercontent.com/{ACTION}/{sha}/{path}"
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def test_every_reports_action_pin_is_one_sha_and_tag():
    pins = action_pins()
    assert len(pins) == 3, pins
    the_action_pin(pins)


def test_the_lock_matches_the_pinned_reports_action():
    if os.environ.get("LIVINGPROOF_OFFLINE") == "1":
        if _in_ci():
            pytest.fail("LIVINGPROOF_OFFLINE=1 must not skip the consumer lock check in CI")
        pytest.skip("LIVINGPROOF_OFFLINE=1")
    sha, _tag = the_action_pin(action_pins())
    action_lock = json.loads(_raw(sha, ACTION_LOCK))
    found = VERIFIER_TAG.findall(_raw(sha, "src/definitions.mjs").decode("utf-8"))
    assert len(found) == 1, found
    check_lock(json.loads(LOCK.read_text(encoding="utf-8")), action_lock, found[0])


# The comparison itself, offline, on the case #83 hit and its neighbours.
ACTION_RELEASES = {
    "verifier": {"repository": "Living-Proof-Labs/capability-verifier", "tag": "v4.1.0"},
    "reporter": {
        "repository": "Living-Proof-Labs/livingproof-capability-report",
        "tag": "v3.26.0",
        "commit": "e06f1084c131bbf15d73636296f6dba356712e1c",
    },
}


def _lock(**releases) -> dict:
    return {"releases": {**json.loads(json.dumps(ACTION_RELEASES)), **releases}}


def test_a_matching_lock_passes():
    check_lock(_lock(), _lock(), "v4.1.0")


@pytest.mark.parametrize(
    ("releases", "verifier_tag"),
    [
        ({"verifier": {**ACTION_RELEASES["verifier"], "tag": "v3.1.5"}}, "v4.1.0"),
        ({}, "v4.2.0"),
        ({"reporter": {**ACTION_RELEASES["reporter"], "tag": "v3.22.0"}}, "v4.1.0"),
        ({"reporter": {**ACTION_RELEASES["reporter"], "commit": "e" * 40}}, "v4.1.0"),
    ],
)
def test_a_lock_that_disagrees_with_the_action_fails(releases, verifier_tag):
    with pytest.raises(AssertionError):
        check_lock(_lock(**releases), _lock(), verifier_tag)


@pytest.mark.parametrize(
    "pins",
    [
        [("verify.yml", "a" * 40, "v4.0.0"), ("docs.yml", "b" * 40, "v4.0.0")],
        [("verify.yml", "a" * 40, "v4.0.0"), ("docs.yml", "a" * 40, "v3.13.0")],
        [("verify.yml", "v4.0.0", "v4.0.0")],
        [("verify.yml", "a" * 40, "")],
        [],
    ],
)
def test_pins_that_disagree_or_are_not_sha_and_tag_fail(pins):
    with pytest.raises(AssertionError):
        the_action_pin(pins)
