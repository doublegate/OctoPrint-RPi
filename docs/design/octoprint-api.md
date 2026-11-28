# OctoPrint-compatible API

**Release:** v1.19.0 (phase 9, part A) ·
**Plan:** [phase 9](https://github.com/doublegate/OctoPrint-RPi/blob/main/to-dos/v1/phase-09-v1.19.0-octoprint-api.md)

## Goal

OctoPrint clients (Cura's OctoPrint plugin, OctoPrint mobile apps, scripts, the desktop apps in
phase 10) can monitor and control the M5 through ankerctl, as if it were an OctoPrint server.

## Today

ankerctl already answers two calls, enough for slicer uploads:

| Endpoint | Behavior |
|---|---|
| `GET /api/version` | `{"api": "0.1", "server": "1.9.0", "text": "OctoPrint 1.9.0"}` |
| `POST /api/files/local` | upload, optionally start the print (`print=true`); requires the API key |

## Target

| Area | Endpoints | Maps to |
|---|---|---|
| Server | `/api/version`, `/api/server`, `/api/connection` | ankerctl version, printer connection state |
| Printer | `/api/printer` and `/tool`, `/bed`, `/command` | MQTT state (temperatures, flags); commands through MQTT with the motion safety guard |
| Job | `/api/job` | progress, times, start/pause/resume/cancel |
| Files | `/api/files`, `/api/files/local` | the G-code archive and printer storage |
| Settings | `/api/settings` (subset) | read-only values clients need |
| Auth | `/api/login`, `/api/currentuser`, app keys | ankerctl accounts and scoped keys |
| Webcam | `/webcam/?action=stream\|snapshot` | the shared MJPEG broadcaster (phase 5) |

Unsupported endpoints return `501` with an explanation, never a fake success. The OctoPrint API
version targeted is pinned in the phase 9 ADR; contract tests compare responses with a real
OctoPrint's.

## Authentication

- `X-Api-Key` and `Authorization: Bearer`, as OctoPrint clients expect.
- **Application keys are issued only from an authenticated page** in the web UI (OctoPrint's
  app-key flow, with approval in the UI). sabrsorensen's fork offered an unauthenticated
  key-request endpoint; that part is rejected.
- Keys are scoped (read-only, control, upload) and revocable.
- Which paths, if any, Caddy lets past its password prompt is decided per path, with the reason,
  extending the current two-path exemption ([ADR 0004](adr/0004-caddy-exemption-for-slicers.md)).

## Verification

Cura's OctoPrint plugin, OrcaSlicer, PrusaSlicer and one OctoPrint monitoring app tested against
the Pi; results recorded per client.
