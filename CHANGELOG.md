# Changelog

All notable changes to this repository are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). Version numbers match the
[ankerctl fork](https://github.com/doublegate/ankermake-m5-protocol): each release is a matched
pair ([ADR 0005](docs/design/adr/0005-matched-version-numbers.md)).

## [Unreleased]

## [1.18.0] - 2026-12-13

Paired with [ankerctl 1.18.0](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.18.0), the local MQTT broker release (phase 8): with the
provisioning script's opt-in printer tasks the M5 joins an access point on the Pi's `wlan0`
(dnsmasq, chrony, NAT out of the uplink with private ranges denied, a redirect of Anker's broker
address to the Pi) and talks to a hardened Mosquitto 2 on the Pi with its own CA, a per-printer
ACL and password, instead of Anker's cloud broker. ankerctl's broker setting picks the local
broker, and `--cloud-broker` switches everything back in one step. The cloud broker stays the
default; nothing changes on a Pi that doesn't opt in. The switch-over on the reference Pi with the
printer on verified joining through the app, camera, light, uploads, LAN search over the AP, a
printer power cycle (back in about 40 s) and a Pi reboot. A print on the local broker and the
24-hour soak run in the printer-on session on v1.19.0 final (maintainer decision 2026-12-13).
Also in this release: the groundwork for v1.19.0's OctoPrint clients (ADRs 0013 to 0015, Caddy
rules and state-transplant entries that apply only to ankerctl 1.19 or later), and documentation
of the OctoPrint 2.0 research.

### Added

- **Caddy rules for OctoPrint clients** (T-09.3-04,
  [ADR 0015](docs/design/adr/0015-caddy-paths-for-octoprint-clients.md)): for ankerctl 1.19 or
  later, the provisioning script lets the listed OctoPrint-compatible paths past Caddy's password
  when the request carries `X-Api-Key` or a Bearer key (uploads now accept Bearer too), the two
  webcam routes when a GET carries a `token`, and, only with the new opt-in
  `--octoprint-pairing` (recorded in the Caddyfile, `--no-octoprint-pairing` to undo), the
  pairing endpoints for Home Assistant. JSON routes are capped at 64 KiB and the pairing request
  at 4 KiB; the access log also redacts `token`. ankerctl's own routes that share a prefix keep
  the password. For 1.18 or older the Caddyfile is byte-identical to before (golden tests).
- **Application keys and pairing** (T-09.3-05): how to create, pair, list and revoke keys, the
  scopes, the per-key webcam token, what to do when a key leaks and per-client setup, in
  [authentication and sessions](docs/operations/authentication-and-sessions.md); the Caddy
  paths and per-client needs in [slicer access](docs/operations/caddy-and-slicer-access.md).

- `ref-docs/octoprint-2.0-findings.md`: the sprint 9.1 research on OctoPrint 2.0 in one place (REST
  shapes, application keys, the connector API, what Cura, OrcaSlicer, PrusaSlicer, OctoPod and Home
  Assistant call, how Moonraker and Prusa-Link emulate it), with sources, versions and how each fact
  was established.

