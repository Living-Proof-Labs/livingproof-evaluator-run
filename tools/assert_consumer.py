# SPDX-License-Identifier: Apache-2.0
"""Fail unless the released Reports Action ran only this Run Integrity commit successfully."""

import argparse
import hashlib
import json
import re
from html.parser import HTMLParser
from pathlib import Path

REPOSITORY = "Living-Proof-Labs/livingproof-evaluator-run"
ROBOT = {
    "repository": "Living-Proof-Labs/livingproof-unitree-g1",
    "ref": "d554c8243a12849dc7fe8acc1921bb3d4e5239a7",
}
IDENTITY = "livingproof-run-integrity"
CHECKS = ("completeness", "pins", "plan-conformance", "termination", "recording")
# The passed row each check writes to descriptor.facts (rows.CHECK_LABELS in the package).
ROW_LABELS = {
    "completeness": "Trial evidence is complete",
    "pins": "Runner, world and settings match the lock",
    "plan-conformance": "Trials match the plan",
    "termination": "Trials ended for allowed reasons",
    "recording": "Recordings are usable",
}


class CardRows(HTMLParser):
    """The card's rows: each ``li.eval-check`` row's title and its state class.

    The title is the text of ``p.eval-check-title`` without its screen-reader state words
    (``span.eval-sr``) or its tag (``span.eval-check-tag``). Text anywhere else on the page,
    such as the raw JSON viewer, is not a row.
    """

    SKIPPED = ("eval-sr", "eval-check-tag")
    VOID = {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "source",
        "wbr",
    }

    def __init__(self):
        super().__init__()
        self.rows = []
        self._row = None
        self._title = None
        self._skip = 0
        self._depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            return
        classes = (dict(attrs).get("class") or "").split()
        if self._row is None:
            if tag == "li" and "eval-check" in classes:
                self._row = {"classes": classes, "title": ""}
                self._depth = 0
            return
        self._depth += 1
        if self._skip:
            self._skip += 1
        elif self._title is not None and any(name in classes for name in self.SKIPPED):
            self._skip = 1
        elif tag == "p" and "eval-check-title" in classes:
            self._title = self._depth

    def handle_endtag(self, tag):
        if self._row is None or tag in self.VOID:
            return
        if self._depth == 0:
            self.rows.append(self._row)
            self._row = None
            return
        if self._skip:
            self._skip -= 1
        elif self._title == self._depth:
            self._title = None
        self._depth -= 1

    def handle_data(self, data):
        if self._row is not None and self._title is not None and not self._skip:
            self._row["title"] += data


def card_rows(page):
    """Card row titles mapped to their state, read from ``li.eval-check`` rows only."""
    parser = CardRows()
    parser.feed(page)
    parser.close()
    states = {}
    for row in parser.rows:
        state = next((name[3:] for name in row["classes"] if name.startswith("is-")), None)
        states.setdefault(row["title"].strip(), state)
    return states


def require(condition, message):
    if not condition:
        raise ValueError(message)


def bound_file(root, uri, digest):
    require(isinstance(uri, str) and uri != "", "missing evidence path")
    require(not Path(uri).is_absolute() and ".." not in Path(uri).parts, "unsafe evidence path")
    path = root / uri
    require(path.resolve().is_relative_to(root.resolve()), "evidence escapes report")
    require(hashlib.sha256(path.read_bytes()).hexdigest() == digest, f"digest mismatch: {uri}")


def result_version(installed):
    """The version the evaluator writes: SemVer, with a PEP 440 development release mapped."""
    return re.sub(r"\.dev([0-9]+)$", r"-dev.\1", installed)


def verify(plan_path, reports, commit, installed_version):
    require(re.fullmatch(r"[0-9a-f]{40}", commit), "expected a full tested commit")
    require(installed_version, "expected the version built from the tested commit")
    line = f"{REPOSITORY}@{commit}/livingproof-evaluator.json"
    plan = json.loads(plan_path.read_bytes())
    require(plan["evaluators"]["lines"] == [line], "only the tested commit may be declared")
    robot = {key: plan["robot"].get(key) for key in ROBOT}
    require(robot == ROBOT, "the robot under test must be the pinned G1 commit")
    definitions = plan["definitions"]
    require(len(definitions) == 1, "expected exactly one definition")
    require(
        definitions[0]["execution"] == "capability-verifier",
        "fixture mode cannot prove Run Integrity",
    )
    require(definitions[0]["configurations"] == ["stock"], "expected one stock configuration")
    paths = list(reports.rglob("report.json"))
    require(len(paths) == 1, "expected exactly one collected report")
    path = paths[0]
    bundle = json.loads(path.read_bytes())["source_bundle"]
    assessment = bundle["assessment"]
    scenario = [
        item
        for entry in bundle.get("results") or []
        for item in entry.get("evaluator_results") or []
        if (item.get("evaluator") or {}).get("kind") == "scenario"
    ]
    require(not scenario, "unexpected Scenario card: this run declares no Scenario line")
    require("integrity_not_run" not in assessment, "Run Integrity was not run or was refused")
    require(set(assessment.get("integrity_results") or {}) == {IDENTITY}, "wrong integrity results")
    require(not assessment.get("advisory_results"), "unexpected advisory result")
    require(not assessment.get("advisory_provenance"), "unexpected advisory provenance")
    result = assessment["integrity_results"][IDENTITY]
    evaluator = result["evaluator"]
    require(evaluator["id"] == IDENTITY, "wrong evaluator identity")
    require(evaluator["kind"] == "integrity", "Run Integrity must stay an integrity evaluator")
    require(
        evaluator["version"] == result_version(installed_version),
        "result version is not the tested commit's version",
    )
    run = result["integrity"]["run"]
    require(run["test_system_status"] == "COMPLETED", "Run Integrity did not complete")
    require(run["success"] is True, "Run Integrity did not record a successful result")
    checks = {item["id"]: item for item in result["integrity"]["checks"]}
    for name in CHECKS:
        require(name in checks, f"missing check: {name}")
        require(checks[name]["applicable"] is True, f"check not applicable: {name}")
        require(checks[name]["success"] is True, f"check failed: {name}")
    evidence = path.parent / "evidence"
    for item in result["inputs"]:
        bound_file(evidence, item["uri"], item["sha256"])
    facts = (result.get("descriptor") or {}).get("facts")
    require(isinstance(facts, list) and facts, "the result wrote no descriptor.facts rows")
    states = {row.get("label"): row.get("state") for row in facts if isinstance(row, dict)}
    for name in CHECKS:
        label = ROW_LABELS[name]
        require(label in states, f"missing descriptor.facts row: {label}")
        require(states[label] == "passed", f"descriptor.facts row not passed: {label}")
    html = path.parent / "report.html"
    require(html.is_file(), "missing user-facing report")
    page = html.read_text(encoding="utf-8")
    require("Run Integrity" in page, "report omits Run Integrity")
    shown = card_rows(page)
    for name in CHECKS:
        label = ROW_LABELS[name]
        require(shown.get(label) == "passed", f"report omits the row: {label}")
    return {
        "commit": commit,
        "version": evaluator["version"],
        "checks": sorted(checks),
        "facts": len(facts),
        "report": str(html),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--installed-version", required=True)
    args = parser.parse_args()
    try:
        summary = verify(args.plan, args.reports, args.commit, args.installed_version)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(1, f"Run Integrity smoke proof failed: {exc}\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
