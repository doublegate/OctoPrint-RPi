# Roadmap: ankerctl on the Raspberry Pi, v1.11.1 → v2.0.0 → v3.0.0

This folder is the plan of record for two repositories developed together:

- **ankerctl fork**: [`doublegate/ankermake-m5-protocol`](https://github.com/doublegate/ankermake-m5-protocol),
  the printer software (Python/Flask web UI plus the `libflagship` protocol library). It starts
  at **v1.11.1**.
- **OctoPrint-RPi** (this repository): deployment, operations and documentation for running
  that software on a Raspberry Pi 3B behind Caddy and Tailscale.

Each release is a matched pair: both repositories carry the same version number. A release
ships when its phase's exit criteria are met, not on a date.

## Why this work exists

1. **Keep running on the Pi 3B**, and make it robust there: the audit found three critical
   defects that can lose data or crash the service on a 1 GB board.
2. **Get off the AnkerMake cloud.** Anker has stopped making 3D printers, so the cloud may not
   last. Back up what it issued, then run the printer against a local MQTT broker.
3. **Extend everything for OctoPrint**: ankerctl answers OctoPrint's API, and OctoPrint itself
   drives the M5 through a connector plugin.
4. **Control and monitor from the desktop** through native apps that talk to the Pi.
5. **Modernize**: current Python, dependencies, front-end libraries and OS, then a complete
   UI/UX overhaul as the centerpiece of v3.0.0.

## Release trains

### Train 1: v1.11.1 → v2.0.0

| Phase | Release | Theme | Plan |
|---|---|---|---|
| 1 | v1.11.2 | Critical fixes (data loss, OOM, packet stealing) | [phase-01](v1/phase-01-v1.11.2-critical-fixes.md) |
| 2 | v1.12.0 | Security and correctness, cheap fork adoptions | [phase-02](v1/phase-02-v1.12.0-security-correctness.md) |
| 3 | v1.13.0 | Cloud-independence safety net | [phase-03](v1/phase-03-v1.13.0-cloud-safety-net.md) |
| 4 | v1.14.0 | Modernization, Python 3.13+, Pi rebuild on trixie | [phase-04](v1/phase-04-v1.14.0-modernization.md) |
| 5 | v1.15.0 | Performance | [phase-05](v1/phase-05-v1.15.0-performance.md) |
| 6 | v1.16.0 | Code quality and structure | [phase-06](v1/phase-06-v1.16.0-code-quality.md) |
| 7 | v1.17.0 | Operations and deployment | [phase-07](v1/phase-07-v1.17.0-operations.md) |
| 8 | v1.18.0 | Local MQTT broker (full cloud independence) | [phase-08](v1/phase-08-v1.18.0-local-mqtt-broker.md) |
| 9 | v1.19.0 | OctoPrint integration, part A: ankerctl's OctoPrint-compatible API | [phase-09](v1/phase-09-v1.19.0-octoprint-api.md) |
| 9b | v1.20.0 | OctoPrint integration, part B: an OctoPrint 2.0 connector plugin for the M5 | [phase-09b](v1/phase-09b-v1.20.0-octoprint-connector.md) |
| 10 | v1.21.0 | Desktop apps (macOS menu bar, Linux tray) | [phase-10](v1/phase-10-v1.21.0-desktop-apps.md) |
| 11 | v1.22.0 | PPPP Wi-Fi signal and ranked features | [phase-11](v1/phase-11-v1.22.0-wifi-and-features.md) |
| 12 | v2.0.0 | Breaking changes, migration, release and deployment | [phase-12](v1/phase-12-v2.0.0-release.md) |

### Train 2: v2.0.0 → v3.0.0

The content of this train is **provisional**. Each phase starts by confirming its scope against
the review findings and what Train 1 taught.

| Phase | Release | Theme | Plan |
|---|---|---|---|
| 13 | v2.1.0 | API-first backend (`/api/v2/`, OpenAPI, one event stream) | [phase-13](v2/phase-13-v2.1.0-api-first-backend.md) |
| 14 | v2.2.0 | UX research and design system | [phase-14](v2/phase-14-v2.2.0-ux-design-system.md) |
| 15 | v2.3.0 | Multi-printer camera wall | [phase-15](v2/phase-15-v2.3.0-camera-wall.md) |
| 16 | v2.4.0 | Browser-native external cameras (HLS/WebRTC) | [phase-16](v2/phase-16-v2.4.0-browser-cameras.md) |
| 17 | v2.5.0 | Full native desktop apps, plus Windows tray | [phase-17](v2/phase-17-v2.5.0-native-desktop-apps.md) |
| 18 | v2.6.0 | Native Home Assistant integration (Marketplace) | [phase-18](v2/phase-18-v2.6.0-home-assistant-integration.md) |
| 19 | v2.7.0 | Protocol tooling and printer-model support | [phase-19](v2/phase-19-v2.7.0-protocol-tooling.md) |
| 20 | v2.8.0 | New web portal, beta | [phase-20](v2/phase-20-v2.8.0-web-portal-beta.md) |
| 21 | v2.9.0 | Remaining features and beta refinements | [phase-21](v2/phase-21-v2.9.0-refinements.md) |
| 22 | v3.0.0 | New UI by default, Moonraker/Mainsail layer, release and deployment | [phase-22](v2/phase-22-v3.0.0-release.md) |

## Every finding has a home

[`traceability.md`](traceability.md) maps all 136 review findings to a phase, sprint and ticket:
the 122 findings of the [multi-viewpoint audit](../docs/reviews/agy-audit/index.md) and the 14
adoption candidates of the [fork survey](../docs/reviews/fork-survey/index.md). A finding leaves
the table only when it is done, merged into another, or rejected with a written reason.

## Where the details are

Each ticket names its finding IDs. The full evidence for an ID (file:line, commands, measured
numbers, the recommended fix) is in these sources, most detailed first:

| Source | Contents | Visibility |
|---|---|---|
| [`docs/reviews/agy-audit/original/report-as-written.md`](../docs/reviews/agy-audit/original/report-as-written.md) | the audit's main report as `agy` wrote it, with every SEC- detail | public since v1.12.0 (placeholders for hosts and paths) |
| [`docs/reviews/agy-audit/viewpoints/`](../docs/reviews/agy-audit/viewpoints/) | detailed sub-reports per viewpoint: `architecture.md` (ARCH-), `correctness.md` (BUG-), `security.md` (SEC-), `performance.md` (PERF-), `quality.md` (QUAL-), `operations.md` (OPS-, including OPS-13 to OPS-24, which appear only there), `features.md` (FEAT-), `adversarial-review.md` (what was challenged, downgraded or refuted) | public since v1.12.0 |
| [`docs/reviews/agy-audit/evidence/`](../docs/reviews/agy-audit/evidence/) | raw tool output, benchmark scripts and results, patches, per viewpoint | public since v1.12.0 |
| [`docs/reviews/agy-audit/report.md`](../docs/reviews/agy-audit/report.md) | the main report: top 10, severity table, roadmap, benchmarks appendix ([summary](../docs/reviews/agy-audit/index.md)) | public |
| [`docs/reviews/fork-survey/index.md`](../docs/reviews/fork-survey/index.md) and `data/` | FORK- candidates with commit links, apply status and attribution; rejected commits with reasons | public |

Read the viewpoint sub-report before starting a ticket: the main report summarizes, and the
sub-reports carry the reproduction steps and the recommended fix.

## Conventions

- **Phases and sprints.** A phase is one release. Sprints are the units of work inside it, named
  `<phase>.<sprint>` (for example `2.3`). The last sprint of every phase is its release sprint.
  A phase split out of another one after its tickets were minted gets a letter suffix and its own
  file (phase 9b, `phase-09b-v1.20.0-...`, split from phase 9 on 2026-12-12); its sprints and
  tickets keep the parent phase's numbers, and later releases move up one minor version.
- **Tickets.** `T-<phase>.<sprint>-<nn>` (for example `T-02.3-04`). Cite the ticket ID in branch
  names, commit bodies and pull requests. A ticket lists the finding IDs it closes.
- **Branches.** `<type>/<ticket>-<short-desc>` off `main` (for example
  `fix/T-01.1-01-upload-streaming`).
- **Status markers.** `[ ]` open, `[~]` in progress, `[x]` done, `[-]` dropped (with a reason).
- **Security findings.** SEC- items (and other security-relevant findings) appear here as an ID
  and a neutral one-line summary only, and their fixes are built on the **private track**: a
  GitHub temporary private fork or unpushed local branches, reviewed locally, never a public
  pull request, until the coordinated release (phase 2). Full write-ups are published after the
  fix ships (see [`SECURITY.md`](../SECURITY.md)).
- **Integration branch for the next release.** Until a release is tagged from the fork's `main`,
  work for the release after it merges into `dev/<version>` (today `dev/v1.14`) so it cannot
  ship early; `dev/<version>` merges into `main` once the earlier release is tagged
  ([ADR 0007](../docs/design/adr/0007-python-313-and-trixie-in-v1.14.md)).
- **No dates in file names.** Dates go inside documents.

## Definition of done (every ticket)

1. A test that failed before the change and passes after it (for performance work: a benchmark
   with before and after numbers, measured or scaled for the Pi 3B).
2. `make check` green in the fork (compile plus the full test suite), and lint clean for the
   files touched.
3. Docs updated in the same change: the fork's `README`/`CHANGELOG`, and this repository's
   `docs/` where operations or deployment change.
4. The traceability row updated.

## Release ceremony (every release sprint)

Every release follows the same gated checklist, recorded in its phase file:

- [ ] All phase tickets done or explicitly deferred (deferrals moved to a named later phase).
- [ ] Clean tree; full suite green on every supported Python; lint and docs build green; CI green.
- [ ] No open dependency advisories without a written exception.
- [ ] If upstream has released the same version number, the fork's release carries all of it
      ([ADR 0009](../docs/design/adr/0009-fork-versions-contain-upstream.md)): `git cherry`
      against upstream's tag, each upstream-only commit picked with `-x` or shown present.
- [ ] Versions consistent across `pyproject.toml`, `hassio-addon/config.yaml`, `CHANGELOG.md`
      (fork) and this repository's `CHANGELOG.md`.
- [ ] **Documentation current, in both repositories** (also before every install on the Pi,
      including staged development builds): `README.md` (status rows, features, setup),
      `CHANGELOG.md` (`[Unreleased]` covers every merged change, sections deduplicated; renamed to
      the version at release), `ROADMAP.md` and the site's status table, `to-dos/` ticks with PR
      links and regenerated traceability, the fork's `documentation/` and `AGENTS.md`, this
      repository's `docs/` (operations runbooks, troubleshooting, reference endpoints and files,
      infrastructure and the Pi host table, architecture), `.gitignore` for anything new and
      generated, and `.env.example` regenerated by the maintainer when an env var changed. Sweep
      for stale statements (`grep` the old version numbers and "planned"/"held"/"not yet" claims)
      and bring in anything learned on the Pi since the last release.
- [ ] Staging deployment on the Pi: provisioning script run, smoke test (web UI, slicer
      upload under the size cap, camera, MQTT state), 24-hour soak for minor releases.
- [ ] Annotated tag and GitHub release with notes (summary, changes, testing evidence,
      upgrade notes), in both repositories.
- [ ] Post-release check on the Pi; rollback path confirmed.

Commits, pushes, tags and GitHub releases each need the maintainer's explicit go-ahead.