- **OctoPrint-compatible API design** (sprint 9.1: T-09.1-01, T-09.1-02, T-09.1-03): three decision
  records for v1.19.0. [ADR 0013](docs/design/adr/0013-octoprint-compatible-api.md) maps every
  OctoPrint endpoint ankerctl will serve (OctoPrint 2.0.3's shapes for unversioned clients) to its
  MQTT and archive state, with error semantics, upload behaviour, contract tests and a
  recommendation to move the connector plugin (part B) to its own minor release.
  [ADR 0014](docs/design/adr/0014-octoprint-api-keys-and-scopes.md) adds scoped, revocable
  application keys stored hashed, `Authorization: Bearer`, and OctoPrint's app-key flow with
  approval only in ankerctl's signed-in UI during a pairing window.
  [ADR 0015](docs/design/adr/0015-caddy-paths-for-octoprint-clients.md) lets the new routes past
  Caddy's password only with a key header or webcam token, and the pairing endpoints only on
  opt-in. Phase 9's sprint 9.2 and 9.3 tickets are refined to match.
- **Printer AP internet and MQTT redirect** (T-08.2-06, T-08.2-07;
  [ADR 0012](docs/design/adr/0012-printer-ap-internet-and-mqtt-redirect.md)): with
  `--local-broker` the AP now gives the printer internet through the Pi by default
  (`--printer-ap-internet on|off`, recorded): DHCP hands out the Pi as the router, dnsmasq
  forwards every name but Anker's MQTT and the time-server names to the Pi's own resolvers (or
  `--printer-ap-dns-upstream IP[,IP]`; it fails clearly when there are none), and a new
  `printer-nat` task loads an nftables table of its own (`ankerctl_printer`, by
  `ankerctl-printer-nat.service`, ordered after ufw) that masquerades the AP subnet out of the
  uplink (the interface of the primary default route) and filters forwarding to the internet
  only, plus a forwarding drop-in `/etc/sysctl.d/91-ankerctl-printer-ap.conf`. ufw denies routed
  AP traffic to `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `100.64.0.0/10` and
  `169.254.0.0/16`, the special-use ranges and the uplink's own on-link networks (captured at
  provisioning time) ahead of a route allow out of the uplink; the table's forward chain drops
  the same on its own (policy accept, drop rules only), so the AP stays isolated while ufw is
  inactive (automated security review of the PR). TCP 8789 from the AP subnet to any
  other address is redirected to the Pi's broker (DNAT), with or without internet.
  `--printer-ap-internet off` keeps ADR 0011's isolated AP.
- **`wlan0` handover** (T-08.2-08): when `wlan0` holds a Wi-Fi client connection and Ethernet
  carries the primary default route, `printer-ap` records the connection, turns its autoconnect
  off and takes it down before bringing the AP up (a dry run only shows it); it still refuses
  when `wlan0` is the primary or only uplink. `--cloud-broker` turns autoconnect back on and
  brings it up again.
- **Local MQTT broker, opt-in** (phase 8; T-08.1-02, T-08.2-01, T-08.2-04, T-08.3-02): the
  printer and ankerctl can use a Mosquitto broker on the Pi instead of Anker's cloud broker.
  Off by default: without the new flags the provisioning script renders exactly what v1.17.0
  rendered (the task list and `/etc/ankerctl.env` are compared with golden copies in the tests).
  The release stays held until the printer session of sprint 8.1 confirms the M5 accepts it.
  - [ADR 0011](docs/design/adr/0011-printer-access-point-for-the-local-broker.md): the DNS
    redirect lives on a Pi-hosted access point for the printer only (the Pi's `wlan0`), not on
    the home router, where a household-wide record would also redirect the Anker app.
  - `--local-broker` adds five tasks ahead of `ankerctl-env`: `printer-ap` (NetworkManager AP,
    WPA2-PSK with CCMP, manual IPv4 on `10.207.0.1/24` by default, no NAT or forwarding; refuses
    the uplink interface), `printer-dns` (dnsmasq on the AP only: DHCP without a router, Anker's
    MQTT names and the printer's NTP names to the Pi, NXDOMAIN for everything else),
    `printer-time` (chrony for the AP subnet only; it replaces systemd-timesyncd), `mosquitto`
    (OPS-19: TLS-only listeners on loopback and the AP address, no anonymous clients, PBKDF2
    password file, topic ACL, a local CA and a 397-day broker certificate renewed by a weekly
    timer) and `printer-firewall` (ufw rules on `wlan0`, routing denied). ankerctl gets
    `ANKERCTL_MQTT_BROKER=local` and the fork's `ANKERCTL_MQTT_LOCAL_HOST`, `_PORT`, `_CA_CERT`,
    `_USERNAME` and `_PASSWORD_FILE`: its own broker account `ankerctl` (password generated once
    into `/etc/ankerctl-mqtt.password`), never the Anker cloud credentials.
  - Hardening from the automated security review of the PR: each Mosquitto listener is also
    bound to its interface (`bind_interface lo` / the AP interface); the password file is
    rewritten whenever a password changes, not only when the set of users does (each stored
    hash is verified against the current password), so rotation works; the anonymous printer
    fallback is refused unless ufw is active with the AP rules; with `--local-broker` the
    `firewall` task and `printer-firewall` run first (before the AP exists; both AP tasks
    refuse the uplink interface or an overlapping subnet before changing anything), and `printer-firewall`
    fails without ufw in that mode; on the AP interface SSH and everything
    but the printer's services are denied ahead of the global SSH/HTTPS allows, and the task
    adds no SSH rule of its own (with `--enable-firewall` it turns ufw on only once the `firewall`
    task's SSH rule exists, else it leaves that to the `firewall` task); the anonymous
    fallback's AP listener has no password file (it also admits a printer that keeps sending an
    unknown login; the ACL stays); a changed AP interface or subnet removes the old interface's
    AP rules first; the certificate timer is re-enabled when switching back to the local broker;
    `printer-firewall`
    installs ufw when it is missing; the AP passphrase is written with keyfile escaping (and
    SSIDs with a backslash or semicolon are refused), so NetworkManager reads it unchanged.
  - `--cloud-broker` switches back in one step: stops and disables the stack, takes the AP down,
    removes the AP rules and re-renders ankerctl for the cloud.
  - Options: `--printer-ap-interface`, `--printer-ap-address`, `--printer-ap-ssid`,
    `--printer-ap-channel`, `--printer-ap-psk-file`, `--printer-mac`,
    `--broker-printer-credentials`, `--broker-printer-auth password|anonymous`,
    `--renew-broker-cert`. Recorded root-only in `/etc/ankerctl-broker/state.env` and kept on
    later runs. The AP passphrase and every login are never printed or put on a command line.
  - [Local MQTT broker](docs/operations/local-mqtt-broker.md): architecture, switch-over and
    switch-back runbooks, what is verified and what waits for the printer, troubleshooting.
  - CI installs dnsmasq, chrony and Mosquitto so the tests check the rendered configs with the
    real tools (`dnsmasq --test`, `chronyd -p`, a running Mosquitto with TLS logins).
- `pi_state_transplant.py` carries the local broker's state in a new `broker` category, only
  where it exists: `/etc/ankerctl-broker/state.env` and `ca.key` (root, `0600`; the directory is
  created `0700`), the CA certificate `/etc/mosquitto/ankerctl/ca.crt` (`0644`) and ankerctl's
  broker password `/etc/ankerctl-mqtt.password` (root, the service user's group, `0640`). The
  rest (broker certificate, password file, ACL, configs) is rendered again by
  `--local-broker`, so the printer keeps trusting the same CA. Mosquitto is stopped while the
  import writes, if it runs. The `mosquitto` task now also reissues a broker certificate that
  the current CA did not sign (`openssl verify`), so a CA restored onto a card that already had a
  broker never leaves the old certificate in service.

- **Sprint 8.1 results** (T-08.1-01, T-08.1-03: **go**): on 2026-12-12 the M5 (firmware V8111)
  accepted the Pi's broker. [ADR 0012](docs/design/adr/0012-printer-ap-internet-and-mqtt-redirect.md)
  records what changes because of it: the printer finishes Wi-Fi setup only on an access point
  with internet, and after the name override it falls back to Anker's broker by IP, so the AP
  gets NAT out of the uplink (private ranges denied) and a destination-NAT redirect of TCP 8789
  to the Pi. New tickets T-08.2-06 to T-08.2-09 and T-08.3-05; the fork's #102 and #103 tick
  T-08.2-02, T-08.2-03, T-08.3-01 and T-08.3-04.
- Performance reference: ankerctl v1.17.0 under gunicorn on the Pi (idle, one viewer, a 50 MiB
  upload through Caddy) and the corrected web-server benchmark, gunicorn against werkzeug.

### Changed

- **Release order** (maintainer decision 2026-12-13): the printer stays off until v1.19.0 final is
  on the Pi, so v1.18.0 releases without a print on the local broker; T-08.3-03's print with the
  cloud blocked, the OctoPrint clients' uploads (T-09.3-02) and the 24-hour soak run in one
  printer-on session on v1.19.0 final (sprint 9.6), and failures go into v1.19.1.
- **ankerctl `v1.19.0-rc.1` on the reference Pi** (2026-12-13): installed with the local broker
  kept, then `--only caddy --octoprint-pairing`; the live path checks over HTTPS are recorded in
  sprint 9.6 of phase 9.
- Soaks are 24 hours, not a week (maintainer decision 2026-12-13): v1.18.0 (T-08.3-03), phase 7's
  T-07.4-04, v1.20.0 (T-09.5-03) and v2.0.0's release candidates (T-12.3-01). Phase 8 (v1.18.0): new ticket T-08.2-11, an "internet on, firmware updates blocked" option for the
  printer's access point, built once the firmware download host names are captured (none seen in
  the printer's first 14 hours of DNS lookups on the AP).

- Sprint 9.3 (v1.19.0): T-09.3-01 (job and printer control) and T-09.3-03 (uploads, files, backups)
  ticked with the fork's #117 to #119; ADR 0013 notes where the write side deliberately differs from
  OctoPrint 2.0.3.

- Caddy (ankerctl 1.19+): `/downloads/files/local/*`, the download links in OctoPrint file
  entries, now skips the password when the request carries an application key, like the other
  OctoPrint paths; ankerctl checks the key's `read` scope. ADR 0015 amended (maintainer decision).

- **State transplant: ankerctl 1.19's OctoPrint files** (T-09.2-05, #53):
  `deploy/pi_state_transplant.py` names `octoprint_app_keys.json` (the hashed application keys),
  `octoprint_app_keys.secret` (their HMAC secret) and `octoprint_upnp_uuid` (Home Assistant's
  unique ID) among ankerctl's secret files, so a new card keeps paired apps and the Home
  Assistant device. They, `default.json`, `camera_token.key` and `flask_secret.key` are installed
  `0600` for `pi` whatever mode the archive records; older ankerctl without them is unaffected.
  [Moving to a new SD card](docs/operations/state-transplant.md) and
  [Files on the Pi](docs/reference/files.md) list the new files.
- **Sprint 9.2 done** (T-09.2-01 to T-09.2-07): ticked with the fork PRs #111, #112, #114 and #115
  on `dev/v1.19`; [ADR 0013](docs/design/adr/0013-octoprint-compatible-api.md) gains dated
  implementation notes where the code follows a real OctoPrint 2.0.3 over the ADR's wording
  (`Offline` connection state, `api.allowCrossOrigin`, `plugin` system commands,
  `/downloads/files/local/<path>`, 403 on the compatibility paths, three keys the contract tests
  found missing), and the three table cells that were plainly wrong are footnoted.
- **v1.19.0 staging on a release candidate**: sprint 9.6 installs `v1.19.0-rc.1` (`1.19.0rc1`)
  on the Pi before testing OctoPrint clients, because the Caddy gate reads the checkout's version
  and development builds still carry an older one; [Caddy and slicer
  access](docs/operations/caddy-and-slicer-access.md#octoprint-apps-ankerctl-119-and-later) says so.

- Release ceremony (`to-dos/README.md`): a documentation-currency gate for both repositories,
  run before every GitHub release and every install on the Pi, staged development builds included.

- Docs: OctoPrint is not installed on the reference Pi's current trixie card (only the rollback
  bookworm card has 2.0.2), so v1.20.0 installs 2.0.3 or newer fresh (T-09.5-04 reworded). The Pi
  host table now shows measured trixie values (2026-12-13).

- **Docs follow the local broker's switch-over on the reference Pi** (2026-12-12): the Pi host
  page lists the interfaces (`eth0` uplink, `wlan0` printer AP) and the broker's units; the
  network page, the architecture pages (a cloud-versus-local MQTT path diagram, new components,
  the AP trust boundary) and the deployment diagram show the printer on the Pi's AP; the local
  broker runbook drops the hand-run IP script for ankerctl 1.18's LAN search and Setup IP field,
  adds the key-backup refresh command and a power-cycle and reboot section, and lists what is
  still open; troubleshooting covers the MQTT key rotation after app onboarding, the printer
  offline before it joins the AP, the LAN search on the AP, the watchdog lines and the two
  provisioning fixes (#38, #43); the endpoints reference adds the broker's ports,
  `POST /api/printers/ip` and the health details' `mqtt_broker` and `online`; the backup pages
  say to export again after a key rotation; T-08.3-03 records its progress (not ticked); the
  security model and the cloud-independence design no longer describe v1.12.0 and sprint 8.1 as
  future.
- The site's home page status table is current again: the security fixes and releases v1.11.2 to
  v1.17.0 are shown as released, the local broker and the OctoPrint API as in development (new
  `status--progress` badge), and the later releases with their new version numbers.

- **Phase 9 part B gets its own release** (maintainer decision 2026-12-12, as ADR 0013
  recommended): v1.19.0 ships part A, the OctoPrint-compatible API; the OctoPrint 2.0 connector
  plugin and OctoPrint on the Pi (sprints 9.4 and 9.5, ticket IDs unchanged) move to **v1.20.0**
  in the new `to-dos/v1/phase-09b-v1.20.0-octoprint-connector.md`. The desktop apps move to
  v1.21.0 and the Wi-Fi signal and ranked features to v1.22.0 (phase files renamed); Train 2 is
  unchanged. `scripts/gen_traceability.py` accepts a letter suffix on phase file names, and the
  roadmap, design pages, ADR notes and traceability table follow.
- **Mosquitto hardening** (T-08.2-09): the default log types are written out (a single
  `log_type` line elsewhere no longer hides the connection lines); the password and ACL files
  are `mosquitto:mosquitto` `0600`, also when their content is unchanged (Mosquitto warned that
  future versions refuse root-owned or world-readable files); the ACL gives each login its own
  printer's topic trees only (the printer `eufy_fdm_<serial>`, ankerctl the trees of every
  printer the broker knows) instead of every printer tree for every client; the anonymous
  fallback keeps its previous ACL, as its AP listener admits unknown logins. A printer login
  must now be `eufy_fdm_<serial>` with a serial of letters and digits.
- `--cloud-broker` also stops the NAT unit and removes the `ankerctl_printer` table and the
  forwarding drop-in (forwarding stays on only where another sysctl file sets it) and removes
  the route rules recorded for the AP; a state file from before this change counts as an AP
  without internet. `printer-firewall` removes the recorded AP's rules first whenever the rule
  set changes (internet setting or uplink included), so old "no routing" denials never shadow
  the new allow.
- [Local MQTT broker](docs/operations/local-mqtt-broker.md) (T-08.3-05): internet and redirect,
  the `wlan0` handover and its undo, fetching ankerctl's config again after the Anker app joins
  the printer to the AP (it rotates the printer's MQTT key); the runbook no longer takes the
  Wi-Fi down by hand.
- CI installs nftables and allows unprivileged user namespaces, so the tests load the rendered
  table with the real `nft` in a private network namespace.
- The LAN certificate timer's removal keeps the shared root-owned script copy while the broker
  certificate timer still uses it.
- Broker password hashes use 1000 PBKDF2-SHA512 iterations, as the fork's
  `scripts/mqtt_broker_tool.py` writes (was 101). Existing entries with another count still
  verify; the next `mosquitto` run rewrites the file once at 1000 with new salts, after which it
  is left alone.
- `--ssh-password-fallback` is now three-way: without it or `--no-ssh-password-fallback`, the
  `ssh` task keeps the choice the existing drop-in records (a dry run says "keeping the existing
  password fallback"); `--no-ssh-password-fallback` turns the fallback off explicitly. A new host
  still gets no fallback by default.
- [Local MQTT broker](docs/operations/local-mqtt-broker.md): set the printer's AP address by
  hand (the Setup tab's LAN search does not reach the AP), always switch over with the `--only`
  list, and the verification table now records what the 2026-12-12 printer sessions showed.

### Fixed

- A full provisioning run without `--ssh-password-fallback` rewrote
  `/etc/ssh/sshd_config.d/10-ankerctl.conf` without `PasswordAuthentication yes` on a host
  provisioned with it (as the rebuild runbook does), silently removing the owner's fallback
  login. Found in a dry run of `--local-broker` without `--only` on the reference Pi.
- The printer AP's dnsmasq answered A queries for Anker's MQTT names and the time-server names
  locally but forwarded their AAAA queries upstream (dnsmasq 2.86 and later forward the types an
  `address=` line does not cover). Each overridden name now also has `local=/<name>/`, so every
  type is answered on the Pi (AAAA with an empty answer), with internet on and off.

- The printer AP's DNS forwarded to Tailscale's MagicDNS resolver on hosts where Tailscale owns
  `/etc/resolv.conf` (`100.100.100.100`, `fd7a:115c:a1e0::53`): the printer could resolve
  tailnet names, and its lookups failed whenever `tailscaled` was down. Those addresses are now
  skipped like loopback, and `/run/NetworkManager/resolv.conf` (the real servers) is read as a
  fallback. Found on the reference Pi in the switch-over session; `--printer-ap-dns-upstream`
  still overrides.

- `--cloud-broker` (and an AP interface or subnet change in `printer-firewall`) left the AP's
  two "no routing" denials in ufw: it ran `ufw delete route deny ...`, which ufw rejects as
  invalid syntax. Route rules are now removed with `ufw route delete ...`. Found in the sprint 8.1
  teardown on the reference Pi. To clean a host that already ran it:
  `sudo ufw route delete deny in on wlan0` and `sudo ufw route delete deny out on wlan0`.

## [1.17.0] - 2026-12-12

Paired with [ankerctl 1.17.0](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.17.0), the operations release (phase 7): a production web server
(gunicorn) with a clean `SIGTERM` shutdown, a shipped systemd unit with CPU, task and memory
limits, opt-in disk quotas and self-rotating logs, `/api/health/details` and a Prometheus
`/metrics` endpoint behind the API key, hash-verified installs (piwheels included), a non-root
container, a Home Assistant app (formerly add-on) with least privilege for Supervisor 2026.12, a
release pipeline that runs the full gate before publishing, and the five phase 6 follow-ups. The
provisioning script renders all of it for ankerctl 1.17 and keeps older releases working; an
existing Pi needs one run of `ankerctl-install,ankerctl-env,ankerctl-service`.

### Added

- **Provisioning for ankerctl 1.17** (sprint 7.4, T-07.4-01): the operations work of fork phase 7
  folded into `deploy/provision_ankerctl_host.py`.
  - `ankerctl-service` renders the unit from the checkout's version. From 1.17: gunicorn
    (`webserver run --server gunicorn`), `KillSignal=SIGTERM`, `KillMode=mixed`,
    `TimeoutStopSec=30`. Earlier releases keep the development server, `SIGINT` and 20 s, since
    they have neither the option nor a SIGTERM handler. Every release gets `CPUQuota=300%`,
    `TasksMax=256`, `UMask=0077`, `ProtectKernelModules=true`, `LockPersonality=true` beside the
    existing memory limits and sandboxing, and `Documentation=` points at the fork. The task now
    restarts ankerctl after a unit change, so the new unit is in force at once. Verified with
    `systemd-analyze verify` on the reference Pi (systemd 257), both variants.
  - `ankerctl-install` installs a lock with hashes (1.17 on) in pip's hash-checking mode from
    wheels only, piwheels first: `pip install --only-binary=:all: --require-hashes --index-url
    https://www.piwheels.org/simple --extra-index-url https://pypi.org/simple -r requirements.lock`.
    A lock without hashes (1.14 to 1.16) installs as before.
  - Opt-in disk limits: `--history-archive-max-mb`, `--timelapse-max-storage-mb`, `--min-free-mb`
    and `--timelapse-keep-raw-frames` write `PRINT_HISTORY_MAX_ARCHIVE_MB`,
    `TIMELAPSE_MAX_STORAGE_MB`, `ANKERCTL_MIN_FREE_MB` and `TIMELAPSE_KEEP_RAW_FRAMES` to
    `/etc/ankerctl.env` only when given; later runs keep them, `--no-disk-quotas` drops them, and a
    bad value stops the run before any task. No value is printed.
  - Logging is unchanged on purpose: `ANKERCTL_LOG_DIR` stays unset (the journal in RAM is the
    sink) and no logrotate file is installed.
- Operations pages: [Web server and stopping](docs/operations/web-server.md),
  [Monitoring](docs/operations/monitoring.md) (`/api/health`, and `/api/health/details` and
  `/metrics` with `X-Api-Key` on `127.0.0.1:4470`, no Caddy exemption) and
  [Disk space](docs/operations/disk-space.md).

### Changed

- The [SEC-15 resolution](docs/reviews/agy-audit/sec-15-resolution.md) marks its three residuals
  resolved in 1.17.0: hash-verified installs (fork #93), a non-root container (fork #91) and the
  add-on's pinned `BUILD_FROM` (fork #91). The `0.0.0.0` default and authentication without an API
  key stay for v2.0.0 (T-12.1-04, T-12.1-07).
- Phase 7 tickets the fork finished are ticked with their PRs; the one-week soak (T-07.4-04) stays
  open for the maintainer to schedule.

- **Home Assistant plans follow its 2026 changes** ([ADR 0010](docs/design/adr/0010-home-assistant-marketplace-and-apps.md)):
  HACS is retired and built in as the Marketplace (2026.11), Core takes new integrations only by
  invitation, and add-ons are now "apps" with a reduced default capability set, no multicast
  plugin and a Dockerfile-based build. Phase 18 (v2.6.0) now publishes the native integration
  through the Marketplace (`phase-18-v2.6.0-home-assistant-integration.md`, renamed from
  `...-hacs.md`); new ticket T-07.3-07 brings the app in line in v1.17.0.
- ankerctl v1.17.0 is [released](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.17.0) (15 PRs, fork #87 to #101) and runs on the reference Pi
  since 2026-12-12 13:27: gunicorn, `KillSignal=SIGTERM`, `KillMode=mixed`, the new limits in
  force, `/api/health` public, `/api/health/details` and `/metrics` 401 without the key and ready
  with it, footer v1.17.0, Tailscale and LAN sites verified, no errors. Phase 7 is closed except
  the one-week soak (T-07.4-04), which the maintainer schedules. ROADMAP and README record the
  release; the README's install example uses `v1.17.0`.
- ankerctl v1.16.0 runs on the reference Pi since 2026-12-12 08:39 (no errors; the footer shows
  the version; Tailscale and LAN sites, including the LAN sign-in page, verified). ROADMAP and
  README say so.

## [1.16.0] - 2026-12-12

Paired with [ankerctl 1.16.0](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.16.0),
the code-quality release (phase 6): the web layer split into Flask blueprints and ES modules, a
blocking lint gate with zero findings, test coverage 81% → 85% with a CI floor, mypy on the public
interfaces and one registry for every environment variable, with no intended behaviour change.
The provisioning script gains the LAN-site options
below; existing hosts need nothing unless they want them.

### Added

- **LAN site options for the slicer's device view and browsers.** OrcaSlicer's device tab is an
  embedded browser: it ignored the HTTPS CA file and asked for Caddy's password.
  - `--lan-auth ankerctl`: no Caddy password on the LAN site; ankerctl's own sign-in page is the
    gate (every API, camera and WebSocket request without a session or key gets 401). The
    Tailscale site keeps both layers. Needs ankerctl 1.12+, else basic auth stays.
  - `--lan-ca pi`: the LAN certificate comes from this Pi's own CA, created with a critical
    `nameConstraints` extension that permits only the LAN site's addresses and names and closes
    every name type the site does not use (no DNS names for an IP-only site, no IPs for a
    name-only one, no email or URI names), with `pathlen:0`, so it is safe in an OS trust store; public copy `/etc/caddy/lan-ca.crt`, keys
    in `/etc/caddy/lan-tls/` (CA key root-only, server key readable by the caddy group). A test
    signs certificates for other names with the CA key and checks OpenSSL rejects them. The
    server certificate (397 days) renews automatically: a weekly `ankerctl-lan-cert.timer`
    reissues it within 30 days of expiry and reloads Caddy, running a root-owned copy of the
    script (`--renew-lan-cert`), never the operator's copy in a home directory.
  - The Caddyfile now splits Caddy's basic auth (`ankerctl_auth`) from the proxy rules
    (`ankerctl_proxy`); `ankerctl_site` imports both. Both choices are recorded and kept by
    re-runs.

### Changed

- ankerctl v1.16.0 is released; installing it on the reference Pi follows. Phase 6 is closed: all 20 tickets
  ticked with their fork PRs (#48 to #83); the deferred items are tickets T-07.6-01 to T-07.6-05
  (the PPPP hot-path split with a benchmark, the grade-D functions and a complexity ceiling, the
  Z-offset query delay, annotating Flask views and CLI commands, rejecting nameless uploads early).
  ROADMAP and README record the release; the README's install example uses `v1.16.0`.

## [1.15.0] - 2026-12-11

Paired with [ankerctl 1.15.0](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.15.0),
the performance release (half the CPU per camera packet, faster history pages, no config reads
per request, one shared camera transcode, Pi-friendly timelapse assembly, the version in the web
footer), installed on the reference Pi on 2026-12-11. The provisioning script's `caddy` task
gains an optional LAN site; existing hosts need nothing unless they want it.

### Added

- **An optional LAN site in Caddy** for devices on the local network without Tailscale
  (`--lan-site <addresses> --lan-cidr <network>`): a certificate from Caddy's local CA (its root
  copied to `/etc/caddy/local-ca-root.crt` for slicers and browsers), only clients inside the
  given RFC 1918/ULA network, and the same rules as the Tailscale site through a shared Caddyfile
  snippet. Addresses and network are validated (no public networks, no Caddyfile syntax in
  names); re-runs keep the site, `--no-lan-site` removes it. Plain HTTP is not offered, since
  the slicer would send the API key unencrypted.
  The Tailscale site now names its certificate source (`get_certificate tailscale`), because
  with a second site Caddy stopped adding it implicitly; and the CA root is copied only if it
  is a regular, unlinked file holding nothing but PEM certificates.

### Changed

- ankerctl v1.15.0 is released and runs on the reference Pi (2026-12-11 19:28; history schema 3;
  video and the light toggle confirmed after the install).
  The printer-on staging run was waived by the maintainer; the "after" comparison moved to
  T-07.4-04. Phase 5's release sprint (5.5) is ticked; ROADMAP and README record it, and the
  README's install example uses `v1.15.0`.

## [1.14.0] - 2026-12-11

Paired with [ankerctl 1.14.0](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.14.0),
the modernization release (Python 3.13+, locked dependencies, armv7 CI, stable front-end
libraries, hardened container, BUG-19 and BUG-21), installed on the reference Pi on 2026-12-11
after a print day on v1.14.0-rc.1. The provisioning script's `firewall` task changes (below):
re-run it with `--only firewall` on an existing host.

### Added

- [SEC-15 resolution](docs/reviews/agy-audit/sec-15-resolution.md): how ankerctl 1.14.0 resolves
  the dependency, front-end and container findings, and the residual risk. New tickets for the
  residuals: T-07.3-05 (hash-verified installs, pinned add-on base), T-07.3-06 (non-root start)
  and T-12.1-07 (API key required by default).
- [Performance](docs/reference/performance.md#on-the-pi): phase 5's benchmarks on the Pi 3B,
  v1.14.0-rc.1 against `dev/v1.15` (720p packet CPU 2.0x, 50 MiB backlog drain 4.4x, history
  pages 8 to 10x at 5,000 rows, no config reads per settings request).
- Print-day results for ankerctl v1.14.0-rc.1 on the reference Pi (2026-12-11): end-to-end
  upload times and memory for 20 and 50 MiB ([Caddy and slicer
  access](docs/operations/caddy-and-slicer-access.md)); camera, timelapse and assembly figures
  with the printer on ([Performance](docs/reference/performance.md#with-the-printer-on-v1140-rc1-2026-12-11));
  notes on T-01.1-04 and T-04.4-05; new ticket T-05.4-04 (the timelapse keeps the camera feed
  open during a print).

### Changed

- ankerctl v1.14.0 is released and runs on the reference Pi (2026-12-11 18:28). The soak
  (T-04.4-05) was cut short at the maintainer's call after the print day, 2 days 17 hours in
  with no errors or restarts; the full one-week soak moves to T-07.4-04 (phase 7). ROADMAP, README and phase 4 record it; the
  README's install example uses `v1.14.0`.
- ankerctl v1.15.0-rc.1 (performance) is released as a pre-release; ROADMAP, README and phase 5
  record it.
- T-02.9-03 done: the DNS-rebinding host list is proposed upstream
  ([Django1982#142](https://github.com/Django1982/ankermake-m5-protocol/issues/142)).
- T-06.5-07 (fork-wide ruff cleanup) states why it stays in phase 6 now that its blocking
  condition is met, with the current baseline; ROADMAP notes it.
- ankerctl v1.14.0-rc.1 is staged on the reference Pi (trixie, Python 3.13.5) and its soak
  (T-04.4-05) has started. Staged checks: 401 without a key, strict CSP, a `Secure; HttpOnly;
  SameSite=Strict` cookie, cookie-only POSTs from a foreign or sibling origin refused (403),
  the new front-end assets served, no journal errors. ROADMAP and README status updated.

### Fixed

- **The camera never connected with UFW on.** The `firewall` task allowed the printer's UDP only
  from source port 32108, but the printer sends PPPP session replies from other, changing ports.
  UFW dropped them all: status (MQTT) kept working, the camera and light (PPPP) did not, and
  ankerctl logged `Saved printer IP … is unreachable`. Found on the reference Pi's first
  printer-on check since UFW was enabled. The rule now allows UDP from each printer's address,
  any source port, to the ephemeral range only; re-running the task replaces the old rules.
  The task warns that the printer needs a DHCP reservation, since the rule names its address.
  Troubleshooting covers the symptoms, and laggy video on the Pi's Wi-Fi.
- The `firewall` task no longer says "rules staged but ufw not enabled" when UFW is already
  active; it checks `ufw status` first and warns only if UFW is off or its state is unknown.

## [1.13.3] - 2026-12-08

Paired with ankerctl 1.13.3 (no socket leak on MQTT reconnects, immediate 503s during the
reconnect back-off). No change to the provisioning script or templates.

### Added

- `ROADMAP.md`: the status of every release at a glance, pointing into `to-dos/`.
- `to-dos/` sprint 3.6 records the patch releases 1.13.1 to 1.13.3 found from the Pi's console.

### Changed

- `to-dos/`: BUG-19 (T-02.5-05), BUG-21 (T-02.4-06) and the release-review follow-ups
  T-02.9-01, T-02.9-02 and T-02.9-04 are done (fork PRs #30 and #32 for v1.14.0, and the
  publication request on upstream PR #141); traceability regenerated.
- Troubleshooting: the status-poll 503s during the reconnect back-off, and why the console goes
  quiet during a long back-off (INFO lines hidden by `-q`).
- README: roadmap link points to `ROADMAP.md`; status rows for v1.13.x and v1.14.0; the quick
  start installs ankerctl `v1.13.3`.

## [1.13.2] - 2026-12-08

Paired with ankerctl 1.13.2 (service restarts that wait disconnected and keep the page's live
socket open). No change to the provisioning script or templates.

### Changed

- Troubleshooting: with ankerctl 1.13.1, once the MQTT back-off began, the console showed a
  `GET /ws/mqtt` and `Service started while waiting for it to stop` about once a second; that
  is fixed in 1.13.2, and the page now says so.
- The README quick start installs ankerctl `v1.13.2` (it still named `v1.12.0`).

## [1.13.1] - 2026-12-08

Paired with ankerctl 1.13.1 (quiet handling of a switched-off printer). No change to the
provisioning script or templates.

### Added

- Troubleshooting: what the console shows while the printer is switched off (the MQTT
  back-off, the Z-offset 503, 404 previews for old cloud links, the development-server
  warning).

## [1.13.0] - 2026-12-08

Paired with ankerctl 1.13.0, the cloud safety net: back up and restore the configuration with
the cloud-issued printer keys, and set ankerctl up with no cloud account. No change to the
provisioning script or templates.

### Added

- **Runbook: [The AnkerMake cloud is gone](docs/operations/cloud-gone.md)** (T-03.4-02): what
  to back up while the cloud works, what keeps working without it (measured on the reference
  Pi with the cloud blocked), and how to set up a new host from a backup or by hand.

### Changed

- **Backup and restore** now leads with `ankerctl config export` / `config import` and the
  Setup tab's Backup and Restore; the manual `tar | age` copy remains for older ankerctl.
- Phase 3 (v1.13.0) ticked; README status.

## [1.12.0] - 2026-12-08

The first public release, paired with ankerctl 1.12.0 (the fork's security release). Everything
below accumulated since the repository was published.

### Added

- **The full audit is published**: the main report, the seven viewpoint sub-reports, the
  adversarial review and the raw evidence under `docs/reviews/agy-audit/`, with host names,
  addresses, paths and key material replaced by placeholders. The to-dos and the traceability
  table link to it, and security findings carry their original titles again.
- **ADR 0009:** each fork release contains upstream's release of the same number; the
  release checklist compares the two before tagging.
- `.gitignore`: coverage data (`.coverage`, `htmlcov/`). Seven benchmark `default.json` files in
  the audit evidence stay out by the existing rule that keeps ankerctl configs out of commits.

- `docs/reference/performance.md`: before and after numbers of the v1.15.0 performance work
  (PPPP hot path, web requests, print history, cameras and timelapse) and the fork benchmarks that
  reproduce them; phase 5 tickets ticked with their results.
- `deploy/pi_state_transplant.py`: carries the reference Pi's secrets and data to a newly built
  SD card in one gpg-encrypted archive (ankerctl env and data, Caddy password hash, SSH host
  and user keys, Tailscale node state, Wi-Fi profiles, login password hashes); plaintext only
  in RAM, a verified SHA-256 manifest, owners and modes restored, replaced files kept, and
  nothing secret printed. The archive is not trusted beyond its encryption (paths, owners and
  modes come from fixed per-category rules). Documented in `docs/operations/state-transplant.md`.
- `.gitignore` excludes state archives, git bundles, NetworkManager profiles, Tailscale and SSH
  identities, env files, databases and passphrase files.
- Provisioning tasks from the reference Pi's root inventory: `tailscale-cert` sets
  `TS_PERMIT_CERT_UID=caddy` once (Caddy's `*.ts.net` certificate failed on a fresh card without
  it); `ssh` disables root login and X11 forwarding (checked with `sshd -t`), and with the opt-in
  `--ssh-password-fallback` keeps password logins as a fallback, overriding Imager's key-only
  choice; `wifi-powersave` keeps Wi-Fi power saving off. The rebuild runbook imports with
  `--skip wifi` and verifies that UFW is active (the old card had its rules staged but UFW off).
- Provisioning for Raspberry Pi OS trixie (T-04.4-01): the release comes from `/etc/os-release`
  (trixie Lite has no `lsb_release`); Tailscale from its `raspbian` (32-bit) or `debian` (64-bit)
  repository for that release; log2ram from azlux's matching suite, pinned with an apt
  preference; new `sysctl` task (`/etc/sysctl.d`, which trixie reads instead of
  `/etc/sysctl.conf`) and `cgroup` task (`cgroup_enable=memory` on the kernel command line, so
  the unit's memory limits apply). New opt-in `ankerctl-install` task (`--install-ankerctl`,
  `--ankerctl-ref`, `--ankerctl-repo`): clones or updates the fork and builds its venv as the
  service user, refuses a dirty checkout or a Python older than the checkout needs, and rebuilds
  a venv made for another Python. `git` and `python3-venv` join the packages. A dry run works
  where systemd or procps are missing (checked in a trixie container).
- Provisioning script (`deploy/provision_ankerctl_host.py`) for a hardened ankerctl host on a
  Raspberry Pi: sandboxed systemd unit with `KillSignal=SIGINT`, `MemoryHigh=448M` and
  `MemoryMax=640M`; Caddy with TLS, basic auth, a two-path exemption for slicers and access-log
  redaction of the API key; volatile journal, log2ram, hardware watchdog, UFW, Tailscale. It
  reuses the existing Caddy password hash, renders `caddy fmt`-clean output and is ruff-clean
  (Python 3.9 target).
- Documentation site (Zensical) with getting-started, architecture, infrastructure, operations,
  design (feature specs and six decision records), reference and roadmap sections; custom theme
  (graphite, circuit-board green, hot-nozzle amber; Inter and JetBrains Mono).
- Generated graphics (`scripts/build-graphics.py`): icon ladder and favicons from a hand-drawn
  SVG mark, banners and a social preview from AI-generated source art, illustrations, a Graphviz
  deployment diagram and two charts.
- Roadmap and plans (`to-dos/`): two release trains, v1.11.1 → v2.0.0 → v3.0.0, 22 phases, with
  a generated traceability table mapping all 136 review findings to tickets
  (`scripts/gen_traceability.py`, with a `--check` mode for CI).
- Review summaries: the multi-viewpoint audit (summary only until v1.12.0; see `SECURITY.md`) and
  the sibling-fork survey.
- `SECURITY.md` with the coordinated-disclosure policy, `CONTRIBUTING.md`,
  `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1), GPL-3.0 license.
- GitHub setup: CI (Markdown lint, link check, ruff, shellcheck, actionlint, gitleaks,
  traceability and graphics checks), Zensical deployment to GitHub Pages, Dependabot, issue and
  pull-request templates, the Antigravity (`agy`) pull-request reviewer pinned to Gemini 4 Neon,
  and `scripts/gh-repo-setup.sh` for the repository's description, topics and settings.
- Reference fetcher (`scripts/fetch-ref-docs.sh`) for upstream sources (OctoPrint, Moonraker,
  Caddy, Raspberry Pi documentation, Mosquitto, ankerctl forks, Zensical).

### Changed

- The reference Pi now runs Raspberry Pi OS trixie (Python 3.13) on a new SD card, rebuilt with
  the runbook and the state transplant (T-04.4-04); the bookworm card is the rollback. The runbook
  gained what the run taught: a first login that leaves `known_hosts` alone, checks that work on
  Lite (no `iw`, `sysctl` off the user `PATH`), a secrets check that never shows the key, and the
  certificate delay on the first HTTPS request.
- Provisioning: `ankerctl-install` installs from the fork's `requirements.lock` when the
  checked-out release has one, so the Pi gets the versions CI tested (T-04.1-05).
- README: a plug-and-play SD card highlight (ready, with the first hardware rebuild in sprint
  4.4), status rows for the trixie rebuild and the fork's v1.14.0 modernization, notes that UFW
  is active, and a runnable quick-start example with `--install-ankerctl`.
- Roadmap: the ankerctl fork requires **Python 3.13+ from v1.14.0** (was: drop 3.10/3.11 in
  v2.0.0), and the Pi's rebuild on Raspberry Pi OS trixie moves from v1.17.0 into v1.14.0
  (sprint 4.4) so the reference host can run it
  ([ADR 0007](docs/design/adr/0007-python-313-and-trixie-in-v1.14.md); ADR 0003's method stands).
  Work for v1.14.0 collects on the fork's `dev/v1.14` branch until v1.13.0 is tagged.

For ankerctl 1.11.2:

- Provisioning firewall: ankerctl 1.11.2 gives every PPPP session its own OS-assigned port, so
  the old rule for destination UDP 32108 matched nothing. The `firewall` task now allows UDP
  from each printer's address (read from ankerctl's config) with source port 32108 to the
  kernel's ephemeral range only, removes the old rule and any open "source port 32108" rule,
  and adds no PPPP rule until a printer is configured.
- `UPLOAD_MAX_MB` is rendered as 100 (was 512 in the script while the Pi ran an interim 50),
  sized from measurements of the streaming upload path on a Pi 3B (peak ~1.5x the file).
- Docs: measured upload memory, the new firewall rule, the cap, troubleshooting; phase 1 ticked
  off; follow-up T-05.2-05 for the buffer retained after a failed transfer.

### Security

- **Caddy's upload exemption needs an `X-Api-Key` header.** `POST /api/files/local` skips basic
  auth only when the request carries the header, so anonymous requests are answered by Caddy
  and never reach ankerctl; its body is capped at `UPLOAD_MAX_MB` + 5 MB, and the server gets
  read-header (10 s) and idle (2 min) timeouts (ADR 0008, amending ADR 0004).
- **`ANKERCTL_TRUST_PROXY=true`** is rendered into `/etc/ankerctl.env`: Caddy is the only way
  in, so ankerctl 1.12 makes the session cookie HTTPS-only and its wrong-key lockout sees each
  client instead of Caddy's loopback address. Older ankerctl ignores it.
- **WebSockets work through Caddy.** `/ws/*` is exempt from basic auth, because browsers do
  not answer a basic-auth challenge on a WebSocket handshake; ankerctl 1.12 refuses
  cross-origin and unauthenticated handshakes before the upgrade. The provisioning script
  reads the checkout's version and renders the exemption only for 1.12 or later; otherwise
  `/ws/*` stays behind basic auth with a warning (ADR 0008). The README quick start installs
  v1.12.0.
- SECURITY.md records the coordinated disclosure: reported 2026-11-29, fixed in ankerctl
  1.12.0, report published with this release.
- The provisioning script never prints secrets: it printed `ANKERCTL_API_KEY` whenever it
  rewrote `/etc/ankerctl.env` and printed newly generated Caddy passwords. A new password now
  goes to `/root/caddy-basic-auth-password.txt` (root, 0600) to be read once and deleted; an
  AST test guards every output call.

- Provisioning script: the captures directory inside the service user's home is now created as
  that user, and elsewhere root refuses symlinks and changes ownership without following them
  (previously a symlink planted by the service user could redirect a root `chown`).
- Provisioning script: backup archives are created with mode `0600` from the first byte and
  never overwrite an existing file; the docs no longer describe them as encrypted.

### Changed on the reference Pi (2026-11-28)

- Fixed the Setup page's empty `HTTP Error 401:` with persistent, key-bound browser sessions (fork
  commits `a8910f2`, `2d176d6`) and the print-history SQLite race (`1856632`).
- `UPLOAD_MAX_MB=50` as an interim cap (raised to 100 with 1.11.2); kernel memory controller
  enabled so the unit's limits are enforced.
- OctoPrint upgraded from 1.11.8 to 2.0.2 (kept disabled); its legacy global API key removed.

### Fixed

- Provisioning: `--hostname` now defaults to the site name already in `/etc/caddy/Caddyfile`
  (`printer.lan` only when there is none). A partial re-run such as `--only caddy` without the
  flag used to rewrite the site as `printer.lan`, taking HTTPS off the Pi's tailnet name.
- Provisioning: package installs keep configuration files that are already in place
  (`--force-confdef --force-confold`). The rebuild runbook imports the state transplant before
  provisioning, so `/etc/caddy/Caddyfile` existed when Caddy was installed: dpkg stopped at its
  conffile prompt and, without a terminal, apt failed (exit 100) with Caddy unconfigured.
- `--dry-run` as a normal user no longer stops with a traceback on root-only files such as
  `/etc/ankerctl.env`: that task is reported as not previewable without root and the rest of
  the dry run continues. Live runs still stop on any permission error.
