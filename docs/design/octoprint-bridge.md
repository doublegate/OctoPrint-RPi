# OctoPrint bridge

**Release:** v1.19.0 (phase 9, part B) ·
**Plan:** [phase 9, sprints 9.4 and 9.5](https://github.com/doublegate/OctoPrint-RPi/blob/main/to-dos/v1/phase-09-v1.19.0-octoprint-api.md) ·
**Decision:** [ADR 0006](adr/0006-octoprint-connector-plugin.md)

## Goal

Make the AnkerMake M5 a first-class printer **inside OctoPrint**, so OctoPrint's web UI, its
plugins and its mobile apps can monitor and control it.

## Why it needs a bridge

OctoPrint traditionally connects to printers over a USB serial port and streams G-code. **The M5
has no USB serial printing**: its USB-C port is for flash drives, and it prints files it has
received over its own network protocols (PPPP for files and video, MQTT for state and commands).
So OctoPrint has never been able to connect to it directly, and no existing plugin bridges the
gap.

**OctoPrint 2.0** (November 2026) rebuilt its printer layer around **connector plugins**:
"connecting to and communicating with a printer is now done through a connector, and connectors can
be added by plugins", explicitly to support proprietary and reverse-engineered printer interfaces.
That is the bridge's foundation.

## Design

```mermaid
flowchart LR
    subgraph op["OctoPrint 2.0 (on the Pi, :5000 → Caddy :8443)"]
        UI["OctoPrint UI, plugins, apps"]
        CON["AnkerMake connector plugin<br/>ConnectedPrinter, connector = &quot;ankermake&quot;"]
        UI --> CON
    end
    subgraph ak["ankerctl (127.0.0.1:4470)"]
        API["HTTP API + OctoPrint-style API (part A)"]
        WS["state stream"]
    end
    CON -- "commands, uploads<br/>(scoped app key)" --> API
    WS -- "state, temperatures,<br/>job progress" --> CON
    ak -- "MQTT · PPPP" --> P["AnkerMake M5"]
```

The plugin subclasses OctoPrint 2.0's `ConnectedPrinter` and translates in both directions:

| OctoPrint side | ankerctl side |
|---|---|
| connection options (URL, app key, printer index), `connection_preconditions_met` | ankerctl health and auth check |
| `ConnectedPrinterState` (operational, printing, paused, error…) | MQTT print state |
| `on_printer_temperature_update` | nozzle and bed temperatures from the state stream |
| `on_printer_job_started` / `_progress` / `_paused` / `_resumed` / `_done` / `_cancelled` | MQTT job events |
| printer-side storage: list, upload, select, print | ankerctl's archive and upload (PPPP to the printer) |
| G-code commands (terminal, controls) | ankerctl's G-code endpoint, with the motion safety guard while printing |
| webcam | ankerctl's shared MJPEG broadcaster |

It talks to ankerctl only through ankerctl's API (never to the printer directly), so ankerctl
stays the single owner of the printer connection.

## Deployment on the Pi

- OctoPrint **2.0.2** is installed in `/opt/octopi/oprint` (upgraded from 1.11.8 on 2026-11-28,
  backup kept) and stays **disabled** until the plugin works.
- The provisioning script gains an `octoprint` task: install the plugin, render a hardened unit
  with memory limits sized for both services on 1 GB, enable it.
- Caddy serves OctoPrint on its own HTTPS port (for example `:8443`) with OctoPrint's own login.
  OctoPrint's legacy global API key has been removed (flagged by its 2.0 health check);
  per-user application keys only.

## Open questions

- Plugin repository and name: `doublegate/OctoPrint-AnkerMake` as its own PyPI package is the
  recommendation (sprint 9.4 ADR).
- Whether part B outgrows v1.19.0 and needs its own minor release (decided at the end of
  sprint 9.1).
- How much of OctoPrint's printer-profile and estimation machinery applies to a printer that
  prints whole files rather than streamed G-code.

## Verification

Unit tests against a fake ankerctl; an integration test running OctoPrint 2.0 with the plugin
against a recorded ankerctl session; then the real printer: connect, temperatures, upload and
print a test model, pause, resume, cancel; one week with both services running.
