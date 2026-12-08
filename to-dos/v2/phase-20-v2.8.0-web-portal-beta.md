# Phase 20: v2.8.0, new web portal (beta)

**Release:** v2.8.0 (minor; the new portal is opt-in) · **Status:** provisional
**Goal:** the new front end, built on the phase 13 API and the phase 14 design system, served
alongside the classic UI at its own path, with every feature surfaced.
**Entry criteria:** v2.7.0 released.

## Sources

- Phase 14's design system, information architecture, performance budgets and stack ADR.
- [`viewpoints/features.md`](../../docs/reviews/agy-audit/viewpoints/features.md): FEAT-14 (PWA, mobile,
  session-expiry UX), delivered properly here.
- [`viewpoints/performance.md`](../../docs/reviews/agy-audit/viewpoints/performance.md): PERF-12 (front-end
  costs to beat).

## Sprints

- [ ] **20.1 Shell:** navigation, auth flows (including session expiry), light and dark themes,
      responsive layout, PWA manifest and offline shell.
- [ ] **20.2 Core screens:** dashboard (status, camera, temperatures), print control, files and
      queue, history.
- [ ] **20.3 Feature screens:** filament and swap, timelapse, camera wall, settings, setup
      (including manual and offline config and the local broker), notifications, Home Assistant.
- [ ] **20.4 Parity and quality:** a feature-parity checklist against the classic UI; WCAG 2.2 AA
      audit; performance against the budgets, measured on the Pi.
- [ ] **20.5 Beta:** usability testing with real tasks; feedback channel.
- [ ] **20.6 Release v2.8.0:** opt-in beta.
