# SPDX-License-Identifier: Apache-2.0
"""The Run Integrity contract, owned here and installed with the wheel (#165).

The generic livingproof-evaluator contract holds only what every evaluator shares. The
integrity shapes moved here from livingproof-evaluator v1.17.24:

- ``SCHEMA_ROOT``: ``schema/integrity/`` (request, result, the check schemas and
  ``checks/registry.json``), with their ``$id`` values moved to this repository's namespace,
  ``https://github.com/Living-Proof-Labs/livingproof-evaluator-run/schema/``. They validate
  the ``integrity`` payload; the generic contract validates the envelope.
- ``EXAMPLES_ROOT``: ``examples/integrity/``, the example requests and results.
- ``integrity_rules``: the reference rules,
  ``from livingproof_evaluator_run.contract import integrity_rules``.

The prose is ``docs/run-integrity.md``. Read the files through ``importlib.resources``.
"""

from __future__ import annotations

from importlib.resources import files

SCHEMA_ROOT = files(__name__) / "schema"
EXAMPLES_ROOT = files(__name__) / "examples"
