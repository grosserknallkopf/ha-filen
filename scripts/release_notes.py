#!/usr/bin/env python3
"""Generate GitHub release notes for an automated filen-rs SDK update.

The body first states that the bundled SDK was updated, then embeds the
upstream release notes for the new ``filen-sdk-rs`` version. Upstream
publishes releases rarely, so if there is no GitHub release for the matching
tag the notes are built from the upstream commits between the old and new
SDK tags (falling back to the old/new revisions).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

UPSTREAM_REPO = "FilenCloudDienste/filen-rs"
RELEASE_COMMIT = re.compile(r"^chore(?:\([^)]*\))?:\s*release\b", re.IGNORECASE)


def github_get(path: str):
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    attempts = [token, None] if token else [None]
    for token_value in attempts:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "ha-filen-release-bot",
        }
        if token_value:
            headers["Authorization"] = f"Bearer {token_value}"
        request = urllib.request.Request(
            f"https://api.github.com{path}", headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            if token_value and error.code in (401, 403):
                continue
            print(
                f"warning: GitHub API request {path} failed with HTTP {error.code}",
                file=sys.stderr,
            )
            return None
        except OSError as error:
            print(
                f"warning: GitHub API request {path} failed: {error}",
                file=sys.stderr,
            )
            return None
    return None


def format_commit(commit: dict) -> str:
    sha = str(commit.get("sha", ""))[:12]
    html_url = (
        commit.get("html_url")
        or f"https://github.com/{UPSTREAM_REPO}/commit/{sha}"
    )
    message = str((commit.get("commit") or {}).get("message") or "").strip()
    lines = message.splitlines()
    subject = lines[0].strip() if lines else sha
    body = "\n".join(lines[1:]).strip()
    entry = f"- **{subject}** ([`{sha}`]({html_url}))"
    if body:
        indented = "\n".join(
            f"  {line}" if line.strip() else "" for line in body.splitlines()
        )
        entry += f"\n\n{indented}"
    return entry


def release_notes_from_release(version: str) -> tuple[str, str] | None:
    if not version:
        return None
    tags = [
        f"filen-sdk-rs@{version}",
        f"filen-js@{version}",
        f"filen-sdk-rs-v{version}",
        f"v{version}",
        version,
    ]
    for tag in dict.fromkeys(tags):
        encoded = urllib.parse.quote(tag, safe="")
        release = github_get(f"/repos/{UPSTREAM_REPO}/releases/tags/{encoded}")
        if isinstance(release, dict):
            body = str(release.get("body") or "").strip()
            if body:
                return body, f"release {tag}"
    return None


def release_notes_from_compare(base: str, head: str) -> tuple[str, str] | None:
    if not base or not head or base == head:
        return None
    encoded_base = urllib.parse.quote(base, safe="")
    encoded_head = urllib.parse.quote(head, safe="")
    comparison = github_get(
        f"/repos/{UPSTREAM_REPO}/compare/{encoded_base}...{encoded_head}"
    )
    if not isinstance(comparison, dict):
        return None
    commits = [c for c in (comparison.get("commits") or []) if isinstance(c, dict)]
    meaningful = []
    for commit in commits:
        message = str((commit.get("commit") or {}).get("message") or "").strip()
        subject = message.splitlines()[0] if message else ""
        if RELEASE_COMMIT.match(subject):
            continue
        meaningful.append(commit)
    if not meaningful:
        return None
    body = "\n\n".join(format_commit(commit) for commit in meaningful)
    return body, f"compare {base}...{head}"


def fetch_sdk_notes(
    old_version: str, new_version: str, old_rev: str, new_rev: str
) -> tuple[str, str]:
    from_release = release_notes_from_release(new_version)
    if from_release:
        return from_release

    pairs: list[tuple[str, str]] = []
    if old_version and new_version and old_version != new_version:
        pairs.extend(
            [
                (f"filen-js@{old_version}", f"filen-js@{new_version}"),
                (f"filen-sdk-rs@{old_version}", f"filen-sdk-rs@{new_version}"),
                (f"v{old_version}", f"v{new_version}"),
            ]
        )
    if old_rev and new_rev and old_rev != new_rev:
        pairs.append((old_rev, new_rev))

    for base, head in pairs:
        from_compare = release_notes_from_compare(base, head)
        if from_compare:
            return from_compare

    version_label = (
        f"`filen-sdk-rs` {new_version}" if new_version else "this SDK revision"
    )
    return (
        f"Upstream did not publish detailed release notes for {version_label}.",
        "fallback",
    )


def build_release_notes(args: argparse.Namespace, sdk_notes: str) -> str:
    if (
        args.old_sdk_version
        and args.new_sdk_version
        and args.old_sdk_version != args.new_sdk_version
    ):
        update_text = (
            "updates the bundled Filen Rust SDK from "
            f"`filen-sdk-rs` `{args.old_sdk_version}` to "
            f"`filen-sdk-rs` `{args.new_sdk_version}` "
            f"(`filen-rs@{args.new_rev[:12]}`)."
        )
    elif args.new_sdk_version:
        update_text = (
            "updates the bundled Filen Rust SDK to "
            f"`filen-sdk-rs` `{args.new_sdk_version}` "
            f"(`filen-rs@{args.new_rev[:12]}`)."
        )
    else:
        update_text = (
            "updates the bundled Filen Rust SDK to "
            f"`filen-rs@{args.new_rev[:12]}`."
        )

    heading = (
        f"### Filen SDK {args.new_sdk_version} release notes"
        if args.new_sdk_version
        else "### Filen SDK release notes"
    )
    upgrade = (
        "### Upgrade\n\n"
        "Update the integration through the Home Assistant Marketplace or HACS "
        "and restart Home Assistant. Manual installations should use:\n\n"
        "```bash\n"
        f"pip install filen-sdk-native=={args.native_version}\n"
        "```\n"
    )
    if args.previous_tag and args.previous_tag != args.integration_tag:
        upgrade += (
            f"\n**Full Changelog**: https://github.com/{args.repository}"
            f"/compare/{args.previous_tag}...{args.integration_tag}\n"
        )

    return (
        f"## SDK update\n\n"
        f"Release `{args.integration_tag}` {update_text} "
        f"It ships the matching native bridge `filen-sdk-native=={args.native_version}`; "
        f"Home Assistant installs it from PyPI automatically.\n\n"
        f"{heading}\n\n"
        f"{sdk_notes.strip()}\n\n"
        f"{upgrade}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old-rev", default="")
    parser.add_argument("--new-rev", required=True)
    parser.add_argument("--old-sdk-version", default="")
    parser.add_argument("--new-sdk-version", default="")
    parser.add_argument("--native-version", required=True)
    parser.add_argument("--integration-version", required=True)
    parser.add_argument("--previous-tag", default="")
    parser.add_argument(
        "--repository",
        default=os.environ.get("GITHUB_REPOSITORY", "grosserknallkopf/ha-filen"),
    )
    parser.add_argument("--output", help="write notes to this file instead of stdout")
    args = parser.parse_args()
    args.integration_tag = f"v{args.integration_version}"

    sdk_notes, source = fetch_sdk_notes(
        args.old_sdk_version,
        args.new_sdk_version,
        args.old_rev,
        args.new_rev,
    )
    print(f"Embedding SDK release notes from {source}", file=sys.stderr)
    notes = build_release_notes(args, sdk_notes)

    if args.output:
        Path(args.output).write_text(notes, encoding="utf-8")
    else:
        sys.stdout.write(notes)


if __name__ == "__main__":
    main()
