# Phase 16: v2.4.0, browser-native external cameras

**Release:** v2.4.0 (minor) · **Status:** provisional
**Goal:** external cameras play directly in the browser (MJPEG, snapshot polling, HLS, WebRTC
via go2rtc or camera-streamer), taking transcoding load off the Pi.
**Entry criteria:** v2.3.0 released.

## Sources

- [`fork-survey`](../../docs/reviews/fork-survey/index.md) §5 item 5: josephbreihan `e838ec8`
  (`static/external-camera.js`, HLS via Apache-2.0 `hls.min.js`, JMuxer, LAN WebRTC; pauses
  hidden streams).
- **Security** (maintainer-only until fixed): `private/reviews/agy-audit/viewpoints/security.md`
  (SEC-03 outbound-request rules, which apply to camera URLs).

## Sprints

- [ ] **16.1 Scope confirmation:** which camera types the maintainer and users run; go2rtc or
      camera-streamer on the Pi or elsewhere.
- [ ] **16.2 Player:** browser playback per type, integrated with `web/camera.py` and the Setup
      UI; streams pause when hidden.
- [ ] **16.3 Security and licensing:** CSP and CORS for direct playback, URL validation (SEC-03
      rules), Apache-2.0 attribution for `hls.min.js`.
- [ ] **16.4 Release v2.4.0.**
