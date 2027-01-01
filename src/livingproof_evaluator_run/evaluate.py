# SPDX-License-Identifier: Apache-2.0

"""Evaluate completeness, pins, plan-conformance, termination and recording.

An evidence manifest is judged as the one trial named by ``trial.name``.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from livingproof_evaluator_run import (
    completeness,
    pins,
    plan_conformance,
    recording,
    rows,
    termination,
    timeline,
)
from livingproof_evaluator_run.identity import (
    DESCRIPTOR_KIND,
    DISPLAY_NAME,
    EVALUATOR_ID,
    EXECUTION,
    ICON,
    PUBLISHER,
    PURPOSE,
    RESULT_FORMAT,
    TIER,
    package_version,
)
from livingproof_evaluator_run.plain import (
    DESCRIPTOR_LIMITS,
    FINDING_LIMITS,
    MAX_FINDINGS,
    is_plain,
    plain,
    shown,
)
from livingproof_evaluator_run.trial import (
    ended_in_error,
    has_known_outcome,
    inside,
    named_trial,
)

EVIDENCE_FORMAT = "livingproof-hallway-evidence/2.0.0"
COMPLETENESS_SUCCESS = completeness.SUCCESS_COPY


@dataclass
class Report:
    """One check's result plus the plain text the descriptor shows for it."""

    check: dict
    success_copy: str | None = None
    notes: list[str] = field(default_factory=list)
    # What the check left out, as short names for the descriptor's one "Not checked" sentence.
    unchecked: list[str] = field(default_factory=list)
    shown: list[dict] = field(default_factory=list)
    # The settings this check judged with, as rows (see ``rows``), when it applied.
    settings: list[dict] = field(default_factory=list)
    # The passed-row detail when it should differ from success_copy (the recordings
    # row omits the gap, which has its own settings row). None means use success_copy.
    pass_detail: str | None = None
    not_applicable_reason: str | None = None


_CHECK_META: dict[str, tuple[str, str]] = {
    "completeness": (
        "Trial evidence is complete",
        "Checks that every planned trial finished and wrote its observation and recording files.",
    ),
    "pins": (
        "Runner, world and settings match the lock",
        "Checks that recorded pin digests for specs, runner, verifier, world, and settings match the verification lock.",
    ),
    "plan-conformance": (
        "Plan conforms to the lock",
        "Checks that the plan's command speed matches the verification lock.",
    ),
    "termination": (
        "Trials ended for allowed reasons",
        "Checks that every trial that finished stopped for a reason the plan allows.",
    ),
    "recording": (
        "Recordings are usable",
        "Checks that every required channel recorded messages without gaps over the limit or backwards timestamps.",
    ),
}


