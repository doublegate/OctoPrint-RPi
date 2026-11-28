# Security policy

## Reporting a vulnerability

Please report security problems **privately**, not in a public issue:

- In this repository (deployment, provisioning script, Caddy and systemd templates,
  documentation): use **GitHub private vulnerability reporting** (the "Report a vulnerability"
  button on the repository's Security tab).
- In the ankerctl software itself: report it the same way on
  [`doublegate/ankermake-m5-protocol`](https://github.com/doublegate/ankermake-m5-protocol/security).

Include what you found, how to reproduce it, the version or commit, and the impact you expect.
You should get an acknowledgement within seven days. Fixes are developed privately and released
before details are published; reporters are credited unless they ask otherwise.

## Supported versions

Only the latest release of each repository receives security fixes. The two repositories share
version numbers; each release is a matched pair.

## Coordinated disclosure of the 2026-11 audit

A multi-viewpoint audit of the ankerctl fork (commit `2d176d6`, 2026-11-28) found security
weaknesses that the fork inherited from its upstream,
[`Django1982/ankermake-m5-protocol`](https://github.com/Django1982/ankermake-m5-protocol). Until
fixes exist, this repository publishes only a
[summary](docs/reviews/agy-audit/index.md): severity counts and a neutral one-line description
per finding (see [`to-dos/traceability.md`](to-dos/traceability.md)).

- Fixes are scheduled for **v1.12.0** ([phase 2](to-dos/v1/phase-02-v1.12.0-security-correctness.md)).
  They are developed privately (a GitHub temporary private fork, not public pull requests), so
  the fixes do not reveal the problems before upstream has them.
- The findings that also affect upstream will be reported to upstream through GitHub private
  vulnerability reporting, with the fixes attached, before anything is published.
- The full report is published when v1.12.0 ships and upstream has the fixes, or when the
  disclosure date agreed with upstream has passed (default: 90 days after the report).

| Item | Status |
|---|---|
| Fixes released | not yet (target v1.12.0) |
| Reported to upstream | not yet |
| Disclosure date agreed | not yet |
| Full report published | not yet |

## Hardening the reference deployment

The documented deployment keeps ankerctl on `127.0.0.1` behind Caddy (HTTPS, basic auth) and
reachable only over Tailscale, with an API key required for every write. See
[`docs/operations/`](docs/operations/) for the current configuration and its interim
mitigations.
