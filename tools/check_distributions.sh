#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Build both distributions and prove the installed evaluator away from its checkout.
set -euo pipefail
shopt -s nullglob

repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
dist="${1:?usage: check_distributions.sh ABSOLUTE_OUTPUT_DIR [RELEASE_VERSION] [verify-only]}"
expected="${2:-}"
mode="${3:-build}"
[[ "$dist" = /* && ( "$mode" = build || "$mode" = verify-only ) ]]
if [[ "$mode" = build ]]; then
    mkdir -- "$dist"
else
    [[ -n "$expected" && -d "$dist" ]]
fi
probe="$(mktemp -d)"
trap 'rm -rf -- "$probe"' EXIT

cd "$repo"
if [[ "$mode" = build ]]; then
    uv --no-config build --wheel --sdist --no-sources --no-python-downloads --out-dir "$dist"
fi
wheel=("$dist"/livingproof_evaluator_run-*-py3-none-any.whl)
sdist=("$dist"/livingproof_evaluator_run-*.tar.gz)
[[ ${#wheel[@]} -eq 1 && ${#sdist[@]} -eq 1 ]]
name="${wheel[0]##*/}"
version="${name#livingproof_evaluator_run-}"
version="${version%-py3-none-any.whl}"
[[ "$version" =~ ^[0-9]+(\.[0-9]+){2}(\.dev[0-9]+)?$ ]]
[[ "${sdist[0]##*/}" = "livingproof_evaluator_run-$version.tar.gz" ]]
[[ -z "$expected" || "$version" = "$expected" ]]

# Check the archives themselves: the wheel and the source distribution must carry
# the same license while keeping all checkout fixtures out of the package.
python3 -I - "$repo/LICENSE" "${wheel[0]}" "${sdist[0]}" <<'PYTHON'
import hashlib
import sys
import tarfile
import zipfile
from email.parser import BytesParser
from pathlib import Path, PurePosixPath

license_path, wheel_path, sdist_path = sys.argv[1:]
license_bytes = Path(license_path).read_bytes()
assert hashlib.sha256(license_bytes).hexdigest() == (
    "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4"
)

def verify_metadata(data):
    metadata = BytesParser().parsebytes(data)
    assert metadata.get_all("Name") == ["livingproof-evaluator-run"]
    assert metadata.get_all("Requires-Dist") == ["mcap==1.6.0"]
    assert metadata.get_all("License-Expression") == ["Apache-2.0"]
    assert metadata.get_all("License-File") == ["LICENSE"]

with zipfile.ZipFile(wheel_path) as wheel:
    metadata_path, = (name for name in wheel.namelist() if name.endswith(".dist-info/METADATA"))
    info = metadata_path.removesuffix("/METADATA")
    assert all(name.startswith(("livingproof_evaluator_run/", info + "/"))
               for name in wheel.namelist())
    assert wheel.read(info + "/licenses/LICENSE") == license_bytes
    verify_metadata(wheel.read(metadata_path))

with tarfile.open(sdist_path, "r:gz") as sdist:
    roots = {PurePosixPath(name).parts[0] for name in sdist.getnames()}
    root, = roots
    build_files = {(), ("src",), (".gitignore",), ("LICENSE",), ("PKG-INFO",),
                   ("README.md",), ("pyproject.toml",)}
    for name in sdist.getnames():
        parts = PurePosixPath(name).parts[1:]
        assert parts in build_files or parts[:2] == ("src", "livingproof_evaluator_run"), name
    assert sdist.extractfile(f"{root}/LICENSE").read() == license_bytes
    verify_metadata(sdist.extractfile(f"{root}/PKG-INFO").read())
PYTHON

# Never import code from the checkout. Its retained fixture is only input data.
cd "$probe"
for distribution in "${wheel[0]}" "${sdist[0]}"; do
    envdir="$(mktemp -d "$probe/install.XXXXXX")"
    uv --no-config venv --python 3.12 --no-python-downloads "$envdir"
    uv --no-config pip install --index-url https://pypi.org/simple/ --python "$envdir/bin/python" "$distribution"
    uv --no-config pip check --python "$envdir/bin/python"
    "$envdir/bin/python" -I -m livingproof_evaluator_run \
        "$repo/tests/fixtures/completeness/good/manifest.json" --out "$envdir/result.json"
    # The imported evaluator must be the installed archive, not a copy bundled in the image.
    "$envdir/bin/python" -I "$repo/tools/installed_archive.py"
    "$envdir/bin/python" -I - "$version" "$envdir/result.json" <<'PYTHON'
import json
import sys
from importlib.metadata import version
from pathlib import Path

expected, result_file = sys.argv[1:]
result = json.loads(Path(result_file).read_text())
assert version("livingproof-evaluator-run") == expected
assert version("mcap") == "1.6.0"
assert result["format"] == "livingproof-evaluator-result/1.2.0"
assert result["evaluator"]["id"] == "livingproof-run-integrity"
assert result["integrity"]["run"]["test_system_status"] == "COMPLETED"
assert result["integrity"]["run"]["success"] is True
PYTHON
done

if [[ "$mode" = build ]]; then
    cd "$dist"
    sha256sum -- "${wheel[0]##*/}" "${sdist[0]##*/}" > SHA256SUMS
fi
