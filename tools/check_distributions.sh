#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Build both distributions and prove the installed evaluator away from its checkout.
set -euo pipefail
shopt -s nullglob

repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
dist="${1:?usage: check_distributions.sh ABSOLUTE_OUTPUT_DIR [RELEASE_VERSION]}"
expected="${2:-}"
[[ "$dist" = /* ]]
mkdir -- "$dist"
probe="$(mktemp -d)"
trap 'rm -rf -- "$probe"' EXIT

cd "$repo"
uv --no-config build --wheel --sdist --no-sources --no-python-downloads --out-dir "$dist"
wheel=("$dist"/livingproof_evaluator_run-*-py3-none-any.whl)
sdist=("$dist"/livingproof_evaluator_run-*.tar.gz)
[[ ${#wheel[@]} -eq 1 && ${#sdist[@]} -eq 1 ]]
name="${wheel[0]##*/}"
version="${name#livingproof_evaluator_run-}"
version="${version%-py3-none-any.whl}"
[[ "$version" =~ ^[0-9]+(\.[0-9]+){2}(\.dev[0-9]+)?$ ]]
[[ "${sdist[0]##*/}" = "livingproof_evaluator_run-$version.tar.gz" ]]
[[ -z "$expected" || "$version" = "$expected" ]]

# Never import code from the checkout. Its retained fixture is only input data.
cd "$probe"
for distribution in "${wheel[0]}" "${sdist[0]}"; do
    envdir="$(mktemp -d "$probe/install.XXXXXX")"
    uv --no-config venv --python 3.12 --no-python-downloads "$envdir"
    uv --no-config pip install --python "$envdir/bin/python" "$distribution"
    uv --no-config pip check --python "$envdir/bin/python"
    "$envdir/bin/python" -I -m livingproof_evaluator_run \
        "$repo/tests/fixtures/completeness/good/manifest.json" --out "$envdir/result.json"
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

cd "$dist"
sha256sum -- "${wheel[0]##*/}" "${sdist[0]##*/}" > SHA256SUMS
