# ADR 0014: Scoped, revocable application keys, issued only through approval in ankerctl's authenticated UI

**Status:** accepted · **Date:** 2026-12-12 · **Tickets:** T-09.1-02 (phase 9, v1.19.0)

## Context

ankerctl has **one** API key (`ANKERCTL_API_KEY`, or the key in its configuration). It grants
everything: printer control, configuration, setup, logs. It is accepted in an `X-Api-Key` header
or an `?apikey=` query parameter, compared in constant time; a browser that signs in with it gets
a session cookie bound to an HMAC fingerprint of the key, so changing the key ends every session.
State-changing requests and WebSocket handshakes must come from ankerctl's own origin, unless they
carry the key in a header. Ten failed attempts in 60 s from one client lock it out (429 with
`Retry-After`). Home Assistant's camera uses a separate camera-only token. Keys and tokens are
redacted from ankerctl's logs, and Caddy's access log redacts `apikey` and `X-Api-Key`.

The OctoPrint-compatible API ([ADR 0013](0013-octoprint-compatible-api.md)) brings many more
clients: slicers, Home Assistant, monitoring apps, the phase 10 desktop apps and, later, the
OctoPrint connector plugin. Handing each of them the all-powerful key means one leaked slicer
profile controls everything, and revoking it breaks every client at once.

**How OctoPrint does it** (2.0.2 and 2.0.3 source; bundled Application Keys plugin docs):

- A key is read from the `apikey` request value, the `X-Api-Key` header, or
  `Authorization: Bearer <key>`. Every denial is **403**.
- Application keys are per user and per application, created by the **app-key flow**:
  1. `GET /plugin/appkeys/probe` answers 204 when the flow is available.
  2. `POST /plugin/appkeys/request {"app": …, "user": …}` answers **201** with an `app_token`, an
     `auth_dialog` URL and a `Location` to poll. It needs no authentication.
  3. The client polls `GET /plugin/appkeys/request/<app_token>` about once a second: 202 while
     pending, 200 with `{"api_key": …}` once granted, 404 when denied or expired. A request not
     polled for 5 s is dropped.
  4. A signed-in user approves or denies in OctoPrint's UI or the `auth_dialog` page, through
     `POST /plugin/appkeys/decision/<user_token>`. The `user_token` is shown only to the UI, never
     to the requesting client. Approval needs a specific permission and a recent password check.
- OctoPrint stores application keys **in plain text** (`keys.yaml`), and its key-listing API
  returns them.
- Clients: Cura accepts 201 or 202 from the request and validates the key with `GET /api/settings`;
  Home Assistant requires exactly 204 and 201 and has no field for entering a key by hand;
  OctoPod supports the flow; OrcaSlicer and PrusaSlicer only take a pasted key.

The fork survey rejected sabrsorensen's version of this flow: its request endpoint copied the real
API key into the pending entry with no approval step, so any unauthenticated network client could
obtain it. That branch later required the key for the request, which defeats the flow's purpose.

## Decision

### Credentials

| Credential | Valid on | Notes |
|---|---|---|
| **Admin key** (`ANKERCTL_API_KEY`, as today) | everything, including the OctoPrint-compatible routes | unchanged; existing slicer profiles keep working; the only credential that can sign in to the web UI and create sessions |
| **Session cookie** (as today) | everything the admin key allows | minted only by the admin key; approvals happen here |
| **Application key** (new) | the OctoPrint-compatible routes of ADR 0013, within its scopes | never signs in, never mints a session, never valid on ankerctl's native routes or `/ws/*` |
| **Camera token** (as today, Home Assistant) | camera GET routes | unchanged |
| **Webcam token** (new, per application key) | `/webcam/` and `/downloads/camera/current` | derived from the application key's record, so it dies with the key |

The connector plugin of part B needs native routes (the state stream); which ones, and with which
scope, is decided in its own ADR (T-09.4-01). Until then application keys reach only the
compatibility layer.

### How keys are presented

- `X-Api-Key: <key>` and `Authorization: Bearer <key>` on every route; a request with both must
  carry the same key in each (otherwise 403).
- `?apikey=` only on GET and HEAD, as today, and never minting a session. Writes with a key only
  in the URL are refused (403), so keys stay out of URLs and access logs on state changes.
- `Authorization: Basic …` (Cura sends it, with the user name and password of a reverse proxy) is
  ignored by ankerctl; it belongs to Caddy.
- Requests that carry a key in a header skip the same-origin check, as `X-Api-Key` requests do
  today: a web page cannot add either header to a cross-site request without a CORS preflight,
  and ankerctl answers no preflight.

### Scopes

Each application key has one or more scopes, chosen by the person approving it:

| Scope | Allows | OctoPrint permissions reported by `/api/currentuser` |
|---|---|---|
| `read` (always included) | every GET of the layer: version, server, connection, printer, job, files, settings subset, printer profiles, webcam, system-command list | `STATUS`, `CONNECTION`, `FILES_LIST`, `FILES_DOWNLOAD`, `WEBCAM`, `SETTINGS_READ` |
| `files` | upload without printing, select, unselect, delete an archived file | adds `FILES_UPLOAD`, `FILES_SELECT`, `FILES_DELETE` |
| `control` | start, pause, resume, cancel; print on upload or select; temperatures; home and jog; G-code commands (with the SEC-13 motion guard) | adds `PRINT`, `CONTROL`, `MONITOR_TERMINAL` |

A request outside the key's scopes answers 403. A slicer that only uploads needs `read` +
`files`; one that also starts prints needs `control`; a monitoring dashboard needs `read`.
The approval dialog defaults to `read` + `files`.

### Storage

