# Phase 10: v1.21.0, desktop apps (macOS menu bar and Linux tray)

**Release:** v1.21.0 (minor; was v1.20.0 until part B of phase 9 got its own release,
2026-12-12). The apps are new release artifacts, versioned with the release.
**Goal:** watch and control the printer from the desktop. The apps are **thin clients of the
Pi**: they never run the ankerctl server themselves.
**Entry criteria:** v1.20.0 released. The apps depend only on v1.19.0's OctoPrint-compatible API
(phase 9 part A), not on the connector plugin of v1.20.0; they speak that API, so they also work
against a real OctoPrint.

## Sources

- [`fork-survey`](../../docs/reviews/fork-survey/index.md) §5 item 7: neekolascmd's SwiftUI
  menu-bar app (`84032d7`, `98f2a39`). It bundles the server, which this design does **not** do,
  but its Local Network permission handling is a useful reference.
- Phase 9's API and its key flow (T-09.1-02).
- [`viewpoints/features.md`](../../docs/reviews/agy-audit/viewpoints/features.md): FEAT-14 (session-expiry
  re-authentication behavior, relevant to the apps' login handling).

## Scope for v1.21.0

Status at a glance (state, progress, time left, temperatures), camera snapshot, notifications
for print finished, failed or paused, pause/resume/cancel with confirmation, "open web UI", and
connection settings (Pi URL, API key stored in the OS keychain). Upload, queue and full camera
views wait for phase 17 (v2.5.0).

## Sprint 10.1: design

- [ ] **T-10.1-01** ADR: one cross-platform codebase (for example Tauri, or Python with a tray
      library) versus native apps per platform (Swift on macOS; Qt or GTK with a
      StatusNotifierItem tray on Linux). Weigh size, battery use, KDE and GNOME tray support,
      signing, and the phase 17 growth path.
- [ ] **T-10.1-02** Connection model: Tailscale hostname plus HTTPS through Caddy, using an
      app-specific API key from the phase 9 key flow; how the apps get past Caddy's password
      prompt (a dedicated exempt path, or basic-auth credentials in the keychain), decided with
      the security model.
- [ ] **T-10.1-03** Update model: event stream subscription if available, otherwise polling
      with back-off; no load on the Pi when idle.

## Sprint 10.2: Linux tray app

- [ ] **T-10.2-01** Tray icon with state, menu, notifications; KDE Plasma (the maintainer's
      desktop) and GNOME with the AppIndicator extension.
- [ ] **T-10.2-02** Packaging: Flatpak or AppImage plus an Arch `PKGBUILD`.

## Sprint 10.3: macOS menu-bar app

- [ ] **T-10.3-01** Menu-bar item with state, menu, notifications; Local Network permission
      handling.
- [ ] **T-10.3-02** Packaging, Developer ID signing and notarization pipeline (maintainer
      credentials in CI secrets only).

## Sprint 10.4: release v1.21.0

- [ ] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint),
      with the app artifacts attached and checksummed.
