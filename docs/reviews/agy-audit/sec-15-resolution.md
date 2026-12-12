# SEC-15: resolution

[SEC-15](report.md#sec-15-dependency-cves-pre-release-bootstrap-alpha-and-container-hardening-gaps)
(Medium) found three kinds of supply-chain and packaging weakness in ankerctl 1.11.x: dependency
pins that allowed known-vulnerable versions, a pre-release Bootstrap with source maps, and
container gaps. ankerctl 1.14.0 resolves what can be resolved without breaking existing setups,
and 1.17.0 resolves the three residuals it left (hash-verified installs, a non-root container, a
pinned add-on base). What remains changes defaults and waits for v2.0.0.

Checked against the
[v1.14.0-rc.1](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.14.0-rc.1)
tree, 2026-12-09.

## 1. Python dependencies

| Finding | Resolution in 1.14.0 |
|---|---|
| `setuptools==84.0.0`, affected by GHSA-xmj3-9gf7-h52w | `setuptools==84.2.1` |
| Transitive `certifi` (PYSEC-2026-4320) and `idna` (CVE-2026-45409) unpinned, so a fresh install could take a vulnerable version | `requirements.lock` pins every runtime package, transitive ones included: `certifi==2026.11.20`, `idna==3.21`. CI, the Docker image and the release bundles install from it, and CI fails when it drifts from `requirements.txt` |
| No process to keep them current | Dependabot for pip, GitHub Actions and Docker base images; `make lock` regenerates the lock |

The Docker image is also scanned by Trivy in CI, which fails on any fixable HIGH or CRITICAL
vulnerability, including Python packages.

## 2. Front-end libraries

| Finding | Resolution in 1.14.0 |
|---|---|
| Bootstrap `5.3.0-alpha3`, a 2023 pre-release (CVE-2024-6485 noted) | Bootstrap 5.3.9, stable, and Bootstrap Icons 1.13.2 |
| `.map` source maps shipped from `static/vendor/` | None left in `static/vendor/` |
| `cash.min.js` and `jmuxer.min.js` without version headers | Identified by checksum (cash-dom 8.1.4, JMuxer 2.0.5) and upgraded to 8.1.5 and 2.1.4. `static/vendor/MANIFEST.json` records every package's npm tarball, registry integrity value, licence and the sha256 of each committed file, and `tests/test_vendor_manifest.py` enforces it |
| `chart.js@4.4.4` | Chart.js 4.6.3 |

## 3. Container and Home Assistant add-on

| Finding | Resolution in 1.14.0 |
|---|---|
| EOL Debian 11 build stage, unpinned runtime base | Both stages are `python:3.13` on Debian 13 (trixie), pinned by digest; Debian security updates are applied during the build |
| pip and setuptools in the runtime image | The runtime installs `requirements.lock` into a virtualenv and ships neither |
| Container starts as root | Still starts as root, and the entrypoint gives the config volume to the `ankerctl` user, then drops to it with `gosu` before ankerctl runs. The compose files add `no-new-privileges` and drop all capabilities except `DAC_READ_SEARCH`, `CHOWN`, `SETUID` and `SETGID`. Residual, see below |
| `docker-compose.yaml` named a mistyped upstream image | Both compose files build `ankerctl:local` from the checkout |
| Add-on pulled upstream's mutable `:latest` image, missing this fork's fixes | The add-on image is `ghcr.io/doublegate/ankermake-m5-protocol-ha`. The release workflow builds it from the same release's versioned base image, and a pre-release never changes the stable add-on version |
| Default bind `0.0.0.0` with host networking and no API key | Unchanged for compatibility. Residual, see below |

A `.dockerignore` allowlist also keeps everything but the copied sources, including a local `.env`
with secrets, out of the build context.

## Residuals resolved in 1.17.0

| Residual left by 1.14.0 | Resolution in 1.17.0 | Ticket |
|---|---|---|
| The lock has no hashes, so installs are not hash-verified | `requirements.lock` carries the sha256 of every PyPI file and of the piwheels wheels an armv7 CPython 3.13 installs (piwheels builds its own, so their hashes differ from PyPI's); CI, the release workflow, the armv7 job and the Docker build install with `--require-hashes`, and `make lock-check` fails CI on a stale lock. The Pi's install task does the same, wheels only, piwheels first ([provisioning script](../../infrastructure/provisioning.md)) ([fork #93](https://github.com/doublegate/ankermake-m5-protocol/pull/93)) | T-07.3-05 |
| The container starts as root before dropping privileges | The image starts as `ankerctl` (`USER ankerctl`), and the compose files drop every capability. Root is a fallback for a volume owned by another UID: the entrypoint changes ownership only of entries ankerctl does not own, then drops privileges; started non-root on such a volume it stops with the two ways out. Migration in the fork's `documentation/install-from-docker.md` ([fork #91](https://github.com/doublegate/ankermake-m5-protocol/pull/91)) | T-07.3-06 |
| The add-on Dockerfile's default `BUILD_FROM` is `:latest` (releases pass a versioned one) | `BUILD_FROM` defaults to the versioned image (`ghcr.io/doublegate/ankermake-m5-protocol:<version>`), bumped with the project version and enforced by a test; the app also lost `full_access` and runs without privileged capabilities ([fork #91](https://github.com/doublegate/ankermake-m5-protocol/pull/91)) | T-07.3-05, T-07.3-03 |

## Residual risk, tracked

| Residual | Why not yet | Ticket |
|---|---|---|
| The image binds `0.0.0.0` by default | A behaviour change for existing users. Since 1.17.0 ankerctl logs a warning at startup when it listens beyond loopback without an API key ([fork #91](https://github.com/doublegate/ankermake-m5-protocol/pull/91)) | [T-12.1-04](https://github.com/doublegate/OctoPrint-RPi/blob/main/to-dos/v1/phase-12-v2.0.0-release.md) |
| Without an API key, authentication is off | Breaking for setups without a key | [T-12.1-07](https://github.com/doublegate/OctoPrint-RPi/blob/main/to-dos/v1/phase-12-v2.0.0-release.md) |

The reference deployment is not exposed to these defaults: it runs ankerctl on loopback behind
Caddy with an API key, from a checkout, not the container ([infrastructure](../../infrastructure/index.md)).

## Where it was done

- Fork PRs [#8](https://github.com/doublegate/ankermake-m5-protocol/pull/8),
  [#13](https://github.com/doublegate/ankermake-m5-protocol/pull/13),
  [#14](https://github.com/doublegate/ankermake-m5-protocol/pull/14),
  [#15](https://github.com/doublegate/ankermake-m5-protocol/pull/15),
  [#16](https://github.com/doublegate/ankermake-m5-protocol/pull/16) and
  [#17](https://github.com/doublegate/ankermake-m5-protocol/pull/17) (phase 4, sprints 4.1 to 4.3),
  and [#37](https://github.com/doublegate/ankermake-m5-protocol/pull/37) (pre-release handling of
  the add-on manifest).
- Fork PRs [#91](https://github.com/doublegate/ankermake-m5-protocol/pull/91) and [#93](https://github.com/doublegate/ankermake-m5-protocol/pull/93) (phase 7, sprint 7.3), and the Pi's
  install task in this repository (sprint 7.4).
- Plan: [phase 4](https://github.com/doublegate/OctoPrint-RPi/blob/main/to-dos/v1/phase-04-v1.14.0-modernization.md),
  tickets T-04.1-01, T-04.3-01 and T-04.3-03;
  [phase 7](https://github.com/doublegate/OctoPrint-RPi/blob/main/to-dos/v1/phase-07-v1.17.0-operations.md),
  tickets T-07.3-03, T-07.3-05, T-07.3-06 and T-07.4-01.
