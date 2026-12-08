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
[`Django1982/ankermake-m5-protocol`](https://github.com/Django1982/ankermake-m5-protocol). They
were fixed privately, reported to upstream with the fixes attached, and released before any
detail was published.

| Item | Status |
|---|---|
| Reported to upstream | 2026-11-29, one combined report (GHSA-x4qf-467w-vfcp) |
| Disclosure date agreed | 2026-12-28, or earlier if upstream released the fixes |
| Fixes released | upstream ankerctl 1.12.0 (2026-12-07); this fork's [1.12.0](https://github.com/doublegate/ankermake-m5-protocol/releases/tag/v1.12.0) (2026-12-08) |
| Full report published | 2026-12-08: [audit](docs/reviews/agy-audit/index.md), with every viewpoint and the evidence |

Upgrade ankerctl to 1.12.0 or later. Follow-ups raised at the release are tracked in
[phase 2, sprint 2.9](to-dos/v1/phase-02-v1.12.0-security-correctness.md).

## Hardening the reference deployment

The documented deployment keeps ankerctl on `127.0.0.1` behind Caddy (HTTPS, basic auth) and
reachable only over Tailscale, with an API key required for every write. See
[`docs/operations/`](docs/operations/) for the current configuration and its interim
mitigations.
