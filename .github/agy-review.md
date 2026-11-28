# Review Style Guide: OctoPrint-RPi

Project-specific rules for the Antigravity pull-request reviewer. This repository holds the
deployment tooling (a provisioning script that runs as root on a Raspberry Pi), documentation,
a Zensical site and the roadmap for running ankerctl. Application code lives in the separate
ankerctl fork.

## Priorities (in order)

1. **No secrets or site details in public files.** No API keys, passwords, hashes, tokens,
   tailnet names, LAN or Tailscale IP addresses, real usernames or home paths. Public text uses
   placeholders: `<pi-host>.<tailnet>.ts.net`, `<pi-lan-ip>`, `<printer-lan-ip>`. Templates carry
   variable names only.
2. **No exploit detail.** Until the coordinated release (see `SECURITY.md`), public text names
   the kind of security problem, never how to trigger it. A pull request that fixes or describes
   an undisclosed security weakness is blocking: it belongs on the private track.
3. **Safety of the provisioning script** (`deploy/provision_ankerctl_host.py`, runs as root):
   idempotent (rewrite only on change, never regenerate existing secrets or the Caddy hash),
   a `.bak` before every overwrite, `--dry-run` changes nothing, every external command through
   the single `run()` wrapper with an argument list (no `shell=True`), standard library only,
   Python 3.9 compatible.
4. **Docs match reality.** A behavior change updates its doc page in the same pull request;
   commands in docs are runnable as written; claims about the Pi cite a measurement.
5. **The plan stays consistent.** Phase files and `to-dos/traceability.md` agree
   (`scripts/gen_traceability.py --check`); finding IDs are never dropped.

## Conventions

- Conventional Commits; ticket IDs (`T-<phase>.<sprint>-<nn>`) in branch names and pull requests.
- `ruff check` and `ruff format` clean (deploy script with `--target-version py39`);
  `shellcheck` clean; `actionlint` clean; markdownlint clean; Zensical builds with `--strict`.
- GitHub Actions pinned to full commit SHAs with a version comment; tool versions pinned;
  `permissions:` least privilege; `persist-credentials: false` on checkout.
- Generated graphics are changed through their sources and `scripts/build-graphics.py`, not by
  editing files in `docs/assets/`.
- `CHANGELOG.md` entry under `[Unreleased]` for user-visible changes.
- No emojis in code, comments, commits or docs.

## What to flag as BLOCKING

- Any secret, credential, hash, real hostname, IP address or personal path in a tracked file.
- Exploit detail for an undisclosed weakness, or a security fix in a public pull request.
- A provisioning change that is not idempotent, overwrites without a backup, regenerates an
  existing secret, uses `shell=True`, or adds a third-party dependency.
- A workflow using `pull_request_target` with a checkout of pull-request code, untrusted
  `github.event.*` values interpolated into `run:`, or an unpinned action.
- A new path exempted from Caddy's basic auth without a decision record.
- Removing a finding ID from the plan without a written reason.

## What to keep as SUGGESTION / NITPICK

- Wording, structure and readability of docs.
- Diagram and chart presentation.
- Performance ideas without a measurement on a Raspberry Pi 3B.
