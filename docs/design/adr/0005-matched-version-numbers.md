# ADR 0005: This repository and the ankerctl fork share version numbers

**Status:** accepted · **Date:** 2026-11-28 · **Extended by:** [ADR 0009](0009-fork-versions-contain-upstream.md)

## Context

Releases change both the software (the ankerctl fork) and how it is deployed (this repository's
provisioning script, templates and docs). The fork is at v1.11.1; this repository is new.

## Decision

Both repositories carry the **same version number**, and each release is a matched pair. This
repository's first public release is **v1.12.0**, alongside the fork's v1.12.0.

## Consequences

- "Deploy v1.15.0" means one tag in each repository; the release ceremony tags and publishes
  both.
- A release that changes only one side still bumps both (the other side's notes say "no
  changes").
- Semantic versioning applies to the pair: anything breaking in either waits for a major release.
