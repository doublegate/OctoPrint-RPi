# Decision records

Architecture decision records (ADRs) capture decisions with lasting consequences: the context,
the decision, and what follows from it. A superseded ADR is never rewritten; a new one supersedes
it and links back.

| # | Decision | Status |
|---|---|---|
| [0001](0001-pi-stays-the-server.md) | The Pi stays the server; desktop apps and OctoPrint are its clients | accepted |
| [0002](0002-coordinated-disclosure.md) | Hold the detailed audit; fix security issues privately; disclose in coordination with upstream | accepted |
| [0003](0003-rebuild-pi-on-trixie.md) | Move the Pi to Raspberry Pi OS trixie by rebuilding, not upgrading in place | accepted; timing superseded by 0007 |
| [0004](0004-caddy-exemption-for-slicers.md) | Let two OctoPrint-API paths skip Caddy's password prompt | accepted |
| [0005](0005-matched-version-numbers.md) | This repository and the ankerctl fork share version numbers | accepted |
| [0006](0006-octoprint-connector-plugin.md) | Drive the M5 from OctoPrint through a 2.0 connector plugin that talks to ankerctl | accepted |
| [0007](0007-python-313-and-trixie-in-v1.14.md) | Require Python 3.13 in v1.14.0 and rebuild the Pi on trixie then | accepted |
| [0008](0008-header-gated-slicer-exemption.md) | Exempt uploads from Caddy's password only with an API-key header | accepted |
| [0009](0009-fork-versions-contain-upstream.md) | Each fork release contains upstream's release of the same number | accepted |
| [0010](0010-home-assistant-marketplace-and-apps.md) | Home Assistant after HACS: publish through the Marketplace; bring the app (formerly add-on) in line with the 2026 apps platform | accepted |
| [0011](0011-printer-access-point-for-the-local-broker.md) | The local broker's DNS redirect lives on a Pi-hosted access point for the printer only | accepted; outbound access amended by 0012 |
| [0012](0012-printer-ap-internet-and-mqtt-redirect.md) | The printer's access point gives it internet, and its MQTT traffic is redirected by address | accepted |
| [0013](0013-octoprint-compatible-api.md) | ankerctl serves OctoPrint's REST API as OctoPrint 2.0 serves it to unversioned clients | accepted; part B's own release (v1.20.0) confirmed by the maintainer 2026-12-12 |
| [0014](0014-octoprint-api-keys-and-scopes.md) | Scoped, revocable application keys, issued only through approval in ankerctl's authenticated UI | accepted |
| [0015](0015-caddy-paths-for-octoprint-clients.md) | OctoPrint clients pass Caddy's password only by carrying a credential, and pairing stays opt-in | accepted |
