# Phase 15: v2.3.0, multi-printer camera wall

**Release:** v2.3.0 (minor) · **Status:** provisional
**Goal:** a `/cameras` view showing every printer and external camera at once, with live print
status overlays.
**Entry criteria:** v2.2.0 released (built with the design system).

## Sources

- [`fork-survey`](../../docs/reviews/fork-survey/index.md) §5 item 1: P0k3sm0t `f060157` and
  `1d94bde` (`/cameras` page, `remaining_seconds` and `telemetry.age_seconds` in
  `MqttQueue.get_state()`).
- [`viewpoints/performance.md`](../../docs/reviews/agy-audit/viewpoints/performance.md): PERF-13 (per-client
  transcodes), already addressed by phase 5's shared broadcaster.

## Sprints

- [ ] **15.1 Scope confirmation:** multi-printer realities (how many printers and cameras the Pi
      can serve at once; measured stream limits).
- [ ] **15.2 Backend:** state fields for overlays on the v2 API and event stream; per-stream
      resource limits.
- [ ] **15.3 View:** the camera wall in the design system (auth per phase 2 and the session
      fingerprint model).
- [ ] **15.4 Release v2.3.0.**
