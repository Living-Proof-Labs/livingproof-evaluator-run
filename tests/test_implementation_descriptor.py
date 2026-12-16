"""The implementation descriptor livingproof-evaluator.json (livingproof-evaluator-run#67).

A loader installs and runs this package from the descriptor alone. The descriptor is checked
against the schemas of the installed livingproof-evaluator package (#126).
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import os
import re
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from packaging.specifiers import SpecifierSet
from referencing import Registry

import contract_validation
from livingproof_evaluator_run import identity

ROOT = Path(__file__).resolve().parents[1]
DESCRIPTOR = ROOT / "livingproof-evaluator.json"
README = ROOT / "README.md"
GOOD = ROOT / "tests" / "fixtures" / "completeness" / "good" / "manifest.json"
# The evidence folder the suite already runs with tests/fixtures/recording/real.
MEDIA_MANIFEST = ROOT / "tests" / "fixtures" / "pins" / "good" / "manifest.json"
MEDIA = ROOT / "tests" / "fixtures" / "recording" / "real"
DESCRIPTOR_LINE = "Living-Proof-Labs/livingproof-evaluator-run@<tag>/livingproof-evaluator.json"
TAG = re.compile(r"^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _descriptor() -> dict:
    return _load(DESCRIPTOR)


def _registry() -> tuple[dict, Registry]:
    """The installed implementation schema, and a registry that resolves its references."""
    return contract_validation.load("implementation.schema.json"), contract_validation.registry()


def _errors(schema: dict, registry: Registry, instance: dict) -> list:
    return list(Draft202012Validator(schema, registry=registry).iter_errors(instance))


def _fill(text: str, values: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        try:
            return values[name]
        except KeyError:
            raise AssertionError(f"placeholder {{{name}}} is not a provided input") from None

    return PLACEHOLDER.sub(replace, text)


def _expand(arguments: list, values: dict[str, str]) -> list[str]:
    """Substitute placeholders. An ``{if, then}`` item is included only when its input is given."""
    expanded: list[str] = []
    for item in arguments:
        if isinstance(item, str):
            expanded.append(_fill(item, values))
            continue
        if not isinstance(item, dict):
            pytest.fail("argument items are strings or {if, then} objects")
        if item["if"] not in values:
            continue
        then = item["then"]
        if not isinstance(then, list) or not then:
            raise AssertionError("conditional then must be a non-empty list")
        for part in then:
            if not isinstance(part, str):
                pytest.fail("conditional then must be argument strings")
            expanded.append(_fill(part, values))
    return expanded


def _run(manifest: Path, result: Path, media: Path | None) -> subprocess.CompletedProcess[str]:
    descriptor = _descriptor()
    result.parent.mkdir(parents=True, exist_ok=True)
    values = {
        "evidence_manifest": str(manifest),
        "result": str(result),
        "result_dir": str(result.parent),
    }
    if media is not None:
        values["media_dir"] = str(media)
    argv = _expand(descriptor["arguments"], values)
    if media is not None:
        assert str(media) in argv
    module = descriptor["entrypoint"]["module"]
    return subprocess.run(
        [sys.executable, "-m", module, *argv],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _assert_result(proc: subprocess.CompletedProcess[str], result: Path) -> None:
    descriptor = _descriptor()
    meaning = descriptor["exit_codes"].get(str(proc.returncode))
    assert meaning == "result", (proc.returncode, meaning, proc.stderr)
    assert result.is_file()
    document = json.loads(result.read_text(encoding="utf-8"))
    assert document["format"] == descriptor["result"]
    assert document["evaluator"]["id"] == descriptor["id"]
    assert "kind" not in document["evaluator"]


def _allowed_minors(requires: str) -> list[str]:
    """``X.Y`` series that ``requires-python`` allows. ``>=3.12,<3.13`` gives ``3.12``."""
    spec = SpecifierSet(requires)
    found = []
    for major in range(3, 5):
        for minor in range(40):
            series = f"{major}.{minor}"
            if any(spec.contains(f"{series}.{micro}") for micro in range(20)):
                found.append(series)
    return found


def _in_ci() -> bool:
    for name in ("CI", "GITHUB_ACTIONS"):
        if os.environ.get(name, "").strip().lower() in {"1", "true", "yes"}:
            return True
    return False


def test_offline_validation() -> None:
    schema, registry = _registry()
    descriptor = _descriptor()
    assert _errors(schema, registry, descriptor) == []

    other_major = {**descriptor, "result": "livingproof-evaluator-result/1.2.0"}
    assert _errors(schema, registry, other_major)
    extra = {**descriptor, "note": "not in the schema"}
    assert _errors(schema, registry, extra)


def test_descriptor_matches_the_code() -> None:
    descriptor = _descriptor()
    assert descriptor["id"] == identity.EVALUATOR_ID
    assert "kind" not in descriptor
    assert descriptor["result"] == identity.RESULT_FORMAT

    name = descriptor["package"]["name"]
    distribution = importlib.metadata.distribution(name)
    assert distribution.metadata["Name"] == name

    module = descriptor["entrypoint"]["module"]
    assert importlib.util.find_spec(module) is not None
    assert importlib.util.find_spec(f"{module}.__main__") is not None

    with (ROOT / "pyproject.toml").open("rb") as handle:
        requires = tomllib.load(handle)["project"]["requires-python"]
    assert _allowed_minors(requires) == [descriptor["runtime"]["python"]]


def test_cli_result_without_media(tmp_path: Path) -> None:
    result = tmp_path / "result.json"
    _assert_result(_run(GOOD, result, None), result)


def test_cli_result_with_media(tmp_path: Path) -> None:
    result = tmp_path / "result.json"
    _assert_result(_run(MEDIA_MANIFEST, result, MEDIA), result)


def test_cli_refuses_zero_trials(tmp_path: Path) -> None:
    """A manifest that does not name a trial is an ERROR result, not trial-01."""
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps({"plan": {"trials": {"count": 0}}}),
        encoding="utf-8",
    )
    result = tmp_path / "result.json"
    proc = _run(manifest, result, None)
    assert proc.returncode == 0, proc.stderr
    document = json.loads(result.read_text(encoding="utf-8"))
    assert document["integrity"]["run"]["test_system_status"] == "ERROR"
    assert "trial-01" not in result.read_text(encoding="utf-8")


def test_readme_names_the_descriptor_line() -> None:
    text = README.read_text(encoding="utf-8")
    matches = [line for line in text.splitlines() if DESCRIPTOR_LINE in line]
    assert matches
    assert "livingproof-evaluator.json" in matches[0]


def test_wheel_ships_implementation_descriptor(tmp_path: Path) -> None:
    out = tmp_path / "wheel"
    subprocess.run(
        [sys.executable, "-m", "hatchling", "build", "-t", "wheel", "-d", str(out)],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    [wheel] = sorted(out.glob("*.whl"))
    with zipfile.ZipFile(wheel) as archive:
        shipped = archive.read("livingproof_evaluator_run/livingproof-evaluator.json")
    assert shipped == DESCRIPTOR.read_bytes()
