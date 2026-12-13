# Slicer access through Caddy

How OrcaSlicer (or any slicer using the OctoPrint host type) reaches ankerctl on the Pi, and
the Caddy configuration that allows it.

## Connection settings

| OrcaSlicer field | Value |
|---|---|
| Host Type | `Octo/Klipper` |
| Hostname, IP or URL | `https://<pi-host>.<tailnet>.ts.net` |
| Port | none (HTTPS, 443) |
| API Key | `ANKERCTL_API_KEY` (see `docs/operations/authentication-and-sessions.md`) |
| HTTPS CA file | blank; the certificate is publicly trusted |

The slicer machine must be on the tailnet, unless the LAN site below is enabled.
`<pi-lan-ip>:4470` never works: ankerctl listens only on `127.0.0.1`.

### From the LAN without Tailscale (optional)

The provisioning script can add a second Caddy site for devices on the local network that are
not on the tailnet. It answers at the Pi's LAN address (and any local DNS names you give it),
uses a certificate from Caddy's own local CA, refuses every client outside the LAN network you
name, and imports exactly the same rules as the Tailscale site: basic auth for the UI, the
`X-Api-Key` slicer exemption, the upload cap and log redaction.

1. Give the Pi a fixed LAN address (a DHCP reservation), then on the Pi:

    ```sh
    sudo python3 ~/provision_ankerctl_host.py --yes --only caddy \
        --lan-site <pi-lan-ip>[,<local-name>] --lan-cidr <lan-network>/24
    ```

    The network must lie inside 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16 or an IPv6 ULA
    range, and an IP address given must lie inside it. Re-runs keep the LAN site (the Caddyfile
    records it); `--no-lan-site` removes it.

2. The task copies Caddy's local CA root to `/etc/caddy/local-ca-root.crt` (a public
   certificate, mode 0644). Fetch it to the slicer machine:
   `scp <pi>:/etc/caddy/local-ca-root.crt .`

3. In OrcaSlicer:

    | OrcaSlicer field | Value |
    |---|---|
    | Hostname, IP or URL | `https://<pi-lan-ip>` (or `https://<local-name>`) |
    | API Key | the same `ANKERCTL_API_KEY` |
    | HTTPS CA file | the `local-ca-root.crt` you fetched |

    Setting the file as OrcaSlicer's **HTTPS CA file** makes only OrcaSlicer trust it. **Do not
    import it into the operating system's trusted root store** (on Windows, "Trusted Root
    Certification Authorities"): it is a certificate authority with no name restrictions, so
    the device would then accept any website certificate the Pi's Caddy signs, for any name.
    A browser on the LAN shows a certificate warning; check the fingerprint against
    `openssl x509 -in /etc/caddy/local-ca-root.crt -noout -fingerprint -sha256` on the Pi and
    accept it for this site, or use the Tailscale address where Tailscale is available.

#### Options for the slicer's device view and browsers

OrcaSlicer's device tab is an embedded browser (WebView2 on Windows): it ignores the HTTPS CA
file, which covers only uploads and the connection test, and has nowhere to keep Caddy's
password. Two options for the LAN site fix both prompts:

| Option | Default | Effect |
|---|---|---|
| `--lan-auth ankerctl` | `basic` | No Caddy password on the LAN site: ankerctl's own sign-in page (API key, a one-year session, a lockout after 10 failures) is the gate, and every API, camera and WebSocket request without a session or key gets 401 from ankerctl. Sign in once in the device tab. Needs ankerctl 1.12 or later. The Tailscale site keeps both layers. |
| `--lan-ca pi` | `caddy` | The LAN certificate comes from this Pi's own CA (`/etc/caddy/lan-tls/`), which is **name-constrained** (critical `nameConstraints`) to the `--lan-site` addresses, with every name type the site does not use closed: it cannot vouch for any other name or address, so it is safe to add to an operating system's trust store. Its public certificate is `/etc/caddy/lan-ca.crt`. |

```sh
sudo python3 ~/provision_ankerctl_host.py --yes --only caddy --lan-auth ankerctl --lan-ca pi
```

