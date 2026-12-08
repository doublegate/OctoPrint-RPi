# Phase 22: v3.0.0, new UI by default, Moonraker/Mainsail layer, release and deployment

**Release:** v3.0.0 (major), through `v3.0.0-rc.N` · **Status:** provisional
**Goal:** the new portal becomes the default and the classic UI is removed; a
Moonraker-compatible API opens ankerctl to Mainsail, Fluidd and Moonraker clients; ship
v3.0.0 to GitHub and the Pi.
**Entry criteria:** v2.9.0 released; the breaking-change list frozen.

## Sources

- [`viewpoints/features.md`](../../docs/reviews/agy-audit/viewpoints/features.md): FEAT-07 (thin
  Moonraker HTTP plus optional JSON-RPC shim).
- [`fork-survey`](../../docs/reviews/fork-survey/index.md) §5 item 10: Ankermgmt
  `chrivers/webserver-mainsail-rpc` (a 290-commit rewrite abandoned in 2023) and billyjbryant
  `mainsail-rpc-webcams`. Reference only; build on the phase 13 API instead of reviving it.
- **Original report**: [`original/report-as-written.md`](../../docs/reviews/agy-audit/original/report-as-written.md)
  (Viewpoint 7, the Moonraker discussion).

## Sprints

- [ ] **22.1 Moonraker-compatible API (FEAT-07):** the HTTP endpoints and JSON-RPC methods Mainsail and
      Fluidd need, on the v2 API; contract tests against a real Moonraker's recorded responses.
- [ ] **22.2 Breaking changes:** the new UI is served at `/`; the classic UI and the legacy
      endpoints marked in phase 13 are removed; the configuration schema bump, if needed.
- [ ] **22.3 Migration guide:** `docs/operations/upgrade-to-3.0.md` (bare metal, Docker, Home
      Assistant add-on, desktop apps).
- [ ] **22.4 Release candidates on the Pi:** `rc.N` until one soaks cleanly for a week.
- [ ] **22.5 Release v3.0.0:** major-release ceremony; final deployment to the Pi; rollback path
      confirmed.
