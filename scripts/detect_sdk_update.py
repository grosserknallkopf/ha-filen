#!/usr/bin/env python3
"""Detect a merged filen-rs SDK update on main and emit release metadata.

Run from a push workflow after checking out the pushed commit. The current
files are read from ``--after`` (and the previous pinned SDK revision from
``--before``) so the decision only depends on git objects, not on a branch
being checked out.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
GIT_REV = re.compile(r'rev = "([0-9a-f]{40})"')
NATIVE_VERSION = re.compile(r'^version = "([^"]+)"', re.MULTILINE)


def git(*args: str) -> str:
    return subprocess.check_output(
        ["git", *args], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
    )


def read_at(rev: str, path: str) -> str | None:
    if not rev or set(rev) == {"0"}:
        return None
    try:
        return git("show", f"{rev}:{path}")
    except subprocess.CalledProcessError:
        return None


def cargo_rev(text: str | None) -> str | None:
    if not text:
        return None
    match = GIT_REV.search(text)
    return match.group(1) if match else None


def lock_sdk_version(text: str | None) -> str | None:
    if not text:
        return None
    for block in text.split("[[package]]"):
        name = re.search(r'^name = "([^"]+)"', block, re.MULTILINE)
        if name is None or name.group(1) != "filen-sdk-rs":
            continue
        version = re.search(r'^version = "([^"]+)"', block, re.MULTILINE)
        if version:
            return version.group(1)
    return None


def pyproject_version(text: str | None) -> str | None:
    if not text:
        return None
    match = NATIVE_VERSION.search(text)
    return match.group(1) if match else None


def remote_tag_exists(tag: str) -> bool:
    result = subprocess.run(
        ["git", "ls-remote", "--tags", "origin", f"refs/tags/{tag}"],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    return result.returncode == 0 and bool(result.stdout.strip())


def pypi_has_version(package: str, version: str) -> bool:
    url = f"https://pypi.org/pypi/{package}/{version}/json"
    request = urllib.request.Request(
        url, headers={"User-Agent": "ha-filen-release-bot"}
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status == 200
    except urllib.error.HTTPError as error:
        if error.code != 404:
            print(
                f"warning: PyPI lookup for {package}=={version} returned HTTP {error.code}",
                file=sys.stderr,
            )
        return False
    except OSError as error:
        print(
            f"warning: PyPI lookup for {package}=={version} failed: {error}",
            file=sys.stderr,
        )
        return False


def previous_release_tag(rev: str) -> str:
    if not rev:
        return ""
    try:
        return git(
            "describe", "--tags", "--match", "v[0-9]*", "--abbrev=0", rev
        ).strip()
    except subprocess.CalledProcessError:
        return ""


def resolve_previous_commit(before: str) -> str:
    if before and set(before) != {"0"}:
        try:
            git("cat-file", "-e", f"{before}^{{commit}}")
            return before
        except subprocess.CalledProcessError:
            pass
    try:
        return git("rev-parse", "HEAD^").strip()
    except subprocess.CalledProcessError:
        return ""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", default=os.environ.get("BEFORE", ""))
    parser.add_argument(
        "--after", default=os.environ.get("AFTER", os.environ.get("GITHUB_SHA", "HEAD"))
    )
    args = parser.parse_args()

    old_commit = resolve_previous_commit(args.before)
    old_cargo = read_at(old_commit, "native/Cargo.toml")
    old_lock = read_at(old_commit, "native/Cargo.lock")
    new_cargo = read_at(args.after, "native/Cargo.toml")
    new_lock = read_at(args.after, "native/Cargo.lock")
    manifest_text = read_at(args.after, "custom_components/filen/manifest.json")
    native_pyproject = read_at(args.after, "native/pyproject.toml")

    if not new_cargo or not new_lock or not manifest_text or not native_pyproject:
        raise SystemExit("could not read version files from the pushed commit")

    manifest = json.loads(manifest_text)
    integration_version = str(manifest["version"])
    native_version = pyproject_version(native_pyproject) or ""
    new_rev = cargo_rev(new_cargo) or ""
    old_rev = cargo_rev(old_cargo) or ""
    new_sdk_version = lock_sdk_version(new_lock) or ""
    old_sdk_version = lock_sdk_version(old_lock) or ""

    native_tag = f"native-v{native_version}"
    integration_tag = f"v{integration_version}"
    native_tag_exists = remote_tag_exists(native_tag)
    integration_tag_exists = remote_tag_exists(integration_tag)

    should_release = bool(new_rev and old_rev and new_rev != old_rev)
    if not should_release:
        print(
            "No filen-rs revision change on main; not an SDK update release.",
            file=sys.stderr,
        )
    elif integration_tag_exists:
        print(
            f"Integration tag {integration_tag} already exists; skipping release.",
            file=sys.stderr,
        )
        should_release = False

    native_on_pypi = False
    if should_release and not native_tag_exists:
        native_on_pypi = pypi_has_version("filen-sdk-native", native_version)
    skip_native = bool(should_release and (native_tag_exists or native_on_pypi))

    if should_release:
        print(
            f"SDK update {old_rev[:12]} -> {new_rev[:12]} "
            f"(filen-sdk-rs {old_sdk_version} -> {new_sdk_version}); "
            f"will release {native_tag} and {integration_tag}"
            + (" (native already published)" if skip_native else ""),
            file=sys.stderr,
        )

    outputs = {
        "should_release": "true" if should_release else "false",
        "skip_native": "true" if skip_native else "false",
        "native_version": native_version,
        "integration_version": integration_version,
        "native_tag": native_tag,
        "integration_tag": integration_tag,
        "old_rev": old_rev,
        "new_rev": new_rev,
        "old_sdk_version": old_sdk_version,
        "new_sdk_version": new_sdk_version,
        "previous_tag": previous_release_tag(old_commit) if should_release else "",
    }

    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as handle:
            for key, value in outputs.items():
                handle.write(f"{key}={value}\n")
    else:
        for key, value in outputs.items():
            print(f"{key}={value}")


if __name__ == "__main__":
    main()
