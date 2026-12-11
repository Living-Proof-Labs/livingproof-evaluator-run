# SPDX-License-Identifier: Apache-2.0
"""Prove that Run Integrity ran at the candidate's version in one verify-action run.

    python tools/smoke_proof.py --run-json RUNS/<id>/run.json --version PEP440_VERSION

The run folder is the one ``livingproof verifier run`` (verify-action) writes. The proof
passes when:

- run.json lists Run Integrity once, and its result artifacts are listed with a sha256
  that matches the file in the run folder;
- each result is a ``livingproof-evaluator-result/2.x`` envelope that validates against
  the installed livingproof-evaluator contract, its integrity payload against this
  package's schema, and each check against the schema its registry entry names;
- ``evaluator.version`` is the version this package writes for ``--version``;
- the result has exactly one entry for each of the five checks, and each entry has a
  status (``applicable`` and ``success``).

A check may grade FAIL, or report that it was not applicable (it says why in its
``not_checked``); both are statuses. A missing check, a check with no status, or a run
in which Run Integrity did not run fails the proof. Run with the locked development
environment (``uv run --no-sync``), which holds the contract schemas.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path, PurePosixPath

from jsonschema import Draft202012Validator
from livingproof_evaluator_schema import SCHEMA_ROOT
from referencing import Registry, Resource
from referencing.exceptions import Unretrievable
from referencing.jsonschema import DRAFT202012

from livingproof_evaluator_run.contract import SCHEMA_ROOT as INTEGRITY_SCHEMA_ROOT
from livingproof_evaluator_run.identity import EVALUATOR_ID, semver

CHECKS = ("completeness", "pins", "plan-conformance", "termination", "recording")
RESULT_2X = re.compile(r"livingproof-evaluator-result/2\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
ENVELOPE_ID = "https://github.com/Living-Proof-Labs/livingproof-evaluator/schema/"
RUN_ID = "https://github.com/Living-Proof-Labs/livingproof-evaluator-run/schema/"


class ProofError(ValueError):
    """The run does not prove that Run Integrity ran at the expected version."""


def _schema(uri: str) -> dict:
    if uri.startswith(RUN_ID):
        path = INTEGRITY_SCHEMA_ROOT / uri[len(RUN_ID) :]
    elif uri.startswith(ENVELOPE_ID):
        path = SCHEMA_ROOT / uri[len(ENVELOPE_ID) :]
    else:
        raise Unretrievable(uri)
    return json.loads(path.read_text(encoding="utf-8"))


_REGISTRY = Registry(
    retrieve=lambda uri: Resource.from_contents(_schema(uri), default_specification=DRAFT202012)
)


def _errors(schema: dict, instance: object) -> list[str]:
    found = Draft202012Validator(schema, registry=_REGISTRY).iter_errors(instance)
    return sorted(f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in found)


def contract_errors(document: object) -> list[str]:
    """Errors against the envelope, the integrity payload and each check's schema."""
    errors = _errors(_schema(ENVELOPE_ID + "evaluator-result.schema.json"), document)
    if errors or not isinstance(document, dict):
        return errors
    payload = document.get("integrity")
    if not isinstance(payload, dict):
        return ["integrity: the result has no integrity payload"]
    errors = [
        f"integrity/{item}"
        for item in _errors(_schema(RUN_ID + "integrity/result.schema.json"), payload)
    ]
    registry = json.loads(
        (INTEGRITY_SCHEMA_ROOT / "integrity/checks/registry.json").read_text(encoding="utf-8")
    )
    entries = {entry["id"]: entry for entry in registry["checks"]}
    for index, check in enumerate(payload.get("checks") or []):
        entry = entries.get(check.get("id")) if isinstance(check, dict) else None
        if entry is None:
            continue
        schema = _schema(RUN_ID + entry["schema"].removeprefix("schema/"))
        errors.extend(f"checks/{index}: {item}" for item in _errors(schema, check))
    return errors


