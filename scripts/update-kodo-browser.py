#!/usr/bin/env python3
"""Update kodo-browser-bin when upstream publishes a newer Linux build."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

UPSTREAM_API = "https://api.github.com/repos/qiniu/kodo-browser/releases/latest"
ASSET_TEMPLATE = "kodo-browser-linux-x64-v{version}.zip"
REQUIRED_ZIP_PATHS = (
    "Kodo Browser",
    "resources/app/renderer/static/brand/qiniu.png",
)


def log(message: str) -> None:
    print(message, file=sys.stderr)


def version_key(version: str) -> tuple[int, ...]:
    parts = version.split(".")
    if not parts or any(not part.isdigit() for part in parts):
        raise SystemExit(f"unsupported version: {version}")
    return tuple(int(part) for part in parts)


def read_pkgver(pkgbuild: str) -> str:
    match = re.search(r"^pkgver=([0-9.]+)\s*$", pkgbuild, re.M)
    if not match:
        raise SystemExit("PKGBUILD is missing pkgver")
    return match.group(1)


def github_json(url: str) -> dict:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "kodo-browser-bin-update",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    def request(request_headers: dict) -> dict:
        req = urllib.request.Request(url, headers=request_headers)
        with urllib.request.urlopen(req, timeout=60) as response:
            return json.load(response)

    try:
        return request(headers)
    except urllib.error.HTTPError as exc:
        if token and exc.code in (401, 403):
            log("GitHub token cannot read the upstream API; retrying without it.")
            headers.pop("Authorization", None)
            return request(headers)
        detail = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"GitHub API {exc.code}: {detail}") from exc


def latest_release() -> tuple[str, str]:
    payload = github_json(UPSTREAM_API)
    tag = str(payload.get("tag_name", ""))
    if not tag.startswith("v"):
        raise SystemExit(f"unexpected upstream tag: {tag!r}")
    version = tag[1:]
    version_key(version)
    asset_name = ASSET_TEMPLATE.format(version=version)
    assets = payload.get("assets") or []
    for asset in assets:
        if asset.get("name") == asset_name:
            url = asset.get("browser_download_url")
            if not url:
                break
            return version, str(url)
    raise SystemExit(f"release {tag} does not contain {asset_name}")


def download_and_hash(url: str) -> tuple[Path, str]:
    temporary = tempfile.NamedTemporaryFile(prefix="kodo-browser-", suffix=".zip", delete=False)
    temporary.close()
    destination = Path(temporary.name)
    digest = hashlib.sha256()
    request = urllib.request.Request(url, headers={"User-Agent": "kodo-browser-bin-update"})
    try:
        with urllib.request.urlopen(request, timeout=300) as response, destination.open("wb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
                output.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return destination, digest.hexdigest()


def validate_layout(archive_path: Path) -> None:
    with zipfile.ZipFile(archive_path) as archive:
        names = set(archive.namelist())
    missing = [name for name in REQUIRED_ZIP_PATHS if name not in names]
    if missing:
        joined = ", ".join(missing)
        raise SystemExit(f"upstream archive layout changed; not updating. missing: {joined}")


def replace_once(text: str, pattern: str, replacement: str, label: str) -> str:
    updated, count = re.subn(pattern, replacement, text, count=1, flags=re.M)
    if count != 1:
        raise SystemExit(f"failed to update {label}")
    return updated


def update_pkgbuild(text: str, version: str, sha256: str) -> str:
    text = replace_once(text, r"^pkgver=.*$", f"pkgver={version}", "PKGBUILD pkgver")
    text = replace_once(text, r"^pkgrel=.*$", "pkgrel=1", "PKGBUILD pkgrel")
    return replace_once(
        text,
        r"(sha256sums=\(\n\s*')[0-9a-f]{64}(')",
        rf"\g<1>{sha256}\2",
        "PKGBUILD sha256sums",
    )


def update_srcinfo(text: str, version: str, sha256: str) -> str:
    text = replace_once(text, r"^\tpkgver = .*$", f"\tpkgver = {version}", ".SRCINFO pkgver")
    text = replace_once(text, r"^\tpkgrel = .*$", "\tpkgrel = 1", ".SRCINFO pkgrel")
    source = (
        "https://github.com/qiniu/kodo-browser/releases/download/"
        f"v{version}/kodo-browser-linux-x64-v{version}.zip"
    )
    text = replace_once(
        text,
        r"^\tsource = https://github.com/qiniu/kodo-browser/releases/download/\S+$",
        f"\tsource = {source}",
        ".SRCINFO source",
    )
    return replace_once(
        text,
        r"^\tsha256sums = [0-9a-f]{64}$",
        f"\tsha256sums = {sha256}",
        ".SRCINFO sha256sums",
    )


def update_readme(text: str, version: str) -> str:
    return replace_once(
        text,
        r"^(- \*\*Version\*\*: ).*$",
        rf"\g<1>{version}",
        "README version",
    )


def emit(updated: bool, version: str) -> None:
    print(f"status={'updated' if updated else 'current'}")
    print(f"version={version}")
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as handle:
            handle.write(f"updated={'true' if updated else 'false'}\n")
            handle.write(f"version={version}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="directory containing PKGBUILD")
    parser.add_argument("--write", action="store_true", help="write updates to the package files")
    args = parser.parse_args()

    root = Path(args.root)
    pkgbuild_path = root / "PKGBUILD"
    srcinfo_path = root / ".SRCINFO"
    readme_path = root / "README.md"
    pkgbuild = pkgbuild_path.read_text(encoding="utf-8")
    current = read_pkgver(pkgbuild)
    latest, asset_url = latest_release()
    log(f"current={current} latest={latest}")

    if version_key(latest) < version_key(current):
        log("local version is newer than upstream; not downgrading")
        emit(False, current)
        return
    if version_key(latest) == version_key(current):
        log("already current")
        emit(False, current)
        return

    archive_path, sha256 = download_and_hash(asset_url)
    try:
        validate_layout(archive_path)
    finally:
        archive_path.unlink(missing_ok=True)

    log(f"sha256={sha256}")
    updated_pkgbuild = update_pkgbuild(pkgbuild, latest, sha256)
    updated_srcinfo = update_srcinfo(srcinfo_path.read_text(encoding="utf-8"), latest, sha256)
    updated_readme = update_readme(readme_path.read_text(encoding="utf-8"), latest)

    if not args.write:
        log("dry run; files were not changed")
        emit(True, latest)
        return

    pkgbuild_path.write_text(updated_pkgbuild, encoding="utf-8")
    srcinfo_path.write_text(updated_srcinfo, encoding="utf-8")
    readme_path.write_text(updated_readme, encoding="utf-8")
    emit(True, latest)


if __name__ == "__main__":
    main()
