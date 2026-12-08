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
- [ ] **T-08.1-02** **Decision (ADR):** where the DNS redirect lives, on the home router or on
      the Pi (`dnsmasq`). Record the trade-offs (household-wide effect, failure modes, how to undo).
- [ ] **T-08.1-03** Go/no-go: if the printer cannot be redirected without firmware changes,
      document why, keep phase 3's safety net as the fallback, and move this phase's remaining
      sprints to "blocked".

## Sprint 8.2: broker on the Pi

- [ ] **T-08.2-01** OPS-19: Mosquitto on the Pi, provisioned by `deploy/provision_ankerctl_host.py`:
      hardened listener configuration (TLS only, authenticated clients, restrictive file
      permissions), certificate lifetime and renewal documented.
- [ ] **T-08.2-02** FORK-03: correct TLS health check, pinned broker hosts.
- [ ] **T-08.2-03** OPS-22: ankerctl trusts the local CA through configuration, not a bundled
      100-year certificate.
- [ ] **T-08.2-04** DNS and time services as decided in T-08.1-02.

## Sprint 8.3: switch-over and fallback

- [ ] **T-08.3-01** ankerctl `mqtt.broker = local | cloud` setting; Setup-tab status shows which
      broker is in use and whether the printer is connected to it.
- [ ] **T-08.3-02** Switch-over and switch-back runbooks in `docs/operations/local-mqtt-broker.md`;
      the switch-back restores cloud operation in one step.
- [ ] **T-08.3-03** End-to-end test with the cloud blocked at the firewall: print from
      OrcaSlicer, camera, status, controls, Home Assistant. One-week soak.

## Sprint 8.4: release v1.18.0

- [ ] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint).
- [ ] Mark it clearly as opt-in in the release notes, with the fallback documented.
