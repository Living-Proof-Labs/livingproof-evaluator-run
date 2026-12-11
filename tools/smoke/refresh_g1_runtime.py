# SPDX-License-Identifier: Apache-2.0
"""Image-build helper for the Run Integrity smoke image (tools/smoke/Dockerfile).

    python refresh_g1_runtime.py keep              # pins for the image's robot and simulator
    python refresh_g1_runtime.py refresh ROOT      # copy the installed G1's bundled data to ROOT

The base image's prepared G1 runtime (``LIVINGPROOF_UNITREE_G1_ROOT``) is the previously
released G1. ``refresh`` copies the installed G1 wheel's bundled runtime data over that root
and leaves fetched assets in place, the same way G1's own verify job does. ``keep`` prints
``name==version`` for the image's robot and simulator packages, so installing the verifier
does not move them. Run ``refresh`` with ``LIVINGPROOF_UNITREE_G1_ROOT`` unset: importing
``lpl_g1`` refuses a root that still holds the old runtime.
"""

from __future__ import annotations

import importlib.metadata
import shutil
import sys
from pathlib import Path

KEEP = ("livingproof-robot", "livingproof-sim", "livingproof-sim-mujoco")
MODEL_CACHE = Path(".cache") / "g1-model"


def keep(names: tuple[str, ...] = KEEP, version=importlib.metadata.version) -> list[str]:
    """``name==version`` for each installed distribution in ``names``."""
    return [f"{name}=={version(name)}" for name in names]


def refresh(bundle: Path, root: Path) -> list[Path]:
    """Copy every file under ``bundle`` to the same relative path under ``root``."""
    files = sorted(path for path in bundle.rglob("*") if path.is_file())
    if not files:
        raise SystemExit(f"installed G1 has no bundled runtime data under {bundle}")
    copied = []
    for source in files:
        target = root / source.relative_to(bundle)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        copied.append(target)
    cache = root / MODEL_CACHE
    cache.mkdir(parents=True, exist_ok=True)
    cache.chmod(0o1777)
    return copied


def main(argv: list[str]) -> int:
    if argv[:1] == ["keep"] and len(argv) == 1:
        print("\n".join(keep()))
        return 0
    if argv[:1] == ["refresh"] and len(argv) == 2:
        import lpl_g1

        bundle = Path(lpl_g1.__file__).resolve().parent / "_runtime_data"
        refresh(bundle, Path(argv[1]))
        return 0
    print("usage: refresh_g1_runtime.py keep | refresh ROOT", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