- A key is 32 random bytes from `secrets`, shown to the client once (the app-key poll) or to the
  admin once (manual creation), and never again.
- ankerctl stores only **HMAC-SHA256(server secret, key)** plus a short random key ID, the
  application name, scopes, creation time, the creating source (approval or manual), and last-use
  time and address. A high-entropy random key needs no slow password hash; the keyed hash means a
  copied database alone cannot be checked against guesses. Lookup is by hash; the stored hash is
  compared with `hmac.compare_digest`.
- The store lives in ankerctl's configuration directory with mode 0600, covered by the state
  transplant and the cloud-key backup like the rest of the configuration.
- At most 32 application keys. Revoking deletes the record; the next request with that key gets
  403.

### The app-key flow, made safe

ankerctl implements the flow with OctoPrint's paths and status codes, so Cura, Home Assistant
and OctoPod use it unmodified, with these differences:

1. **Requests are accepted only inside a pairing window.** A signed-in user opens it from
   ankerctl's Settings ("Pair an OctoPrint app"); it closes after 5 minutes or after one key is
   issued. Outside the window `GET /plugin/appkeys/probe` answers 404 (clients then fall back to
   asking for a pasted key) and `POST /plugin/appkeys/request` answers 403.
2. **Approval happens only in an authenticated ankerctl page**: the Settings page while the
   window is open, or the `auth_dialog` page, which shows ankerctl's sign-in first when there is
   no session. The decision endpoint `POST /plugin/appkeys/decision/<user_token>` requires a
   session cookie and the same-origin check; an API key in a header is not accepted there,
   because approval is a person's act in a browser. The `user_token` is never sent to the
   requesting client.
3. The pending request shows the application name, the requesting address, its User-Agent and
   when it arrived; the approver picks the scopes. Nothing is approved automatically, ever, and
   the request endpoint never touches the admin key.
4. Bounds: at most 3 pending requests; one new request per client address per 10 s; a pending
   request expires when not polled for 5 s (OctoPrint's rule) and after 5 minutes regardless;
   the `app_token` is 32 random bytes; request bodies over 4 KB are refused. A granted key is
   returned by exactly one successful poll, then the pending entry is deleted.
5. Status codes as OctoPrint: probe 204; request 201 with `app_token`, `auth_dialog` and
   `Location`; poll 202, 200 or 404.

Manual creation (Settings, "Create application key": name, scopes, shown once) covers OrcaSlicer,
PrusaSlicer and scripts, which take a pasted key.

### Webcam URLs

`/api/settings` returns `webcam.streamUrl` and `snapshotUrl` as `/webcam/?action=stream` and
`?action=snapshot`, with `&token=<webcam token>` appended when the caller used an application
key: Cura and Home Assistant fetch the stream without sending their API key. The webcam token is
an HMAC of the key's record, valid only for those two routes and GET, and stops working when the
key is revoked. Admin-key callers get the existing camera token in the same place.

### Rate limits

- The existing lockout (10 failures in 60 s per client, 429 with `Retry-After`) counts failed
  application keys, webcam tokens, app-key polls with unknown tokens and refused requests outside
  the pairing window.
- The pairing limits above bound the unauthenticated endpoints.

### Audit log

ankerctl logs, at INFO, with the key ID and application name and never the key: pairing window
opened and closed (by which session's address), request received (app, address, User-Agent),
approved (scopes) or denied, expired, key created manually, key revoked, and a key's first use
from a new address. The Settings list shows each key's name, scopes, creation, last use and last
address, with a revoke button.

### No key echo

No response body, header, redirect or log line contains a key, except the single poll response
that delivers a newly approved key. `/api/login` returns `apikey: null`; `/api/currentuser` and
`/api/settings` contain no key. ankerctl's log redaction gains the webcam token and the app-key
`app_token`; Caddy's access-log filter gains the `token` query parameter
([ADR 0015](0015-caddy-paths-for-octoprint-clients.md)).

## Consequences

- Each client gets its own key with the least it needs, and one can be revoked without touching
  the others; the admin key stops being something to paste into every tool.
- Home Assistant and Cura pair with one click, but only while a signed-in user has opened the
  pairing window and approves; a tailnet or LAN peer that requests a key outside that window, or
  that nobody approves, gets nothing.
- Existing setups keep working with the admin key; moving slicers to application keys is
  recommended in the operations docs, not forced.
- OctoPrint clients that read `apikey` from `/api/login` get `null`; none of the clients surveyed
  does.
- More state to back up and transplant (the key store), and a new Settings section in the UI.
- The 403-not-401 rule applies to the compatibility layer only; native routes keep 401.

## Sources

Accessed 2026-12-12.

- OctoPrint Application Keys plugin: <https://docs.octoprint.org/en/main/bundledplugins/appkeys.html>;
  API authentication: <https://docs.octoprint.org/en/main/api/authentication.html>; general (key
  headers, 403): <https://docs.octoprint.org/en/main/api/general.html>.
- OctoPrint 2.0.2 and 2.0.3 source from PyPI (<https://pypi.org/project/OctoPrint/2.0.3/>):
  `plugins/appkeys/__init__.py` (flow, 5 s poll timeout, plain-text `keys.yaml`),
  `server/util/__init__.py` (key from `apikey`, `X-Api-Key`, Bearer), `access/permissions.py`.
- Client source, commits as in [ADR 0013](0013-octoprint-compatible-api.md): Cura
  `DiscoverOctoPrintAction.py`, Home Assistant `pyoctoprintapi/api.py` and `config_flow.py`,
  OctoPod `HTTPClient.swift`.
- [Fork survey](../../reviews/fork-survey/index.md) §4 (the rejected app-key endpoint);
  [authentication and sessions](../../operations/authentication-and-sessions.md).