def evaluate_evidence(manifest_path: Path, out: Path, media: Path | None = None) -> int:
    """Write a 1.1.0 integrity result for the evidence manifest at ``manifest_path``.

    ``media`` is the directory holding ``media.json`` and ``mcap/`` (the media job's artifact).
    ``completeness`` reads the recordings ``media.json`` lists, and ``recording`` judges the ones
    that are present; without ``media`` neither looks at a recording and ``recording`` is not
    applicable.
    """
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    trial = named_trial(manifest)
    read = recording.read_media(media, trial)
    refusal = recording.refused_without_limit(manifest, read)
    if refusal is not None:
        # A broken media.json with no gap limit has no result the contract can carry: write none.
        print(
            f"livingproof-evaluator-run: media is refused: {refusal}; no result written",
            file=sys.stderr,
        )
        return 2
    findings: list[dict] = []
    trials: list[dict] = []
    inputs = [_input("manifest", manifest_path)]
    complete = 0
    # The named trial's observation file is there and matches its digest: termination judges it,
    # whatever the state of the recording.
    observed = False
    applicable = completeness.applicable_for_evidence(manifest)
    safe_trial_path: Path | None = None
    if trial is None:
        # A missing name is a failed check, including when preconditions were unmet: there is
        # no trial to excuse. The evaluator-result schema requires a non-empty trials array,
        # so the unnamed run is one error row. The finding itself carries no trial id.
        applicable = True
        findings.append(completeness.missing_name_finding())
        trials.append(_trial_status(UNNAMED_TRIAL, ok=False))
    elif not applicable:
        # The run ran no trials: nothing is wrong with a trial that never ran.
        trials.append(_trial_status(trial["name"], ok=True))
    elif ended_in_error(trial):
        # trial.outcome ERROR: the trial could not run as planned, so it did not end on its own.
        # completeness owns that ending (as a crash) and it is the trial's one finding;
        # termination refers to it.
        findings.append(
            _finding(
                "ended-by-crash",
                trial["name"],
                f"Trial {trial['name']} did not run as planned: its outcome is ERROR.",
            )
        )
        trials.append(_trial_status(trial["name"], ok=False))
    elif not has_known_outcome(trial):
        # An absent, unknown or lowercase trial.outcome does not say the trial ran as planned, so
        # it is not read as PASS. The contract's completeness categories are a closed list; the
        # manifest's record of the trial is unusable, which is missing-observations (as for a
        # digest mismatch). It is the trial's one finding and termination does not judge it.
        recorded_outcome = trial.get("outcome")
        what = (
            "no outcome"
            if recorded_outcome in (None, "")
            else f"the outcome {_shown(recorded_outcome)}"
        )
        findings.append(
            _finding(
                "missing-observations",
                trial["name"],
                f"Trial {trial['name']} records {what}, not PASS, FAIL or ERROR.",
            )
        )
        trials.append(_trial_status(trial["name"], ok=False))
    else:
        trial_id = trial["name"]
        recorded = trial.get("path")
        path = inside(manifest_path.parent, recorded) if isinstance(recorded, str) else None
        if isinstance(recorded, str) and recorded and path is None:
            # trial.path leaves the evidence folder (.., an absolute path or a symlink out): the
            # file is not read. missing-trial is the contract's category for trial evidence that
            # is not there to judge.
            findings.append(
                _finding(
                    "missing-trial",
                    trial_id,
                    f"Trial {trial_id} names a trial file outside the evidence folder.",
                )
            )
            trials.append(_trial_status(trial_id, ok=False))
        elif path is None or not _is_file(path):
            findings.append(
                _finding("missing-trial", trial_id, f"Trial {trial_id} has no trial evidence.")
            )
            trials.append(_trial_status(trial_id, ok=False))
        elif (digest := _readable_sha256(path)) is None:
            # The trial file is there but cannot be read (permissions, or any OSError on open or
            # read): no trial evidence to judge, so missing-trial and not a traceback.
            findings.append(
                _finding(
                    "missing-trial",
                    trial_id,
                    f"Trial {trial_id} has a trial file that cannot be read.",
                )
            )
            trials.append(_trial_status(trial_id, ok=False))
        else:
            inputs.append({"role": "observations", "uri": recorded, "sha256": digest})
            mine: list[dict] = []
            found = completeness.recording_finding(trial_id, read.state() if read else None)
            if found:
                mine.append(found)
            expected = trial.get("sha256")
            if not isinstance(expected, str) or digest != expected:
                mine.append(
                    _finding(
                        "missing-observations",
                        trial_id,
                        f"Trial {trial_id} observation digest does not match the declared sha256.",
                    )
                )
            elif _no_records(path):
                # An empty list is not an open loop: with no records there is no evidence of the
                # trial at all (Rivet's ruling on PR 200).
                mine.append(
                    _finding(
                        "missing-observations",
                        trial_id,
                        f"Trial {trial_id} records no observations: its trial file is an empty list.",
                    )
                )
            else:
                observed = True
                safe_trial_path = path
            if mine:
                findings.extend(mine)
                trials.append(_trial_status(trial_id, ok=False))
            else:
                complete = 1
                trials.append(_trial_status(trial_id, ok=True))
    reports = [_completeness(findings, complete, 1, applicable)]
    outcome = pins.from_evidence(manifest, manifest_path)
    reports.append(_pins(outcome))
    reports.append(_plan_conformance(plan_conformance.from_evidence(manifest)))
    reports.append(
        _termination(termination.from_evidence(manifest, manifest_path, trial, observed))
    )
    raw_end: object = None
    if safe_trial_path is not None:
        trial_doc = _read_json_object(safe_trial_path)
        if isinstance(trial_doc, dict):
            raw_end = trial_doc.get("end")
    rec_outcome = recording.from_evidence(manifest, media, trial, read=read)
    reports.append(_recording(rec_outcome))
    timeline_artifact = timeline.build_recording_timeline(
        read,
        rec_outcome,
        raw_end=raw_end,
        trial_termination=trial.get("termination") if isinstance(trial, dict) else None,
    )
    return _write_result(
        out,
        run_id=str(manifest.get("run_id") or "run"),
        inputs=inputs,
        trials=trials,
        reports=reports,
        timeline_artifact=timeline_artifact,
        raw_end=raw_end,
        trial_termination=trial.get("termination") if isinstance(trial, dict) else None,
    )