The LAN addresses and network are kept from the earlier run. Then, on Windows, import
`lan-ca.crt` into **Trusted Root Certification Authorities** (double-click the file, Install
Certificate, Current User, Place all certificates in the following store), and point
OrcaSlicer's HTTPS CA file at the same file. Name constraints are enforced by Windows'
certificate validation (and so by WebView2, Edge and Chrome), as well as by OpenSSL; Firefox
uses its own store.

**Renewal is automatic.** The server certificate is valid for 397 days. With `--lan-ca pi` the
task installs a weekly timer (`ankerctl-lan-cert.timer`) that reissues it from the same CA within
30 days of expiry and reloads Caddy, so clients need nothing. The timer runs a root-owned copy of
the script in `/usr/local/lib/ankerctl-provision/`, never the copy in a home directory. Check it
with `systemctl list-timers ankerctl-lan-cert.timer` and `journalctl -u ankerctl-lan-cert`.
Changing the LAN addresses creates a new LAN CA, which clients must import again.
With `--lan-ca caddy`, keep Caddy's root out of OS trust stores, as above.

Plain HTTP on the LAN is deliberately not offered: the slicer would send the API key, which
controls the printer, unencrypted over the network on every upload.

## Upload size cap

**Before 1.11.2 (interim, 2026-11-28):** `UPLOAD_MAX_MB=50` (was 512). The audit's
BUG-02/PERF-01/PERF-02 found the upload path needed about 7× the file size in memory, enough to
get ankerctl OOM-killed on a Pi 3B. Flask enforces the cap through `MAX_CONTENT_LENGTH` before the
body is processed; a 51 MB upload returned **413** with ankerctl unaffected.

**Since 1.11.2:** uploads stream (one buffer of the final size, block-wise G-code scanning, lazy
32 KiB chunks). Measured on the reference Pi 3B, `ankerctl.service` cgroup, read, patch and
archive path (printer offline, so the transfer itself is not included; it uses constant memory):

| Upload | cgroup peak | Increase | Ratio |
|---|---|---|---|
| 20 MiB | 25 → 67 MB | +42 MB | 2.0× (includes request start-up) |
| 45 MiB | 67 → 138 MB | +71 MB | 1.5× |

On the workstation the same path measured 7.41× → 1.03× at 50 MiB (`benchmarks/bench_upload_path.py`
in the fork). The cap is now **100 MB**, rendered by the provisioning script: a 100 MB upload peaks
near 175 MB, which leaves room for a timelapse `ffmpeg` (150–300 MB) under `MemoryMax=640M`.
After a failed transfer the buffer of that one upload stays referenced until the next request
(bounded, not cumulative; tracked as T-05.2-05). Until that is fixed, the worst case is a failed
100 MB upload followed by a retry: about 25 + 100 + 150 ≈ 275 MB, which still fits under
`MemoryMax=640M` beside a timelapse `ffmpeg` (but exceeds the soft `MemoryHigh=448M`, so the
kernel throttles). A 100 MB upload and retry has not yet been measured on the Pi.

**End to end with the printer on** (2026-12-11, v1.14.0-rc.1, OrcaSlicer "Send", the Pi on
Wi-Fi). The time runs from OrcaSlicer starting the upload to ankerctl's answer, which comes after
the printer has the file:

| G-code | Slicer to Pi | Pi to printer | Total | ankerctl peak RSS |
|---|---|---|---|---|
| 20.3 MiB | about 25 s | about 30 s | about 57 s | 53 → 71 MB |
| 50.7 MiB | about 35 s | about 105 s | about 140 s | 54 → 99 MB |

Memory returned to the baseline within seconds; the Pi never had less than 571 MB available. The
printer leg (about 0.5 MiB/s) shared the Pi 3B's single 2.4 GHz radio; with the Pi on Ethernet a
4.3 MB print upload took 12 s. OrcaSlicer reports the upload finished when the Pi has the file.

## OctoPrint apps (ankerctl 1.19 and later)

ankerctl v1.19.0 (unreleased) serves part of OctoPrint's REST API
([ADR 0013](../design/adr/0013-octoprint-compatible-api.md)) and issues scoped application keys
([ADR 0014](../design/adr/0014-octoprint-api-keys-and-scopes.md)). The provisioning script then
lets a request past Caddy's password only when it carries a credential, which ankerctl checks
([ADR 0015](../design/adr/0015-caddy-paths-for-octoprint-clients.md)). It reads the version from
the checkout's `pyproject.toml`; for 1.18 or older, or an unreadable checkout, it renders the
Caddyfile exactly as before and warns. Development checkouts that still carry an older version
number (the fork raises it only at release) therefore render the pre-1.19 Caddyfile: test
OctoPrint clients on a release candidate such as `1.19.0rc1`.

