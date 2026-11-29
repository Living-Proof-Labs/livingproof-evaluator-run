"""Run Integrity rows: a state, a label and a detail (livingproof-evaluator-run#77 and #78).

This follows the wording contract in livingproof-capability-report#166. Every row has three
fields and no others:

* ``state`` is exactly one of ``passed``, ``failed``, ``not_checked`` and ``setting``. The words
  a reader sees are Passed, Failed, Not checked and Setting (``DISPLAY``).
* ``label`` is a short plain label. It leads the row.
* ``detail`` is one line. For a ``not_checked`` row it is the reason (#78). For a ``setting`` row
  it is the value (#77). A value that is the evaluator's default says so with a trailing
  ``(Default)``, decided by the code that picked the default and not read back from prose.

A row has no colour, icon or style field. How a state looks is the report's decision.

Rows come in the order the report should show them: one row per check (a pass, or a failed row
for each finding, or a not-checked row when the check did not apply), then a not-checked row for
each item a check left out, then the settings. Nothing that was not checked is ever a pass.

The contract has no field to carry rows yet (livingproof-evaluator#86), so the evaluator builds
and validates them and the result document does not include them.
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
FIELDS = ("state", "label", "detail")
LIMITS = {"label": 80, "detail": 280}
# The most failed rows kept for one run; the last of them says how many more there were.
MAX_FAILED = 40
DEFAULT_MARK = "(Default)"

CHECK_LABELS = {
    completeness.COMPLETENESS_ID: "Trial evidence is complete",
    pins.PINS_ID: "Pins match the lock",
    plan_conformance.PLAN_CONFORMANCE_ID: "Trials match the plan",
    termination.TERMINATION_ID: "Trials ended for allowed reasons",
    recording.RECORDING_ID: "Recordings are usable",
}

STOP_REASONS_LABEL = "Stop reasons allowed"
CHANNELS_LABEL = "Channels every recording needs"
GAP_LABEL = "Longest gap allowed"

# Not-checked subjects, as a short label and as the thing the reason is about.
_SUBJECTS = {
    "specs": ("Spec files", "its spec files"),
    "runner": ("Runner", "its runner"),
    "verifier": ("Verifier", "its verifier"),
    "world": ("World", "its world"),
    "configuration": ("Configuration", "its configuration"),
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


def setting(label: str, value: str, *, default: bool = False) -> dict[str, str]:
    """A settings row. ``default`` marks a value the evaluator chose because the plan gave none."""
    return row("setting", label, f"{value} {DEFAULT_MARK}" if default else value)


def stop_reasons_setting(allowed: list[str], *, default: bool) -> dict[str, str]:
    """The stop reasons the plan allows, and the one that is never allowed."""
    value = ", ".join(allowed)
    never = " simulation-broken is never allowed." if "simulation-broken" not in allowed else ""
    value = f"{value} {DEFAULT_MARK}." if default else f"{value}."
    return row("setting", STOP_REASONS_LABEL, f"{value}{never}")


def channels_setting(channels: list[str], *, default: bool) -> dict[str, str]:
    return setting(CHANNELS_LABEL, ", ".join(channels), default=default)


def gap_setting(max_gap_seconds: object) -> dict[str, str]:
    return setting(GAP_LABEL, f"{max_gap_seconds} s")


def _why(report: Any) -> str:
    """The one-line reason a check did not apply, from the sentence the check wrote."""
    for note in report.notes:
        found = _NOT_CHECKED_NOTE.match(note)
        if found:
            why = found["why"]
            return why[:1].upper() + why[1:] + "."
    return "Nothing in this run applied to it."


def _item_row(item: dict) -> dict[str, str]:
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
        label, what = "Trial count against the lock", "a trial count"
        detail = f"The lock does not declare {what}, so there was nothing to compare."
        return row("not_checked", label, detail)
    if subject == "lock-command-speed":
        detail = (
            "The plan or the lock does not record a command speed, so there was nothing to compare."
        )
        return row("not_checked", "Command speed against the lock", detail)
    label, what = _SUBJECTS.get(subject, (subject.replace("-", " ").capitalize(), subject))
    if reason == "not-recorded":
        detail = f"The run did not record {what}, so it could not be compared with the lock."
    else:
        detail = f"The lock does not declare {what}, so there was nothing to compare."
    return row("not_checked", label, detail)


def _check_rows(report: Any) -> list[dict[str, str]]:
    check = report.check
    label = CHECK_LABELS.get(check["id"], str(check["id"]).replace("-", " ").capitalize())
    if not check["applicable"]:
        return [row("not_checked", label, _why(report))]
    if check["success"]:
        return [row("passed", label, report.success_copy or "Nothing was found wrong.")]
    found = []
    for item in report.shown:
        text = str(item["text"])
        trial = item.get("trial")
        detail = f"{text} ({trial})" if trial and str(trial) not in text else text
        found.append(row("failed", label, detail))
    return found or [row("failed", label, "The check found a problem.")]


def collect(reports: list[Any]) -> list[dict[str, str]]:
    """Every row for a run: check rows, then not-checked items, then settings."""
    checks: list[dict[str, str]] = []
    unchecked: list[dict[str, str]] = []
    settings: list[dict[str, str]] = []
    for report in reports:
        checks.extend(_check_rows(report))
        for item in report.check.get("not_checked") or []:
            unchecked.append(_item_row(item))
        settings.extend(report.settings)
    failed = [r for r in checks if r["state"] == "failed"]
    if len(failed) > MAX_FAILED:
        keep = MAX_FAILED - 1
        more = row("failed", "More findings", f"And {len(failed) - keep} more (showing {keep}).")
        seen = 0
        trimmed = []
        for item in checks:
            if item["state"] == "failed":
                seen += 1
                if seen > keep:
                    continue
            trimmed.append(item)
        trimmed.append(more)
        checks = trimmed
    return [*checks, *unchecked, *settings]


def validate(found: list[Any]) -> list[str]:
    """What is wrong with the rows, as short sentences. Empty when they are all well formed."""
    problems: list[str] = []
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
        for key in ("label", "detail"):
            value = item.get(key)
            if not isinstance(value, str) or not value.strip():
                problems.append(f"{where}.{key} is missing or empty")
            elif not is_plain(value):
                problems.append(f"{where}.{key} is not plain text")
            elif len(value) > LIMITS[key]:
                problems.append(f"{where}.{key} is longer than {LIMITS[key]} characters")
    return problems
