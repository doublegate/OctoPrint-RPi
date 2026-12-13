# ADR 0015: OctoPrint clients pass Caddy's password only by carrying a credential, and pairing stays opt-in

**Status:** accepted · **Date:** 2026-12-12 · **Tickets:** T-09.1-03 (phase 9, v1.19.0) ·
**Extends:** [ADR 0004](0004-caddy-exemption-for-slicers.md), [ADR 0008](0008-header-gated-slicer-exemption.md)

## Context

Caddy puts HTTP basic auth in front of ankerctl on the Tailscale site (and on the optional LAN
site unless it runs with `--lan-auth ankerctl`, where ankerctl's own sign-in is the only gate).
Today three things pass without the password:

- `GET /api/version` (a version banner);
- `/ws/*`, which ankerctl authenticates before the upgrade (ADR 0008);
- `POST /api/files/local` **only when the request carries an `X-Api-Key` header** (ADR 0008),
  with the body capped at 105 MB.

ADR 0004 requires every further exemption to be justified path by path. The OctoPrint-compatible
API ([ADR 0013](0013-octoprint-compatible-api.md)) and application keys
([ADR 0014](0014-octoprint-api-keys-and-scopes.md)) add routes that clients call. What each
client can send (read in their source, 2026-12-12):

| Client | Basic auth | Key header | Needs past Caddy without the password |
|---|---|---|---|
| OrcaSlicer, PrusaSlicer (OctoPrint host type) | no (only as `user:pass@` in the URL) | `X-Api-Key` | `/api/version`, `/api/files/local`: already exempt |
| Cura OctoPrint plugin | **yes** (user name and password fields) | `X-Api-Key` | nothing, if the Caddy credentials are entered; otherwise the API routes, the webcam stream and the pairing flow |
| Home Assistant `octoprint` | no | `X-Api-Key` | the API routes it polls, the webcam URLs, and the pairing flow (it has no field for a pasted key) |
| OctoPod | **yes** (for reverse proxies) | `X-Api-Key` | nothing |
| Phase 10 desktop apps (ours) | can | `X-Api-Key` or Bearer | the API routes |
| Part B connector plugin | | | nothing: it runs on the Pi and talks to ankerctl on `127.0.0.1` directly |

A browser `<img>` or a media player fetching an MJPEG URL sends no custom header, so the webcam
routes cannot be gated by a key header.

## Decision

The default stays ADR 0008's set. Every new exemption is gated on a **credential the request
carries**, so anonymous requests are still answered by Caddy and never reach ankerctl; ankerctl
then validates that credential (Caddy only checks that it is present). Nothing becomes reachable
without any credential, except the pairing endpoints, and those only when the operator opts in.

1. **OctoPrint API routes, header-gated.** These exact paths skip basic auth when the request
   has an `X-Api-Key` header or an `Authorization: Bearer` header:
   `/api/server`, `/api/connection`, `/api/printer`, `/api/printer/command`, `/api/printer/tool`,
   `/api/printer/bed`, `/api/printer/printhead`, `/api/job`, `/api/files`, `/api/files/local`,
   `/api/files/local/*`, `/api/settings`, `/api/printerprofiles`, `/api/currentuser`,
   `/api/login`, `/api/logout`, `/api/system/commands`.
   ankerctl's native routes that share a prefix (`/api/printer/gcode`, `/api/files/printer`,
   `/api/settings/*` and the rest) are **not** in the list and keep the password, as do
   `/api/printer/chamber` and `/api/printer/sd` (no client needs them).
   *Why safe:* the request reaches only the compatibility layer, which accepts the admin key or
   an application key within its scopes and answers 403 otherwise; failures count toward
   ankerctl's lockout; the drain that ADR 0008 guarded against is gone since gunicorn replaced the
   development server in v1.17.0.
2. **The upload exemption accepts Bearer too**: `/api/files/local` skips basic auth with either
   header, with the 105 MB cap unchanged.
3. **Webcam routes, token-gated.** `/webcam/` and `/downloads/camera/current` skip basic auth for
   GET requests that carry a `token` query parameter (the per-key webcam token of ADR 0014, or the
   camera token). *Why safe:* the token is valid only for these two read-only routes, ankerctl
   validates it and counts failures toward the lockout, and revoking the application key revokes
   its token.
