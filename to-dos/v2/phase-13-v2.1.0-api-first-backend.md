# Phase 13: v2.1.0, API-first backend

**Release:** v2.1.0 (minor) · **Status:** provisional
**Goal:** one versioned, documented API that the new web portal, the desktop apps, Home
Assistant and the Moonraker layer all consume, so no client depends on page-rendering code.
**Entry criteria:** v2.0.0 released.

## Sources

- **Original report**: [`original/report-as-written.md`](../../docs/reviews/agy-audit/original/report-as-written.md)
  (Viewpoint 1 module map; Viewpoint 4 websocket fan-out costs).
- [`viewpoints/architecture.md`](../../docs/reviews/agy-audit/viewpoints/architecture.md) (route and
  service layout) and [`viewpoints/performance.md`](../../docs/reviews/agy-audit/viewpoints/performance.md)
  (PERF-10: per-tab websocket thread fan-out).
- Phase 6's Blueprint layout and phase 9's OctoPrint layer (the v2 API sits beside it).

## Sprints

- [ ] **13.1 Scope confirmation:** inventory every route and websocket after Train 1; decide what
      `/api/v2/` covers and what stays legacy until v3.0.0.
- [ ] **13.2 Versioned JSON API:** `/api/v2/` resources with consistent errors, pagination and
      auth (session, API key, scoped app keys from phase 9).
- [ ] **13.3 OpenAPI:** spec generated from the code, published on the documentation site,
      contract tests in CI.
- [ ] **13.4 Event stream:** one authenticated stream (WebSocket or Server-Sent Events) for
      printer state, progress, temperatures, camera and notification events, replacing the
      ad hoc websockets for new clients. Measured idle and loaded cost on the Pi.
- [ ] **13.5 Release v2.1.0:** release ceremony; old endpoints kept, marked for removal in v3.0.0.
