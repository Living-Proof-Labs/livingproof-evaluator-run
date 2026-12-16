"""Build the manual and validate its local rendered destinations."""

import json
import os
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
REPO = "https://github.com/Living-Proof-Labs/livingproof-evaluator-run"


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.ids, self.links = set(), []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        for key in ("href", "src"):
            if attrs.get(key):
                self.links.append(attrs[key])


stage = Path(".build/docs")
shutil.rmtree(".build", ignore_errors=True)
shutil.rmtree("site", ignore_errors=True)
shutil.copytree("docs", stage)
staged = Path(os.environ.get("DOCS_BRAND_CSS") or "artifacts/docs-brand.css")
if not staged.is_file():
    raise SystemExit(f"Missing staged brand.css at {staged}; set DOCS_BRAND_CSS")
brand = staged.read_bytes()
if not brand.strip():
    raise SystemExit(f"Staged brand.css at {staged} is empty")
(stage / "assets").mkdir()
(stage / "assets/brand.css").write_bytes(brand)
sha = git("rev-parse", "HEAD")
identity = {"source_commit": sha, "source_dirty": bool(git("status", "--porcelain"))}
version = os.environ.get("MANUAL_VERSION", "development")
if version != "development" and not re.fullmatch(
    r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
    r"(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?",
    version,
):
    raise SystemExit("Invalid manual build version")
identity["version"] = version
identity["edition"] = (
    "release"
    if re.fullmatch(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", version)
    else ("development" if version == "development" else "preview")
)
run_id = os.environ.get("GITHUB_RUN_ID")
if run_id:
    identity["workflow_run"] = f"{REPO}/actions/runs/{run_id}"
    identity["run_id"] = run_id
    identity["run_attempt"] = os.environ["GITHUB_RUN_ATTEMPT"]
(stage / "version.md").write_text(f"""# Version and source

Docs: {version} · [{sha[:7]}]({REPO}/tree/{sha})

Full source commit: `{sha}`. Uncommitted source changes: `{identity["source_dirty"]}`.
The deployment workflow publishes only manuals bound to a stable release.

[Source tree]({REPO}/tree/{sha}) ·
[Verification workflow]({REPO}/actions/workflows/verify.yml) ·
[Machine-readable build identity](build.json)

The live manual tracks the newest deployment, not a historical archive.
Consult [source tags]({REPO}/tags) and Git history for older revisions.
""")
subprocess.run(["zensical", "build", "--clean"], check=True)
Path("site/build.json").write_text(json.dumps(identity, indent=2) + "\n")
site = Path("site").resolve()
pages = {p.resolve(): Page(p.read_text()) for p in site.rglob("*.html")}
errors = []
for path, page in pages.items():
    text = path.read_text()
    if "assets/brand.css" not in text or 'data-md-color-primary="indigo"' in text:
        errors.append(f"{path.relative_to(site)}: missing brand or stock indigo")
    for link in page.links:
        parsed = urlsplit(link)
        if parsed.scheme or parsed.netloc or parsed.path.startswith("/"):
            continue
        target = (path.parent / unquote(parsed.path)).resolve() if parsed.path else path
        if target.is_dir():
            target /= "index.html"
        if not target.is_relative_to(site) or not target.exists():
            errors.append(f"{path.relative_to(site)}: missing local destination {link}")
        elif (
            parsed.fragment
            and target in pages
            and unquote(parsed.fragment) not in pages[target].ids
        ):
            errors.append(f"{path.relative_to(site)}: missing fragment {link}")
if errors:
    raise SystemExit("\n".join(errors))
print(f"PASS: {len(pages)} HTML pages; local links/fragments and shared brand checked.")
