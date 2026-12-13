# Local MQTT broker (opt-in)

By default the printer and ankerctl both talk to Anker's cloud MQTT broker
(`make-mqtt.ankermake.com`, TCP 8789, TLS): status, progress, temperatures and every control.
v1.18.0 can replace it with a Mosquitto broker on the Pi, so nothing in the printing path
depends on Anker's cloud. It is **opt-in and off by default**; the cloud stays the default
broker, and one command switches back.

!!! warning "Live on the reference Pi, v1.18.0 not released yet"
    The printer-on session of sprint 8.1 (2026-12-12) confirmed that the M5 accepts the local
    broker once it has internet through the Pi and its MQTT traffic is redirected
    ([ADR 0012](../design/adr/0012-printer-ap-internet-and-mqtt-redirect.md)). The same evening
    the reference Pi was switched over with the provisioning below (internet, redirect, `wlan0`
    handover) and has run the printer on its own broker since. v1.18.0 is released after a print
    with the cloud blocked, a test with the AP's internet off and a 24-hour soak (maintainer decision 2026-12-13)
    ([what is still open](#what-is-verified-and-what-is-still-open)).

## How it fits together

The printer joins a Wi-Fi access point on the Pi's `wlan0` (the Pi itself stays on Ethernet).
The Pi hands it an address, answers its DNS lookups for Anker's broker with its own AP address,
serves it time, and terminates its MQTT connection in Mosquitto. ankerctl connects to the same
Mosquitto over loopback. Why an access point rather than a DNS record on the router:
[ADR 0011](../design/adr/0011-printer-access-point-for-the-local-broker.md). Why the AP gives
the printer internet and redirects its MQTT traffic by address:
[ADR 0012](../design/adr/0012-printer-ap-internet-and-mqtt-redirect.md).

```mermaid
flowchart LR
    subgraph AP["Printer AP: wlan0, WPA2, 10.207.0.0/24, internet only"]
        M5["AnkerMake M5<br/>DHCP lease"]
    end
    subgraph PI["Raspberry Pi 3B"]
        DNSMASQ["dnsmasq<br/>DHCP + DNS on wlan0"]
        CHRONY["chrony<br/>NTP on wlan0"]
        NFT["nftables ankerctl_printer<br/>DNAT 8789, NAT, forward filter"]
        MOSQ["Mosquitto :8789<br/>TLS, logins, ACL"]
        ANKERCTL["ankerctl"]
        CADDY["Caddy :443"]
    end
    LAN["Home LAN / tailnet<br/>(eth0, tailscale0)"]
    CLOUD["Anker cloud"]

    M5 -- "DHCP, DNS: make-mqtt.ankermake.com?" --> DNSMASQ
    DNSMASQ -- "10.207.0.1; other names forwarded upstream" --> M5
    M5 -- "NTP" --> CHRONY
    M5 -- "MQTT/TLS 8789 (to any address)" --> NFT
    NFT -- "redirected" --> MOSQ
    ANKERCTL -- "MQTT/TLS 127.0.0.1:8789" --> MOSQ
    ANKERCTL -- "PPPP (camera, files) over wlan0" --> M5
    LAN -- "HTTPS" --> CADDY --> ANKERCTL
    M5 -- "app setup, other cloud services (NAT via eth0)" --> CLOUD
    M5 -. "ufw route deny" .-x LAN
```

| Piece | Where | What it does |
|---|---|---|
| Access point | NetworkManager profile `ankerctl-printer-ap` on `wlan0` | WPA2-PSK (CCMP), 2.4 GHz, Pi at `10.207.0.1/24` (`--printer-ap-address`), IPv6 off; takes `wlan0` over from its Wi-Fi connection (see below) |
| DHCP and DNS | `ankerctl-printer-dns.service` (`dnsmasq`) | leases on the AP only, the Pi as the router; `make-mqtt.ankermake.com`, `make-mqtt-eu.ankermake.com` and the printer's NTP names resolve to the Pi; every other name is forwarded to the Pi's own resolvers (`--printer-ap-dns-upstream` to choose others). With `--printer-ap-internet off`: no router option, every other name NXDOMAIN |
| MQTT redirect, NAT | `ankerctl-printer-nat.service` loads the nftables table `ankerctl_printer` (`/etc/ankerctl-broker/printer-nat.nft`); forwarding drop-in `/etc/sysctl.d/91-ankerctl-printer-ap.conf` | TCP 8789 from the AP subnet to any other address goes to the Pi's broker (always); the AP subnet is masqueraded out of the uplink (the interface of the primary default route) and may be forwarded there only, never to private, link-local or CGNAT ranges (internet on) |
| Time | `chrony`, `/etc/chrony/conf.d/ankerctl-printer-ap.conf` | serves the Pi's clock on `wlan0` to the AP subnet only |
| Broker | Mosquitto, `/etc/mosquitto/conf.d/ankerctl-local-broker.conf` | TLS only on `127.0.0.1:8789` and `10.207.0.1:8789`; no anonymous clients; password logins; per-printer ACL (below); default log types spelled out, connections logged; password and ACL files `mosquitto:mosquitto` `0600` |
| Certificates | CA key `/etc/ankerctl-broker/ca.key` (root only), certs in `/etc/mosquitto/ankerctl/` | local CA (RSA, 10 years); broker certificate (397 days) for Anker's two MQTT names, `localhost`, `127.0.0.1` and the AP address; renewed weekly by `ankerctl-broker-cert.timer` within 30 days of expiry |
| Firewall | ufw, comment `ankerctl printer-ap` | DHCP, DNS, NTP, MQTT, PPPP from the AP subnet on `wlan0`; SSH and everything else on `wlan0` denied, ahead of the global SSH/HTTPS allows; routed traffic from the AP to `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `100.64.0.0/10` and `169.254.0.0/16` denied, then allowed out of the uplink only (internet on); any other routing in and out of `wlan0` denied |
| ankerctl | `/etc/ankerctl.env` | `ANKERCTL_MQTT_BROKER=local`, `ANKERCTL_MQTT_LOCAL_HOST=127.0.0.1`, `ANKERCTL_MQTT_LOCAL_PORT=8789`, `ANKERCTL_MQTT_LOCAL_CA_CERT=/etc/mosquitto/ankerctl/ca.crt`, `ANKERCTL_MQTT_LOCAL_USERNAME=ankerctl`, `ANKERCTL_MQTT_LOCAL_PASSWORD_FILE=/etc/ankerctl-mqtt.password` |

**Logins.** ankerctl logs in with its **own** broker account, `ankerctl`, never with the
Anker cloud credentials: the `mosquitto` task generates its password once into
`/etc/ankerctl-mqtt.password` (root, the service user's group, `0640`) and stores only a hash
in Mosquitto's password file. The hash is PBKDF2-SHA512 (`$7$`) with 1000 iterations and a
fresh 12-byte salt, the format the fork's `scripts/mqtt_broker_tool.py passwd` writes. The printer's own login (sprint 8.1: `eufy_fdm_<serial>`, with a password that stays the same) is given with
`--broker-printer-credentials FILE` (one line,
`username:password`). If it cannot be found, `--broker-printer-auth anonymous` admits clients
without a login, or with one the broker does not know (the printer may keep sending its
built-in login), **on the AP listener only**, still limited by the ACL; the loopback listener always requires one. The AP
holds only the printer and is WPA2-protected, but that is weaker than a login, so it is the
documented fallback, not the default. It also needs ufw **active** with the AP rules
(`printer-firewall`, `--enable-firewall`): the `mosquitto` task refuses it otherwise, and
`printer-firewall` fails instead of skipping when ufw is missing. Each listener is bound to its
interface as well (`bind_interface`), so the AP listener never answers on `eth0` or the tailnet.

**Topic ACL.** The printer logs in as `eufy_fdm_<serial>`; the provisioning script takes the
serial from that name (letters and digits only, otherwise it refuses the login) and gives the
printer its own four trees only: `/phone/maker/<serial>/#` (it publishes its status there) and
`/device`, `/smart` and `/server` under `maker/<serial>/#` (its commands and queries). ankerctl's
account gets the same trees of every printer the broker knows. Mosquitto's `%u` pattern cannot
strip the `eufy_fdm_` prefix, so the ACL holds one block per login. The anonymous fallback keeps
the ACL it had: the four trees of every serial for anonymous clients and for any login, because
its AP listener admits a printer that keeps sending a login the broker does not know, and
Mosquitto then checks the ACL under that name. Per-printer scoping needs the printer's login.

**Rotating a login.** Give the new printer login with `--broker-printer-credentials` (or log
ankerctl in again) and re-run the `mosquitto` task: the password file is rewritten whenever a
password differs from its stored hash, and Mosquitto restarts. A file written by an earlier
version (101 iterations, as `mosquitto_passwd` 2.0 writes) still verifies; the next run of the
`mosquitto` task rewrites it once at 1000 iterations with new salts (Mosquitto restarts on every
run of the task anyway, and 2.0 and 2.1 both read the count from each entry), and later runs
leave it alone.

**Secrets.** The AP passphrase, the printer's login and the CA key live in
`/etc/ankerctl-broker/` (root, `0700`; `state.env` `0600`) and are never printed. Read the
passphrase yourself when the printer needs it:

```sh
sudo grep '^AP_PSK=' /etc/ankerctl-broker/state.env
```

**Moving to a new SD card.** [`pi_state_transplant.py`](state-transplant.md) carries the
`broker` category when the host has one: `state.env`, the CA key, the CA certificate and
ankerctl's broker password. Then run the provisioning script with `--local-broker` on the new
card: it keeps the CA (so the printer's trust is unchanged) and renders the broker certificate,
the password file, the ACL and the AP, DNS and Mosquitto configs again from the recorded settings.

## Internet for the printer, and the MQTT redirect

The printer does not finish its Wi-Fi setup on an access point without internet: setup talks to
Anker's app service and the firmware checks its connectivity first. So by default
(`--printer-ap-internet on`) the Pi routes the AP subnet to the internet:

- DHCP hands out the Pi (`10.207.0.1`) as the router, and `dnsmasq` forwards every name except
  Anker's MQTT names and the time-server names to the Pi's own resolvers (from
  `/etc/resolv.conf`, loopback excluded; `--printer-ap-dns-upstream IP[,IP]` to choose; the
  task fails if it finds none). Where Tailscale owns `/etc/resolv.conf`, its MagicDNS address
  is skipped and the upstream comes from NetworkManager (`/run/NetworkManager/resolv.conf`).
  The overridden names are answered on the Pi for every record type: AAAA gets an empty answer
  (the AP is IPv4-only) instead of being forwarded.
- The AP subnet is masqueraded out of the uplink, the interface of the Pi's primary default
  route (Ethernet), and IPv4 forwarding is switched on by its own drop-in.
- Routed traffic from the printer may reach the internet only. Denied: the private,
  link-local and CGNAT ranges (the home LAN, the tailnet), the special-use ranges
  (`0.0.0.0/8`, `192.0.0.0/24`, `198.18.0.0/15`, `224.0.0.0/4`, `240.0.0.0/4`) and the
  uplink's own directly connected networks, so a LAN with public addressing stays unreachable
  too. ufw denies them ahead of its route allow; the nftables table drops them (and anything
  from the AP that is not leaving through the uplink, and anything towards the printer that is
  not a reply) on its own, so the isolation holds even while ufw is inactive. Its forward chain
  keeps policy accept, so other forwarding on the Pi (Tailscale, containers) is untouched.
- The uplink's networks are captured when the provisioning runs, from its addresses and
  scope-link routes. **Re-run the provisioning (`--local-broker`) after the uplink moves to
  another network**: it updates the table and replaces the ufw rules. (They are not
  rediscovered at boot, because the ufw rules, which must match, are static.)

The printer's MQTT traffic is redirected by **address** as well as by name: it may fall back to
Anker's broker by IP when the name it was given does not answer, so TCP 8789 from the AP subnet
to any address other than the Pi is rewritten to the Pi's broker (always, also without
internet). The printer's TLS client checks the broker's host name, so the local CA's broker
certificate carries Anker's MQTT names; the printer has no other check on its broker.

The table, its boot unit (ordered after ufw) and the forwarding drop-in survive reboots.
`--printer-ap-internet off` restores the isolated AP of ADR 0011 (no router, NXDOMAIN for every
other name, no NAT, forwarding drop-in removed; the redirect stays). **The printer then cannot
finish onboarding** or reach Anker's other services there; use it only for a printer that has
already joined. The choice is recorded: a later run keeps it.

## Taking over `wlan0`

If `wlan0` still holds the Pi's home Wi-Fi connection while Ethernet carries the primary
default route, `printer-ap` takes it over: it records the connection's name, turns its
autoconnect off and takes it down, then brings the AP up. `--cloud-broker` turns its autoconnect
back on and brings it up again. The task still refuses when `wlan0` carries the only or the
primary default route (that would cut the Pi off), or a route that is not a NetworkManager Wi-Fi
connection. Run the provisioning over Ethernet or the tailnet, not over `wlan0`'s own address.
A dry run shows the handover without making it.

## Before you start

- The Pi is on **Ethernet**. The AP takes `wlan0` (see above); the tasks refuse to run if
  `wlan0` carries the primary or only default route.
- **Back up** while the cloud works ([The AnkerMake cloud is gone](cloud-gone.md)): the printer
  keys cannot be fetched again later.
- ankerctl with the fork's broker setting (1.18, T-08.3-01). Older releases ignore the
  `ANKERCTL_MQTT_BROKER`/`ANKERCTL_MQTT_LOCAL_*` lines and keep using the cloud.
- The printer's MQTT login (sprint 8.1) in a root-only file, unless you use the anonymous
  fallback:

  ```sh
  sudo install -m 600 /dev/null /root/printer-mqtt.txt
  sudo nano /root/printer-mqtt.txt      # one line: username:password
  ```

- Optional: the printer's Wi-Fi MAC (printer screen or your router's client list), so it always
  gets the first DHCP address and ankerctl's saved address stays valid.

## Switch over

1. Preview, then provision (the AP comes up at the end of `printer-ap`; `wlan0` is handed over
   from the home Wi-Fi automatically, no need to take it down by hand):

    ```sh
    python3 provision_ankerctl_host.py --list --local-broker
    sudo python3 provision_ankerctl_host.py --dry-run --yes --local-broker \
        --only printer-firewall,printer-nat,printer-ap,printer-dns,printer-time,mosquitto,ankerctl-env,ankerctl-service \
        --printer-mac <printer-mac> --broker-printer-credentials /root/printer-mqtt.txt
    sudo python3 provision_ankerctl_host.py --yes --local-broker \
        --only printer-firewall,printer-nat,printer-ap,printer-dns,printer-time,mosquitto,ankerctl-env,ankerctl-service \
        --printer-mac <printer-mac> --broker-printer-credentials /root/printer-mqtt.txt
    sudo shred -u /root/printer-mqtt.txt   # the login is now in the root-only state file
    ```

    The settings are recorded: later runs (also without `--only`) keep them as long as
    `--local-broker` is given, and a plain run keeps ankerctl on the local broker.

    **Always switch over with the `--only` list shown.** Without it, the run also re-applies
    every other task (Caddy, firewall, SSH, the ankerctl environment and so on) with whatever
    flags this command line carries, not the ones the host was first provisioned with. The
    `ssh` task keeps an existing password fallback when neither `--ssh-password-fallback` nor
    `--no-ssh-password-fallback` is given; other tasks have no such memory.
2. **Join the printer to the AP**: on the printer (or through the Anker app), pick the SSID
   (default `ankerctl-printer`) and enter the passphrase. Watch it arrive:

    ```sh
    journalctl -u ankerctl-printer-dns -f      # DHCPACK, then queries for make-mqtt...
    journalctl -u mosquitto -f                  # "New client connected from 10.207.0.11 ..."
    ```

3. **Fetch ankerctl's printer configuration again** (Setup tab, with your Anker account), right
   away while the AP has internet: joining through the Anker app re-binds the printer and
   rotates its MQTT key, and until the config is fetched ankerctl logs "Failed to decode mqtt
   message" / "Padding is incorrect". Then refresh the key backup of
   [The AnkerMake cloud is gone](cloud-gone.md), because the old one holds the old key. As the
   user ankerctl runs as, from its checkout:

    ```sh
    cd ~/ankerctl
    .venv/bin/python ankerctl.py config export --encrypt -o ankerctl-backup-$(date +%F).zip
    ```

    (or **Setup → Account → Backup and Restore → Export**), and copy it off the Pi.
4. **Point ankerctl at the printer's AP address**, `10.207.0.11` with a reserved lease (the
   first address of the range). With ankerctl 1.18, **Setup → Find Printer on LAN** finds it:
   the search also goes to the directed broadcast address of every interface, `wlan0`
   included (fork [#109](https://github.com/doublegate/ankermake-m5-protocol/pull/109), and
   [#110](https://github.com/doublegate/ankermake-m5-protocol/pull/110) for the service's
   sandbox). If it does not, enter the address by hand: **Setup → Refresh Printer IP → Save IP**
   (`POST /api/printers/ip`), then **Reload Services**. Earlier builds sent the search out of
   the uplink only and had no IP field. Re-run the `firewall` task if you use its per-printer
   PPPP rule (the AP rule already allows PPPP from the AP subnet).
5. Check: the Home tab shows live temperatures; a control (light, home) answers; the camera
   streams; an upload with print starts.

## Switch back (one step)

```sh
sudo python3 provision_ankerctl_host.py --yes --cloud-broker
```

This stops and disables Mosquitto, the AP's DHCP/DNS, the certificate timer and the NAT unit
(the `ankerctl_printer` table goes with it), removes the forwarding drop-in (forwarding goes off
unless another sysctl file, such as Tailscale's, turns it on), takes the AP down (autoconnect
off), brings `wlan0`'s recorded Wi-Fi connection back (autoconnect on, connection up), removes
the chrony drop-in and the `ankerctl printer-ap` ufw rules recorded for the AP, drops the `ANKERCTL_MQTT_BROKER`/`ANKERCTL_MQTT_LOCAL_*` lines from `/etc/ankerctl.env`, and
restarts ankerctl on Anker's cloud broker. Then **rejoin the printer to the home Wi-Fi** (printer
screen or the Anker app) and set its LAN address in ankerctl again. Files, the CA and the
recorded settings stay, so `--local-broker` brings the same AP and certificates back. `chrony`
stays installed as the Pi's time client.

## What is verified, and what is still open

| Verified now (CI and the workstation) | Shown on the reference Pi with the printer (2026-12-12: sprint 8.1 and the switch-over) |
|---|---|
| Default provisioning unchanged: task list and `/etc/ankerctl.env` byte-identical to v1.17.0 | The M5 accepts the local broker: its TLS client checks the host name, which the broker certificate carries |
| `dnsmasq --test` accepts the rendered config (dnsmasq 2.91 trixie, 2.93); the real dnsmasq answers AAAA for the overridden names locally (empty answer, nothing forwarded) | Its MQTT login is stable, and its topics stay inside the four `maker` trees |
| `chronyd -p` accepts the drop-in (chrony 4.6.1 trixie) | It joins the WPA2 AP of the Pi 3B, but only with internet (ADR 0012) |
| A real Mosquitto (2.0.21 trixie, 2.1.2) with the rendered config: TLS logins accepted, wrong password, anonymous and plaintext refused; the fallback admits anonymous on the AP listener only | Its fallback to Anker's broker by IP is caught by the redirect |
| The broker certificate verifies against the CA, carries the expected names, keys `0600`/`0640` | Camera, controls and upload work over `wlan0` |
| `systemd-analyze verify` on the DNS unit; the AP profile is WPA2/CCMP, manual IPv4, no NAT | After a printer power cycle it is back on the broker in about 40 s; after a Pi reboot everything returns by itself, and `nftables.service` stays disabled |
| ufw rule set, removal on switch-back, no secret printed | Mosquitto 2.0.21 loads the password and ACL files without warnings |
| `nft` loads the `ankerctl_printer` table twice in a private network namespace; ufw route order (private denials before the internet allow); a real Mosquitto loads the `0600` password and ACL files without warnings and keeps the printer to its own serial's topics | The per-printer ACL passes the printer's status messages and ankerctl's commands |

Also shown on the reference Pi: "Find Printer on LAN" finds the printer at `10.207.0.11` with
ankerctl 1.18 (fork #109 and #110); before, the address had to be set by hand.

Still open (T-08.3-03): a print with the cloud blocked, internet off after onboarding
(`--printer-ap-internet off`), the host names the printer uses for firmware updates (for the
"internet on, firmware updates blocked" option, T-08.2-11), and the 24-hour soak. v1.18.0 was
released before these (maintainer decision 2026-12-13): they run in one printer-on session on
v1.19.0 final, and anything that fails is fixed in v1.19.1.

## Power cycles and reboots

Nothing needs doing by hand after either:

- **Printer switched off and on:** it rejoins the AP, gets its reserved address and is back on
  the Pi's broker about 40 s after power-on. While it is off, ankerctl's MQTT watchdog logs
  `No messages for 90 s ... reconnecting` and backs off; that is expected
  ([Troubleshooting](troubleshooting.md#console-messages-while-the-printer-is-switched-off)).
- **Pi rebooted:** the AP, `ankerctl-printer-dns`, `ankerctl-printer-nat` (started after ufw, so
  its table sits beside ufw's), the forwarding drop-in, chrony and Mosquitto all come back, the
  printer reconnects, and ankerctl is on the local broker again. `nftables.service` stays
  disabled: the table belongs to `ankerctl-printer-nat` alone.

## Troubleshooting

| Symptom | Check |
|---|---|
| `printer-ap` refuses: "carries this Pi's primary default route" | the Pi is not on Ethernet, or Wi-Fi has the lower route metric; fix the uplink first |
| `printer-ap` refuses: "not a NetworkManager Wi-Fi connection" | `wlan0` has a default route from outside NetworkManager; take it down yourself |
| `printer-firewall`/`printer-nat` refuse: "needs another uplink" | no default route besides `wlan0`; connect Ethernet, or `--printer-ap-internet off` |
| `printer-dns` fails: "no upstream DNS server" | `/etc/resolv.conf` lists only loopback (and no systemd-resolved list): pass `--printer-ap-dns-upstream` |
| The printer joins but has no internet (setup does not finish) | `systemctl status ankerctl-printer-nat`; `sudo nft list table ip ankerctl_printer`; `sysctl net.ipv4.ip_forward`; `sudo ufw status \| grep printer-ap` (the "no lan" denials, then the "internet" allow) |
| ankerctl: "Failed to decode mqtt message" / "Padding is incorrect" | the printer's MQTT key rotated when it joined through the app: fetch the config again in the Setup tab, then refresh the key backup (step 3) |
| The printer shows offline right after the switch-over | expected until it has joined the AP: it is still on the home Wi-Fi and talking to Anker's broker; join it (step 2) and watch `journalctl -u mosquitto -f` |
| "Find Printer on LAN" finds nothing | ankerctl before 1.18 searches out of the uplink only: enter the address in **Setup → Refresh Printer IP** (1.18) or upgrade |
| ankerctl logs `No messages for 90 s` every 90 s, then less often | the printer is off or not yet on the AP; the watchdog backs off and recovers by itself once the printer talks |
| The printer's lookups go to Tailscale's MagicDNS (`100.100.100.100`) and fail while `tailscaled` is down | provisioning before [#43](https://github.com/doublegate/OctoPrint-RPi/pull/43) took that resolver from a Tailscale-owned `/etc/resolv.conf`; re-run the `printer-dns` task, or pass `--printer-ap-dns-upstream` |
| ufw reports invalid syntax during `--cloud-broker`, and two `route deny` rules for `wlan0` stay behind | provisioning before [#38](https://github.com/doublegate/OctoPrint-RPi/pull/38) removed them with `ufw delete route`, which ufw rejects; update the script and run `--cloud-broker` again |
| After `--cloud-broker`, `wlan0` stays off the home Wi-Fi | the connection did not come back: `nmcli connection up id <name>` (the warning names it) |
| `printer-ap` refuses: "overlaps a network" | choose another `--printer-ap-address` |
| The AP does not come up | `nmcli connection up ankerctl-printer-ap`; `journalctl -u NetworkManager -b \| grep -i ap`; `iw dev` (only one AP plus one station on one channel) |
| The printer does not see the SSID | 2.4 GHz channel 1 to 11 only; try `--printer-ap-channel 1` or `11` |
| The printer joins but gets no address | `systemctl status ankerctl-printer-dns`; `journalctl -u ankerctl-printer-dns`; ufw allows UDP 67 on `wlan0` |
| No DNS query for `make-mqtt...` in the log | the printer may use a cached or hard-coded resolver (the redirect by address still catches its MQTT): capture (`tcpdump -i wlan0 port 53 or port 8789`) |
| Mosquitto does not start | `journalctl -u mosquitto`; it binds the AP address, which exists only once the AP is up (the unit retries every 10 s) |
| The printer connects, then "not authorised" | its login is missing or wrong: `--broker-printer-credentials`, or the anonymous fallback |
| ankerctl: certificate verify failed | `ANKERCTL_MQTT_LOCAL_CA_CERT` must be `/etc/mosquitto/ankerctl/ca.crt`; `openssl s_client -connect 127.0.0.1:8789 -CAfile /etc/mosquitto/ankerctl/ca.crt -servername localhost` |
| ankerctl: not authorised | `/etc/ankerctl-mqtt.password` was changed or removed: re-run the `mosquitto` task (it rewrites the password file when a password differs), then restart ankerctl |
| Camera does not connect | ankerctl's saved printer address must be the AP address; `sudo ufw status \| grep printer-ap` |
| The certificate expired | `systemctl list-timers ankerctl-broker-cert.timer`; `sudo python3 provision_ankerctl_host.py --yes --renew-broker-cert` |
