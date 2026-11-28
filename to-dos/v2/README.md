# Train 2: v2.0.0 → v3.0.0

**Status: provisional.** Train 1 is driven by review findings; this train is driven by features
and by the **complete UI/UX overhaul** that is the centerpiece of v3.0.0. Each phase therefore
opens with a scope-confirmation sprint, and its detailed tickets are written when the phase
starts, against what Train 1 taught.

## The UI/UX overhaul, staged

The overhaul refreshes the web portal to current technologies, with a better backend and
front end, and surfaces every feature (old and new) in an organized, visually appealing
way, plus UI/UX enhancements, feature improvements and performance gains. It is staged so the
backend and the design are settled before front-end code:

| Phase | Release | Overhaul step |
|---|---|---|
| 13 | v2.1.0 | API-first backend that every client consumes |
| 14 | v2.2.0 | UX research and design system; front-end stack decision |
| 15–19 | v2.3.0–v2.7.0 | feature releases built on the design system |
| 20 | v2.8.0 | new web portal in beta, alongside the classic UI |
| 21 | v2.9.0 | refinements from beta feedback |
| 22 | v3.0.0 | new UI becomes the default; the classic UI is removed |

**Open decision for phase 14:** build a custom portal, or adopt Mainsail as the front end on the
Moonraker layer of phase 22. Surfacing every ankerctl-specific feature favours a custom portal;
decide with the designs in hand.

## Considered and deferred

- **Windows firewall helper** (P0k3sm0t `3b25ed4`, fork survey §5 item 3): deferred. The
  deployment is a Pi with macOS and Linux desktops. Revisit if Windows desktop support (phase
  17's tray app) brings Windows users who run the server locally.
