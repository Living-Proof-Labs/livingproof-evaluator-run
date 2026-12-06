# SPDX-License-Identifier: Apache-2.0
"""Validate documents against the generic contract plus this repository's integrity shapes.

The generic envelope schemas (evaluator request and result, descriptor, defs) come from
``livingproof_evaluator_schema.SCHEMA_ROOT`` of the installed livingproof-evaluator. Every
integrity schema, ``integrity/**``, comes from this package's own contract,
``livingproof_evaluator_run.contract.SCHEMA_ROOT`` (#165); nothing is fetched. A document is
checked against its envelope schema (request or result), and each integrity check in a
result against the schema its registry entry names.
"""

from __future__ import annotations

import json
import re
from functools import cache

from jsonschema import Draft202012Validator
from livingproof_evaluator_schema import SCHEMA_ROOT
from referencing import Registry, Resource
from referencing.exceptions import Unretrievable
from referencing.jsonschema import DRAFT202012

from livingproof_evaluator_run.contract import SCHEMA_ROOT as INTEGRITY_SCHEMA_ROOT

SCHEMA_ID = "https://github.com/Living-Proof-Labs/livingproof-evaluator/schema/"
REGISTRY = "integrity/checks/registry.json"


def load(relative: str) -> dict:
    """A schema by its path under ``schema/``: integrity shapes from here, the rest generic."""
    root = INTEGRITY_SCHEMA_ROOT if relative.startswith("integrity/") else SCHEMA_ROOT
    return json.loads((root / relative).read_text(encoding="utf-8"))


@cache
def registry() -> Registry:
    def retrieve(uri: str):
        if not uri.startswith(SCHEMA_ID):
            raise Unretrievable(uri)
        return Resource.from_contents(
            load(uri[len(SCHEMA_ID) :]), default_specification=DRAFT202012
        )

    return Registry(retrieve=retrieve)


def schema_errors(schema: dict, instance: object) -> list[str]:
    errors = sorted(
        Draft202012Validator(schema, registry=registry()).iter_errors(instance),
        key=lambda error: list(error.absolute_path),
    )
    return [
        f"{'/'.join(map(str, error.absolute_path)) or '<root>'}: {error.message}"
        for error in errors
    ]


def _check_errors(document: dict) -> list[str]:
    """Each integrity check against the schema its registry entry names."""
    payload = document.get("integrity")
    if not isinstance(payload, dict):
        return []
    entries = {entry["id"]: entry for entry in load(REGISTRY)["checks"]}
    errors: list[str] = []
    for index, check in enumerate(payload.get("checks") or []):
        if not isinstance(check, dict):
            continue
        entry = entries.get(check.get("id"))
        if entry is None:
            errors.append(f"checks/{index}: id {check.get('id')!r} is not in the registry")
            continue
        accepted = [entry["version"], *entry.get("previous_versions", [])]
        if check.get("version") not in accepted:
            errors.append(
                f"checks/{index}: version {check.get('version')!r} does not match {entry['version']}"
            )
        schema = load(entry["schema"].removeprefix("schema/"))
        errors.extend(f"checks/{index}: {item}" for item in schema_errors(schema, check))
    return errors


def _inconclusive_with_applicable_errors(document: dict) -> list[str]:
    """From result 1.2.0 on, a run with an applicable check cannot be INCONCLUSIVE."""
    fmt = document.get("format")
    if not isinstance(fmt, str) or "result/" not in fmt:
        return []
    if re.fullmatch(r"livingproof-evaluator-result/1\.(0|1)\.(0|[1-9][0-9]*)", fmt):
        return []
    payload = document.get("integrity")
    if not isinstance(payload, dict) or not isinstance(payload.get("run"), dict):
        return []
    if payload["run"].get("test_system_status") != "INCONCLUSIVE":
        return []
    checks = payload.get("checks")
    if isinstance(checks, list) and any(
        isinstance(c, dict) and c.get("applicable") is True for c in checks
    ):
        return ["integrity/run: INCONCLUSIVE is not allowed when a check is applicable"]
    return []


def validate_document(document: dict) -> list[str]:
    """Envelope schema plus the registry's check schemas. Empty means the document is valid."""
    fmt = str(document.get("format", ""))
    name = "evaluator-request.schema.json" if "request/" in fmt else "evaluator-result.schema.json"
    errors = schema_errors(load(name), document)
    if "result/" in fmt and document.get("evaluator", {}).get("kind") == "integrity":
        errors.extend(_check_errors(document))
    errors.extend(_inconclusive_with_applicable_errors(document))
    return errors
