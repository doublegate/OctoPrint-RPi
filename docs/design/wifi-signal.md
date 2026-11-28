# PPPP Wi-Fi signal

**Release:** v1.21.0 ·
**Plan:** [phase 11](https://github.com/doublegate/OctoPrint-RPi/blob/main/to-dos/v1/phase-11-v1.21.0-wifi-and-features.md)

## Goal

Show the printer's Wi-Fi signal strength in the web UI and Home Assistant, so a flaky print
upload or video stream can be traced to a weak signal.

## Source

The original project's `chrivers/wifi-signal-strength` branch (Ankermgmt, commits
`6056479`..`c838f62`) decodes `APP_CMD_WIFI_CONFIG` messages on PPPP channel 2 as a 64-bit
little-endian value. It has not been tested against current firmware since 2023.

## Design

1. **Verify first** (sprint 11.1): with the live printer, confirm current M5 firmware still sends
   the message and determine what the value means (dBm or a percentage). If it does not, record
   that and drop the feature.
2. Decode it inside the existing PPPP service and expose it through `MqttQueue`'s state (not a
   separate service), so the web UI, the APIs and Home Assistant all see it.
3. Show it next to the connection status, with thresholds for weak and poor signal.

## Verification

Readings compared against the printer's own display (if it shows one) and against moving the
printer or the access point.
