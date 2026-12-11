# SPDX-License-Identifier: Apache-2.0

"""The one trial a recorded evidence manifest names.

The manifest carries ``trial: {name, path, sha256, outcome}``. ``path`` is
``trials/<name>/trial.json``. Run Integrity reads this object. It does not read ``run.json``,
and it needs no trial count: livingproof-verifier 13 records none.

``outcome`` says how the trial executed, not how it was graded (livingproof-verifier 13,
robot-capability-specs run manifest v4.0.0): ``PASS`` when the trial ran as planned, ``FAIL`` for
a closed-loop mission failure and ``ERROR`` when it could not run as planned. A trial that ran and
was graded FAIL still has ``outcome`` ``PASS``. The stop reason is never ``outcome``: it is ``end``
in the trial file.
"""

from __future__ import annotations

from pathlib import Path

MISSING_NAME = "The evidence manifest has no trial name."
# trial.outcome when the trial could not run as planned. A test-system status, never a grade.
ERROR = "ERROR"
# Every trial.outcome livingproof-verifier 13 writes. Nothing else is accepted, in any case.
OUTCOMES = ("PASS", "FAIL", ERROR)


def has_known_outcome(trial: dict | None) -> bool:
    """True when the named trial's ``outcome`` is exactly ``PASS``, ``FAIL`` or ``ERROR``.

    An absent, unknown or differently cased outcome says nothing about how the trial ran, so
    Run Integrity must not read it as ``PASS``: it is a completeness finding (fail closed).
    """
    return trial is not None and trial.get("outcome") in OUTCOMES


def ended_in_error(trial: dict | None) -> bool:
    """True when the named trial's ``outcome`` is ``ERROR``: it did not run as planned."""
    return trial is not None and trial.get("outcome") == ERROR


def named_trial(manifest: object) -> dict | None:
    """The trial when ``trial.name`` is a non-empty string, otherwise None.

    ``path`` and ``sha256`` are kept when they are non-empty strings. ``outcome`` is
    kept as recorded, including when it is absent, so a later check can compare it
    with the trial file.
    """
    if not isinstance(manifest, dict):
        return None
    raw = manifest.get("trial")
    if not isinstance(raw, dict):
        return None
    name = raw.get("name")
    if not isinstance(name, str) or name.strip() == "":
        return None
    path = raw.get("path")
    digest = raw.get("sha256")
    return {
        "name": name,
        "path": path if isinstance(path, str) and path != "" else None,
        "sha256": digest if isinstance(digest, str) and digest != "" else None,
        "outcome": raw.get("outcome"),
    }


def inside(folder: Path, recorded: str) -> Path | None:
    """The file ``recorded`` names under ``folder``, or None when it would leave the folder.

    ``trial.path`` comes from the manifest, so it is not trusted: a ``..`` segment, an absolute
    path, or a symlink that resolves outside ``folder`` must not be read. The returned path is
    the resolved file, so what is read and hashed is what was checked. A path that cannot be
    resolved (for example an embedded NUL) is also None.
    """
    try:
        root = folder.resolve()
        target = (root / recorded).resolve()
    except (OSError, ValueError, RuntimeError):
        return None
    return target if target.is_relative_to(root) else None
