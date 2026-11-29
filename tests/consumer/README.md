# Run Integrity-only smoke against the released Reports Action

At the end of CI, Verify calls Reports Action v4.0.0
(`ce268f5892e53b9f7b211bae3745efc2c2daf2bd`) with one caller declaration: Run Integrity
at the exact commit under test. Then `smoke-proof` checks the result. The commit under test
is the pull request head, or the merge-group or `main` commit.

Download `run-integrity-smoke-report` from the run (30 days) and open `report.html` to see
the report panel for this commit. The run summary links it. Nothing is deployed to Pages and
no Action version is bumped.

## Input

The one-trial stock G1 definition and lock come from the Action's own `tests/smoke/g1`
at v4.0.0. The lock's legacy `evaluators` entry is removed because the Action ignores it.
Fixture definitions never run the evaluator loader, so this stage records one real pinned
G1 simulation with MCAP. The robot, world, specs, runner, verifier and reporter pins are the Action's;
`tests/test_consumer_lock_pins.py` fails if the verifier or reporter drifts from the pinned
Action's. The
workflow passes `repository` and `ref` for that robot (the peeled commit of
`livingproof-unitree-g1` v2.3.34); without them the Action treats the calling repository as
the robot.

## What the proof requires

`tools/assert_consumer.py` fails unless all of these hold:

- the robot under test is the pinned G1 commit, not this repository;
- the plan declares exactly one evaluator line, Run Integrity at the tested commit, for one
  `capability-verifier` definition (not a fixture);
- the report has exactly one integrity result, `livingproof-run-integrity`, no
  `integrity_not_run` entry (a skipped, failed or refused run is one), and no advisory result;
- no result carries a Scenario evaluator result (no Scenario card): this run declares no
  Scenario line, and from Reports Action v4.0.0 (capability-verifier v4) none is added;
- the result's `evaluator.version` is the version built from the tested commit;
- the run completed with `success: true`, and the `completeness`, `pins`,
  `plan-conformance`, `termination` and `recording` checks all applied and passed, so the
  recording was read;
- every input the result names is in the report and matches its sha256;
- `report.html` exists and names Run Integrity.

The released Action does not retain the Run Integrity loader's `evaluators-provenance.json`
(it stays in the collect job's workspace), so the commit is bound by the plan's exact-commit
declaration and the version the evaluator reports, not by a recorded provenance line.

## Security boundary

The nested workflow needs the caller job to grant `contents: read` and
`pull-requests: write`, even with `comment: false`. Only its `comment` job writes, and that
job is skipped. The evaluator is installed in jobs that have `contents: read` and no token in
their environment. The smoke job runs for same-repository pull requests only: a fork's token is
read-only, so a fork's change is not run here and the gate fails for it. There is no
`pull_request_target`, no inherited secret and no persisted checkout credential.

To check a downloaded run locally, put the plan at `artifacts/smoke-plan/plan.json` and the
report under `artifacts/smoke-report`, then run:

```sh
python3 tools/assert_consumer.py --plan artifacts/smoke-plan/plan.json \
  --reports artifacts/smoke-report --commit <tested-commit> --installed-version <version>
```
