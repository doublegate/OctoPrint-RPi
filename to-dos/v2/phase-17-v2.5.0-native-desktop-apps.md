# Phase 17: v2.5.0, full native desktop apps and a Windows tray app

**Release:** v2.5.0 (minor) · **Status:** provisional
**Goal:** grow the phase 10 thin clients into full desktop apps (upload, queue, live camera,
settings) on the v2 API and event stream, sharing the design system; add a Windows tray app.
The Pi stays the server.
**Entry criteria:** v2.4.0 released; phase 14's design system available.

## Sources

- Phase 10's ADR (codebase choice) and apps.
- [`fork-survey`](../../docs/reviews/fork-survey/index.md) §5 item 7: neekolascmd's macOS app
  (reference only; its bundled-server model is not used).

## Sprints

- [ ] **17.1 Scope confirmation:** which features belong in the apps versus the web portal.
- [ ] **17.2 Upload and queue:** drag-and-drop G-code upload, queue view, start and cancel.
- [ ] **17.3 Live camera and settings:** live view from the shared broadcaster or browser-native
      cameras; app settings and Pi connection management.
- [ ] **17.4 Windows tray app:** same feature set; MSIX or installer, code signing.
- [ ] **17.5 Release v2.5.0:** app artifacts for all three platforms, signed and checksummed.
