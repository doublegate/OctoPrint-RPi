# Desktop apps

![Laptop and monitor status panels connected through the Pi to the printer](../assets/illustrations/desktop-control.webp){ .diagram }

**Releases:** v1.21.0 (thin clients), v2.5.0 (full apps) ·
**Plans:** [phase 10](https://github.com/doublegate/OctoPrint-RPi/blob/main/to-dos/v1/phase-10-v1.21.0-desktop-apps.md),
[phase 17](https://github.com/doublegate/OctoPrint-RPi/blob/main/to-dos/v2/phase-17-v2.5.0-native-desktop-apps.md)

## Goal

Watch and control the printer from macOS and Linux desktops without opening a browser, while the
Pi stays the only server ([ADR 0001](adr/0001-pi-stays-the-server.md)).

## v1.21.0: thin clients

| Feature | macOS menu bar | Linux tray |
|---|---|---|
| State, progress, time left, temperatures | ✓ | ✓ |
| Camera snapshot | ✓ | ✓ |
| Notifications: finished, failed, paused | ✓ | ✓ |
| Pause, resume, cancel (with confirmation) | ✓ | ✓ |
| Open the web UI | ✓ | ✓ |
| Settings: Pi URL, API key in the OS keychain | ✓ | ✓ |

Both apps speak the **OctoPrint-compatible API** (v1.19.0, phase 9 part A), so they also work
with a real OctoPrint server; they do not need the connector plugin of v1.20.0.

## Design decisions to make (sprint 10.1)

- **Codebase**: one cross-platform codebase (for example Tauri, or Python with a tray library)
  versus native per platform (Swift on macOS; Qt or GTK with a StatusNotifierItem tray on Linux).
  Weighed on size, battery use, KDE and GNOME tray support, signing, and the growth path to v2.5.0.
- **Getting through Caddy**: a dedicated exempt path with an app-specific key, or basic-auth
  credentials stored in the keychain; decided with the security model.
- **Updates**: subscribe to the event stream where available; otherwise poll with back-off, and
  never load the Pi when idle.

## Packaging

- Linux: Flatpak or AppImage, plus an Arch `PKGBUILD`.
- macOS: Developer ID signing and notarization in CI (credentials as CI secrets only).

## v2.5.0: full apps

Upload by drag and drop, the print queue, a live camera view, settings, and a **Windows tray app**,
sharing the v2 design system.
