# UI/UX overhaul

**Releases:** v2.1.0 → v3.0.0 ·
**Plans:** [Train 2](https://github.com/doublegate/OctoPrint-RPi/tree/main/to-dos/v2)

## Goal

A complete refresh of the web portal to current technologies: a better backend and front end,
with every feature (old and new) surfaced in an organized, visually appealing way, plus UI/UX
enhancements, feature improvements and performance gains. It is the centerpiece of v3.0.0.

## Why staged

Today's UI is one 7,226-line JavaScript file over a 6,000-line Flask module. Rewriting the front
end on top of that would bake in its shape. The overhaul therefore settles the backend and the
design first:

```mermaid
flowchart LR
    A["v2.1.0<br/>API-first backend<br/>/api/v2, OpenAPI,<br/>one event stream"] --> B["v2.2.0<br/>UX research and<br/>design system"]
    B --> C["v2.3–v2.7<br/>features built on<br/>the design system"]
    C --> D["v2.8.0<br/>new portal (beta)<br/>beside the classic UI"]
    D --> E["v2.9.0<br/>refinements"]
    E --> F["v3.0.0<br/>new UI by default<br/>classic UI removed"]
```

## Principles

- **API first.** The portal, the desktop apps, Home Assistant and the Moonraker layer all consume
  the same versioned API and event stream.
- **Every feature placed.** Information architecture covers printing, monitoring, files and
  queue, history, filament and swap, timelapse, cameras, settings, setup (including offline and
  manual configuration and the local broker), notifications and integrations.
- **Accessible.** WCAG 2.2 AA.
- **Budgeted for the Pi.** Static build output (no Node runtime on the Pi), small bundles, and
  measured budgets for page weight, time to interactive over Tailscale, and idle CPU per open tab.
- **Light and dark**, desktop and phone, with an installable PWA shell.

## Open decision (v2.2.0)

A **custom portal** versus **adopting Mainsail** as the front end on the Moonraker-compatible
layer of v3.0.0. Surfacing every ankerctl-specific feature favors a custom portal; the decision is
made with the designs in hand and recorded as an ADR.
