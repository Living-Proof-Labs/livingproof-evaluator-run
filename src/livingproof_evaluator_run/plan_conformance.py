# SPDX-License-Identifier: Apache-2.0

"""plan-conformance 1.2.0: the plan's command speed matches the lock's.

The contract (this package's ``contract/schema/integrity/checks/plan-conformance.schema.json``
and ``docs/run-integrity.md``) fixes the rule. The check compares ``command_speed`` only.
It does not read a trial count or a numbered trial path, and it has no earlier version.

This check reads structure only. It never opens a trial file: a missing or hash-mismatched
trial file stays a ``completeness`` finding, so a finding here carries no trial id. It never
grades the robot.

The one subject is the command speed, compared when both the plan and the lock record one.
With nothing to compare the check is not applicable. ``not_checked`` lists
``lock-command-speed`` when that comparison is not made.

The evidence is the contract's ``evidence['plan-conformance']``. ``from_evidence`` reads a
``livingproof-hallway-evidence/2.0.0`` manifest, ``from_request`` reads a
``livingproof-evaluator-request``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from livingproof_evaluator_run.plain import shown

PLAN_CONFORMANCE_ID = "plan-conformance"
PLAN_CONFORMANCE_VERSION = "1.2.0"
PREVIOUS_VERSIONS = ()
# The contract's category enum. Only the command-speed comparison is offered.
CATEGORIES = ("command-speed-mismatch",)


@dataclass
class Outcome:
    """What the check found. ``applicable`` false means nothing was compared."""

    applicable: bool
    findings: list[dict] = field(default_factory=list)
    subjects: int = 0
    failing: int = 0
    # Plain text for the descriptor: why nothing was compared, or what was left out.
    notes: list[str] = field(default_factory=list)
    # True when the plan was compared with the lock's plan.
    with_lock: bool = False
    version: str = PLAN_CONFORMANCE_VERSION
    # The comparisons not made, as the contract's ``not_checked`` items.
    not_checked: list[dict] | None = None

    @property
    def percentage(self) -> float:
        """100 times the subjects without a finding over the subjects."""
        return 100 * (self.subjects - self.failing) / self.subjects


def _not_applicable(reason: str) -> Outcome:
    return Outcome(
        applicable=False,
        notes=[f"Not checked: plan-conformance, {reason}."],
        not_checked=[],
    )


# A side that records no command speed. Both sides must record one for it to be compared.
NO_SPEED = object()


def _speed(value: object) -> object:
    """The recorded command speed as written, or NO_SPEED when there is none (absent or null)."""
    return NO_SPEED if value is None else value


def _same_speed(plan: object, lock: object) -> bool:
    """Equal by value, and both a positive number (the contract's type). Anything else, such as
    a string or a boolean, is not a command speed and is not equal to anything."""
    return (
        all(
            isinstance(value, int | float) and not isinstance(value, bool) and value > 0
            for value in (plan, lock)
        )
        and plan == lock
    )


def _json(value: object) -> str:
    """A recorded value as JSON, bounded and escaped, so ``"2"`` and ``2`` differ."""
    try:
        return shown(json.dumps(value, ensure_ascii=False, default=str))
    except (TypeError, ValueError):
        return shown(repr(value))


def _finding(category: str, summary: str) -> dict:
    return {"category": category, "classification": "test_system", "summary": summary}


def _command_speed(plan_speed: object, lock_speed: object, has_lock: bool) -> Outcome:
    """The only comparison is command speed. Nothing to compare is not applicable."""
    compared = plan_speed is not NO_SPEED and lock_speed is not NO_SPEED
    if not compared:
        return Outcome(
            applicable=False,
            notes=["Not checked: plan-conformance, the plan or the lock records no command speed."],
            with_lock=has_lock,
            not_checked=[{"subject": "lock-command-speed", "reason": "not-declared"}],
        )
    findings: list[dict] = []
    failing = 0
    if not _same_speed(plan_speed, lock_speed):
        failing = 1
        findings.append(
            _finding(
                "command-speed-mismatch",
                f"The plan's command_speed is {_json(plan_speed)}"
                f" and the lock's is {_json(lock_speed)}.",
            )
        )
    return Outcome(
        True,
        findings,
        1,
        failing,
        [],
        with_lock=has_lock,
        not_checked=[],
    )


def _dig(document: object, *path: str) -> object:
    for key in path:
        if not isinstance(document, dict):
            return None
        document = document.get(key)
    return document


def _unmet(preconditions: object) -> bool:
    """A precondition that is explicitly not met and required: the run ran no trials.

    Evidence 2.0.0 records ``preconditions`` as a list of ``{name, met, detail}`` and a
    precondition is required unless it says ``"required": false``. The runner stops at the
    first required one that is not met.
    """
    if not isinstance(preconditions, list):
        return False
    return any(
        isinstance(item, dict) and item.get("required", True) and item.get("met") is False
        for item in preconditions
    )


def from_evidence(manifest: dict) -> Outcome:
    """Check a ``livingproof-hallway-evidence/2.0.0`` manifest, with its embedded lock if any."""
    if _unmet(manifest.get("preconditions")):
        return _not_applicable("the run's preconditions were unmet and it ran no trials")
    lock_plan = _dig(manifest, "lock", "content", "plan")
    lock_plan = lock_plan if isinstance(lock_plan, dict) else None
    return _command_speed(
        _speed(_dig(manifest, "plan", "command_speed")),
        _speed(_dig(lock_plan, "command_speed") if lock_plan else None),
        lock_plan is not None,
    )


def from_request(integrity: dict) -> Outcome:
    """Check ``integrity.evidence['plan-conformance']`` of a livingproof-evaluator-request."""
    evidence = _dig(integrity, "evidence", PLAN_CONFORMANCE_ID)
    if not isinstance(evidence, dict):
        return _not_applicable("the request carries no plan-conformance evidence")
    if _dig(evidence, "preconditions", "met") is False:
        return _not_applicable("the run's preconditions were unmet and it ran no trials")
    lock_plan = _dig(evidence, "lock", "plan")
    lock_plan = lock_plan if isinstance(lock_plan, dict) else None
    return _command_speed(
        _speed(_dig(evidence, "plan", "command_speed")),
        _speed(_dig(lock_plan, "command_speed") if lock_plan else None),
        lock_plan is not None,
    )
