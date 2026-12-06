# ADR 0003: Rebuild the Pi on Raspberry Pi OS trixie

**Status:** accepted · **Date:** 2026-11-28 · **Timing superseded by:**
[ADR 0007](0007-python-313-and-trixie-in-v1.14.md) (the rebuild moves to v1.14.0)

## Context

v2.0.0 drops Python 3.10 and 3.11. The Pi runs Raspbian bookworm with Python 3.11.2, so it
cannot run v2.0.0 as it is. Alternatives: rebuild on Raspberry Pi OS trixie (Debian 13, Python
3.13); keep bookworm and run a uv-managed Python 3.13 alongside the system one; or keep 3.11
support until v3.0.0. Raspberry Pi recommends a fresh image over an in-place bookworm → trixie
upgrade. piwheels' prebuilt packages target the system Python.

## Decision

Rebuild on a **fresh trixie install** with the provisioning script in **v1.17.0**, well before
the v2.0.0 release candidates. Use a new SD card and keep the bookworm card as an instant
rollback.

## Consequences

- v1.14.0 makes the provisioning script trixie-ready and adds an armv7 Python 3.13 CI job to
  catch missing wheels early.
- The rebuild doubles as a full test of the provisioning script and of restore-from-export
  (v1.13.0).
- About an hour of downtime and an SD card; no in-place upgrade risk.