| Request | Skips the password when | Body cap |
|---|---|---|
| `/api/server`, `/api/connection`, `/api/printer`, `/api/printer/command`, `/api/printer/tool`, `/api/printer/bed`, `/api/printer/printhead`, `/api/job`, `/api/files`, `/api/files/local/*`, `/api/settings`, `/api/printerprofiles`, `/api/currentuser`, `/api/login`, `/api/logout`, `/api/system/commands`, `/downloads/files/local/*` (the `refs.download` links in file entries) | it has an `X-Api-Key` header or `Authorization: Bearer <key>` | 64 KiB |
| `/api/files/local` (uploads) | the same (before 1.19: `X-Api-Key` only) | 105 MB |
| `GET /webcam/`, `GET /downloads/camera/current` | it has a `token` query parameter (the webcam token that `/api/settings` puts in the stream and snapshot URLs) | |
| `GET /plugin/appkeys/probe`, `POST /plugin/appkeys/request`, `GET /plugin/appkeys/request/*` | only with `--octoprint-pairing` (off by default) | 4 KiB on the request |
| everything else, including ankerctl's own routes that share a prefix (`/api/files/printer`, `/api/printer/gcode`, `/api/settings/camera`), `/api/printer/chamber`, `/api/printer/sd`, `/api/printerprofiles/<id>` and the approval pages `/plugin/appkeys/auth/*` and `/plugin/appkeys/decision/*` | never | |

Caddy checks only that the header or token is present. ankerctl validates it, answers 403 to a
wrong or out-of-scope key, and counts failures toward its lockout. Paths are exact; Caddy cleans
`..` and repeated slashes before matching, so a crafted path cannot reach a native route through
an exempt one. The access log now also writes `REDACTED` for the `token` query parameter; Caddy
already redacts `Authorization`.

The rules live in the shared snippets, so the Tailscale site and a LAN site with
`--lan-auth basic` behave the same. A LAN site with `--lan-auth ankerctl` has no Caddy password
to skip; it gets the same body caps and log redaction.

### Which client needs what

| Client | What to enter | Needs from Caddy |
|---|---|---|
| OrcaSlicer, PrusaSlicer (OctoPrint host type) | an application key with `read` + `files` (+ `control` for Send and Print) | `/api/version` and the upload: nothing new |
| Cura (OctoPrint Connection plugin) | pair from the plugin (with the Caddy user name and password in its fields, or with `--octoprint-pairing`), or paste an application key | the API paths and the webcam token |
| Home Assistant (`octoprint` integration) | pairs only; it has no field for a pasted key | the API paths, the webcam token and `--octoprint-pairing` |
| OctoPod and similar apps | an application key; the reverse-proxy user and password are optional | the API paths (no live push socket: REST snapshots only) |

### Pairing is opt-in

Home Assistant can neither send a password nor take a pasted key, so it needs the pairing
endpoints without the password. Enable that once:

```sh
sudo python3 provision_ankerctl_host.py --only caddy --octoprint-pairing
```

The choice is recorded in the Caddyfile (`# octoprint-pairing: on`) and kept on later runs;
`--no-octoprint-pairing` removes it. Even with it on, ankerctl answers the pairing endpoints only
while a signed-in user has opened the pairing window in Setup (5 minutes, one key), and a key is
issued only after that user approves the request in ankerctl's own page, which always keeps the
password. Cura and OctoPod can pair without it when their user name and password fields hold the
Caddy credentials.

