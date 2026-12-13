# ADR 0011: The local broker's DNS redirect lives on a Pi-hosted access point for the printer

**Status:** accepted; outbound access amended by [ADR 0012](0012-printer-ap-internet-and-mqtt-redirect.md) · **Date:** 2026-12-12 · **Ticket:** T-08.1-02 (phase 8, v1.18.0)

## Context

Phase 8 replaces Anker's cloud MQTT broker with a Mosquitto broker on the Pi, opt-in. The M5
firmware dials `make-mqtt.ankermake.com` (or `make-mqtt-eu.ankermake.com`) on TCP 8789 with TLS,
so something has to answer that name with the Pi's address for the printer. Three places can do
it:

1. **A household-wide record on the home router** (UniFi local DNS). Every client resolves the
   name to the Pi, including phones running the Anker app, which then fail to reach the real
   broker. The redirect cannot be scoped to one device, and when the Pi is down every client
   that asks for the name loses it.
2. **A per-client DNS override on the router:** a DHCP reservation for the printer that hands it
   a different DNS server (the Pi). Scoped to the printer, but it depends on the router's DHCP
   options, the printer still has an internet path (so a stale or cached answer, or a hard-coded
   resolver, can bypass the Pi), and the Pi's resolver would have to serve the whole LAN port.
3. **A Pi-hosted access point just for the printer.** The Pi 3B's onboard Wi-Fi (`wlan0`) is
   free once the Pi runs on Ethernet (it does since 2026-12-11). The printer joins that AP and
   gets its address, DNS and time from the Pi. bigminer's fork proved this stack on an M5C:
   NetworkManager AP, `dnsmasq`, `chrony`, Mosquitto (fork survey §5 item 4, commits `3546ef9`,
   `32105bb`, `348f419`).

Facts that bear on the choice:

- The M5 supports **2.4 GHz Wi-Fi only** ([AnkerMake M5 user manual](https://www.manualslib.com/manual/3021358/Ankermake-M5.html);
  [setup article](https://service.eufymake.com/article-description/How-to-Download-and-Setup-the-AnkerMake-App)).
  The Pi 3B's radio is 2.4 GHz only too.
- On the reference Pi (read-only check, 2026-12-12): `brcmfmac` reports AP mode (`iw list`:
  AP among the supported interface modes; one AP alongside one managed interface on one
  channel), WPA2/CCMP, 2.4 GHz channels 1 to 11, no 5 GHz. NetworkManager 1.52 manages `wlan0`,
  `dnsmasq-base` 2.91 is already installed (NetworkManager uses it); `dnsmasq`, `chrony` 4.6.1 and
  `mosquitto` 2.0.21 are available from trixie. AppArmor is not enabled on the Pi's kernel.
- bigminer's capture: the printer resolves the MQTT name through the DHCP-provided DNS, asks for
  public NTP names (`pool.ntp.org`, `time.nist.gov`, ...), logs in with a user name of the form
  `eufy_fdm_<serial>`, and accepted a self-signed broker certificate (M5C). Upstream records the
  same acceptance for the M5 on firmware V8111. Both are second-hand until sprint 8.1 confirms
  them on this printer (T-08.1-01).

## Decision

The DNS redirect lives on **a Pi-hosted access point for the printer only** (option 3;
maintainer decision 2026-12-12). The provisioning script builds it, opt-in, with
`--local-broker`:

- `printer-ap`: a NetworkManager AP on `wlan0`, WPA2-PSK with CCMP only, band `bg`, a dedicated
  private subnet (default `10.207.0.1/24`), **manual** IPv4 (not NetworkManager's `shared`
  mode, which would start its own `dnsmasq` and turn on forwarding and NAT). The passphrase is
  generated once (or read from a file), stored root-only and never printed. The task refuses to
  run on the interface that carries the Pi's default route.
- `printer-dns`: `dnsmasq` (from `dnsmasq-base`, under its own unit), bound to the AP interface
  only: DHCP for the AP subnet with **no router option**, and DNS that answers Anker's two MQTT
  names and the printer's time-server names with the Pi's AP address and **NXDOMAIN for every
  other name**. Nothing is forwarded.
- `printer-time`: `chrony` serves the Pi's clock to the AP subnet only (`allow` the subnet,
  `binddevice` the AP interface).
- `mosquitto`: TLS-only listeners on loopback (for ankerctl) and the AP address (for the
  printer), no anonymous clients, per-client password logins, topic ACLs, a local CA.
- `printer-firewall`: ufw allows DHCP, DNS, NTP, MQTT and PPPP from the AP subnet on the AP
  interface, and denies routing through it.

**Outbound access for the printer: none by default.** Nothing on the AP has a route off the
subnet: DHCP offers no gateway, forwarding stays off, and ufw denies routed traffic on the
interface. The printer's firmware update checks (`ota.eufylife.com` in bigminer's capture), the
PPPP cloud relay and Anker's other endpoints fail fast with NXDOMAIN. Firmware updates need the
switch back to the cloud.

**WPA3 is not offered.** The Pi 3B's `brcmfmac` firmware shows no SAE support in AP mode and the
M5's support for WPA3 is undocumented; WPA2 with CCMP on a subnet that holds only the printer is
the setting both ends support. Protected management frames stay off for the same reason.

## Consequences

- **The printer leaves the home Wi-Fi.** While the local broker is in use it is on the AP and
  the Anker app cannot reach it, locally or through the cloud. **Undo:** `--cloud-broker`
  stops the AP, DNS, broker and renewal timer, removes the ufw rules, and re-renders ankerctl
  for the cloud in one step; the printer then has to rejoin the home Wi-Fi (printer screen or
  the Anker app), which is the one manual step.
- **`wlan0` is no longer a fallback uplink.** The reference Pi kept `wlan0` on the home network
  as a fallback since moving to Ethernet; the AP takes the radio, so a failed Ethernet link
  leaves the Pi reachable only on the console until it is fixed.
- **ankerctl reaches the printer over the AP subnet.** MQTT goes through loopback to Mosquitto;
  PPPP (camera, file transfer) goes to the printer's AP address on `wlan0`, a directly connected
  route. The printer's saved address in ankerctl's config must be its AP address: a reserved
  lease (`--printer-mac`) keeps it fixed at the start of the DHCP range.
- **PPPP LAN search and broadcasts:** ankerctl's LAN search broadcasts reach the AP subnet only
  through `wlan0`; whether the search finds the printer there is checked in sprint 8.1. A saved
  address works without the search.
- **The camera's UDP path:** the printer answers PPPP from changing source ports; the AP rules
  allow UDP from the AP subnet to the kernel's ephemeral range (tailscaled's port denied ahead of
  it), as the LAN rules do for the printer's LAN address.
- **Time:** `chrony` replaces `systemd-timesyncd` as the Pi's own time client (Debian packages
  conflict); the Pi keeps syncing over Ethernet and serves its clock to the printer, also while
  its own sources are unreachable (`local stratum 10 orphan`).
- **Firewall:** the AP rules carry the comment `ankerctl printer-ap` and are removed again by
  `--cloud-broker`. Without `ufw` enabled they are staged only, but the AP still has no route off
  the subnet.
- **Failure modes:** if the Pi is down, the printer has no network at all (it keeps printing a
  job it already has). If the AP does not come up, the printer cannot join and nothing else on
  the home network is affected. A household-wide record (option 1) would have failed every Anker
  client instead.
- **Reversibility:** the local broker's files and state stay on disk after `--cloud-broker`, so
  `--local-broker` brings it back without a new passphrase or CA.
