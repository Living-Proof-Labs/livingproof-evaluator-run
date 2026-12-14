# SPDX-License-Identifier: Apache-2.0
"""Print the installed smoke runtime constraints before installing a candidate wheel."""

from __future__ import annotations

import importlib.metadata
import sys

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


def main(argv: list[str]) -> int:
    if argv == ["keep"]:
        print("\n".join(keep()))
        return 0
    print("usage: runtime_constraints.py keep", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
