# SPDX-License-Identifier: Apache-2.0

"""The one trial a recorded evidence manifest names.

The manifest carries ``trial: {name, path, sha256, outcome}``. ``path`` is
``trials/<name>/trial.json``. This replaces ``plan.trials.count``, ``trials.count``
and ``trials.results``. Run Integrity reads this object. It does not read ``run.json``.
"""

from __future__ import annotations

MISSING_NAME = "The evidence manifest has no trial name."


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
