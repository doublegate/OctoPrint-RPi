# Phase 6: v1.16.0, code quality and structure

**Release:** v1.16.0 (minor; no user-visible behavior change)
**Goal:** a codebase that is safe to extend: break up the monoliths, raise test coverage on the
core protocol paths, and clear the lint debt, before the large features of phases 8–11 land on
it.
**Entry criteria:** v1.15.0 released.

## Sources

- **Original report**: [`original/report-as-written.md`](../../docs/reviews/agy-audit/original/report-as-written.md),
  Viewpoints 1 and 5, including the **17-module Flask Blueprint decomposition plan** for
  `web/__init__.py`.
- [`viewpoints/architecture.md`](../../docs/reviews/agy-audit/viewpoints/architecture.md): ARCH-02 to
  ARCH-10 (module map, import cycles, coverage per module, dead code, doc drift).
- [`viewpoints/quality.md`](../../docs/reviews/agy-audit/viewpoints/quality.md): QUAL-01 to QUAL-16
  (radon complexity and maintainability, ruff counts by rule, duplication, typing).
- [`evidence/architecture/`](../../docs/reviews/agy-audit/evidence/architecture/) (coverage,
  TODO inventory, `transwarp` diffs) and [`evidence/quality/`](../../docs/reviews/agy-audit/evidence/quality/)
  (`radon_*.json`, `ruff_*.json`, test durations).

## Rule for this phase

Pure refactoring: tests stay green after every step, and no behavior changes. Each split is its
own pull request. A behavior bug found along the way gets its own ticket.

## Sprint 6.1: decompose the web layer (ARCH-03, QUAL-02)

- [ ] **T-06.1-01** ARCH-03 + QUAL-02: split `web/__init__.py` (6,182 lines, maintainability index 0) into Flask
      Blueprints along the audit's 17-module plan; one Blueprint per pull request, leaves first.
      *Accept:* the 7 circular import cycles are gone; `web/__init__.py` holds only app setup.
- [ ] **T-06.1-02** ARCH-02: handlers call the service layer instead of doing synchronous MQTT
      I/O themselves (and the socket leak that came with it).
- [ ] **T-06.1-03** Split `static/ankersrv.js` (7,226 lines) into ES modules per tab, loaded
      without a build step (the v2.x UI rebuild replaces it later; keep this proportionate).
- [ ] **T-06.1-04** QUAL-08: one shared `fetch()` helper (error display was fixed in T-02.6-06).

## Sprint 6.2: complexity and duplication

- [ ] **T-06.2-01** QUAL-03: break up the cyclomatic-complexity hot spots (one function at
      CC 104, three at grade E), with characterization tests first.
- [ ] **T-06.2-02** QUAL-04: one shared SQLite store base for `PrintHistory` and
      `FilamentStore` (the duplication that let BUG-06 happen).
- [ ] **T-06.2-03** QUAL-05: one camera/ffmpeg snapshot module (the duplication behind the
      `api_key` URL exposure and the port divergence).

## Sprint 6.3: error handling, configuration code, logging

- [ ] **T-06.3-01** QUAL-06: no blanket exception swallowing; preserve exception chains.
- [ ] **T-06.3-02** QUAL-07: one typed environment-parsing helper (the bugs were fixed in
      T-02.4-04; this removes the duplicated code).
- [ ] **T-06.3-03** QUAL-09 (logging part): module loggers instead of the root logger; no
      `log.warn`.
- [ ] **T-06.3-04** QUAL-01: the unbound exception variable in the `ankerctl.py` login error
      handler, if T-02.5-09 has not already covered it.

## Sprint 6.4: tests and coverage (ARCH-05, QUAL-11)

- [ ] **T-06.4-01** ARCH-05: coverage for the core protocol and notification paths; turn the
      15 permanently skipped security stubs into real tests or delete them with a reason.
- [ ] **T-06.4-02** QUAL-11: remove tautological mock tests, repeated module reloads and sleeps.
- [ ] **T-06.4-03** Coverage floor enforced in CI (set from the measured value after this
      sprint).

## Sprint 6.5: hygiene

- [ ] **T-06.5-01** ARCH-06: name the magic `commandType` literals from the `.stf` spec; remove
      the dead generated `static/libflagship.js`.
- [ ] **T-06.5-02** ARCH-10, QUAL-13: dead functions, the embedded `unittest.TestCase`, file
      handle hygiene, mutable class defaults, unused variables.
- [ ] **T-06.5-03** ARCH-08, QUAL-15: untrack binary build artifacts and scratch files;
      out-of-order imports.
- [ ] **T-06.5-04** ARCH-07, ARCH-09, QUAL-14: one source of truth for environment variable
      docs (generated from code), stale working docs removed, version drift across manifests
      checked in CI, German comments translated.
- [ ] **T-06.5-05** QUAL-12: type annotations for public interfaces; `isinstance` instead of
      `type ==`.
- [ ] **T-06.5-06** QUAL-16: exclude generated `libflagship/` modules from lint, or fix the
      templates that produce `import *`.
- [ ] **T-06.5-07** QUAL-10 follow-up *(the v1.12.0/v1.13.0 condition is met since 2026-12-08;
      it stays in phase 6 because reformatting the whole tree would conflict with every open
      branch, `dev/v1.15` and the upstream PRs, and phase 6 rewrites `web/__init__.py` anyway.
      Baseline 2026-12-09: 600 findings, 86 unformatted files, down from 624 and 90)*: run `ruff format` and the safe `ruff --fix` across the
      fork, fix the remaining findings, and shrink `ruff-baseline.json` to empty. Regenerate
      upstream PR #132 from the result.

## Sprint 6.6: release v1.16.0

- [ ] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint).
