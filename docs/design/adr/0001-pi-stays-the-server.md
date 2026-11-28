# ADR 0001: The Pi stays the server

**Status:** accepted · **Date:** 2026-11-28

## Context

The maintainer wants to control and monitor the printer from macOS and Linux desktops, use
OctoPrint, and keep running on the Raspberry Pi 3B. A sibling fork (neekolascmd) ships a macOS
menu-bar app that bundles and runs the ankerctl server itself on the desktop.

## Decision

The Pi runs the only ankerctl server. Desktop apps, slicers and OctoPrint are **clients** of it,
over the Pi's APIs. Nothing bundles or duplicates the server.

## Consequences

- One printer connection, one owner: no two servers fighting over PPPP and MQTT.
- The desktop apps are small and depend on the API being good; they are built after the
  OctoPrint-compatible API (v1.19.0) and use it, so they also work with a real OctoPrint.
- When the desktop is off, printing and monitoring still work from any browser.
- The Pi's resources bound everything: every client feature is measured against a 1 GB Pi 3B.
