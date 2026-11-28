# ankerctl API-key logins on the Pi

How the ankerctl web UI on the Raspberry Pi 3B authenticates browsers, why the Setup page's
AnkerMake config fetch failed with `HTTP Error 401:` (with nothing after the colon), and the fix now deployed.
Background research (maintainer-only): `private/research/ankerctl-config-login-401.md`.

## Host layout

| Item | Value |
|---|---|
| Host | Raspberry Pi 3B, Raspbian 12 (bookworm), armv7l, Python 3.11.2 |
| Addresses | LAN `<pi-lan-ip>`; Tailscale machine `<pi-host>`; `https://<pi-host>.<tailnet>.ts.net` |
| Service | `ankerctl.service` (`/etc/systemd/system/ankerctl.service`), user `pi` |
| Code | `/home/pi/ankerctl`, clone of `doublegate/ankermake-m5-protocol` on `main` |
| Settings | `EnvironmentFile=/etc/ankerctl.env` (root:root 0600) |
| Config dir | `/home/pi/.config/ankerctl/` (`default.json`, `flask_secret.key`, history/filament DBs) |
| Listener | `127.0.0.1:4470`, reachable from outside only through Caddy (see `docs/operations/caddy-and-slicer-access.md`) |

`/etc/ankerctl.env` sets `ANKERCTL_API_KEY`, `FLASK_SECRET_KEY`, `FLASK_HOST`, `FLASK_PORT`,
`PRINTER_INDEX` and `ANKERCTL_DEV_MODE`. The API key exists only there; `default.json` holds
none.

## How browser authentication works

With `ANKERCTL_API_KEY` set, ankerctl's `_check_api_key` hook allows page loads (GET) but
requires authentication for every write, including `POST /api/ankerctl/config/login`.
A browser authenticates by opening any page once with `?apikey=<KEY>`. ankerctl then sets
a session cookie and redirects to the clean URL. Slicers send the key as the `X-Api-Key` header.

## The 401, and the fix

The session cookie used to be a browser-session cookie, so the login ended when the
browser closed, and every later write returned 401. The fix is fork commit `a8910f2`
(`fix(web): keep API-key logins across browser restarts`):

- `_mark_session_authenticated()` in `web/__init__.py` sets `session.permanent = True` and is
  used at all four login sites: `?apikey=`, login-file import, slicer-login import, and
  cloud login.
- `PERMANENT_SESSION_LIFETIME` defaults to 365 days unless `FLASK_PERMANENT_SESSION_LIFETIME`
  (seconds) is set. Flask renews the expiry on each request, so the login lapses only after
  a year without use.
- Regression test:
  `tests/test_security_validation.py::TestAuthenticationBypass::test_api_key_session_survives_browser_restart`.
  `make check` on Python 3.11: 520 passed, 15 skipped.

Verified on the Pi after the restart (2026-11-28): the cookie is
`Set-Cookie: session=...; Expires=<one year ahead>; HttpOnly; Path=/; SameSite=Strict`, and
that cookie alone lets `POST /api/ankerctl/config/login` through (HTTP 200).

## Sessions are bound to the key (fork `2d176d6`, deployed 2026-11-28)

The session also stores `api_key_fp`, an HMAC-SHA256 of the API key keyed by the Flask secret
and truncated to 128 bits. Flask cookies are signed but not encrypted, so the key itself
never goes in the cookie. `_session_is_authenticated()` accepts a session only when that
fingerprint matches the key currently configured. It is used by `_check_api_key`, the
`/video` handler and the websocket auth check. Consequences:

- Changing `ANKERCTL_API_KEY` (then restarting) logs out every browser that used the old key.
- On first deployment, existing cookies carry no fingerprint, so each browser needs one more
  `?apikey=` visit.

Tests: `test_rotating_api_key_invalidates_existing_sessions`,
`test_session_without_key_fingerprint_is_rejected`, `test_session_stores_no_plain_api_key`.

Verified on the Pi after the restart (13:12 EST):

| Check | Result |
|---|---|
| Fresh `?apikey=` cookie | one-year `Expires`, write gets 200 |
| Validly signed cookie with `{authenticated: True}`, no fingerprint | 401 |
| Same signing, correct fingerprint (control) | 200 |

The same deployment includes fork `1856632` (`fix(history): hold the store lock inside
_connect()`), which fixes the SQLite race in the shared print-history connection.

## Operating notes

- **Each browser or device** needs `https://<pi-host>.<tailnet>.ts.net/?apikey=<KEY>`
  once. It needs it again only after clearing cookies, a year without use, or a change of
  `FLASK_SECRET_KEY`.
- **Reading the key.** Run this in your own terminal, not in an agent session:
  `ssh <pi-host> 'tr "\0" "\n" </proc/$(pgrep -u pi -f "ankerctl.py.*webserver"|head -1)/environ | sed -n "s/^ANKERCTL_API_KEY=//p"'`
- **Logging out every browser:** change `FLASK_SECRET_KEY` in `/etc/ankerctl.env`, then
  `sudo systemctl restart ankerctl`. Changing `ANKERCTL_API_KEY` (then restarting) does the
  same. Update the slicer's API key field too.
- **Shorter lifetime:** set `FLASK_PERMANENT_SESSION_LIFETIME=<seconds>` in `/etc/ankerctl.env`
  and restart.
- **Updating:** `cd ~/ankerctl && git pull --ff-only`, then `sudo systemctl restart ankerctl`.
  The checkout was clean at `2d176d6` on 2026-11-28. With an SSH alias for the Pi in
  `~/.ssh/config`: `ssh -t <pi-host> sudo systemctl restart ankerctl`.
- **Rollback of this fix:** `git -C ~/ankerctl revert a8910f2` (or check out `90b18c3`), then
  restart. A copy of the pre-fix `web/__init__.py` is at
  `/home/pi/ankerctl-web-__init__.py.bak-2026-11-28`.

## Still open

- `static/ankersrv.js` shows `HTTP Error ${status}: ${statusText}`. `statusText` is always
  empty over HTTP/2, so it should show the JSON `error` from the response body instead.
