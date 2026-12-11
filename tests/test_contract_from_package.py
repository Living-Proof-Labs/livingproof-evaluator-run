# SPDX-License-Identifier: Apache-2.0
"""The contract schemas come from installed packages (#126, #165).

The generic schemas come from the installed livingproof-evaluator package and the integrity
schemas from this package's own contract. The real descriptor and a real result are
validated against them with every network connection blocked. Neither the fetched contract checkout nor the vendored
implementation-schema copy may come back.
"""

from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.exceptions import Unretrievable
from referencing.jsonschema import DRAFT202012

from livingproof_evaluator_run import evaluate_evidence

ROOT = Path(__file__).resolve().parents[1]
GOOD = ROOT / "tests" / "fixtures" / "completeness" / "good" / "manifest.json"
SCHEMA_ID = "https://github.com/Living-Proof-Labs/livingproof-evaluator/schema/"
RUN_SCHEMA_ID = "https://github.com/Living-Proof-Labs/livingproof-evaluator-run/schema/"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("network access is blocked")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)


def _schemas():
    from livingproof_evaluator_schema import SCHEMA_ROOT

    from livingproof_evaluator_run.contract import SCHEMA_ROOT as INTEGRITY_SCHEMA_ROOT

    def load(name: str) -> dict:
        if name.startswith(RUN_SCHEMA_ID):
            return json.loads((INTEGRITY_SCHEMA_ROOT / name[len(RUN_SCHEMA_ID) :]).read_text())
        return json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))

    def retrieve(uri: str):
        if uri.startswith(RUN_SCHEMA_ID):
            return Resource.from_contents(load(uri), default_specification=DRAFT202012)
        if not uri.startswith(SCHEMA_ID):
            raise Unretrievable(uri)
        # The locked generic envelope still $refs its old integrity ids: an open object here,
        # as livingproof-evaluator#185 makes it. The payload is validated against ours.
        if uri.startswith(SCHEMA_ID + "integrity/"):
            return Resource.from_contents({"type": "object"}, default_specification=DRAFT202012)
        return Resource.from_contents(
            load(uri[len(SCHEMA_ID) :]), default_specification=DRAFT202012
        )

    return load, Registry(retrieve=retrieve)


def _errors(name: str, instance: dict) -> list:
    load, registry = _schemas()
    return list(Draft202012Validator(load(name), registry=registry).iter_errors(instance))


def test_the_real_descriptor_validates_against_the_installed_schema() -> None:
    descriptor = json.loads((ROOT / "livingproof-evaluator.json").read_text(encoding="utf-8"))
    assert _errors("implementation.schema.json", descriptor) == []
    assert _errors("implementation.schema.json", {**descriptor, "note": "not in the schema"})
    other_major = {**descriptor, "result": "livingproof-evaluator-result/1.2.0"}
    assert _errors("implementation.schema.json", other_major)


def test_a_real_result_validates_against_the_installed_schema(tmp_path: Path) -> None:
    out = tmp_path / "result.json"
    assert evaluate_evidence(GOOD, out) == 0
    document = json.loads(out.read_text(encoding="utf-8"))
    assert _errors("evaluator-result.schema.json", document) == []
    payload = RUN_SCHEMA_ID + "integrity/result.schema.json"
    assert _errors(payload, document["integrity"]) == []
    assert _errors(payload, {**document["integrity"], "verdict": "PASS"})
    del document["inputs"]
    assert _errors("evaluator-result.schema.json", document)


@pytest.mark.parametrize(
    "path",
    [".livingproof-evaluator", "tests/fixtures/implementation-schema", "tools/fetch_contract.py"],
)
def test_the_fetched_or_copied_contract_does_not_come_back(path: str) -> None:
    assert not (ROOT / path).exists()
