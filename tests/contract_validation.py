# SPDX-License-Identifier: Apache-2.0
"""Validate documents: the envelope against the generic contract, the payload against ours.

The generic envelope schemas (evaluator request and result, descriptor, defs) come from
``livingproof_evaluator_schema.SCHEMA_ROOT`` of the installed livingproof-evaluator. The
integrity schemas are this package's own contract, ``livingproof_evaluator_run.contract``,
under this repository's ``$id`` namespace (#165); nothing is fetched.

The locked livingproof-evaluator 1.x envelope still ``$ref``s its old integrity ids
(``livingproof-evaluator/schema/integrity/...``). The generic contract must not define
evaluator-specific shapes, so those ids resolve to an open object here, which is what
livingproof-evaluator#185 makes the payload in the shared schema. The ``integrity`` payload is
then validated separately against the packaged request or result schema, and each integrity
check in a result against the schema its registry entry names.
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
RUN_SCHEMA_ID = "https://github.com/Living-Proof-Labs/livingproof-evaluator-run/schema/"
REGISTRY = "integrity/checks/registry.json"
# What the generic envelope's old integrity ids stand for until livingproof-evaluator#185.
OPEN_PAYLOAD = {"type": "object"}


def load(relative: str) -> dict:
    """A generic schema by its path under livingproof-evaluator's ``schema/``."""
    return json.loads((SCHEMA_ROOT / relative).read_text(encoding="utf-8"))


def load_integrity(relative: str) -> dict:
    """An integrity schema by its path under this package's ``schema/``."""
    return json.loads((INTEGRITY_SCHEMA_ROOT / relative).read_text(encoding="utf-8"))


def resolve(uri: str) -> dict:
    """The schema document for an ``$id``: ours, generic, or the open stand-in."""
    if uri.startswith(RUN_SCHEMA_ID):
        return load_integrity(uri[len(RUN_SCHEMA_ID) :])
    if uri.startswith(SCHEMA_ID + "integrity/"):
        return OPEN_PAYLOAD
    if uri.startswith(SCHEMA_ID):
        return load(uri[len(SCHEMA_ID) :])
    raise Unretrievable(uri)


@cache
def registry() -> Registry:
    def retrieve(uri: str):
        return Resource.from_contents(resolve(uri), default_specification=DRAFT202012)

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
    entries = {entry["id"]: entry for entry in load_integrity(REGISTRY)["checks"]}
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
        schema = load_integrity(entry["schema"].removeprefix("schema/"))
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
    if document.get("evaluator", {}).get("kind") == "integrity" and "integrity" in document:
        payload = (
            "integrity/request.schema.json" if "request/" in fmt else "integrity/result.schema.json"
        )
        errors.extend(
            f"integrity/{item}"
            for item in schema_errors(load_integrity(payload), document["integrity"])
        )
    if "result/" in fmt and document.get("evaluator", {}).get("kind") == "integrity":
        errors.extend(_check_errors(document))
    errors.extend(_inconclusive_with_applicable_errors(document))
    return errors
