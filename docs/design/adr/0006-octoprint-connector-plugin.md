# ADR 0006: Drive the M5 from OctoPrint through a 2.0 connector plugin

**Status:** accepted · **Date:** 2026-11-28

**Note (2026-12-12):** the plugin no longer lands with the OctoPrint-compatible API in v1.19.0;
it has its own release, v1.20.0 ([ADR 0013](0013-octoprint-compatible-api.md), part B timing,
confirmed by the maintainer). The decision below is unchanged.

## Context

The maintainer wants OctoPrint to work with the M5. OctoPrint was installed on the Pi (OctoPi) but
never connected to the printer: the M5 has no USB serial printing, and no existing plugin bridges
to it. OctoPrint 2.0 (released 2026-11-16) replaced its serial-only communication layer with
**connector plugins** (`ConnectedPrinter`), intended for exactly this kind of proprietary
interface. ankerctl already owns the printer's protocols (PPPP and MQTT) on the Pi.

Alternatives considered:

- A virtual serial port that turns streamed G-code into ankerctl calls: fragile, because the M5
  prints whole files and does not accept streamed G-code as a print.
- A plugin that speaks PPPP and MQTT to the printer itself: duplicates ankerctl and creates a
  second owner of the printer connection.
- No OctoPrint, only ankerctl's OctoPrint-compatible API: covers OctoPrint *clients*, but not
  OctoPrint's own UI and plugin ecosystem.

## Decision

Build an **OctoPrint 2.0 connector plugin** (`connector = "ankermake"`) that talks only to
ankerctl's API. OctoPrint stays disabled on the Pi until it works; it was upgraded to 2.0.2 in
preparation.

## Consequences

- ankerctl remains the single owner of the printer connection ([ADR 0001](0001-pi-stays-the-server.md)).
- The plugin depends on ankerctl's API being stable and authenticated with scoped keys, which is why
  it lands with the OctoPrint-compatible API in v1.19.0.
- Running both services on a 1 GB Pi needs memory limits sized for the pair.
- Requires OctoPrint 2.0 or newer.
