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

- [x] **T-08.1-01** Establish what the M5 needs to accept a local broker: the hostname it
      resolves, whether it verifies the broker's TLS certificate (and against what), the time
      source it needs, and which topics it publishes and subscribes to. Start from bigminer's
      findings; confirm on the real printer with a capture on the Pi.
      Prepared: the session runbook (maintainer-only kit, `private/sprint-8.1/`) with the capture,
      `openssl s_client` and Mosquitto checks, the printer-login probe and the go/no-go table;
      the provisioning tasks bring the AP up for the session and `--cloud-broker` tears it down.
      Done 2026-12-12 on firmware V8111 (results in the maintainer-only kit; summary in
      [ADR 0012](../../docs/design/adr/0012-printer-ap-internet-and-mqtt-redirect.md)): the printer
      uses the DHCP DNS but falls back to Anker's broker **by IP**; it accepts the local CA's
      certificate (it checks the host name); login stable (`eufy_fdm_<serial>`); topics inside the
      four `/maker/` trees; it finishes Wi-Fi setup only on an AP with internet. Not tested: PPPP and
      LAN search over the AP (moved to T-08.3-03).
- [x] **T-08.1-02** **Decision (ADR):** where the DNS redirect lives, on the home router or on
      the Pi (`dnsmasq`). Record the trade-offs (household-wide effect, failure modes, how to undo).
      Decided 2026-12-12: [ADR 0011](../../docs/design/adr/0011-printer-access-point-for-the-local-broker.md),
      a Pi-hosted access point for the printer only (dnsmasq on `wlan0`, no route off the AP
      subnet); [#36](https://github.com/doublegate/OctoPrint-RPi/pull/36).
- [x] **T-08.1-03** Go/no-go: if the printer cannot be redirected without firmware changes,
      document why, keep phase 3's safety net as the fallback, and move this phase's remaining
      sprints to "blocked".
      **GO** (2026-12-12), with the design changes of
      [ADR 0012](../../docs/design/adr/0012-printer-ap-internet-and-mqtt-redirect.md) (T-08.2-06 to
      T-08.2-08) and the broker hardening of T-08.2-09.

## Sprint 8.2: broker on the Pi

- [x] **T-08.2-01** OPS-19: Mosquitto on the Pi, provisioned by `deploy/provision_ankerctl_host.py`:
      hardened listener configuration (TLS only, authenticated clients, restrictive file
      permissions), certificate lifetime and renewal documented.
      Done: [#36](https://github.com/doublegate/OctoPrint-RPi/pull/36); the opt-in `mosquitto` task (`--local-broker`): TLS-only listeners on loopback
      and the AP address, no anonymous clients, PBKDF2 password file and ACL, local CA (10 years)
      and broker certificate (397 days) renewed weekly within 30 days of expiry. Checked against
      a real Mosquitto in CI.
- [x] **T-08.2-02** FORK-03: correct TLS health check, pinned broker hosts.
      Done: fork [#102](https://github.com/doublegate/ankermake-m5-protocol/pull/102) (`bbf0d7c`).
- [x] **T-08.2-03** OPS-22: ankerctl trusts the local CA through configuration, not a bundled
      100-year certificate.
      Done: fork [#102](https://github.com/doublegate/ankermake-m5-protocol/pull/102) (`ANKERCTL_MQTT_LOCAL_CA_CERT`; the offline stack's CA is 10 years,
      the broker certificate 825 days).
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
- [x] **T-08.2-10** `--cloud-broker` removes the AP's route rules with `ufw route delete` (ufw
      rejected `ufw delete route ...`; found in the sprint 8.1 teardown).
      Done: [#38](https://github.com/doublegate/OctoPrint-RPi/pull/38).

- [ ] **T-08.2-11** "Internet on, firmware updates blocked" option for the printer's AP
      (maintainer decision 2026-12-13): keep the internet the printer needs for onboarding and the
      Anker app, but answer the firmware **download** host names locally (dnsmasq), so no update
      can install while the printer runs on the local broker. Built once the names are captured.
      Captured so far (about 14 hours on the AP, 2026-12-12/13): only `make-app.ankermake.com`
      (app API), `www.microsoft.com` (connectivity check), `p2p-mk-ohi`/`p2p-mk-cal.ankermake.com`
      (camera relay), `make-mqtt.ankermake.com` and `time.nist.gov`; no separate update host. The
      update check therefore seems to go through the app API, which cannot be blocked without
      breaking onboarding, and the download host only appears when an update is offered: capture it
      with the printer's "check for updates" (cancel before installing) while the AP's DNS log is
      watched. Not a blocker for the v1.18.0 release: it ships when the names are known.

Follow-ups from sprint 8.1 ([ADR 0012](../../docs/design/adr/0012-printer-ap-internet-and-mqtt-redirect.md)):

- [x] **T-08.2-06** The AP gives the printer internet: NAT out of the uplink, forwarding for the
      AP subnet, DHCP router option, `dnsmasq` forwarding upstream except the overridden names;
      routed traffic denied to private, link-local and CGNAT ranges; `--printer-ap-internet off`
      keeps ADR 0011's isolated AP.
      Done: [#40](https://github.com/doublegate/OctoPrint-RPi/pull/40); `--printer-ap-internet on|off` (default on), the `printer-nat` task and `ankerctl-printer-nat.service` (nftables table `ip ankerctl_printer`; its forward chain keeps the AP isolated even without ufw), forwarding drop-in, upstream DNS with `stop-dns-rebind`, denials for private, CGNAT, link-local and special-use ranges and the uplink's on-link networks.
- [x] **T-08.2-07** Destination NAT of TCP 8789 from the AP subnet to the Pi's broker, so the
      firmware's fallback to Anker's broker by IP lands on the Pi too; persistent across reboots,
      removed by `--cloud-broker`.
      Done: [#40](https://github.com/doublegate/OctoPrint-RPi/pull/40); applies with internet on or off.
- [x] **T-08.2-08** `wlan0` handover: a secondary station connection on the AP interface is
      deactivated and recorded (autoconnect off), and restored by `--cloud-broker`; refuse only
      when it is the Pi's only uplink.
      Done: [#41](https://github.com/doublegate/OctoPrint-RPi/pull/41).
- [x] **T-08.2-09** Broker hardening (OPS-19), provisioning and the fork's offline stack:
      explicit Mosquitto `log_type`; password file and ACL owned by `mosquitto`, no group or other
      access; ACL scoped per printer (each printer account to its own serial's topic trees,
      ankerctl to the known printers').
      Done: [#41](https://github.com/doublegate/OctoPrint-RPi/pull/41) (provisioning: `log_type` written out, passwd and ACL `mosquitto:mosquitto` `0600`, per-printer ACL; printer logins must be `eufy_fdm_<serial>`; anonymous mode keeps its pattern ACL) and fork [#108](https://github.com/doublegate/ankermake-m5-protocol/pull/108) (offline stack: per-printer ACL from `mqtt_broker_tool.py acl`, files handed to the broker's uid by the container entrypoint).

## Sprint 8.3: switch-over and fallback

- [x] **T-08.3-01** ankerctl `mqtt.broker = local | cloud` setting; Setup-tab status shows which
      broker is in use and whether the printer is connected to it.
      Done: fork [#102](https://github.com/doublegate/ankermake-m5-protocol/pull/102): `ANKERCTL_MQTT_BROKER=cloud|local` with the `ANKERCTL_MQTT_LOCAL_*`
      settings, the Setup tab's "Printer MQTT Broker" card, `mqtt_broker` and per-printer `online`
      in `/api/health/details`.
- [x] **T-08.3-02** Switch-over and switch-back runbooks in `docs/operations/local-mqtt-broker.md`;
      the switch-back restores cloud operation in one step.
      Done: [#36](https://github.com/doublegate/OctoPrint-RPi/pull/36); [Local MQTT broker](../../docs/operations/local-mqtt-broker.md), and
      `--cloud-broker` stops the stack, removes the AP rules and re-renders ankerctl for the cloud
      (the printer's rejoin to the home Wi-Fi stays manual).
- [ ] **T-08.3-03** End-to-end test with the cloud blocked at the firewall: print from
      OrcaSlicer, camera, status, controls, Home Assistant. 24-hour soak (shortened from one week by
      the maintainer, 2026-12-13). Includes sprint 8.1's
      untested question: PPPP (camera, upload) and LAN search over the AP subnet.
      Progress 2026-12-12 (switch-over on the reference Pi, with the runbook's `--only` task list;
      the Pi has run the printer on its own broker since): `wlan0` handed over from the home Wi-Fi
      connection; the printer joined through the app, got its reserved lease and went straight
      to Anker's broker address, which the redirect delivered to the Pi; Setup's broker card
      shows the local broker with ankerctl and the printer connected. Camera (PPPP), light and
      upload-only work over `wlan0`; "Find Printer on LAN" finds the printer on the AP after fork
      [#109](https://github.com/doublegate/ankermake-m5-protocol/pull/109) and
      [#110](https://github.com/doublegate/ankermake-m5-protocol/pull/110) (which also add the
      manual IP field). A printer power cycle is back on the broker in about 40 s; after a Pi
      reboot every unit returns and the printer reconnects. Mosquitto 2.0.21 loads the password
      and ACL files without warnings; the per-printer ACL passes status and commands. Fixed on
      the way: [#43](https://github.com/doublegate/OctoPrint-RPi/pull/43) (AP DNS skipped
      Tailscale's resolver) and [#44](https://github.com/doublegate/OctoPrint-RPi/pull/44) (AAAA
      answered locally, SSH fallback kept).
      Remaining: a print with the cloud blocked (from OrcaSlicer, with status, controls and Home
      Assistant), internet off after onboarding (`--printer-ap-internet off`), the host names
      the printer uses for firmware updates (T-08.2-11), and the 24-hour soak.
      Release order changed (maintainer decision 2026-12-13): the printer stays off until
      v1.19.0 final is on the Pi, so v1.18.0 releases without the print, and this ticket's
      remaining checks run in one printer-on session on v1.19.0 final (sprint 9.6), together with
      the OctoPrint clients' uploads and the 24-hour soak. Failures are fixed in v1.19.1.
- [x] **T-08.3-04** Home tab Live Console starts collapsed (maintainer request, 2026-12-12; fork
      side, done by the fork's phase 8 work).
      Done: fork [#103](https://github.com/doublegate/ankermake-m5-protocol/pull/103) (`3975865`); polling and the status text are unchanged.
- [x] **T-08.3-05** Runbook: joining the printer through the Anker app rotates its MQTT key, so
      ankerctl's configuration is fetched again (Setup tab) right after, and the key backup is
      refreshed.
      Done: [#41](https://github.com/doublegate/OctoPrint-RPi/pull/41), in [Local MQTT broker](../../docs/operations/local-mqtt-broker.md).

## Sprint 8.4: release v1.18.0

- [x] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint).
      Done 2026-12-13: [ankerctl 1.18.0](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.18.0) and this repository's v1.18.0.
- [x] Mark it clearly as opt-in in the release notes, with the fallback documented.
- [x] Say in the release notes what the switch-over session verified with the printer on (join,
      camera, light, upload, power cycle, Pi reboot) and that a print on the local broker and the
      soak follow on v1.19.0 final (T-08.3-03; maintainer decision 2026-12-13).
