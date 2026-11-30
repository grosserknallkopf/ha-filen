#!/usr/bin/env python3
"""Pin a filen-rs revision and bump the native + integration versions.

Used by ``.github/workflows/sdk-update.yaml`` after an upstream SDK change has
been detected. Keeping the mechanically boring edits here (instead of in shell
``sed``/``jq``) makes them reviewable and testable.

The native bridge and the integration both get a patch bump: the wheel must be
published under a new version (PyPI rejects a reused one) and HACS/Marketplace
only offer a new integration version. Everything else keeps its layout.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent
NATIVE_CARGO = ROOT / "native" / "Cargo.toml"
NATIVE_PYPROJECT = ROOT / "native" / "pyproject.toml"
AIOFILEN_PYPROJECT = ROOT / "aiofilen" / "pyproject.toml"
MANIFEST = ROOT / "custom_components" / "filen" / "manifest.json"
README = ROOT / "README.md"
NATIVE_DOC = ROOT / "NATIVE.md"

SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
GIT_REV = re.compile(r'rev = "[0-9a-f]{40}"')


def bump_patch(version: str) -> str:
    match = SEMVER.fullmatch(version)
    if match is None:
        raise SystemExit(
            f"expected a plain x.y.z version, got {version!r}; "
            "bump pre-release versions by hand first"
        )
    major, minor, patch = (int(part) for part in match.groups())
    return f"{major}.{minor}.{patch + 1}"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def replace_in(path: Path, old: str, new: str) -> None:
    """Replace ``old`` with ``new`` if the file contains it."""
    if not path.exists():
        return
    text = _read(path)
    if old in text:
        _write(path, text.replace(old, new))


def update_rev(rev: str) -> None:
    text = _read(NATIVE_CARGO)
    if not GIT_REV.search(text):
        raise SystemExit(f"no pinned 40-character rev found in {NATIVE_CARGO}")
    _write(NATIVE_CARGO, GIT_REV.sub(f'rev = "{rev}"', text))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rev", help="new filen-rs commit to pin")
    args = parser.parse_args()

    if args.rev:
        if re.fullmatch(r"[0-9a-f]{40}", args.rev) is None:
            raise SystemExit("--rev must be a full 40-character commit hash")
        update_rev(args.rev)

    pyproject = _read(NATIVE_PYPROJECT)
    native_match = re.search(r'^version = "([^"]+)"', pyproject, re.MULTILINE)
    if native_match is None:
        raise SystemExit(f"no version in {NATIVE_PYPROJECT}")
    old_native = native_match.group(1)
    new_native = bump_patch(old_native)
    _write(
        NATIVE_PYPROJECT,
        pyproject.replace(
            f'version = "{old_native}"', f'version = "{new_native}"', 1
        ),
    )

    cargo = _read(NATIVE_CARGO)
    # The first `version =` is the crate's own; later ones belong to dependencies.
    cargo, count = re.subn(
        r'^version = "[^"]+"',
        f'version = "{new_native}"',
        cargo,
        count=1,
        flags=re.MULTILINE,
    )
    if count != 1:
        raise SystemExit(f"could not bump the crate version in {NATIVE_CARGO}")
    _write(NATIVE_CARGO, cargo)

    aiofilen = _read(AIOFILEN_PYPROJECT)
    updated = aiofilen.replace(
        f"filen-sdk-native=={old_native}", f"filen-sdk-native=={new_native}"
    )
    if updated == aiofilen:
        raise SystemExit("the aiofilen pin did not mention the old native version")
    _write(AIOFILEN_PYPROJECT, updated)

    manifest = json.loads(_read(MANIFEST))
    old_integration = manifest["version"]
    new_integration = bump_patch(old_integration)
    manifest["requirements"] = [
        f"filen-sdk-native=={new_native}"
        if requirement.startswith("filen-sdk-native==")
        else requirement
        for requirement in manifest["requirements"]
    ]
    manifest["version"] = new_integration
    _write(MANIFEST, json.dumps(manifest, indent=2) + "\n")

    # Keep the copy-paste pins and release examples in the docs current.
    replace_in(README, f"filen-sdk-native=={old_native}", f"filen-sdk-native=={new_native}")
    replace_in(
        NATIVE_DOC,
        f"filen-sdk-native=={old_native}",
        f"filen-sdk-native=={new_native}",
    )
    replace_in(
        NATIVE_DOC,
        f"filen_sdk_native-{old_native}-",
        f"filen_sdk_native-{new_native}-",
    )
    replace_in(NATIVE_DOC, old_native, new_native)
    replace_in(NATIVE_DOC, old_integration, new_integration)

    print(
        json.dumps(
            {
                "native_version": new_native,
                "integration_version": new_integration,
            }
        )
    )


if __name__ == "__main__":
    main()
