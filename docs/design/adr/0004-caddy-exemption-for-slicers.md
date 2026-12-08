# ADR 0004: Let two OctoPrint-API paths skip Caddy's password prompt

**Status:** accepted, amended by [ADR 0008](0008-header-gated-slicer-exemption.md) · **Date:** 2026-11-28

## Context

Caddy protects the whole site with HTTP basic auth. OrcaSlicer's OctoPrint client
(`OctoPrint::set_auth`) sends only an `X-Api-Key` header and has no basic-auth option, so every
slicer request was rejected before reaching ankerctl. Putting the password in the URL
(`https://user:pass@host`) would work through libcurl, but stores the password in the slicer
profile and is awkward.

## Decision

Exempt exactly two paths from basic auth: `GET /api/version` (returns only a version banner) and
`POST /api/files/local` (upload, which ankerctl itself rejects without a valid API key). Every other
path keeps the password prompt.

```caddyfile
@protected not path /api/version /api/files/local
basic_auth @protected { … }
```

## Consequences

- Slicers connect with just the URL and the API key.
- Those two paths rely on ankerctl's API-key check alone; the upload endpoint's limits matter
  more (streaming since 1.11.2, capped at 100 MB).
- Any future exempt path needs its own ADR-level justification (phase 9 extends this list
  deliberately, path by path).
- Verified 2026-11-28: protected paths 401 without the password; `/api/version` 200; uploads 401
  without a key, accepted with one; a `/../` path trick still 401.
