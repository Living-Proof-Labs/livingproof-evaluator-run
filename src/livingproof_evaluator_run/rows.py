# SPDX-License-Identifier: Apache-2.0

"""Run Integrity rows: a state, a label and a detail (livingproof-evaluator-run#77 and #78).

This follows the wording contract in livingproof-capability-report#166, with Art's
changes on livingproof-evaluator-run#86. Every row has three required fields:

* ``state`` is exactly one of ``passed``, ``failed``, ``not_checked`` and ``setting``. The words
  a reader sees are Passed, Failed, Not checked and Setting (``DISPLAY``).
* ``label`` is a short plain label. It leads the row.
* ``detail`` is one line. For a ``not_checked`` row it is the reason (#78). For a ``setting`` row
  it is the value (#77).

A setting row that uses a default also carries ``default`` set to true. The field is omitted
otherwise. It is allowed only on a setting row and must be a bool. The value in ``detail`` does
not mention Default; the report shows a pill from this field.

A row has no colour, icon or style field. How a state looks is the report's decision.

Rows come in the order the report should show them: failed checks, then passed checks, then
every not-checked row (a check that did not apply, then each item a check left out), then the
settings. Nothing that was not checked is ever a pass. Failed rows are capped at 40 (the last
of them is a summary). The contract allows at most 50 rows in all: any overflow is dropped
from the back and replaced by one "More rows" summary, so failed rows are never dropped to
make room for later ones.

The evaluator writes the validated rows to ``descriptor.facts`` (livingproof-evaluator v1.12.0,
livingproof-evaluator-run#88). No rows means the field is omitted.
"""

from __future__ import annotations

import re
from typing import Any

from livingproof_evaluator_run import completeness, pins, plan_conformance, recording, termination
from livingproof_evaluator_run.plain import is_plain, plain

STATES = ("passed", "failed", "not_checked", "setting")
DISPLAY = {
    "passed": "Passed",
    "failed": "Failed",
    "not_checked": "Not checked",
    "setting": "Setting",
}
FIELDS = ("state", "label", "detail", "default")
REQUIRED = ("state", "label", "detail")
LIMITS = {"label": 80, "detail": 280}
# The most failed rows kept for one run; the last of them says how many more there were.
MAX_FAILED = 40
# The contract's facts cap (descriptor.facts maxItems in livingproof-evaluator v1.12.0).
MAX_ROWS = 50

CHECK_LABELS = {
    completeness.COMPLETENESS_ID: "Trial evidence is complete",
    pins.PINS_ID: "Runner, world and settings match the lock",
    plan_conformance.PLAN_CONFORMANCE_ID: "Trials match the plan",
    termination.TERMINATION_ID: "Trials ended for allowed reasons",
    recording.RECORDING_ID: "Recordings are usable",
}

STOP_REASONS_LABEL = "Stop reasons allowed"
CHANNELS_LABEL = "Channels every recording needs"
GAP_LABEL = "Longest gap allowed"
# The recordings pass line without the gap, which has its own settings row.
RECORDINGS_PASSED = "Every recording read is a usable MCAP file that matches media.json."

# Not-checked subjects: a short label, the phrase the reason is about, and the pronoun
# that agrees with the item (they for a plural, it for a singular).
SUBJECTS = {
    "specs": ("Spec files", "its spec files", "they"),
    "runner": ("Runner", "its runner", "it"),
    "verifier": ("Verifier", "its verifier", "it"),
    "world": ("World", "its world", "it"),
    "configuration": ("Configuration", "its configuration", "it"),
}
_NOT_CHECKED_NOTE = re.compile(r"^Not checked: [a-z-]+, (?P<why>.+?)\.?$")


def _text(value: str, limit: int) -> str:
    value = plain(" ".join(value.split()))
    if len(value) <= limit:
        return value
    cut = limit - 1
    # Never cut inside an escape such as \u003c.
    for match in re.finditer(r"\\(?:x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4})", value):
        if match.start() < cut < match.end():
            cut = match.start()
            break
    return value[:cut].rstrip() + "\u2026"


def row(state: str, label: str, detail: str) -> dict[str, str]:
    """One row, its text escaped and cut to length."""
    return {
        "state": state,
        "label": _text(label, LIMITS["label"]),
        "detail": _text(detail, LIMITS["detail"]),
    }


def setting(label: str, value: str, *, default: bool = False) -> dict[str, str | bool]:
    """A settings row. ``default`` is true when the evaluator chose the value because the plan
    gave none. The field is omitted when it is not a default, and ``detail`` is only the value.
    """
    item: dict[str, str | bool] = dict(row("setting", label, value))
    if default:
        item["default"] = True
    return item


def stop_reasons_setting(allowed: list[str], *, default: bool) -> dict[str, str | bool]:
    """The stop reasons the plan allows, and the one that is never allowed."""
    parts: list[str] = []
    if allowed:
        parts.append(", ".join(allowed))
    if "simulation-broken" not in allowed:
        parts.append("simulation-broken is never allowed")
    return setting(STOP_REASONS_LABEL, ". ".join(parts) + "." if parts else "", default=default)


def channels_setting(channels: list[str], *, default: bool) -> dict[str, str | bool]:
    return setting(CHANNELS_LABEL, ", ".join(channels), default=default)


