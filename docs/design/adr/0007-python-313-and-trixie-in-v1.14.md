# ADR 0007: Require Python 3.13 in v1.14.0 and rebuild the Pi on trixie then

**Status:** accepted · **Date:** 2026-12-06 · **Supersedes:** the timing in
[ADR 0003](0003-rebuild-pi-on-trixie.md)

## Context

The roadmap dropped Python 3.10 and 3.11 in v2.0.0 and rebuilt the Pi on Raspberry Pi OS
trixie in v1.17.0 ([ADR 0003](0003-rebuild-pi-on-trixie.md)). The maintainer decided to
migrate the fork to Python 3.13+ now, in the modernization release v1.14.0, and drop every
older Python and the dependencies held back for it (platformdirs 4.13+ already needs 3.11,
the Docker build stage still ran on Debian 11). 3.13 rather than 3.11 or 3.12: it is Debian 13
(trixie)'s system Python, so the Pi, the Docker image and the oldest supported interpreter are
one line, and the project tests a short, current matrix (3.13 to 3.15) instead of four or five
minor versions.

The Pi runs bookworm with Python 3.11.2, so it cannot run v1.14.0 as it is. Three ways were
considered:

1. rebuild the Pi on trixie (Debian 13, Python 3.13) in v1.14.0;
2. keep bookworm and give ankerctl a uv-managed Python 3.13;
3. keep the Pi on v1.13.x until the v1.17.0 rebuild.

Option 2 runs a second interpreter on an OS release whose piwheels builds target its own
Python (3.11 on bookworm): piwheels' cp313 armv7 wheels are built on trixie, against its newer
glibc and libraries, so on bookworm they may not load and packages fall back to source builds
on the Pi 3B. Option 3 leaves the reference deployment three
releases behind and gives v1.14.0 to v1.16.0 no staging run on the hardware they target.

## Decision

- ankerctl **v1.14.0 requires Python 3.13 or newer**. CI tests 3.13, 3.14 and 3.15; Docker
  builds and runs on `python:3.13-trixie` / `python:3.13-slim-trixie` (Debian 13). v1.12.0 and v1.13.0 still support 3.10+.
- The **Pi is rebuilt on a fresh trixie install in v1.14.0** (sprint 4.4), with the
  provisioning script, on a new SD card; the bookworm card stays as an instant rollback. ADR
  0003's method is unchanged; only its timing moves from v1.17.0 to v1.14.0.
- Until v1.13.0 is tagged, v1.14.0 work merges into the fork's `dev/v1.14` integration branch,
  not `main`: v1.12.0 and v1.13.0 are released from `main` and must keep Python 3.10+.

## Consequences

- v1.14.0 is a minor version that drops Python versions: a deliberate departure from SemVer,
  stated plainly in its upgrade notes and changelog. Users on older distributions install
  Python 3.13 with uv or pyenv, or use the Docker image.
- Phase 4 carries the Pi rebuild and a one-week soak (T-04.4-04, T-04.4-05, formerly
  T-07.4-02/03); phase 7 keeps folding operations changes into the provisioning script.
- v2.0.0 no longer drops Python versions (T-12.1-01 moved to T-04.1-06).
- The rebuild needs the user for the SD card swap and about an hour of downtime.
