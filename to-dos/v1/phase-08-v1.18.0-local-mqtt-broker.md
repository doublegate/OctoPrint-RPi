# Phase 8: v1.18.0, local MQTT broker (full cloud independence)

**Release:** v1.18.0 (minor; opt-in)
**Goal:** the printer and ankerctl talk through a Mosquitto broker on the Pi, with no AnkerMake
cloud in the path.
**Entry criteria:** v1.17.0 released; the Pi runs trixie; phase 3's offline restore is proven.

## Sources

- [`fork-survey`](../../docs/reviews/fork-survey/index.md) §5 item 4: bigminer's Linux and macOS
  local-broker stack (NetworkManager access point, `dnsmasq`, `chrony`, `mosquitto`, systemd;
  commits `3546ef9`, `32105bb`, `348f419`) and FORK-03 (the offline stack's TLS health check).
- The fork's existing `docker-compose_offline.yaml`, `offline/mosquitto/`, `offline/setup-certs.sh`.
- [`viewpoints/operations.md`](../../docs/reviews/agy-audit/viewpoints/operations.md): OPS-19 (offline
  stack hardening), OPS-22
  (certificate pinning fragility).
- **Original report**: [`original/report-as-written.md`](../../docs/reviews/agy-audit/original/report-as-written.md)
  (Viewpoint 6, offline MQTT stack row of the deployment matrix).
- Protocol reference: bigminer `documentation/printer-findings.md` and bobbyb's capture notes
  (fork survey §5 item 9).

## Sprint 8.1: feasibility spike (live printer, maintainer present)

- [ ] **T-08.1-01** Establish what the M5 needs to accept a local broker: the hostname it
      resolves, whether it verifies the broker's TLS certificate (and against what), the time
      source it needs, and which topics it publishes and subscribes to. Start from bigminer's
      findings; confirm on the real printer with a capture on the Pi.
      Prepared: the session runbook (maintainer-only kit, `private/sprint-8.1/`) with the capture,
      `openssl s_client` and Mosquitto checks, the printer-login probe and the go/no-go table;
      the provisioning tasks bring the AP up for the session and `--cloud-broker` tears it down.
- [x] **T-08.1-02** **Decision (ADR):** where the DNS redirect lives, on the home router or on
      the Pi (`dnsmasq`). Record the trade-offs (household-wide effect, failure modes, how to undo).
      Decided 2026-12-12: [ADR 0011](../../docs/design/adr/0011-printer-access-point-for-the-local-broker.md),
      a Pi-hosted access point for the printer only (dnsmasq on `wlan0`, no route off the AP
      subnet); [#36](https://github.com/doublegate/OctoPrint-RPi/pull/36).
- [ ] **T-08.1-03** Go/no-go: if the printer cannot be redirected without firmware changes,
      document why, keep phase 3's safety net as the fallback, and move this phase's remaining
      sprints to "blocked".

## Sprint 8.2: broker on the Pi

- [x] **T-08.2-01** OPS-19: Mosquitto on the Pi, provisioned by `deploy/provision_ankerctl_host.py`:
      hardened listener configuration (TLS only, authenticated clients, restrictive file
      permissions), certificate lifetime and renewal documented.
      Done: [#36](https://github.com/doublegate/OctoPrint-RPi/pull/36); the opt-in `mosquitto` task (`--local-broker`): TLS-only listeners on loopback
      and the AP address, no anonymous clients, PBKDF2 password file and ACL, local CA (10 years)
      and broker certificate (397 days) renewed weekly within 30 days of expiry. Checked against
      a real Mosquitto in CI.
- [ ] **T-08.2-02** FORK-03: correct TLS health check, pinned broker hosts.
- [ ] **T-08.2-03** OPS-22: ankerctl trusts the local CA through configuration, not a bundled
      100-year certificate.
- [x] **T-08.2-04** DNS and time services as decided in T-08.1-02.
      Done: [#36](https://github.com/doublegate/OctoPrint-RPi/pull/36); `printer-ap` (NetworkManager AP, WPA2/CCMP, manual IPv4, no NAT),
      `printer-dns` (dnsmasq on `wlan0`: DHCP without a router, Anker's MQTT and the printer's NTP
      names to the Pi, NXDOMAIN otherwise), `printer-time` (chrony for the AP subnet only),
      `printer-firewall` (ufw on `wlan0`, routing denied).
- [x] **T-08.2-05** Follow-ups to #36: broker password hashes match the fork's
      `scripts/mqtt_broker_tool.py`, and a rebuilt card keeps the broker's CA.
      Done: [#37](https://github.com/doublegate/OctoPrint-RPi/pull/37); `$7$` PBKDF2-SHA512 at 1000
      iterations (101-iteration entries still verify and are rewritten once); the state
      transplant's `broker` category carries `state.env`, the CA key and certificate and
      ankerctl's broker password, and `--local-broker` renders the rest again.

## Sprint 8.3: switch-over and fallback

- [ ] **T-08.3-01** ankerctl `mqtt.broker = local | cloud` setting; Setup-tab status shows which
      broker is in use and whether the printer is connected to it.
- [x] **T-08.3-02** Switch-over and switch-back runbooks in `docs/operations/local-mqtt-broker.md`;
      the switch-back restores cloud operation in one step.
      Done: [#36](https://github.com/doublegate/OctoPrint-RPi/pull/36); [Local MQTT broker](../../docs/operations/local-mqtt-broker.md), and
      `--cloud-broker` stops the stack, removes the AP rules and re-renders ankerctl for the cloud
      (the printer's rejoin to the home Wi-Fi stays manual).
- [ ] **T-08.3-03** End-to-end test with the cloud blocked at the firewall: print from
      OrcaSlicer, camera, status, controls, Home Assistant. One-week soak.
- [ ] **T-08.3-04** Home tab Live Console starts collapsed (maintainer request, 2026-12-12; fork
      side, done by the fork's phase 8 work).

## Sprint 8.4: release v1.18.0

- [ ] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint).
- [ ] Mark it clearly as opt-in in the release notes, with the fallback documented.
