# Reference material

Upstream reference material used while developing this project.

Research notes written for this project (for example the investigation behind the
authentication fix in [`docs/operations/authentication-and-sessions.md`](../docs/operations/authentication-and-sessions.md))
are maintainer-only, kept under `private/research/` alongside the held-back audit.

## Upstream sources (`external/`, git-ignored)

Shallow, sparse clones of the projects this repository builds on, for offline reading and
`grep`. They are **not committed**: each is third-party content under its own license, and
`scripts/fetch-ref-docs.sh` re-creates them anywhere. After a fetch,
`external/SOURCES.md` lists the commit of each.

```sh
scripts/fetch-ref-docs.sh          # clone or refresh everything
scripts/fetch-ref-docs.sh --list   # show what it fetches
```

| Folder | Source | Used for |
|---|---|---|
| `ankerctl-upstream-django1982/` | `Django1982/ankermake-m5-protocol` | the fork's upstream: compare fixes, prepare issues and advisories |
| `ankerctl-original-ankermgmt/` | `Ankermgmt/ankermake-m5-protocol` | the original project: protocol specification, `libflagship` history |
| `ankerctl-bigminer/` | `bigminer/ankermake-m5-protocol` (sparse) | local-broker stack, printer findings, PPPP capture decoder (phases 3, 8, 19) |
| `octoprint/` | `OctoPrint/OctoPrint` (sparse: `docs/api`, `docs/configuration`, `docs/bundledplugins`) | OctoPrint REST API reference (phase 9) |
| `moonraker/` | `Arksine/moonraker` (sparse: `docs`) | Moonraker web API and JSON-RPC (phase 22) |
| `orcaslicer-octoprint-client/` | `SoftFever/OrcaSlicer` (sparse: `src/slic3r/Utils`) | how OrcaSlicer talks to OctoPrint hosts |
| `caddy-website/` | `caddyserver/website` (sparse: `src/docs/markdown`) | Caddyfile directives: `basic_auth`, `log` filters, `reverse_proxy`, matchers |
| `raspberrypi-documentation/` | `raspberrypi/documentation` (sparse: computers) | Pi 3B hardware, `cmdline.txt`/`config.txt`, OS upgrades |
| `mosquitto/` | `eclipse-mosquitto/mosquitto` (sparse: `man`) | `mosquitto.conf` reference (phase 8) |
| `zensical-docs/` | `zensical/docs` | the documentation-site generator used for GitHub Pages |
| `antigravity-pr-review-template/` | maintainer's local template (present only on the maintainer's machine) | the `agy` PR reviewer installed in `.github/` |

Tailscale's documentation is not a public Git repository; use
<https://tailscale.com/kb> directly.
