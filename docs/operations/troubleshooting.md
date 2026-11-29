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

## The web UI shows the printer offline

1. `journalctl -u ankerctl --since -10min` for MQTT or PPPP errors.
2. Is the printer on and on the LAN? `ankerctl pppp lan-search` from `~/ankerctl` finds it.
3. MQTT goes through the AnkerMake cloud today: check the Pi's internet access.
4. Restart: `sudo systemctl restart ankerctl`.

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
connector plugin in phase 9 is the fix ([OctoPrint bridge](../design/octoprint-bridge.md)).

## Uploads or API calls fail with "Too many failed API key attempts"

From ankerctl 1.12, a client that sends 10 wrong API keys within a minute is refused (HTTP 429
with `Retry-After`) for the rest of that minute, even with the right key. Signed-in browsers
are never refused. Usual causes: a slicer or Home Assistant still holding an old key after a
rotation. Update that client's key, then wait a minute.

If every client is refused at once, `ANKERCTL_TRUST_PROXY=true` is missing from
`/etc/ankerctl.env`: without it ankerctl sees every request as coming from Caddy. It then turns
the lockout off and logs a warning, so this should only happen on a hand-edited setup.