4. **Pairing endpoints, opt-in.** With the provisioning option `--octoprint-pairing` (off by
   default, recorded like the LAN-site options), `GET /plugin/appkeys/probe`,
   `POST /plugin/appkeys/request` and `GET /plugin/appkeys/request/*` skip basic auth, with
   request bodies capped at 4 KB. This is for Home Assistant, which can neither do basic auth nor
   take a pasted key. *Why safe:* ankerctl accepts requests only inside a pairing window that a
   signed-in user opened (5 minutes, one key), issues a key only after that user approves in an
   authenticated page, bounds pending requests and rate-limits them per address, and the poll
   needs a 256-bit token. The approval routes (`/plugin/appkeys/auth/*`,
   `/plugin/appkeys/decision/*`) always keep the password.
5. **Bodies and logs.** JSON routes in item 1 get a 64 KB body cap (uploads keep 105 MB). Caddy's
   access-log filter adds the `token` query parameter to the redacted `apikey` and `X-Api-Key`;
   Caddy already redacts `Authorization`.
6. **Both sites.** The rules live in the shared `(ankerctl_site)` snippet, so the Tailscale site
   and a LAN site with `--lan-auth basic` behave the same. A LAN site with `--lan-auth ankerctl`
   has no Caddy password at all and needs no exemptions; the pairing window still applies there.
7. The provisioning script renders items 1–4 only when the ankerctl checkout is v1.19.0 or later
   (it reads the version, as it does for the `/ws/*` exemption); otherwise it keeps ADR 0008's
   set and warns.

`forward_auth` (Caddy asking ankerctl to validate the key before proxying) was considered and
not adopted: it doubles the requests on a Pi 3B and adds a new endpoint, while presence gating
already keeps anonymous traffic at Caddy and ankerctl validates every credential.

**Amendment (2026-12-13, maintainer decision):** `/downloads/files/local/*`, the `refs.download`
links that `/api/files` entries carry (added in sprint 9.2), joins item 1's key-header paths. A
download is a read: ankerctl requires a valid application key with the `read` scope, which
includes OctoPrint's `FILES_DOWNLOAD` permission (ADR 0014), and answers 403 otherwise. Without a
key header the path keeps the password.

## Consequences

- OrcaSlicer and PrusaSlicer need nothing new. Cura and OctoPod can keep using the Caddy password
  or rely on their key alone. Home Assistant works with a key and webcam token, and pairs only
  when the operator has enabled pairing and opened the window.
- A tailnet (or LAN) peer that sends any `X-Api-Key` or Bearer header reaches the compatibility
  layer, which then rejects it: the password is no longer a second factor for those routes, only
  for the UI and the native API. The lockout and the gunicorn worker limits bound the cost.
- The path list must change with the compatibility layer; a test in the provisioning suite renders
  the Caddyfile and checks every route of ADR 0013 against it, and `caddy validate` runs on the
  result.
- The operations doc `docs/operations/caddy-and-slicer-access.md` gains the new matcher and a
  per-client table when this is implemented.

## Sources

Accessed 2026-12-12.

- Caddy `basic_auth` and `forward_auth` directives and request matchers (local copy of the Caddy
  website at fef9d0c): <https://caddyserver.com/docs/caddyfile/directives/basic_auth>,
  <https://caddyserver.com/docs/caddyfile/directives/forward_auth>,
  <https://caddyserver.com/docs/caddyfile/matchers>.
- Client authentication, at the commits listed in [ADR 0013](0013-octoprint-compatible-api.md):
  Cura `OctoPrintOutputDevice.py` (`_createEmptyRequest`: key plus optional basic auth), OrcaSlicer
  `OctoPrint.cpp` (`set_auth`: `X-Api-Key` only), Home Assistant `pyoctoprintapi/api.py`
  (`X-Api-Key` only), OctoPod `HTTPClient.swift` (key plus optional basic auth).
- [Slicer access through Caddy](../../operations/caddy-and-slicer-access.md),
  [ADR 0004](0004-caddy-exemption-for-slicers.md), [ADR 0008](0008-header-gated-slicer-exemption.md).
