# Phase 18: v2.6.0, native Home Assistant integration (Marketplace)

**Release:** v2.6.0 (minor) · **Status:** provisional
**Goal:** a Home Assistant custom integration that talks to ankerctl's v2 API directly,
alongside (not replacing) today's MQTT Discovery, published through Home Assistant's
Marketplace, which replaced HACS in Home Assistant 2026.11
([ADR 0010](../../docs/design/adr/0010-home-assistant-marketplace-and-apps.md)).
**Entry criteria:** v2.5.0 released.

## Sources

- [`fork-survey`](../../docs/reviews/fork-survey/index.md) §5 item 8: neekolascmd `3ef5167`,
  `b796052` and Gentoshi `c870604`, `f0f141d` (`custom_components/ankermake`). Rated low
  priority there because MQTT Discovery is mature; confirm demand before building.
- [`viewpoints/operations.md`](../../docs/reviews/agy-audit/viewpoints/operations.md): OPS-14 (add-on
  privileges, addressed in phase 7).

## Sprints

- [ ] **18.1 Scope confirmation:** what the integration adds over MQTT Discovery (config flow,
      services, camera entity, no broker required). Drop the phase if the answer is "little".
- [ ] **18.2 Integration:** config flow, entities, services, camera.
- [ ] **18.3 Marketplace packaging:** a public GitHub repository in the integration layout
      (`custom_components/<domain>/` with `manifest.json`), a `hacs.json` that describes it
      (minimum Home Assistant version included), `hacs/action` validation and hassfest in CI,
      GitHub releases for versions; installable at once through **Add from link**, then submitted
      to the `hacs/default` catalog. Pick a domain that does not shadow a Core integration (the
      Marketplace warns and the community version replaces the built-in one). Core is not a
      target: it takes new integrations by invitation only.
      ([Marketplace documentation](https://www.home-assistant.io/integrations/marketplace/))
- [ ] **18.4 Release v2.6.0.**
