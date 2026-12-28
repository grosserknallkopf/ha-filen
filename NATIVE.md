# Native SDK bridge

The integration talks to Filen through the official `filen-rs` Rust SDK, wrapped
by the small UniFFI bridge in `native/` and published to PyPI as
`filen-sdk-native`. The integration pins an exact version in
`custom_components/filen/manifest.json`, so Home Assistant installs it when the
integration starts.

## Stable releases

- Native bridge: `filen-sdk-native==0.1.3`
- Integration: `0.2.3`, which pins that wheel in `manifest.json`

Publish the native wheel before the integration: Home Assistant installs the
pinned `filen-sdk-native` at startup, so the wheel must already be on PyPI.

1. Push the native tag first:

   ```bash
   git tag native-v0.1.3
   git push origin main native-v0.1.3
   ```

   The workflow builds and verifies the six glibc/musl wheels for x86_64,
   aarch64 and armv7, runs the bridge and facade compatibility tests, and only
   then publishes to PyPI. Confirm `0.1.3` exists on PyPI.
2. Publish the integration tag:

   ```bash
   git tag v0.2.3
   git push origin v0.2.3
   ```

   `v0.2.3` is the GitHub release HACS/Marketplace installs.
3. Install/update from HACS or the Marketplace, then restart Home Assistant.

## Automatic SDK updates

`.github/workflows/sdk-update.yaml` runs weekly (and on demand). It resolves the
current `FilenCloudDienste/filen-rs` default-branch commit, compares it with the
revision pinned in `native/Cargo.toml`, and, when it differs, updates both the
`filen-sdk-rs` and `filen-types` revisions and bumps the native and integration
patch versions (`scripts/bump_sdk_versions.py`). It then runs the compatibility
gate:

- `cargo test --lib` in `native/` (bridge)
- `maturin build` plus `native/verify_wheels.py` (wheel contents and API)
- the `aiofilen` facade tests against the freshly built wheel

Only if all of that passes does it open a pull request with the new revision and
the refreshed `Cargo.lock`. Merging is the review step.

After an SDK-update pull request is merged, `.github/workflows/auto-release.yaml`
detects the changed `filen-rs` revision on `main`. It runs the native release
workflow first, which repeats the compatibility checks and publishes the matching
`filen-sdk-native` wheel to PyPI. Only after that succeeds does it create the
`native-v<version>` tag and the `v<integration>` GitHub release. The release notes
state which SDK revision was updated and embed the release notes of the new
`filen-sdk-rs` version (taken from the upstream GitHub release, or generated from
the upstream commits between the old and new SDK tags when upstream has no
release entry).

Opening that pull request requires the repository setting **Allow GitHub Actions
to create and approve pull requests** (Settings → Actions → General → Workflow
permissions). Without it the workflow still pushes the tested `sdk-update/<sha>`
branch, but `gh pr create` is rejected by GitHub. Enable the setting or open the
pull request manually from the pushed branch.

## Test a wheel without PyPI

Release builds are also stored as GitHub Actions artifacts. On a Debian/glibc HA
Container:

```bash
pip install filen_sdk_native-0.1.3-*.whl
```

On Home Assistant OS (Alpine/musl), use the `*-musllinux_*.whl` matching the
architecture. A manual `pip install` inside the HA container does not persist
across Home Assistant OS updates; PyPI is the supported route.
