# SPDX-License-Identifier: Apache-2.0
"""The archive metadata check follows pyproject.toml's declared requirements (#140).

tools/check_distributions.sh builds and then verifies both archives, on candidates and again
before PyPI publication. It used to require `Requires-Dist: mcap==1.6.0`, which refuses the
`>=` floor the package now declares, so a release would stop at its own distribution check.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from distribution_metadata import declared_dependencies, verify_metadata  # noqa: E402


def core_metadata(*requires: str) -> bytes:
    lines = [
        "Metadata-Version: 2.4",
        "Name: livingproof-evaluator-run",
        "Version: 1.2.3",
        "License-Expression: Apache-2.0",
        "License-File: LICENSE",
        *(f"Requires-Dist: {item}" for item in requires),
    ]
    return ("\n".join(lines) + "\n").encode()


def test_archives_built_from_this_checkout_pass_with_the_declared_floor():
    declared = declared_dependencies(ROOT / "pyproject.toml")
    assert declared, "expected runtime dependencies"
    verify_metadata(core_metadata(*declared), declared)


def test_a_floor_declaration_is_accepted():
    verify_metadata(core_metadata("mcap>=1.6.0"), ["mcap>=1.6.0"])


@pytest.mark.parametrize(
    "published",
    [
        ("mcap==1.6.0",),
        ("mcap>=1.5.0",),
        (),
        ("mcap>=1.6.0", "zstandard>=0.25.0"),
    ],
)
def test_metadata_that_differs_from_the_declaration_is_refused(published):
    with pytest.raises(AssertionError):
        verify_metadata(core_metadata(*published), ["mcap>=1.6.0"])
