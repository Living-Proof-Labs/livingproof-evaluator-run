# livingproof-evaluator-run

Run integrity grows one check at a time. Every time we lose time to something that wasn't the robot, the follow-up is a new integrity check, plus the run that would have caught it.

This repository implements the [Run Integrity](docs/run-integrity.md) evaluator, and owns its contract: the integrity schemas, examples and reference rules ship with this package as `livingproof_evaluator_run.contract`. It gives a separate opinion on whether anything besides the robot shaped a run. It invalidates the run; it does not grade the robot.

The first slice is one check, `completeness` 1.1.0: the one trial named by the evidence manifest (`trial.name`, `trial.path`, `trial.sha256`) has its observation file, on `livingproof-hallway-evidence/2.0.0`. With `--media` it also reads the recording `media.json` lists for that trial and reports one that is missing, truncated or empty (`missing-recording`, `truncated-recording`, `empty-recording`); it owns truncation, so `recording` does not judge such a file. A trial whose `trial.outcome` is `ERROR` did not run as planned and is an `ended-by-crash` finding; an outcome that is not exactly `PASS`, `FAIL` or `ERROR` (absent, unknown or lowercase) is a `missing-observations` finding, never a pass. Apart from `outcome` `ERROR`, it does not detect a timeout or a crash from an evidence manifest; on a `livingproof-evaluator-request` a trial whose `termination` is `timeout` or `crash` is an `ended-by-timeout` or `ended-by-crash` finding.

```bash
python -m livingproof_evaluator_run evidence/manifest.json --out result.json
```

The implementation descriptor is [`livingproof-evaluator.json`](livingproof-evaluator.json). A loader pins `Living-Proof-Labs/livingproof-evaluator-run@<tag>/livingproof-evaluator.json`.

`pins` 1.1.0 compares the pins the verification lock declares with what the run recorded: world, configuration and runner today. Specs and verifier are listed in `not_checked` until the evidence records them. See [the checks](docs/index.md#checks).

`plan-conformance` 1.2.0 checks that the plan and the lock agree on the command speed. It does not compare a trial count. A run whose preconditions are unmet is not applicable. See [the checks](docs/index.md#checks).

`termination` 1.1.0 checks that the named trial, when it ended on its own, records a stop reason the plan allows. The reason is the `end` in the trial's observation file, mapped to the contract's words (`crossed_exit` is `mission-done`, `left_hallway` and `left_world` are `left-world`, `time_limit` is `time-limit`, `non_finite_state` is `simulation-broken`, `verdict_settled` and `verdict-settled` are `verdict-settled`), and nothing else: `trial.outcome` in the manifest says how the trial executed (`PASS`, `FAIL` or `ERROR`, livingproof-verifier 13), not how it was graded or why it stopped, so it is never compared with `end`. A trial whose `outcome` is `ERROR` did not run as planned: `completeness` reports it as `ended-by-crash`, and `termination` refers to it. The plan's allowed list is `plan.allowed_stop_reasons`, else the lock's plan, else a default that leaves out `simulation-broken`, which is never allowed. A timeout or crash is `completeness`'s finding, and `termination` only refers to it. Apart from `outcome` `ERROR`, it does not detect a crash or a killed runner from an evidence manifest: an evidence manifest does not independently record those events. See [the checks](docs/index.md#checks).

`recording` 1.2.0 checks that each recording that is present is a usable MCAP file: complete, with every required channel carrying messages, no timestamp that goes backwards, no gap over the limit, and the size, sha256 and observation digest that `media.json` and the run evidence record. The recordings are the media job's artifact, so they are a separate input: `--media DIR` (a directory with `media.json` and `mcap/`). Without it there is no media and the check is not applicable. A recording that would decompress past a size limit (32 MiB a chunk, 2 GiB in all, 50,000,000 records, 100,000 chunks) is not read, so a small hostile file cannot exhaust the evaluator. It is still present, not truncated: `recording` judges it and fails closed with `recording-over-limit`, naming the limit and its value, and `completeness` reports nothing. **The gap limit has no default.** It must be declared in the evidence (`plan.recording.max_gap_seconds`), and without one the check is not applicable and says so. On the legacy manifest path, the check applies only when the caller supplies both that limit and the recorded media. See [the checks](docs/index.md#checks).

The result is a `livingproof-evaluator-result/2.0.0` document. It has no `evaluator.kind`. When no check applies the run is `INCONCLUSIVE` (status and conclusion), `success` is false and there is no `percentage`: nothing was judged, so it is not graded. Checks that do not compare everything list what they left out in `not_checked`. A `livingproof-evaluator-request` whose recording state contradicts its evidence is malformed: the command exits 2 and writes no result. A failed check reports test-system status `ERROR` and conclusion `INCONCLUSIVE`. It never changes a robot grade.

**Documentation** — [published manual](https://docs.livingprooflabs.com/livingproof-evaluator-run/) · [manual source](docs/index.md).

[Documentation home](https://docs.livingprooflabs.com/) ·
[Build and verification](docs/verification.md) ·
[Contribute and license](docs/contribute.md)
