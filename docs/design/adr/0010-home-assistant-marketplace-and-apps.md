# ADR 0010: Home Assistant after HACS: the Marketplace, apps and their 2026 platform changes

**Status:** accepted · **Date:** 2026-12-12

## Context

ankerctl reaches Home Assistant two ways today: a Home Assistant add-on (the container image
`ankermake-m5-protocol-ha`, manifest in the fork's `hassio-addon/`) and MQTT Discovery entities.
Phase 18 (v2.6.0) planned a native custom integration "packaged for HACS". Home Assistant changed
the ground under both during 2026:

- **HACS is retired; the Marketplace replaces it.** Since Home Assistant 2026.11 the community
  store is built in as **Settings > Marketplace** for integrations, dashboard cards, themes and
  templates. The standalone HACS installer stops at 2026.11 and gets no new releases; existing
  HACS installations migrate automatically, keeping installed projects, custom repositories and
  update entities. Dashboard resources are served from `/local/community/`, the `hacs` integration
  name becomes `marketplace`, and HACS's `hacs/` WebSocket commands are gone.
  ([2026.11 release](https://www.home-assistant.io/blog/2026/11/04/release-202611/),
  [Marketplace documentation](https://www.home-assistant.io/integrations/marketplace/))
- **Publishing still uses the HACS artifacts.** A Marketplace repository is a public GitHub
  repository with a `hacs.json` that describes it and the folder structure of its content type;
  the catalog is still `hacs/default` and validation still `hacs/action`. Users can add an
  unlisted repository with **Add from link** (needs a GitHub connection); the Marketplace adopts
  it as a catalog entry once the catalog lists it. The Marketplace does not install apps.
  ([Marketplace documentation](https://www.home-assistant.io/integrations/marketplace/#custom-repositories),
  [contributor glossary: HACS](https://contributors.home-assistant.io/glossary/hacs/))
- **Core no longer accepts new integrations.** New integrations go to the Marketplace; Core adds
  integrations only by curation (invitation). ([Contributor blog, 2026-12-01](https://contributors.home-assistant.io/blog/))
- **Add-ons are now "apps",** installed from **Settings > Apps**, and the apps platform changes:
  - Supervisor 2026.12 drops `NET_RAW`, `MKNOD`, `AUDIT_WRITE` and `SETFCAP` from app containers by
    default on new installations (all installations by Supervisor 2027.05 at the latest); an app
    that needs one lists it under `privileged:`.
    ([Apps will lose four default Linux capabilities](https://contributors.home-assistant.io/blog/2026/11/06/apps-fewer-default-capabilities/))
  - The multicast plugin is deprecated (not installed on new installations from Supervisor
    2026.12): an app that discovers devices by multicast or broadcast must use
    `host_network: true`.
    ([The multicast plugin is being deprecated](https://contributors.home-assistant.io/blog/2026/11/17/multicast-plugin-deprecation/))
  - The legacy `home-assistant/builder` is retired: the Dockerfile replaces `build.yaml` (`FROM`
    the multi-platform base, explicit `LABEL`s including `io.hass.*`, `ARG` defaults), CI uses the
    composite actions in `home-assistant/builder`, and `image:` should name the generic
    multi-arch image instead of `{arch}-…`.
    ([Migrating app builds to Docker BuildKit](https://contributors.home-assistant.io/blog/2026/04/02/builder-migration/))

## Decision

1. **Say "Home Assistant app (formerly add-on)"** in new text; keep the fork's directory and image
   names (`hassio-addon/`, `ankermake-m5-protocol-ha`) so existing installations and repository
   links keep working.
2. **Bring the app in line with the 2026 platform in v1.17.0** (T-07.3-03 and T-07.3-07): request
   no capability unless a test shows it is needed (ankerctl uses UDP datagram and TCP sockets,
   which need none of the four), keep or set `host_network: true` because PPPP LAN search uses
   UDP broadcast, and migrate the image build off `build.yaml` and the legacy builder.
3. **Phase 18 publishes the native integration through the Marketplace,** not HACS and not Core:
   a public repository with `hacs.json`, validated by `hacs/action`, installable at once via
   **Add from link**, and submitted to the `hacs/default` catalog. Core is not a target (by
   invitation only).
4. **MQTT Discovery stays** the default way to get entities without installing anything.

## Consequences

- No user action is needed for MQTT Discovery or for the app's existing installations; new
  installations on Supervisor 2026.12+ get the reduced capability set, which the app must work
  under (tested in v1.17.0).
- Phase 18's packaging work is the Marketplace's requirements; any "HACS" wording in the plans
  means the Marketplace.
- Users of the future integration accept the Marketplace's community-content notice; the
  integration is not reviewed by the Home Assistant project, so its own tests and reviews carry
  the quality bar.
