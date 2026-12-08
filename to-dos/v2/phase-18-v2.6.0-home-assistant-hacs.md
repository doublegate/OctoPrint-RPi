# Phase 18: v2.6.0, native Home Assistant (HACS) integration

**Release:** v2.6.0 (minor) · **Status:** provisional
**Goal:** a Home Assistant custom integration that talks to ankerctl's v2 API directly,
alongside (not replacing) today's MQTT Discovery.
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
- [ ] **18.2 Integration:** config flow, entities, services, camera; HACS packaging.
- [ ] **18.3 Release v2.6.0.**
