# Phase 4: v1.14.0, modernization

**Release:** v1.14.0 (minor by number, but **breaking for Python**: requires 3.13+, see
[ADR 0007](../../docs/design/adr/0007-python-313-and-trixie-in-v1.14.md))
**Goal:** bring every dependency, tool and base image to its newest version, require Python
3.13+, and rebuild the Pi on trixie (Python 3.13) so it can run this release.
**Entry criteria:** v1.13.0 released.

## Sources

- **Measured baseline:** [`docs/design/modernization-baseline.md`](../../docs/design/modernization-baseline.md)
  (Python 3.11–3.14 install and test results, outdated packages, vendored front-end libraries,
  Actions pins, the Pi's environment).
- **Original report**: [`original/report-as-written.md`](../../docs/reviews/agy-audit/original/report-as-written.md)
  (SEC-15 dependency findings, OPS-15/21/22).
- **Security**: [`viewpoints/security.md`](../../docs/reviews/agy-audit/viewpoints/security.md)
  (SEC-15: advisories, pre-release Bootstrap, container hardening) and
  [`evidence/security/`](../../docs/reviews/agy-audit/evidence/security/) (`osv.txt`, `pip_audit.txt`).
- [`viewpoints/operations.md`](../../docs/reviews/agy-audit/viewpoints/operations.md): OPS-15 (Docker
  base mismatch, `.dockerignore`), OPS-21 (CI matrix, stale pins, Dependabot), OPS-22 (paho
  callback API v1, certificate pinning).
- [`viewpoints/architecture.md`](../../docs/reviews/agy-audit/viewpoints/architecture.md): ARCH-01
  (`transwarp` code generation broken, generated code edited by hand).
- [`viewpoints/quality.md`](../../docs/reviews/agy-audit/viewpoints/quality.md): QUAL-09 (paho warnings),
  QUAL-10 (linter configs).
- [`fork-survey`](../../docs/reviews/fork-survey/index.md): FORK-10 (upstream dependency and
  Actions bumps, Django1982 PRs #111, #112).

## Sprint 4.1: Python dependencies

- [x] **T-04.1-01** SEC-15 (dependency part) + FORK-10: upgrade every pinned package to its newest
      compatible release (baseline: click, paho-mqtt, platformdirs, pycryptodomex, setuptools,
      tqdm, Werkzeug, pip, pytest). Read the changelog for each; full suite green.
      Done: every direct dependency is at its newest release on `dev/v1.14` (fork PRs #8, #9).
- [x] **T-04.1-02** OPS-22 + QUAL-09 + BUG-24 (paho part): migrate to paho-mqtt's callback API
      v2 everywhere; no deprecation warnings in the test run.
      Done: fork PR [#9](https://github.com/doublegate/ankermake-m5-protocol/pull/9) (paho-mqtt 2.2.0, callback API v2; the suite runs with `-W error`).
- [x] **T-04.1-03** ARCH-01: pin `transwarp` to a released version (0.12.0 today, 1.0.2 latest),
      fix the code-generation pipeline, regenerate `libflagship` and confirm the output matches
      the committed files, or reconcile the hand edits into the templates.
      Done: fork PR [#11](https://github.com/doublegate/ankermake-m5-protocol/pull/11) pins 0.12.0 (the submodule's commit) in `requirements-codegen.txt`; regenerated output matches the committed files. Moving to 1.x is left for a later sprint.
- [x] **T-04.1-04** Replace or vendor-pin unmaintained packages (`tinyec`, `crcmod`) after
      checking for maintained equivalents; keep the protocol test vectors byte-identical.
      Done: fork PR [#13](https://github.com/doublegate/ankermake-m5-protocol/pull/13): pycryptodomex ECC for the login ECDH, `binascii.crc_hqx` for the PPPP CRC-16; golden vectors recorded from tinyec and crcmod keep the output byte-identical.
- [x] **T-04.1-05** Add a lock file (`uv lock` or `pip-tools`) so CI, Docker and the Pi install
      the same versions.
      Done: fork PR [#14](https://github.com/doublegate/ankermake-m5-protocol/pull/14): `requirements.lock` (uv, universal) used by CI, Docker and release bundles; CI fails when it disagrees with `requirements.txt`. The Pi: OctoPrint-RPi's `ankerctl-install` task installs from the lock whenever the checked-out release has one (older releases fall back to `requirements.txt`).

- [x] **T-04.1-06** Require **Python 3.13+** (drop 3.10, 3.11 and 3.12; maintainer decision
      2026-12-06, ADR 0007): `requires-python`, the runtime check, CI, release bundles, Docker,
      docs and upgrade notes. Fork PR
      [#8](https://github.com/doublegate/ankermake-m5-protocol/pull/8) (merged into `dev/v1.14`).

## Sprint 4.2: Python versions and CI

- [x] **T-04.2-01** OPS-21: the pinned pytest and dev tools match `requirements-dev.txt`, and stale
      pins are gone. (The CI matrix, 3.13/3.14/3.15, is part of T-04.1-06.)
      Done: fork PRs [#14](https://github.com/doublegate/ankermake-m5-protocol/pull/14) and [#15](https://github.com/doublegate/ankermake-m5-protocol/pull/15): tool pins come from `requirements-dev.txt`; no stale pins left.
- [x] **T-04.2-02** An **armv7** CI job (QEMU or an ARM runner) installs and tests on Python 3.13,
      the trixie target, so wheel gaps show up before the Pi rebuild.
      Done: fork PR [#15](https://github.com/doublegate/ankermake-m5-protocol/pull/15): armv7 job (QEMU, `python:3.13-slim-trixie`, wheels only from piwheels/PyPI, full suite); first run green in about 3 minutes.
- [x] **T-04.2-03** QUAL-10: one linter and formatter configuration (ruff), enforced in CI, with
      a recorded baseline so new code is clean.
      Done: fork PR [#15](https://github.com/doublegate/ankermake-m5-protocol/pull/15): ruff config in `pyproject.toml` and a ratchet (`scripts/ruff_ratchet.py`, 624 findings and 90 unformatted files recorded); the fork-wide reformat that empties the baseline is [T-06.5-07](phase-06-v1.16.0-code-quality.md), after the v1.12/v1.13 merge. No conflicting linter configuration remains (`.editorconfig` sets only a final newline).
- [x] **T-04.2-04** Pin every GitHub Action to a commit SHA (with the version in a comment);
      Dependabot for `pip`, `github-actions` and `docker`.
      Done: fork PR [#15](https://github.com/doublegate/ankermake-m5-protocol/pull/15): every action pinned to a commit SHA; Dependabot also for Docker.

## Sprint 4.3: front end and containers

- [x] **T-04.3-01** SEC-15 (front-end part): Bootstrap 5.3.0-alpha3 → current 5.3.x stable,
      Bootstrap Icons → current, Chart.js → current 4.x; identify and pin versions of `jmuxer`
      and `cash`; record checksums in a vendor manifest.
      Done: fork PR [#16](https://github.com/doublegate/ankermake-m5-protocol/pull/16): Bootstrap 5.3.9, Bootstrap Icons 1.13.2, Chart.js 4.6.3, cash-dom 8.1.5, JMuxer 2.1.4; `static/vendor/MANIFEST.json` with registry integrity and per-file checksums, enforced by a test.
- [x] **T-04.3-02** OPS-15: `.dockerignore`, non-root user, config mount ownership. (Build and
      runtime on the same Debian 13 base, `python:3.13-trixie` / `-slim-trixie`, is part of
      T-04.1-06.)
      Done: fork PR [#17](https://github.com/doublegate/ankermake-m5-protocol/pull/17): `.dockerignore` allowlist, config volume ownership fixed in the entrypoint (with DAC_READ_SEARCH), compose builds the local image and runs with no-new-privileges. Only the entrypoint holds capabilities (DAC_READ_SEARCH, CHOWN, SETUID, SETGID) to fix volume ownership; it then drops to the non-root `ankerctl` user (UID 1000) through gosu, and ankerctl runs with no effective capabilities (`CapEff 0`, verified).
- [x] **T-04.3-03** SEC-15 (container part): image hardening and a vulnerability scan in CI.
      Done: fork PR [#17](https://github.com/doublegate/ankermake-m5-protocol/pull/17): digest-pinned bases, Debian security updates, a clean venv without pip/setuptools; Trivy in CI fails on fixable HIGH/CRITICAL (0 at merge).

## Sprint 4.4: rebuild the Pi on trixie (OctoPrint-RPi)

Moved forward from phase 7 (ADR 0007): v1.14.0 needs Python 3.13, which bookworm does not have.

- [x] **T-04.4-01** Make `deploy/provision_ankerctl_host.py` trixie-ready: package names, Caddy
      repository, Python 3.13 venv, systemd and journald settings. Test with `--dry-run` in a
      trixie container.
      Done: [#6](https://github.com/doublegate/OctoPrint-RPi/pull/6).
- [x] **T-04.4-02** Check piwheels coverage for the locked dependency set on trixie/armv7
      (`pycryptodomex`, `MarkupSafe` and the rest); measure any source builds.
      Done: every package resolves to a `cp313` `linux_armv7l` wheel from piwheels or PyPI (compiled: `crcmod`, `MarkupSafe`, `pycryptodomex`); no source builds on 32-bit. On 64-bit, `tinyec` and `crcmod` are source-only, hence the 32-bit image in the runbook.
- [x] **T-04.4-03** Write the rebuild runbook (`docs/operations/rebuild-on-trixie.md`): new SD
      card, provisioning, restore from the phase 3 export, verification, rollback by swapping
      the old card back.
      Done: [`docs/operations/rebuild-on-trixie.md`](../../docs/operations/rebuild-on-trixie.md), with [`state-transplant.md`](../../docs/operations/state-transplant.md) for secrets and data.
- [x] **T-04.4-04** Rebuild on a **new SD card** with Raspberry Pi OS trixie: provision with
      the untagged v1.14.0 pre-release from the fork's `main` (by then `dev/v1.14` has merged;
      v1.13.0 is not tested or supported on Python 3.13, and v1.14.0 is tagged only in sprint
      4.5), restore from the phase 3 export, verify (web UI, OrcaSlicer upload, camera, MQTT,
      Tailscale, Caddy). Keep the bookworm card as an instant rollback. T-04.4-01 covers
      provisioning from an untagged commit. (Was T-07.4-02.)
      Done 2026-12-06: Raspberry Pi OS Lite 32-bit trixie (Python 3.13.5) on a new card,
      provisioned from the fork's `main`, state restored with `pi_state_transplant.py`; every
      runbook check without the printer passes (Tailscale kept its node and IP). The v1.14.0
      pre-release goes on this card once `dev/v1.14` merges; the printer checks (upload,
      camera, MQTT) run with the first print of the soak. Runbook fixes from the run are in
      the doc.
- [x] **T-04.4-05** *(Started 2026-12-08 23:10 with v1.14.0-rc.1: staged checks passed, see the CHANGELOG; printer checks with the first print.)* One-week soak on trixie before the release sprint; record CPU, memory,
      temperature and disk use. The soak covers the OS move and v1.14.0's Python and dependency
      changes together; a regression is narrowed down by comparing with the bookworm card
      (v1.13.x) and with earlier `main` builds on the trixie card. (Was T-07.4-03.)
      *Print day 2026-12-11:* camera, snapshot, light, 20 and 50 MiB uploads, upload and print,
      history and timelapse pass; no ankerctl errors. Up 2 days 17 hours with 0 restarts, then
      a planned reboot to move the Pi to Ethernet (the soak clock restarted at 16:32). Found: the
      firewall task's PPPP rule ([#23](https://github.com/doublegate/OctoPrint-RPi/pull/23)), and
      the Pi's Wi-Fi congested by the camera stream (see
      [troubleshooting](../../docs/operations/troubleshooting.md)).
      *Cut short 2026-12-11 by the maintainer:* v1.14.0 was released after the print day, and
      the Pi moves on to v1.15.0. The full one-week soak is
      [T-07.4-04](phase-07-v1.17.0-operations.md), with a later release.

## Sprint 4.5: release v1.14.0

- [x] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint),
      with the staging run on the rebuilt trixie Pi; upgrade notes state the Python 3.13 floor.
      Done 2026-12-11: [ankerctl v1.14.0](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.14.0)
      (fork #42, #43; Latest, Docker `latest` and the add-on's stable version moved), staged as
      rc.1 from 2026-12-08 with the print day on 2026-12-11, installed on the Pi at 18:28.
      Upstream has no 1.14.0, so ADR 0009 has nothing to carry. Cut before the soak's full week
      at the maintainer's call; the soak was cut short (T-04.4-05) and the full week moved
      to T-07.4-04.
- [x] Publish the SEC-15 write-up: [SEC-15 resolution](../../docs/reviews/agy-audit/sec-15-resolution.md)
      (2026-12-09); residuals tracked as T-07.3-05, T-07.3-06 and T-12.1-07.
