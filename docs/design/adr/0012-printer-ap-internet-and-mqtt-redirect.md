# ADR 0012: The printer's access point gives it internet, and its MQTT traffic is redirected by address

**Status:** accepted · **Date:** 2026-12-12 · **Tickets:** T-08.1-01, T-08.1-03, T-08.2-06,
T-08.2-07, T-08.2-08 (phase 8, v1.18.0) · **Amends:** [ADR 0011](0011-printer-access-point-for-the-local-broker.md)
(its "outbound access: none" decision; the access point itself stands)

## Context

ADR 0011 put the local broker's DNS redirect on a Pi-hosted access point (`wlan0`) for the
printer only, with **no route off the subnet**: DHCP without a gateway, NXDOMAIN for every name
except Anker's MQTT and time-server names, forwarding off. Sprint 8.1 tested that design on the
reference printer (AnkerMake M5, firmware V8111) on 2026-12-12. Findings:

1. **The printer does not finish Wi-Fi setup on an access point without internet.** Joining
   through the Anker app failed twice on the isolated AP. Setup needs Anker's app endpoint and the
   firmware's connectivity checks against several well-known public sites. With internet through
   the Pi (NAT out of the Ethernet uplink, DNS forwarded upstream, a DHCP router option) it joined,
   appeared in the app and ran its auto-leveling.
2. **DNS alone does not redirect it.** The printer resolved Anker's MQTT name through the
   DHCP-provided DNS and got the Pi, tried the Pi once (no broker was listening yet), then
   connected to **Anker's broker by IP address** on the same port. Any design that relies only on
   the name loses the printer to the cloud the first time the Pi's broker is slow or down.
3. **It accepts the local broker.** With TCP 8789 from the AP subnet redirected to the Pi
   (destination NAT), the printer completed a TLS 1.3 handshake with a certificate from the
   Pi's local CA carrying Anker's MQTT host name, logged in with a stable user name and password,
   and published its status every 3 seconds. Its subscriptions match the broker's topic trees.
   Its TLS client checks the certificate's host name; it did not insist on Anker's issuer.
4. **Joining through the Anker app re-binds the printer and rotates its MQTT key.** ankerctl's
   stored key went stale until the configuration was fetched again in its Setup tab.
5. The provisioning preflight refused to start while `wlan0` still held the Pi's home Wi-Fi
   connection as a secondary default route; it had to be taken down by hand, and brought back by
   hand after the switch back.

## Decision

The access point of ADR 0011 stays. Four things change:

- **Internet for the printer, through the Pi, by default.** With `--local-broker`, the AP
  subnet is masqueraded out of the Pi's uplink (the interface of the primary default route), and
  forwarding is on for it. DHCP hands out the AP address as the router, and `dnsmasq` forwards
  every name upstream except the ones it overrides (Anker's MQTT names, and the time-server names,
  which `chrony` on the Pi answers). `--printer-ap-internet off` restores ADR 0011's isolated AP
  for owners who accept that the printer cannot finish onboarding or reach Anker's other services
  there.
- **The printer's own network stays closed.** Routed traffic from the AP subnet may go to the
  internet only: ufw denies it to private, link-local and CGNAT ranges (the home LAN, the
  tailnet) ahead of the route allow. The Pi's own services on the AP stay limited to DHCP, DNS,
  NTP, MQTT and the PPPP replies, as in ADR 0011.
- **MQTT is redirected by address, not only by name.** TCP 8789 from the AP subnet to any
  address other than the Pi is rewritten to the Pi's broker (destination NAT in an nftables table
  of our own, persistent across reboots, removed by `--cloud-broker`). The name override stays, so
  the first connection attempt already lands on the Pi.
- **`wlan0` is taken over cleanly.** If it carries a station connection and another interface
  holds the primary default route, provisioning deactivates that connection, records it and turns
  its autoconnect off; `--cloud-broker` restores it. If `wlan0` is the only uplink, provisioning
  refuses, as before.

Joining the printer to the AP includes fetching ankerctl's configuration again (Setup tab) while
the AP has internet, because the app's setup rotates the printer's MQTT key.

## Consequences

- **The printer is no longer offline by construction.** It reaches Anker's cloud for anything
  except MQTT (app endpoints, the PPPP relay, firmware update checks). That keeps onboarding and
  the Anker app working, and it is what the firmware demonstrably needs; full cloud independence
  becomes a policy choice (`--printer-ap-internet off`, or blocking more at the firewall), tested
  in T-08.3-03.
- **The printer cannot reach the home LAN or the tailnet through the Pi.** The private-range
  denials keep a compromised or misbehaving printer away from the rest of the network; it sees
  the Pi's listed services and the internet.
- **Traffic leaves through the Pi.** The printer's cloud traffic is NATed through the Pi's
  Ethernet link. On a Pi 3B that is light (status messages and the odd app request); camera and
  file transfer stay on the AP subnet between the printer and ankerctl.
- **Name checks are the printer's only check on its broker.** Anyone who can redirect the
  printer's traffic can stand in for its broker, which is also why this design works without the
  printer's cooperation. The AP keeps that path inside the Pi: the redirect, the DNS and the
  broker are all on the Pi, and the printer's subnet holds nothing else.
- **A config fetch after every app setup.** Re-adding the printer through the Anker app (on any
  network) changes its MQTT key; ankerctl logs undecodable messages until its configuration is
  fetched again. The key backup from phase 3 has to be refreshed afterwards too.
- **Undo is still one step**, plus the printer's rejoin: `--cloud-broker` removes the NAT and
  redirect table, the forwarding drop-in and the route rules, stops the AP stack, and brings the
  recorded station connection on `wlan0` back.
