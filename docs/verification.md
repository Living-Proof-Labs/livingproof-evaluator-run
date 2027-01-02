# Verification

## Build and inspect

Use Python 3.12.14 and uv 0.13.6 in a prepared environment:

```sh
uv sync --locked
uv run --no-sync python tools/docs.py
uv run --no-sync python -m http.server 8000 --directory site
```

Open `http://localhost:8000/`. The build stages canonical Markdown, fetches the
brand at its locked commit and checks its SHA-256, generates source identity,
builds with Zensical, and checks rendered links, fragments, brand inclusion,
and absence of the stock indigo palette. `site/build.json` records the source
commit and whether the checkout had uncommitted changes.

Pull requests use the same builder to verify a read-only version plan and retain
`evaluator-documentation-review-<attempt>` for 14 days. They cannot tag,
release or deploy. On `main`, verification (tests and the Run Integrity smoke)
gates the release, and the release tags `main` first. Only
when that push published `v<version>` at the exact commit does the workflow
build and verify the Pages tar from the release's version and commit. It then
checks the stable release and current `main` inside the deployment lock and
deploys that tar. A main run with no release due does not build or deploy.

The Run Integrity smoke records one verify-action run of the released Living
Proof image's Unitree G1, MuJoCo, and Verifier with this commit's candidate Run
Integrity wheel, using the local `tools/smoke/verifier.json` and
`tools/smoke/hallway-open.json` fixture (no external repository checkout). Verifier
generates the manifest for the named hallway trial; the smoke uploads the run
folder as `run-integrity-smoke-results-<run>-<attempt>` (14 days).
`tools/smoke_proof.py` then requires Run Integrity at the candidate's version, a
`livingproof-evaluator-result/2.x` result that matches the contract, and a
status for each of the five checks. A check that grades FAIL, or is not
applicable, is a status; a missing check or a check with no status fails it.
`report-action` then assembles the origin report from that run folder using the
same prepared image, `tools/origin_reports.py` validates provenance, the
`livingproof-run-integrity`-only evaluator set, interactive viewer assets, and
replay video integrity before writing `publication.json`, and pull request
previews embed that validated report under `site/reports/`.

On `main`, after `release` and `publish-release` publish `v<version>`, the
`manual-release` job installs the exact released wheel from `package-release`
into the pinned `livingproof` runtime image, runs `verify-action`,
`tools/smoke_proof.py`, a first `report-action` pass assembling a rolling viewer
into `${RUNNER_TEMP}/origin-viewer`, and `tools/origin_reports.py`. A second
`report-action` pass (`viewer-dir`, `report-version`, and `previous-site`)
then carries earlier versions forward from the live site (up to the default
10 newest versions within the 950 MB site cap), publishes the validated viewer
into `site/reports/<version>/` under the `livingproof-versioned-reports/2`
catalog bootstrapped in `v3.4.0`, and writes `site/404.html` with the
`/livingproof-evaluator-run/` site prefix.
`tools/origin_reports.py --finalize-root` then writes root
`site/reports/publication.json`.

To retry a Pages delivery after publication, use **Verify → Run workflow** on
`main` with the existing stable tag (`vX.Y.Z`) that points to current `main`.
This read-only release check downloads the published release wheel, verifies
`SHA256SUMS`, rebuilds and verifies the same versioned manual and origin report
without invoking the release writer. This does not redeploy older commits or
unpublished tags.

## Publication prerequisites

A maintainer must enable GitHub Pages with GitHub Actions as the source, ensure
Actions and the `github-pages` environment permit the deployment. The workflow
does not change repository settings; Pages permissions are scoped to the deploy job.

The configured destination is
`https://docs.livingprooflabs.com/livingproof-evaluator-run/`, subject to the
organization's Pages domain configuration. Use the deployment job's actual
`page_url` as evidence. After publication, check the README journey, source
identity, desktop/mobile/keyboard navigation, a deep link reload, search for
`infrastructure` and opening its result, and organization discovery. Update the
README link to the verified destination only after these checks.

## Scope and adoption exceptions

There is no product code, executable scenario, measured software coverage,
Taskfile, or public command/API/contract to generate reference pages from.
Build checks concern the manual only; they establish no robot capability or
evidence suitability.

For this initial documentation-only scaffold, the local override is a locked
Python environment and one build script instead of Docker, a published tooling
image, and Task. Container/image/Task adoption is deferred to a future tooling
change. This is partial documentation adoption, not full engineering-standards
compliance. The existing Renovate policy remains unchanged.

Current organization/manual/source-directory links are the bounded navigation
exception to release pinning. Executable dependencies and the brand are pinned.
No prior published pages or fragment bookmarks were found to migrate.
External link availability, interactive search, browser navigation and deployed
source identity require separate checks; the static build does not establish them.
