# SPDX-License-Identifier: Apache-2.0
"""Check a built archive's core metadata against what pyproject.toml declares.

tools/check_distributions.sh calls this for the wheel and the source distribution. The
published requirements must be the declared ones (#140: `>=` floors, with uv.lock holding the
exact versions), so the check reads them from pyproject.toml instead of repeating a version.
"""

import tomllib
from email.parser import BytesParser
from pathlib import Path


def declared_dependencies(pyproject: Path) -> list[str]:
    with pyproject.open("rb") as handle:
        return list(tomllib.load(handle)["project"]["dependencies"])


def verify_metadata(data: bytes, declared: list[str]) -> None:
    metadata = BytesParser().parsebytes(data)
    assert metadata.get_all("Name") == ["livingproof-evaluator-run"]
    assert metadata.get_all("Requires-Dist") == declared, (
        metadata.get_all("Requires-Dist"),
        declared,
    )
    assert metadata.get_all("License-Expression") == ["Apache-2.0"]
    assert metadata.get_all("License-File") == ["LICENSE"]
