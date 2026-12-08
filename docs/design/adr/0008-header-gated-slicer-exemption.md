# ADR 0008: Exempt uploads from Caddy's password only with an API-key header

**Status:** accepted · **Date:** 2026-11-28 · **Amends:** [ADR 0004](0004-caddy-exemption-for-slicers.md)

## Context

ADR 0004 let `POST /api/files/local` skip Caddy's basic auth so slicers, which send only an
`X-Api-Key` header, can upload. ankerctl rejects an upload without a valid key, but it rejects it
inside the Werkzeug development server, which after answering keeps reading the request body
(up to 10 GB, 10 MB at a time) before closing the connection. Any peer on the tailnet could
therefore occupy server threads and memory without credentials.

## Decision

- The upload path skips basic auth only when the request carries an `X-Api-Key` header.
  Anonymous requests are answered by Caddy (401) and never reach ankerctl.
- Upload bodies are capped at the proxy, 5 MB above `UPLOAD_MAX_MB` for multipart framing.
- Caddy's server timeouts bound slow clients: 10 s to send request headers, 2 minutes idle.
- `/ws/*` skips basic auth. Browsers do not answer a basic-auth challenge on a WebSocket
  handshake, so the UI's sockets looped on the password dialog (found in sprint 3.4).
  ankerctl 1.12 refuses a cross-origin handshake and an unauthenticated one before the upgrade
  (session or API key, counted toward the same lockout), so Caddy can leave these paths to it.

## Consequences

- Slicers are unaffected (they always send the header); `/api/version` stays open.
- A peer that sends a wrong key still reaches ankerctl, so the drain remains possible for it;
  the production WSGI server planned for v1.17.0 removes the drain itself.
- The WebSocket exemption needs ankerctl 1.12 or later, because an older ankerctl accepts
  `/ws/*` handshakes without authentication. The provisioning script reads the checkout's
  version and renders the exemption only for 1.12 or later; otherwise `/ws/*` stays behind
  basic auth and the script warns (amended 2026-12-08, after review).
- The body cap must follow `UPLOAD_MAX_MB`; the provisioning script renders both from one
  constant.
