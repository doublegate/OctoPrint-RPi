# Phase 14: v2.2.0, UX research and design system

**Release:** v2.2.0 (minor; design artifacts, a component library and a front-end scaffold, no
user-facing UI change yet) · **Status:** provisional
**Goal:** decide how every feature should look and work before building the new portal.
**Entry criteria:** v2.1.0 released (the API the design is built on).

## Sources

- [`viewpoints/quality.md`](../../docs/reviews/agy-audit/viewpoints/quality.md): QUAL-02 (the 7,226-line
  front-end closure the new UI replaces).
- [`viewpoints/features.md`](../../docs/reviews/agy-audit/viewpoints/features.md): FEAT-14 (mobile, PWA,
  session-expiry UX) and the full feature list.
- [`viewpoints/performance.md`](../../docs/reviews/agy-audit/viewpoints/performance.md): PERF-12 (front-end
  polling and rendering costs), the basis for performance budgets.

## Sprints

- [ ] **14.1 Research:** how the portal is used today (tasks, frequency, desktop and phone),
      pain points, what OctoPrint, Mainsail and Fluidd do well and badly.
- [ ] **14.2 Information architecture:** every feature from Trains 1 and 2 placed; navigation;
      the user flows that matter most (start a print, monitor, recover from a failure,
      filament swap, timelapse, settings).
- [ ] **14.3 Visual design and design system:** tokens (color, type, spacing, light and dark),
      components, layouts for desktop and phone, wireframes then high-fidelity mock-ups for
      the main screens. Accessibility target WCAG 2.2 AA.
- [ ] **14.4 Front-end stack ADR:** chosen for serving from a Pi 3B (static build output, no Node
      runtime on the Pi, small bundles), long-term maintenance and the desktop apps' reuse.
      Includes the **custom portal vs Mainsail** decision.
- [ ] **14.5 Performance budgets:** page weight, time to interactive on the Pi over Tailscale,
      idle CPU on the Pi per open tab.
- [ ] **14.6 Release v2.2.0:** design docs and the component library published on the site.
