# SPDX-License-Identifier: Apache-2.0
"""Carry published reports forward from the live site for a released-manual rebuild."""

import hashlib
import json
import re
import shutil
import tempfile
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SITE = "https://docs.livingprooflabs.com/livingproof-evaluator-run/"


def safe(relative):
    if (
        not isinstance(relative, str)
        or not relative
        or "\\" in relative
        or ":" in relative
        or any(part in ("", ".", "..") for part in relative.split("/"))
    ):
        raise ValueError(f"Unsafe report path: {relative!r}")
    return relative


class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != "https":
            raise ValueError("Refusing a redirect away from HTTPS")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetcher(site):
    opener = urllib.request.build_opener(HTTPSRedirect())

    def fetch(relative):
        url = site.rstrip("/") + "/" + urllib.parse.quote(safe(relative), safe="/")
        request = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
        with opener.open(request, timeout=60) as response:
            return response.read()

    return fetch


def inventory(fetch, version):
    raw = fetch("reports/report-files.json")
    files = dict(entries(raw))
    for required in ("index.html", "index.json", "publication.json"):
        if required not in files:
            raise ValueError(f"Published report inventory is missing {required}")
    files["report-files.json"] = hashlib.sha256(raw).hexdigest()
    return files


def restore(destination, version, commit, site=SITE, fetch=None):
    fetch = fetch or fetcher(site)

    def check_identity():
        build = json.loads(fetch("build.json"))
        if (
            build.get("version") != version
            or build.get("source_commit") != commit
            or build.get("edition") != "release"
        ):
            raise ValueError(
                f"The live site is not the released manual {version} at {commit}; "
                "wait for that release to publish before rebuilding its previews"
            )

    check_identity()
    publication_raw = fetch("reports/publication.json")
    publication = json.loads(publication_raw)
    if (
        publication.get("release_tag") != f"v{version}"
        or publication.get("release_commit") != commit
    ):
        raise ValueError(f"Published reports do not belong to release v{version} at {commit}")

    files = inventory(fetch, version)
    destination = Path(destination)
    if destination.exists():
        raise ValueError(f"Report destination already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="reports-", dir=destination.parent))
    try:

        def download(item):
            relative, digest = item
            data = (
                publication_raw
                if relative == "publication.json"
                else fetch("reports/" + safe(relative))
            )
            if digest is not None and hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"Published report checksum mismatch: {relative}")
            target = staging / "reports" / safe(relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

        with ThreadPoolExecutor(max_workers=12) as pool:
            list(pool.map(download, files.items()))
        (staging / "404.html").write_bytes(fetch("404.html"))
        check_identity()
        error_target = destination.parent / "404.html"
        if error_target.is_symlink() or error_target.is_dir():
            raise ValueError(f"Refusing to overwrite non-file 404.html target: {error_target}")
        (staging / "reports").rename(destination)
        shutil.copyfile(staging / "404.html", error_target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def write_inventory(reports):
    reports = Path(reports)
    files = {}
    for path in sorted(reports.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Report contains a symbolic link: {path}")
        if path.is_file():
            relative = path.relative_to(reports).as_posix()
            if relative == "report-files.json":
                continue
            with path.open("rb") as handle:
                files[safe(relative)] = hashlib.file_digest(handle, "sha256").hexdigest()
    if not files:
        raise ValueError(f"No published report files under {reports}")
    (reports / "report-files.json").write_text(
        json.dumps({"files": files}, sort_keys=True) + "\n", encoding="utf-8"
    )


def entries(raw):
    files = json.loads(raw)["files"]
    if not isinstance(files, dict) or not files:
        raise ValueError("Invalid published report file inventory")
    for name, digest in files.items():
        safe(name)
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"Invalid checksum for published report file {name}")
    return files


if __name__ == "__main__":
    import sys

    write_inventory(sys.argv[1])