def _read_json_object(path: Path) -> dict | None:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None


def evaluate(source: Path, out: Path, media: Path | None = None) -> int:
    """Evaluate an evidence manifest or a livingproof-evaluator-request.

    ``media`` applies to a manifest only; a request carries its recording evidence.
    """
    source = Path(source)
    document = json.loads(source.read_text(encoding="utf-8"))
    fmt = document.get("format")
    if isinstance(fmt, str) and fmt.startswith("livingproof-evaluator-request/"):
        try:
            return _evaluate_request(document, source, out)
        except recording.MalformedRequest as exc:
            # An inconsistent request gives no trustworthy result: write none, exit 2, the same
            # as for any other malformed request.
            print(
                f"livingproof-evaluator-run: malformed request: {exc}; no result written",
                file=sys.stderr,
            )
            return 2
    return evaluate_evidence(source, out, media)


def _evaluate_request(request: dict, _source: Path, out: Path) -> int:
    payload = request.get("integrity") if isinstance(request.get("integrity"), dict) else {}
    manifest = payload.get("manifest") if isinstance(payload.get("manifest"), dict) else {}
    raw_planned = manifest.get("planned_trials") or []
    if not raw_planned or any(
        not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]
        for item in raw_planned
    ):
        return 2
    planned = [item["id"] for item in raw_planned]
    evidence = {
        item["id"]: item
        for item in payload.get("trials") or []
        if isinstance(item, dict) and item.get("id")
    }
    findings: list[dict] = []
    trials: list[dict] = []
    complete = 0
    applicable = completeness.applicable_for_request(payload)
    for trial_id in planned:
        if not applicable:
            # The run ran no trials: nothing is wrong with a trial that never ran.
            trials.append(_trial_status(trial_id, ok=True))
            continue
        trial = evidence.get(trial_id)
        if trial is None:
            findings.append(
                _finding(
                    "missing-trial", trial_id, f"Planned trial {trial_id} has no trial evidence."
                )
            )
            trials.append(_trial_status(trial_id, ok=False))
            continue
        ended = trial.get("termination")
        if ended in ("timeout", "crash"):
            # completeness owns a trial that did not end on its own; termination refers to this.
            # It is the one report of that ending, so the trial has no other finding.
            findings.append(
                _finding(
                    f"ended-by-{ended}",
                    trial_id,
                    f"The trial did not end on its own: it ended by {ended}.",
                )
            )
            trials.append(_trial_status(trial_id, ok=False))
            continue
        mine = [
            found
            for found in (
                completeness.recording_finding(trial_id, _state(trial, "recording")),
                completeness.observations_finding(trial_id, _state(trial, "observations")),
            )
            if found
        ]
        if mine:
            findings.extend(mine)
            trials.append(_trial_status(trial_id, ok=False))
            continue
        complete += 1
        trials.append(_trial_status(trial_id, ok=True))
    inputs = list(request.get("inputs") or [])
    reports = [_completeness(findings, complete, len(planned), applicable)]
    reports.append(_pins(pins.from_request(payload)))
    reports.append(_plan_conformance(plan_conformance.from_request(payload)))
    reports.append(_termination(termination.from_request(payload)))
    reports.append(_recording(recording.from_request(payload)))
    # Overflow counts every descriptor finding, including pins, plan-conformance
    # and termination, so a non-plain trial id at the 50th completeness slot can
    # be dropped from the descriptor.
    shown_items = [item for report in reports for item in report.shown]
    visible = shown_items[: MAX_FINDINGS - 1] if len(shown_items) > MAX_FINDINGS else shown_items
    in_descriptor = [item["trial"] for item in visible if "trial" in item]
    if any(not is_plain(plain(tid)) for tid in planned) and not any(
        not is_plain(plain(tid)) for tid in in_descriptor
    ):
        print(
            "livingproof-evaluator-run: planned trial id is not plain text; no result written",
            file=sys.stderr,
        )
        return 1
    return _write_result(
        out,
        run_id=str(manifest.get("id") or "run"),
        inputs=inputs,
        trials=trials,
        reports=reports,
    )


def _state(trial: dict, key: str) -> object:
    """The ``state`` of a trial's ``recording`` or ``observations``, None when it has none."""
    value = trial.get(key)
    return value.get("state") if isinstance(value, dict) else None


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _readable_sha256(path: Path) -> str | None:
    """The trial file's sha256, or None when it cannot be opened or read (any ``OSError``)."""
    try:
        return _sha256(path)
    except OSError:
        return None


