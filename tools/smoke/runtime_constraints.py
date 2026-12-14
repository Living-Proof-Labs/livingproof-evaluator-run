# SPDX-License-Identifier: Apache-2.0
"""Read the released smoke image pin and protect its installed runtime distributions."""

from __future__ import annotations

import importlib.metadata
import re
import sys
from pathlib import Path

KEEP = (
    "livingproof-robot",
    "livingproof-sim",
    "livingproof-sim-mujoco",
    "livingproof-unitree-g1",
    "livingproof-verifier",
)


def keep(names: tuple[str, ...] = KEEP, version=importlib.metadata.version) -> list[str]:
    """``name==version`` for each installed distribution in ``names``."""
    return [f"{name}=={version(name)}" for name in names]


def image_ref(dockerfile: str) -> str:
    """Return the single digest-pinned Living Proof runtime image used by the smoke."""
    bases = re.findall(
        r"^[ \t]*FROM[ \t]+([^\n]+)$", dockerfile, flags=re.IGNORECASE | re.MULTILINE
    )
    if len(bases) != 1 or not re.fullmatch(
        r"ghcr\.io/living-proof-labs/livingproof:[0-9]+\.[0-9]+\.[0-9]+@sha256:[a-f0-9]{64}",
        bases[0].strip(),
    ):
        raise ValueError(
            "the smoke Dockerfile must have one digest-pinned Living Proof runtime FROM"
        )
    return bases[0].strip()


def main(argv: list[str]) -> int:
    if argv == ["keep"]:
        print("\n".join(keep()))
        return 0
    if len(argv) == 2 and argv[0] == "image-ref":
        try:
            print(image_ref(Path(argv[1]).read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            print(exc, file=sys.stderr)
            return 1
        return 0
    print("usage: runtime_constraints.py keep | image-ref DOCKERFILE", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
