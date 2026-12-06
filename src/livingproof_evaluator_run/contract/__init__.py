# SPDX-License-Identifier: Apache-2.0
"""The Run Integrity contract, owned here and installed with the wheel (#165).

The generic livingproof-evaluator contract holds only what every evaluator shares. The
integrity shapes moved here from livingproof-evaluator v1.17.24, byte for byte:

- ``SCHEMA_ROOT``: ``schema/integrity/`` (request, result, the check schemas and
  ``checks/registry.json``). Their ``$id`` values are unchanged, so the generic
  ``evaluator-request`` and ``evaluator-result`` schemas resolve their ``integrity`` payload
  to these files.
- ``EXAMPLES_ROOT``: ``examples/integrity/``, the example requests and results.
- ``integrity_rules``: the reference rules,
  ``from livingproof_evaluator_run.contract import integrity_rules``.

The prose is ``docs/run-integrity.md``. Read the files through ``importlib.resources``.
"""

from __future__ import annotations

from importlib.resources import files

SCHEMA_ROOT = files(__name__) / "schema"
EXAMPLES_ROOT = files(__name__) / "examples"