**Never give a client the admin key** (`ANKERCTL_API_KEY`) for these routes: create an
application key per client instead, so one can be revoked without touching the others (see
[application keys](authentication-and-sessions.md#application-keys-and-pairing-ankerctl-119-and-later)).

## Why Caddy needs an exemption

Caddy fronts ankerctl with `basic_auth` (user `printer`). OrcaSlicer's OctoPrint client sends
only an `X-Api-Key` header (`OctoPrint::set_auth`) and has no basic-auth field, so Caddy
rejected every slicer request before it reached ankerctl.

## Caddyfile change (live 2026-11-28)

In `/etc/caddy/Caddyfile`, `basic_auth` applies to everything except `/api/version` and the
WebSockets under `/ws/*` (ankerctl 1.12 and later authenticates those before the upgrade; with
an older or unreadable checkout the provisioning script leaves them behind basic auth), and to
uploads that carry no `X-Api-Key` header (so anonymous requests never reach ankerctl; see
[ADR 0008](../design/adr/0008-header-gated-slicer-exemption.md)). Upload bodies are capped at
105 MB:

```caddyfile
@protected {
	not path /api/version
	not path /ws/*
	not {
		path /api/files/local
		header X-Api-Key *
	}
}
request_body /api/files/local {
	max_size 105MB
}

basic_auth @protected {
	printer <bcrypt hash>
}
```

The exemption is safe because ankerctl guards both paths itself:

- `GET /api/version` returns only a version banner (`OctoPrint 1.9.0`).
- `POST /api/files/local` requires a valid API key (401 otherwise). GET returns 405.

The previous file is at `/etc/caddy/Caddyfile.bak.20261128`. An older one, from initial
provisioning, is at `/etc/caddy/Caddyfile.bak.20260912164550`.

## Verification (from the workstation, 2026-11-28)

| Request | Result |
|---|---|
| `GET /`, `POST /api/ankerctl/config/login`, no credentials | 401 from Caddy |
| `GET /api/version` | 200, version banner |
| `POST /api/files/local`, no key or a wrong key | 401 from ankerctl |
| `POST /api/files/local`, valid key, no file | 400: auth passed, nothing reached the printer |
| `GET /api/version/../` with `--path-as-is` | 401 |

Log redaction, verified after the reload (backup of the previous file:
`/etc/caddy/Caddyfile.bak.20261128b`). A marker key sent as `?apikey=` was logged as
`apikey=REDACTED`, and sent as `X-Api-Key` it was logged as `REDACTED`. The marker appeared 0
times in `journalctl -u caddy`. Key copies logged before the filter remain in the volatile
journal until reboot or `sudo journalctl --rotate && sudo journalctl --vacuum-time=1s`.

## Maintenance

- Edit the Caddyfile and validate it as `pi`:
  `caddy validate --adapter caddyfile --config <file>`. Then install it with
  `sudo install -m 644 -o root -g root <file> /etc/caddy/Caddyfile && sudo systemctl reload caddy`.
  A reload keeps the old config if the new one fails.
- `/home/pi/provision_ankerctl_host.py` (task `caddy`) generates this Caddyfile. As of
  2026-11-28 it:
  - writes the slicer exemption;
  - **reuses the existing bcrypt hash**. Before, every run generated a new password and
    rewrote the file;
  - omits `tls internal` for `*.ts.net` hostnames, which get Tailscale certificates.

  - adds an access-log filter that writes `REDACTED` for the `apikey` query parameter and the
    `X-Api-Key` header. Caddy already redacts `Authorization`, `Cookie` and `Set-Cookie`,
    but logged `X-Api-Key` in plain text;
  - emits tab-indented output, so `caddy validate` raises no warnings and `caddy fmt`
    changes nothing.

  The script passes `ruff check` and `ruff format --check` (target Python 3.9, its stated
  minimum). Its `--dry-run` output (`--skip ankerctl-env`, which needs root) is identical to the
  pre-cleanup version apart from the Caddyfile size. `~/Caddyfile.new` is rendered by the
  script itself, so the installed file and a re-run agree byte for byte. Earlier versions:
  `/home/pi/provision_ankerctl_host.py.bak-2026-11-28` (original),
  `.bak-2026-11-28b` (exemption and hash reuse), `.bak-2026-11-28c` (log filter, before the cleanup). Run it as
  `sudo python3 provision_ankerctl_host.py --only caddy --hostname <pi-host>.<tailnet>.ts.net`
  (add `--dry-run` to preview).
- Rollback: `sudo cp -p /etc/caddy/Caddyfile.bak.20261128 /etc/caddy/Caddyfile && sudo systemctl reload caddy`.