def gap_setting(max_gap_seconds: object) -> dict[str, str | bool]:
    return setting(GAP_LABEL, f"{max_gap_seconds} s")


def _why(report: Any) -> str:
    """The one-line reason a check did not apply, from the sentence the check wrote."""
    for note in report.notes:
        found = _NOT_CHECKED_NOTE.match(note)
        if found:
            why = found["why"]
            return why[:1].upper() + why[1:] + "."
    return "Nothing in this run applied to it."


def item_row(item: dict) -> dict[str, str]:
    """A not-checked row for one item a check left out, with a pronoun that agrees."""
    reason = item.get("reason")
    if "trial_id" in item:
        label = f"Recording of {item['trial_id']}"
        detail = (
            "There is no readable recording for this trial, so it was not checked."
            if reason == "not-present"
            else "The run's record has nothing to check this recording against."
        )
        return row("not_checked", label, detail)
    subject = str(item.get("subject", ""))
    if subject == "lock-trial-count":
        detail = "The lock does not declare a trial count, so there was nothing to compare."
        return row("not_checked", "Trial count against the lock", detail)
    if subject == "lock-command-speed":
        detail = (
            "The plan or the lock does not record a command speed, so there was nothing to compare."
        )
        return row("not_checked", "Command speed against the lock", detail)
    known = SUBJECTS.get(subject)
    if known is None:
        label = subject.replace("-", " ").capitalize()
        what, pronoun = subject, "it"
    else:
        label, what, pronoun = known
    if reason == "not-recorded":
        verb = "did not record"
        whose = "The run"
    else:
        verb = "does not declare"
        whose = "The lock"
    detail = f"{whose} {verb} {what}, so {pronoun} could not be compared with the lock."
    return row("not_checked", label, detail)


def _check_rows(report: Any) -> list[dict[str, str]]:
    check = report.check
    label = CHECK_LABELS.get(check["id"], str(check["id"]).replace("-", " ").capitalize())
    if not check["applicable"]:
        return [row("not_checked", label, _why(report))]
    if check["success"]:
        detail = report.pass_detail or report.success_copy or "Nothing was found wrong."
        return [row("passed", label, detail)]
    found = []
    for item in report.shown:
        text = str(item["text"])
        trial = item.get("trial")
        detail = f"{text} ({trial})" if trial and str(trial) not in text else text
        found.append(row("failed", label, detail))
    return found or [row("failed", label, "The check found a problem.")]


def collect(reports: list[Any]) -> list[dict[str, str | bool]]:
    """Every row for a run: failed checks, passed checks, not-checked rows, then settings."""
    failed: list[dict[str, str | bool]] = []
    passed: list[dict[str, str | bool]] = []
    unchecked: list[dict[str, str | bool]] = []
    settings: list[dict[str, str | bool]] = []
    for report in reports:
        for item in _check_rows(report):
            if item["state"] == "failed":
                failed.append(item)
            elif item["state"] == "passed":
                passed.append(item)
            else:
                unchecked.append(item)
        for item in report.check.get("not_checked") or []:
            unchecked.append(item_row(item))
        settings.extend(report.settings)
    if len(failed) > MAX_FAILED:
        keep = MAX_FAILED - 1
        more = row("failed", "More findings", f"And {len(failed) - keep} more (showing {keep}).")
        failed = [*failed[:keep], more]
    found = [*failed, *passed, *unchecked, *settings]
    if len(found) <= MAX_ROWS:
        return found
    # Drop from the back (settings, then not_checked, then passed) so failed
    # rows stay first. Keep 49 and add a summary whose state is the first
    # dropped row, so the failed / passed / not_checked / setting order holds.
    keep = MAX_ROWS - 1
    dropped = found[keep:]
    more = row(
        str(dropped[0]["state"]),
        "More rows",
        f"And {len(dropped)} more (showing {keep} of {len(found)}).",
    )
    return [*found[:keep], more]


def validate(found: list[Any]) -> list[str]:
    """What is wrong with the rows, as short sentences. Empty when they are all well formed."""
    problems: list[str] = []
    if len(found) > MAX_ROWS:
        problems.append(f"has {len(found)} rows, more than {MAX_ROWS}")
    for index, item in enumerate(found):
        where = f"rows[{index}]"
        if not isinstance(item, dict):
            problems.append(f"{where} is not an object")
            continue
        extra = sorted(set(item) - set(FIELDS))
        if extra:
            problems.append(
                f"{where} has fields other than {', '.join(FIELDS)}: {', '.join(extra)}"
            )
        if item.get("state") not in STATES:
            problems.append(f"{where}.state is not one of {', '.join(STATES)}")
        if "default" in item:
            if item.get("state") != "setting":
                problems.append(f"{where}.default is only allowed on a setting row")
            elif not isinstance(item["default"], bool):
                problems.append(f"{where}.default must be a bool")
        for key in ("label", "detail"):
            value = item.get(key)
            if not isinstance(value, str) or not value.strip():
                problems.append(f"{where}.{key} is missing or empty")
            elif not is_plain(value):
                problems.append(f"{where}.{key} is not plain text")
            elif len(value) > LIMITS[key]:
                problems.append(f"{where}.{key} is longer than {LIMITS[key]} characters")
    return problems
