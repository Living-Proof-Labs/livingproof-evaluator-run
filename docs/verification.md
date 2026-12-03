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
release or deploy. On `main`, verification (tests, the Run Integrity smoke and
the reports section) gates the release, and the release tags `main` first. Only
when that push published `v<version>` at the exact commit does the workflow
build and verify the Pages tar from the release's version and commit. It then
checks the stable release and current `main` inside the deployment lock and
deploys that tar. A main run with no release due does not build or deploy.

After a successful Verify on `main` that cuts a release, that same manual
includes the Run Integrity-only smoke report at
<https://docs.livingprooflabs.com/livingproof-evaluator-run/reports/>,
from the `run-integrity-smoke-report` artifact of the Verify run for the exact
commit being deployed. The CI artifact is temporary and needs a GitHub
sign-in; the manual page is the public copy. A Pages retry looks up that
commit's successful Verify push to `main`.


To retry a Pages delivery after publication, use **Verify → Run workflow** on
`main` with the existing stable tag (`vX.Y.Z`) that points to current `main`.
This read-only release check rebuilds and verifies the same versioned manual
without invoking the release writer. This does not redeploy older commits or
unpublished tags.

If the old Pages artifact expired and the reports index should intentionally
start fresh, `reset_history` defaults to false. Opt in only for the latest
immutable release at current `main`, and set `reset_from` to the prior live
manual's run ID, attempt, and full source commit, separated by colons. The
retry uses the release's original successful smoke and verification gates
even though its downstream manual alone failed. Under the existing Pages lock,
deploy checks that the exact prior manual is still live. The same reset cannot
apply to the new manual. Reset replaces the public reports index, not GitHub
releases or existing artifacts. Ordinary deploys still restore history.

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
