# Troubleshooting

## "HTTP Error 401: " when fetching the AnkerMake config

**Cause:** ankerctl's API-key gate, not the AnkerMake cloud. Pages load without the key, but every
write (including Setup → fetch config) needs it, and the browser's login cookie was missing.
The message has nothing after `401:` because HTTP/2 has no status text.

**Fix:** open `https://<pi-host>.<tailnet>.ts.net/?apikey=<KEY>` once in that browser. Since fork
commit `a8910f2` the cookie lasts a year. Details:
[Authentication and sessions](authentication-and-sessions.md).

## A slicer upload fails

| Symptom | Likely cause | Check |
|---|---|---|
| Test connection fails | wrong URL, or the machine is not on the tailnet | `curl https://<pi-host>.<tailnet>.ts.net/api/version` from that machine |
| 401 on upload | wrong or missing API key in the slicer | the key matches `ANKERCTL_API_KEY` |
| 413 on upload | file larger than the 100 MB cap | `UPLOAD_MAX_MB` in `/etc/ankerctl.env` (see [Caddy and slicer access](caddy-and-slicer-access.md) before raising it) |
| Upload takes a long time before failing | the printer is off or unreachable (the connection attempt times out) | power on the printer; `ankerctl pppp lan-search` |

## Status works, but the camera never loads

Temperatures and printer state update, but video (HD or SD) never starts, and the journal
repeats `Saved printer IP <address> is unreachable; attempting LAN search` followed by
`PPPP IP validation failed and LAN search found no match`.

**Cause:** the firewall drops the printer's PPPP replies. Status comes over MQTT, the camera and
light over PPPP on the LAN. Check: `sudo journalctl -k --since -10min | grep 'UFW BLOCK' | grep
SRC=<printer-address>`.

**Fix:** re-run the `firewall` task (`sudo python3 provision_ankerctl_host.py --yes --only
firewall`). Rules from before 2026-12 required the printer's source port 32108, which the
printer does not use for session replies. If the printer's address changed, update it in
ankerctl's Setup page first, and give the printer a DHCP reservation.

## Laggy, blocky video and a slow light toggle on Wi-Fi

The Pi 3B has one 2.4 GHz radio. Watching the stream sends the video over it twice (printer to
Pi, Pi to browser), and light commands queue behind it. On the reference Pi, pings to the router
went from 4 ms idle to 254 ms with an HD stream, with 5 % loss to the printer; on Ethernet they
stayed at 7 ms with no loss. **Fix:** connect the Pi by Ethernet. NetworkManager prefers it over
Wi-Fi without extra configuration.

## The web UI shows the printer offline

1. `journalctl -u ankerctl --since -10min` for MQTT or PPPP errors.
2. Is the printer on and on the LAN? `ankerctl pppp lan-search` from `~/ankerctl` finds it.
3. Which broker? **Setup → Printer MQTT Broker** (or `mqtt_broker` in
   [`/api/health/details`](monitoring.md)). With the cloud broker (the default), check the Pi's
   internet access. With the [local broker](local-mqtt-broker.md), check that the printer has
   joined the Pi's access point (`journalctl -u mosquitto -f` shows it connect); right after a
   switch-over it stays offline until it has.
4. Restart: `sudo systemctl restart ankerctl`.

## "Failed to decode mqtt message" / "Padding is incorrect"