def _input(role: str, path: Path, uri: str | None = None) -> dict:
    return {"role": role, "uri": uri or path.name, "sha256": _sha256(path)}


_finding = completeness.finding


def _is_file(path: Path) -> bool:
    """``path.is_file()``, but False when the path cannot be checked at all.

    A ``trial.path`` comes from the manifest. A component over the filesystem's name limit
    (``ENAMETOOLONG``) or another ``stat`` error raises ``OSError`` from ``is_file``; that is no
    trial file to read, so it is ``missing-trial`` and not a traceback.
    """
    try:
        return path.is_file()
    except (OSError, ValueError):
        return False


def _no_records(path: Path) -> bool:
    """True when the trial file is the JSON empty list ``[]``: no observation was recorded."""
    try:
        return json.loads(path.read_text(encoding="utf-8")) == []
    except (OSError, ValueError):
        return False


def _shown(value: object) -> str:
    """A recorded value as short plain text for a summary (JSON for anything but a string)."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return shown(text)


# A manifest with no trial name still needs one trials entry. This is not a planned index.
UNNAMED_TRIAL = "unnamed"


def _trial_status(trial_id: str, *, ok: bool) -> dict:
    return {
        "id": trial_id,
        "test_system_status": "COMPLETED" if ok else "ERROR",
        "success": ok,
        "percentage": 100 if ok else 0,
    }


def _completeness(findings: list[dict], complete: int, planned: int, applicable: bool) -> Report:
    """completeness 1.1.0. Not applicable when the run's preconditions were unmet (it ran no
    trials), so no planned trial is reported as missing."""
    if not applicable:
        check = {
            "id": completeness.COMPLETENESS_ID,
            "version": completeness.COMPLETENESS_VERSION,
            "applicable": False,
            "success": True,
            "findings": [],
        }
        note = "Not checked: completeness, the run's preconditions were unmet and it ran no trials."
        return Report(check, notes=[note])
    check = {
        "id": completeness.COMPLETENESS_ID,
        "version": completeness.COMPLETENESS_VERSION,
        "applicable": True,
        "success": not findings,
        "percentage": 100 * complete / planned,
        "findings": findings,
    }
    shown = []
    for item in findings:
        row = {"text": item["summary"], "severity": "Needs attention"}
        if "trial_id" in item:
            row["trial"] = item["trial_id"]
        shown.append(row)
    return Report(check, success_copy=COMPLETENESS_SUCCESS, shown=shown)


def _pins(outcome: pins.PinsOutcome | None) -> Report:
    """pins 1.1.0. If nothing could be compared it is not applicable, never a pass.

    That is no lock in the evidence, a lock that declares nothing the run recorded, or a run
    that recorded nothing the lock declares: success and 100 would be a pass nothing earned. The
    subjects that were not checked are in ``not_checked``, and the descriptor's note is made from
    that list.
    """
    nothing = outcome is None
    outcome = outcome or pins.nothing_to_compare()
    check: dict = {
        "id": pins.PINS_ID,
        "version": outcome.version,
        "applicable": outcome.compared,
        "success": not outcome.findings,
    }
    # No lock, or none declared on either side, is not a note on every card.
    unchecked = [] if nothing else outcome.unchecked
    if not outcome.compared:
        check["findings"] = []
        if outcome.not_checked is not None:
            check["not_checked"] = outcome.not_checked
        return Report(check, unchecked=unchecked)
    findings = outcome.findings
    check["percentage"] = outcome.percentage
    check["findings"] = findings
    if outcome.not_checked is not None:
        check["not_checked"] = outcome.not_checked
    success = None
    if not findings:
        success = _matched_lock_sentence(outcome.matched)
    shown = [
        {"text": _clip(item["summary"], 280), "severity": "Needs attention"} for item in findings
    ]
    return Report(check, success_copy=success, unchecked=unchecked, shown=shown)


def _matched_lock_sentence(matched: list[str]) -> str:
    """A pins pass line that states which subjects matched, as a current state."""
    if not matched:
        return "Nothing matched the verification lock."
    names: list[str] = []
    plural = False
    for index, subject in enumerate(matched):
        name, is_plural = _pass_name(subject, first=index == 0)
        names.append(name)
        plural = plural or is_plural
    if len(names) == 1:
        verb = "match" if plural else "matches"
        return f"{names[0]} {verb} the verification lock."
    if len(names) == 2:
        return f"{names[0]} and {names[1]} match the verification lock."
    return f"{', '.join(names[:-1])} and {names[-1]} match the verification lock."


def _pass_name(subject: str, *, first: bool) -> tuple[str, bool]:
    """The wording and whether it takes a plural verb, for one pins subject.

    The pins check label says "settings", so the pass sentence uses that word
    for the configuration subject, as a plural, rather than "configuration".
    """
    if subject == "configuration":
        name = "Settings" if first else "settings"
        return name, True
    if subject in rows.SUBJECTS:
        label, _phrase, pronoun = rows.SUBJECTS[subject]
        name = label if first else label[:1].lower() + label[1:]
        return name, pronoun == "they"
    name = subject.replace("-", " ")
    if first:
        name = name[:1].upper() + name[1:]
    return name, False


def _words(subject: str) -> str:
    """A not-checked subject as the descriptor says it: ``lock-command-speed`` is
    ``lock command speed``."""
    return subject.replace("-", " ")


def _plan_conformance(outcome: plan_conformance.Outcome) -> Report:
    """plan-conformance 1.1.0. Nothing compared is not applicable, never a pass.

    Its findings carry no trial id (a missing trial file is a completeness finding), so the
    descriptor's findings name no trial either. The comparisons not made are in ``not_checked``,
    and the descriptor's note is made from that list.
    """
    check = {
        "id": plan_conformance.PLAN_CONFORMANCE_ID,
        "version": outcome.version,
        "applicable": outcome.applicable,
        "success": not outcome.findings,
    }
    if outcome.applicable:
        check["percentage"] = outcome.percentage
    check["findings"] = outcome.findings
    notes = outcome.notes
    unchecked: list[str] = []
    if outcome.not_checked is not None:
        check["not_checked"] = outcome.not_checked
        if outcome.applicable:
            notes = []
            unchecked = [_words(item["subject"]) for item in outcome.not_checked]
    if not outcome.applicable or outcome.findings:
        shown = [
            {"text": _clip(item["summary"], 280), "severity": "Needs attention"}
            for item in outcome.findings
        ]
        return Report(check, notes=notes, unchecked=unchecked, shown=shown)
    agree = "The plan and the lock" if outcome.with_lock else "The plan"
    return Report(
        check,
        success_copy=f"{agree} agree on the command speed.",
        notes=notes,
        unchecked=unchecked,
    )


def _termination(outcome: termination.Outcome) -> Report:
    """termination 1.1.0. No judged trial is not applicable, never a pass.

    A referral points at a ``completeness`` finding and is not a finding: it changes neither
    ``success`` nor ``percentage``. ``referrals`` is always present on this check.
    """
    check = {
        "id": termination.TERMINATION_ID,
        "version": outcome.version,
        "applicable": outcome.applicable,
        "success": not outcome.findings,
    }
    if outcome.applicable:
        check["percentage"] = outcome.percentage
    check["findings"] = outcome.findings
    check["referrals"] = outcome.referrals
    shown = [
        {
            "text": _clip(item["summary"], 280),
            "severity": "Needs attention",
            "trial": item["trial_id"],
        }
        for item in outcome.findings
    ]
    success = None
    if outcome.applicable and not outcome.findings:
        success = "Every trial that ended on its own stopped for a reason the plan allows."
    settings = []
    if outcome.applicable and outcome.allowed is not None:
        settings.append(
            rows.stop_reasons_setting(outcome.allowed, default=outcome.allowed_is_default)
        )
    return Report(check, success_copy=success, notes=outcome.notes, shown=shown, settings=settings)


def _recording(outcome: recording.Outcome) -> Report:
    """recording 1.2.0. Nothing judged is not applicable, never a pass.

    ``limits`` is present exactly when the check is applicable, and equals the evidence's gap limit.
    ``not_checked`` lists every trial that was not judged, and the descriptor's note is made from
    that list.
    """
    check = {
        "id": recording.RECORDING_ID,
        "version": outcome.version,
        "applicable": outcome.applicable,
        "success": not outcome.findings,
    }
    if outcome.applicable:
        check["percentage"] = outcome.percentage
        check["limits"] = outcome.limits
    check["findings"] = outcome.findings
    notes = list(outcome.notes)
    if outcome.not_checked is not None:
        check["not_checked"] = outcome.not_checked
        for reason, words in (("not-present", "not present"), ("not-recorded", "not recorded")):
            ids = [item["trial_id"] for item in outcome.not_checked if item["reason"] == reason]
            if ids:
                notes.append(f"Not checked: recording of {recording.listed_ids(ids)} ({words}).")
    shown = [
        {
            "text": _clip(item["summary"], 280),
            "severity": "Needs attention",
            "trial": item["trial_id"],
        }
        for item in outcome.findings
    ]
    success = None
    passed = None
    if outcome.applicable and not outcome.findings:
        gap = outcome.limits["max_gap_seconds"]
        success = (
            "Every recording read is a usable MCAP file that matches media.json,"
            f" with no gap over {gap} s."
        )
        # The gap is a settings row; the passed row does not repeat it.
        passed = rows.RECORDINGS_PASSED
    settings = []
    if outcome.applicable and outcome.limits is not None:
        if outcome.required_channels:
            settings.append(
                rows.channels_setting(
                    outcome.required_channels, default=outcome.channels_are_default
                )
            )
        settings.append(rows.gap_setting(outcome.limits["max_gap_seconds"]))
    return Report(
        check,
        success_copy=success,
        notes=notes,
        shown=shown,
        settings=settings,
        pass_detail=passed,
        not_applicable_reason=outcome.reason,
    )


_ESCAPE = re.compile(r"\\(?:x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4})")


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = max(0, limit - 1)
    for match in _ESCAPE.finditer(text):
        if match.start() >= cut:
            break
        if match.end() > cut:
            cut = match.start()
            break
    return text[:cut].rstrip() + "\u2026"


def _check_summary(report: Report) -> str:
    check = report.check
    cid = check["id"]
    if not check["applicable"]:
        if report.not_applicable_reason:
            return plain(f"Not checked: {report.not_applicable_reason}.")
        prefix = f"Not checked: {cid}, "
        for note in report.notes:
            if note.startswith(prefix):
                return plain(f"Not checked: {note[len(prefix) :]}")
        if cid == "completeness":
            return "Not checked: the run's preconditions were unmet."
        if cid == "pins":
            return "Not checked: no pin digests were declared in both the manifest and lock."
        if cid == "plan-conformance":
            return "Not checked: no command speed was declared to compare against the lock."
        if cid == "termination":
            return "Not checked: no completed trial stop reason was recorded."
        return "Not checked."
    if check["success"]:
        return plain(report.success_copy or "Checked cleanly.")
    findings = check.get("findings") or []
    if len(findings) == 1:
        return plain(str(findings[0].get("summary") or "Check found a problem."))
    if findings:
        first = str(findings[0].get("summary") or "")
        return plain(f"Found {len(findings)} problems; first: {first}")
    return "Check failed."


def _run_summary(
    checks: list[dict],
    trials: list[dict],
    raw_end: object = None,
    trial_termination: object = None,
) -> str:
    by_id = {c["id"]: c for c in checks}
    if not any(c["applicable"] for c in checks):
        comp = by_id.get("completeness")
        if comp is not None and not comp["applicable"]:
            return "No integrity checks applied because the run's preconditions were unmet."
        return "No integrity checks were applicable to this run."

    plural = len(trials) > 1
    subj = "The trials" if plural else "The trial"
    comp = by_id.get("completeness")
    c1: str | None = None
    if comp is not None and comp["applicable"]:
        if comp["success"]:
            c1 = f"{subj} ran to the end"
        else:
            cats = {f.get("category") for f in comp.get("findings") or []}
            if "ended-by-timeout" in cats:
                c1 = f"{subj} timed out"
            elif "ended-by-crash" in cats:
                c1 = f"{subj} crashed"
            elif "truncated-recording" in cats:
                c1 = f"{subj} had a truncated recording"
            elif "empty-recording" in cats:
                c1 = f"{subj} had an empty recording"
            elif "missing-recording" in cats:
                c1 = f"{subj} had a missing recording"
            elif cats & {"missing-observations", "missing-trial"}:
                c1 = f"{subj} had missing observations"
            else:
                c1 = f"{subj} had incomplete evidence"

    term = by_id.get("termination")
    comp_cats = {f.get("category") for f in (comp or {}).get("findings") or []}
    c2: str | None
    if term is None or not term["applicable"]:
        if comp_cats & {"ended-by-timeout", "ended-by-crash"}:
            c2 = None
        elif trial_termination == "timeout":
            c2 = "the trial timed out"
        elif trial_termination == "crash":
            c2 = "the trial crashed"
        else:
            c2 = "termination could not be checked"
    elif term["success"]:
        end_clauses = {
            "crossed_exit": "stopped at the exit as planned",
            "mission-done": "stopped at the exit as planned",
            "left_hallway": "left the hallway (allowed by plan)",
            "left_world": "left the world (allowed by plan)",
            "left-world": "left the world (allowed by plan)",
            "time_limit": "stopped at the time limit as allowed",
            "time-limit": "stopped at the time limit as allowed",
            "verdict_settled": "stopped early after a live verdict settled (allowed by plan)",
            "verdict-settled": "stopped early after a live verdict settled (allowed by plan)",
        }
        c2 = (
            end_clauses[raw_end]
            if isinstance(raw_end, str) and raw_end in end_clauses
            else "stopped for a reason the plan allows"
        )
    else:
        c2 = "stopped for a disallowed or missing reason"

    rec = by_id.get("recording")
    c3_standalone = False
    if rec is None or not rec["applicable"]:
        c3_standalone = True
        summary_lower = str((rec or {}).get("summary") or "").lower()
        if recording.NO_MEDIA_REASON.lower() in summary_lower:
            c3 = (
                "recording checks were not run because no separate recording directory "
                "with media.json was provided"
            )
        else:
            c3 = "its recording could not be checked"
    elif rec["success"]:
        c3 = "its recording is complete"
    else:
        cats = {f.get("category") for f in rec.get("findings") or []}
        if "message-gap-exceeded" in cats and "timestamps-backwards" in cats:
            c3 = "its recording had gaps over the limit and backwards timestamps"
        elif "message-gap-exceeded" in cats:
            c3 = "its recording had a gap over the limit"
        elif "timestamps-backwards" in cats:
            c3 = "its recording had timestamps that went backwards"
        elif "missing-channel" in cats:
            c3 = "its recording missed a required channel"
        elif "recording-over-limit" in cats:
            c3 = "its recording exceeded size limits"
        elif "media-file-mismatch" in cats:
            c3 = "its recording did not match media.json"
        else:
            c3 = "its recording had issues"

    if c1 is None and c2 is None:
        base_sentence = c3[0].upper() + c3[1:]
    elif c1 is None:
        assert c2 is not None
        base_sentence = f"{c2[0].upper() + c2[1:]}; {c3}"
    elif c2 is None:
        sep = "; " if c3_standalone else ", and "
        base_sentence = f"{c1}{sep}{c3}"
    elif c3_standalone:
        base_sentence = f"{c1} and {c2}; {c3}"
    else:
        base_sentence = f"{c1}, {c2}, and {c3}"

    bad_extra = [
        name
        for cid, name in (("pins", "pins"), ("plan-conformance", "plan conformance"))
        if cid in by_id and by_id[cid]["applicable"] and not by_id[cid]["success"]
    ]
    if bad_extra:
        joined = " and ".join(bad_extra)
        base_sentence = f"{base_sentence}, though {joined} did not match the lock"
    return plain(base_sentence + ".")


def _enrich_checks(reports: list[Report]) -> list[dict]:
    enriched: list[dict] = []
    for report in reports:
        check = dict(report.check)
        title, description = _CHECK_META.get(
            check["id"],
            (str(check["id"]).replace("-", " ").capitalize(), "Checks run integrity."),
        )
        check["title"] = plain(title)
        check["description"] = plain(description)
        check["summary"] = _check_summary(report)
        enriched.append(check)
    return enriched


def _write_result(
    out: Path,
    *,
    run_id: str,
    inputs: list[dict],
    trials: list[dict],
    reports: list[Report],
    timeline_artifact: timeline.TimelineArtifact | None = None,
    raw_end: object = None,
    trial_termination: object = None,
) -> int:
    checks = _enrich_checks(reports)
    applicable = [check for check in checks if check["applicable"]]
    success = all(check["success"] for check in checks)
    run: dict
    if not applicable:
        # Result format 1.2.0 (livingproof-evaluator#38): no check applied, so nothing was
        # judged. The run is INCONCLUSIVE, not a pass, and carries no percentage.
        run = {
            "id": run_id,
            "test_system_status": "INCONCLUSIVE",
            "conclusion": "INCONCLUSIVE",
            "success": False,
        }
    else:
        run = {
            "id": run_id,
            "test_system_status": "COMPLETED" if success else "ERROR",
            "success": success,
            "percentage": min(check["percentage"] for check in applicable),
        }
        if not success:
            run["conclusion"] = "INCONCLUSIVE"
    run["summary"] = _run_summary(
        checks, trials, raw_end=raw_end, trial_termination=trial_termination
    )
    version = package_version()
    descriptor = {
        "title": DISPLAY_NAME,
        "purpose": PURPOSE,
        "version": version,
        "kind": DESCRIPTOR_KIND,
        "source": PUBLISHER,
        "tier": TIER,
        "icon": ICON,
        "icon_accessible_name": DISPLAY_NAME,
    }
    # Text copied out of evidence is escaped, so the descriptor matches the contract's
    # plain-text pattern whatever the evidence holds.
    # They are also cut to the contract's lengths on whole escape boundaries. The check's
    # own findings keep the full trial id; only the descriptor's short form is clipped.
    all_shown = [
        {
            key: _clip(plain(value), FINDING_LIMITS.get(key, 280))
            if isinstance(value, str)
            else value
            for key, value in item.items()
        }
        for report in reports
        for item in report.shown
    ]
    if len(all_shown) > MAX_FINDINGS:
        keep = MAX_FINDINGS - 1
        dropped = len(all_shown) - keep
        noun = "finding" if dropped == 1 else "findings"
        overflow_note = f"And {dropped} more {noun} (showing {keep} of {len(all_shown)})."
        shown = [*all_shown[:keep], {"text": overflow_note}]
    else:
        shown = all_shown
    # The rows now carry the checks, the not-checked reasons and the settings, so
    # details_copy must not repeat that prose. success_copy keeps only the check
    # sentences, as a fallback for a reporter that does not yet render facts.
    if not applicable:
        descriptor["findings"] = []
    elif success:
        all_parts = [report.success_copy for report in reports if report.success_copy]
        if all_parts:
            descriptor["success_copy"] = _clip(" ".join(all_parts), 400)
    else:
        descriptor["findings"] = shown
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    document = {
        "format": RESULT_FORMAT,
        "evaluator": {
            "id": EVALUATOR_ID,
            "version": version,
            "execution": EXECUTION,
            "display_name": DISPLAY_NAME,
            "publisher": PUBLISHER,
            "icon": ICON,
        },
        "inputs": inputs,
        "timestamps": {"started_at": now, "completed_at": now},
        "integrity": {"run": run, "trials": trials, "checks": checks},
        "descriptor": descriptor,
    }
    # Cap at 50 (failed first) and validate before writing descriptor.facts
    # (livingproof-evaluator v1.12.0, accepted by Reports Action v4.1.1). A list
    # that would overflow descriptor.facts is rejected rather than written.
    facts = rows.collect(reports)
    malformed = rows.validate(facts)
    if malformed:
        print(
            f"livingproof-evaluator-run: rows {malformed[0]}; no result written",
            file=sys.stderr,
        )
        return 1
    if facts:
        descriptor["facts"] = facts
    refused = _refused(descriptor)
    if refused:
        # Never write a result the contract would reject and report success.
        print(
            f"livingproof-evaluator-run: descriptor {refused}; no result written",
            file=sys.stderr,
        )
        return 1
    out = Path(out)
    if out.is_dir() or (not out.exists() and out.suffix.lower() != ".json"):
        out_dir: Path | None = out
        result_path = out / "result.json"
    else:
        out_dir = None
        result_path = out
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.write_text(json.dumps(document, indent=2) + "\n")
    if out_dir is not None:
        timeline_path = out_dir / timeline.TIMELINE_FILENAME
        if timeline_artifact is not None:
            timeline_path.write_text(timeline_artifact.svg, encoding="utf-8")
        else:
            timeline_path.unlink(missing_ok=True)
    return 0


def _refused(descriptor: dict) -> str | None:
    """Why the contract would reject the descriptor's text, or None.

    Checks the plain-text pattern and the maximum length of each field (the contract's
    ``descriptor.schema.json``), for the descriptor and for every finding.
    """
    findings = descriptor.get("findings", [])
    if len(findings) > MAX_FINDINGS:
        return f"has {len(findings)} findings, more than {MAX_FINDINGS}"
    for key, value in descriptor.items():
        if key not in ("icon", "findings", "facts"):
            reason = _text_problem(key, value, DESCRIPTOR_LIMITS)
            if reason:
                return reason
    for index, item in enumerate(findings):
        for key, value in item.items():
            reason = _text_problem(f"findings[{index}].{key}", value, FINDING_LIMITS, key)
            if reason:
                return reason
    return None


def _text_problem(
    name: str, value: object, limits: dict[str, int], key: str | None = None
) -> str | None:
    if not isinstance(value, str):
        return None
    if not is_plain(value):
        return f"text is not plain text ({name})"
    limit = limits.get(key or name)
    if limit is not None and len(value) > limit:
        return f"text is too long ({name} is {len(value)} characters, the limit is {limit})"
    return None