def _inside(root: Path, relative: object) -> Path:
    if not isinstance(relative, str) or not relative:
        raise ProofError("an artifact path is missing")
    pure = PurePosixPath(relative)
    if pure.is_absolute() or ".." in pure.parts:
        raise ProofError(f"artifact path {relative!r} leaves the run folder")
    path = root / pure
    if path.is_symlink() or not path.is_file():
        raise ProofError(f"artifact {relative!r} is not a file in the run folder")
    return path


def _statuses(document: dict) -> dict[str, str]:
    checks = document["integrity"].get("checks")
    if not isinstance(checks, list):
        raise ProofError("the result lists no checks")
    seen: dict[str, str] = {}
    for check in checks:
        name = check.get("id") if isinstance(check, dict) else None
        if name in seen:
            raise ProofError(f"check {name!r} is reported twice")
        applicable, success = check.get("applicable"), check.get("success")
        if not isinstance(applicable, bool) or not isinstance(success, bool):
            raise ProofError(f"check {name!r} has no status (it was skipped)")
        if not applicable:
            seen[name] = "not applicable"
        else:
            seen[name] = "passed" if success else "failed"
    missing = [name for name in CHECKS if name not in seen]
    if missing:
        raise ProofError("missing checks: " + ", ".join(missing))
    extra = sorted(set(seen) - set(CHECKS))
    if extra:
        raise ProofError("unexpected checks: " + ", ".join(extra))
    return {name: seen[name] for name in CHECKS}


def prove(run_json: Path, version: str) -> dict:
    """The proof for one run folder, or ProofError."""
    run_json = Path(run_json)
    root = run_json.parent
    run = json.loads(run_json.read_text(encoding="utf-8"))
    expected = semver(version)
    entries = [e for e in run.get("evaluators") or [] if e.get("id") == EVALUATOR_ID]
    if len(entries) != 1:
        raise ProofError(f"run.json lists Run Integrity {len(entries)} times, not once")
    entry = entries[0]
    if entry.get("version") != expected:
        raise ProofError(f"run.json records Run Integrity {entry.get('version')!r}, not {expected}")
    listed = {
        a.get("path"): a
        for a in run.get("artifacts") or []
        if a.get("role") == "evaluator-result" and a.get("evaluator") == EVALUATOR_ID
    }
    paths = entry.get("artifacts") or []
    if not paths:
        raise ProofError("Run Integrity wrote no result")
    results = []
    for relative in paths:
        artifact = listed.get(relative)
        if artifact is None:
            raise ProofError(f"result {relative!r} is not listed as an evaluator-result artifact")
        path = _inside(root, relative)
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != artifact.get("sha256"):
            raise ProofError(f"result {relative!r} does not match its recorded sha256")
        document = json.loads(data)
        if not isinstance(document, dict) or not RESULT_2X.fullmatch(str(document.get("format"))):
            raise ProofError(f"result {relative!r} is not a livingproof-evaluator-result/2.x")
        errors = contract_errors(document)
        if errors:
            raise ProofError(f"result {relative!r} does not match the contract: {errors[0]}")
        evaluator = document["evaluator"]
        if evaluator.get("id") != EVALUATOR_ID or evaluator.get("version") != expected:
            raise ProofError(
                f"result {relative!r} is from {evaluator.get('id')} {evaluator.get('version')}, "
                f"not {EVALUATOR_ID} {expected}"
            )
        results.append(
            {
                "path": relative,
                "trial": artifact.get("trial"),
                "run": document["integrity"]["run"].get("test_system_status"),
                "checks": _statuses(document),
            }
        )
    return {
        "run": run.get("id"),
        "evaluator": EVALUATOR_ID,
        "version": expected,
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run-json", required=True, type=Path)
    parser.add_argument("--version", required=True, help="The candidate's distribution version")
    args = parser.parse_args(argv)
    try:
        proof = prove(args.run_json, args.version)
    except (ProofError, OSError, json.JSONDecodeError) as exc:
        print(f"Run Integrity smoke proof failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(proof, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