ankerctl repeats this for every message from the printer. **Cause:** the printer's MQTT key
changed, usually because it was set up again through the Anker app (for example to join the
local broker's access point), which re-binds it and rotates the key. **Fix:** fetch the printer
configuration again in the Setup tab while the printer and the Pi have internet, then export a
fresh key backup (`ankerctl config export --encrypt -o FILE`): the old backup holds the old
key ([The AnkerMake cloud is gone](cloud-gone.md)).

## "Find Printer on LAN" does not find a printer on the Pi's access point

ankerctl before 1.18 broadcasts its LAN search out of the default-route interface only, so a
printer on the [local broker's access point](local-mqtt-broker.md) (`wlan0`) never hears it.
ankerctl 1.18 also sends to every interface's directed broadcast address and finds it. Either
way the address can be entered by hand: **Setup → Refresh Printer IP → Save IP** (1.18), then
**Reload Services**.

## Local broker provisioning

More symptoms with fixes (the access point, DNS, Mosquitto, certificates) are in
[Local MQTT broker → Troubleshooting](local-mqtt-broker.md#troubleshooting). Two came from the
first switch-over on the reference Pi and are fixed in the provisioning script:

- **The printer's DNS went to Tailscale's MagicDNS** (`100.100.100.100`) where Tailscale owns
  `/etc/resolv.conf`
  ([#43](https://github.com/doublegate/OctoPrint-RPi/pull/43)): re-run the `printer-dns` task;
  `--printer-ap-dns-upstream IP[,IP]` chooses the upstream explicitly.
- **ufw rejected the removal of the AP's route rules** as invalid syntax during
  `--cloud-broker` ([#38](https://github.com/doublegate/OctoPrint-RPi/pull/38)): update the
  script and run `--cloud-broker` again.

## Console messages while the printer is switched off

Normal with the printer off; nothing to fix:

| Message | Meaning |
|---|---|
| `MQTT: No messages for 90 s (... silent_count=N) — reconnecting in S s` | The printer has not spoken through the broker (the cloud's or the [local one](local-mqtt-broker.md); the same with either). After three silent periods ankerctl backs off (60 s, doubling to 5 min) and logs at INFO from then on. With ankerctl before 1.13.1, an open browser tab kept cancelling the back-off, so this repeated every 90 s. With 1.13.1, once the back-off began, the page reconnected about once a second (each a `GET /ws/mqtt` and `Service started while waiting for it to stop`); fixed in 1.13.2. From the fifth period on, these lines are logged at INFO, which the service's `-q` hides: a console that goes quiet during a long back-off is the watchdog waiting, not a hang |
| `GET /api/printer/runtime-state` 503 every 10 s with `Request needed a service that is not ready` | The page polls status while the watchdog waits to reconnect (up to 5 min). From 1.13.3 the 503 is immediate with a `Retry-After` header and no warning; before, each poll waited 5 s and logged one |
| `POST /api/printer/z-offset/refresh` 503 | Answered at once while the printer is silent (1.13.1; before, a 504 after the timeout) |
| `GET /api/history/<n>/thumbnail` 404 | The print's preview image was a link to the AnkerMake cloud, and those links expire. Prints sent through ankerctl since 1.12 keep a local copy; older ones show no preview. Before 1.13.1 this was a 502 on every page load |
| `WARNING: This is a development server` | ankerctl before 1.17 runs on Werkzeug's server behind Caddy. From 1.17 the unit runs gunicorn ([Web server and stopping](web-server.md)); if the warning remains after an upgrade, re-run the `ankerctl-service` task |

After switching the printer on, the Reconnect button on the Home tab ends the back-off at once.

## ankerctl restarted on its own

- `journalctl -u ankerctl -b` around the restart. `Main process exited` with a memory message
  means `MemoryMax` was hit. The peak since the service started is in
  `/sys/fs/cgroup/system.slice/ankerctl.service/memory.peak` (bookworm's systemd 252 has no
  `MemoryPeak` property).
- A reboot you did not trigger may be the hardware watchdog:
  `journalctl --list-boots` and the end of the previous boot.

## Memory limits show `infinity` or `[not set]`

The kernel memory controller is off. Add `cgroup_enable=memory cgroup_memory=1` to
`/boot/firmware/cmdline.txt` and reboot ([The Pi host](../infrastructure/pi-host.md)).

## Caddy

- `systemctl status caddy`; `journalctl -u caddy -p warning`.
- After editing the Caddyfile: `caddy validate --adapter caddyfile --config /etc/caddy/Caddyfile`,
  then `sudo systemctl reload caddy` (a reload keeps the old config if the new one fails).
- Certificate problems: `tailscale cert` must work on the Pi, and HTTPS must be enabled for the
  tailnet.

## OctoPrint does not see the printer

Expected: the M5 has no USB serial printing, so OctoPrint cannot connect to it directly. The
connector plugin in phase 9b (v1.20.0) is the fix ([OctoPrint bridge](../design/octoprint-bridge.md)).

## Uploads or API calls fail with "Too many failed API key attempts"

From ankerctl 1.12, a client that sends 10 wrong API keys within a minute is refused (HTTP 429
with `Retry-After`) for the rest of that minute, even with the right key. Signed-in browsers
are never refused. Usual causes: a slicer or Home Assistant still holding an old key after a
rotation. Update that client's key, then wait a minute.

If every client is refused at once, `ANKERCTL_TRUST_PROXY=true` is missing from
`/etc/ankerctl.env`: without it ankerctl sees every request as coming from Caddy. It then turns
the lockout off and logs a warning, so this should only happen on a hand-edited setup.
