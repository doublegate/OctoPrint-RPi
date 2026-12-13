# Phase 11: v1.22.0, PPPP Wi-Fi signal strength and ranked features

**Release:** v1.22.0 (minor; the last feature release of the 1.x line; was v1.21.0 until part B of
phase 9 got its own release, 2026-12-12)
**Goal:** the Wi-Fi signal-strength readout, plus the remaining ranked feature proposals from
both reviews.
**Entry criteria:** v1.21.0 released.

## Sources

- [`fork-survey`](../../docs/reviews/fork-survey/index.md) §5 item 6: Ankermgmt's
  `chrivers/wifi-signal-strength` branch (`6056479`..`c838f62`), which decodes
  `APP_CMD_WIFI_CONFIG` on PPPP channel 2; untested on current firmware since 2023.
- [`viewpoints/features.md`](../../docs/reviews/agy-audit/viewpoints/features.md): FEAT-09, FEAT-10,
  FEAT-14, FEAT-15, with priority and effort.
- [`fork-survey`](../../docs/reviews/fork-survey/index.md): FORK-12 (AnkerMake PLA+ profiles
  with a schema v2 migration).
- **Original report**: [`original/report-as-written.md`](../../docs/reviews/agy-audit/original/report-as-written.md)
  (Viewpoint 7 ranking).

## Sprint 11.1: Wi-Fi signal strength

- [ ] **T-11.1-01** Verify on the live printer that current M5 firmware still sends
      `APP_CMD_WIFI_CONFIG`, and what the value means (RSSI in dBm or a percentage). If it
      does not, record that and drop this sprint.
- [ ] **T-11.1-02** Fold the decoding into the existing PPPP service and `MqttQueue` state
      (not a new service, as the fork survey recommends); show it in the UI and in Home
      Assistant.

## Sprint 11.2: printer controls and analytics

- [ ] **T-11.2-01** FEAT-09: expose the MQTT controls the UI does not offer yet (fan speed,
      print speed, file delete), with Home Assistant action buttons.
- [ ] **T-11.2-02** FEAT-10: filament weight and cost per print in History, from G-code
      metadata; optional Spoolman sync.

## Sprint 11.3: filament profiles and mobile

- [ ] **T-11.3-01** FEAT-15 + FORK-12: the 5 AnkerMake PLA+ default profiles (upstream PR
      #115) with the schema v2 migration; selective badge and discovery polish from PR #121.
- [ ] **T-11.3-02** FEAT-14: PWA manifest, touch polish, and an explicit session-expiry
      re-authentication flow. Keep it modest: the new UI in phase 20 supersedes it.

## Sprint 11.4: release v1.22.0

- [ ] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint).
- [ ] Freeze the list of breaking changes for v2.0.0 (phase 12).
