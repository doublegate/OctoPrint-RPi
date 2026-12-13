# Phase 12: v2.0.0, breaking changes, migration, release and deployment

**Release:** v2.0.0 (major), through release candidates `v2.0.0-rc.N`.
**Goal:** apply the breaking changes saved up during 1.x, give users a tested migration path,
and ship v2.0.0 to GitHub and to the Pi.
**Entry criteria:** v1.22.0 released; the breaking-change list frozen (T-11.4).

## Sources

- Every phase file in this folder (each lists the defaults it deferred to v2.0.0).
- [`traceability.md`](../traceability.md): nothing may be open against Train 1 except items
  explicitly moved to Train 2.
- **Original report**: [`original/report-as-written.md`](../../docs/reviews/agy-audit/original/report-as-written.md)
  (Appendix B, the audit's remediation roadmap; check nothing was missed).

## Sprint 12.1: breaking changes

- **T-12.1-01** Moved to [T-04.1-06](phase-04-v1.14.0-modernization.md): v1.14.0 requires
  Python 3.13+ (ADR 0007).
- **T-12.1-02** Covered by [T-04.1-06 and T-04.3-02](phase-04-v1.14.0-modernization.md)
  (Docker and CI on Debian 13 trixie only).
- [ ] **T-12.1-03** OPS-10: environment variables override the config file by default (the
      opt-in from T-02.4-03 becomes the default; the old behavior stays available as an opt-out
      for one major).
- [ ] **T-12.1-04** OPS-12: safe network-binding defaults in the Docker image, with an explicit
      opt-in for wider exposure.
- [ ] **T-12.1-05** Configuration schema version bump, with an automatic, backed-up migration
      on first start and a `ankerctl config migrate --dry-run`.
- [ ] **T-12.1-06** Remove options deprecated during 1.x (each listed with its replacement).
- [ ] **T-12.1-07** SEC-15 residual: an API key is required by default; without one, ankerctl
      generates and prints a key on first start instead of running unauthenticated. The
      migration guide covers setups that relied on no key.
      ([write-up](../../docs/reviews/agy-audit/sec-15-resolution.md))

## Sprint 12.2: migration guide and documentation

- [ ] **T-12.2-01** `docs/operations/upgrade-to-2.0.md`: what changed, what to check, how to
      roll back, for bare metal, Docker and the Home Assistant add-on.
- [ ] **T-12.2-02** Full documentation pass across both repositories; README, platform matrix
      and site refreshed.

## Sprint 12.3: release candidates on the Pi

- [ ] **T-12.3-01** `v2.0.0-rc.1` on the Pi (staging), 24-hour soak (shortened from one week by the maintainer, 2026-12-13); fix and repeat with
      `rc.N` until a candidate soaks cleanly.
- [ ] **T-12.3-02** Upgrade test from v1.22.0 on a copy of the Pi's real config and databases.

## Sprint 12.4: release v2.0.0

- [ ] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint),
      for a major release: headline release notes, upgrade guide linked, assets checksummed.
- [ ] Final deployment to the Pi, post-release verification, rollback path confirmed (the
      previous SD-card image or the v1.22.0 install).
