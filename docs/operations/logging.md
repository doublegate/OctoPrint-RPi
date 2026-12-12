# Logging and redaction

## Where logs go

| Source | Where | Retention |
|---|---|---|
| ankerctl | the systemd journal (`journalctl -u ankerctl`) | in RAM; lost on reboot (`Storage=volatile`, 32 MB cap) |
| Caddy access and error log | the journal (`journalctl -u caddy`), JSON | same |
| System logs under `/var/log` | log2ram (RAM, written to the card daily) | per logrotate |
| OctoPrint (when enabled) | `~/.octoprint/logs/` | OctoPrint's own rotation |

ankerctl's optional file logging (`ANKERCTL_LOG_DIR`) is **left unset**: the journal in RAM is the
log sink, so nothing is written to the SD card twice. From 1.17 ankerctl rotates its own log files
when the variable is set (`ANKERCTL_LOG_MAX_MB`, 10 MB, and `ANKERCTL_LOG_BACKUPS`, four), so the
provisioning script installs no logrotate file. Under gunicorn (1.17) ankerctl keeps no access log
of its own; Caddy's, with the redactions below, is the only one.

## What is redacted

Caddy's access log replaces two things before they are written:

- the `apikey` query parameter, which browsers send once to log in;
- the `X-Api-Key` request header, which slicers send on every upload.

Caddy already redacts `Authorization`, `Cookie` and `Set-Cookie` by default.

Verify after any Caddyfile change with a **marker** value, never the real key:

```sh
C=canary-$(date +%s)
curl -s -o /dev/null "https://<pi-host>.<tailnet>.ts.net/api/version?apikey=$C"
curl -s -o /dev/null -H "X-Api-Key: $C" -X POST https://<pi-host>.<tailnet>.ts.net/api/files/local
ssh <pi-host> "journalctl -u caddy --since -2min -o cat | grep -c $C"   # expect 0
```

## Reading logs without leaking secrets

- Never `cat /etc/ankerctl.env` or print a process environment. To use the API key in a command,
  read it into a shell variable on the Pi and pass it straight to `curl`.
- When masking output, mask by **value**, not by expected format: a different printer of the same
  data (YAML versus a Python dict) slips past a format-based filter.
- If a secret does reach the journal, `sudo journalctl --rotate && sudo journalctl --vacuum-time=1s`
  clears all stored journal data, then confirm with a search for the value (by hash).
