# Design

Specifications for the work on the [roadmap](../roadmap.md). Each spec states the goal, the
constraints, the design, what is still open, and how it will be verified. Decisions with lasting
consequences are recorded as [decision records](adr/index.md).

| Spec | Release | Summary |
|---|---|---|
| [Cloud independence](cloud-independence.md) | v1.13.0, v1.18.0 | back up and restore the cloud-issued keys; then a local MQTT broker on the Pi |
| [OctoPrint-compatible API](octoprint-api.md) | v1.19.0 (phase 9 part A) | ankerctl answers OctoPrint's REST API, authenticated |
| [OctoPrint bridge](octoprint-bridge.md) | v1.20.0 (phase 9 part B) | an OctoPrint 2.0 connector plugin that drives the M5 through ankerctl |
| [Desktop apps](desktop-apps.md) | v1.21.0, v2.5.0 | macOS menu bar and Linux tray, thin clients of the Pi; full apps later |
| [PPPP Wi-Fi signal](wifi-signal.md) | v1.22.0 | show the printer's Wi-Fi signal strength |
| [UI/UX overhaul](ui-overhaul.md) | v2.1.0 – v3.0.0 | API-first backend, design system, a new web portal |
| [Modernization baseline](modernization-baseline.md) | v1.14.0 | measured starting point for dependency and platform upgrades |

## Constraints every design respects

- **A Raspberry Pi 3B is the server**: 1 GB RAM, four slow cores, an SD card. Measure on it.
- **No new unauthenticated surface.** Anything exempt from Caddy's password must be safe without
  it and still check the API key.
- **Additive in 1.x.** Behavior changes that could break someone wait for 2.0.0 or 3.0.0.
- **Upstream-friendly.** Fixes that apply to Django1982's ankerctl are offered back.
