# Phase 19: v2.7.0, protocol tooling and printer-model support

**Release:** v2.7.0 (minor) · **Status:** provisional
**Goal:** turn the community's protocol research into maintained developer tooling, tests and
docs, and broaden printer-model support (M5C and others).
**Entry criteria:** v2.6.0 released.

## Sources

- [`fork-survey`](../../docs/reviews/fork-survey/index.md) §5 item 9: bobbyb `78b4547`,
  `0f48bf2` (capture and MITM tooling, M5C findings); bigminer `examples/decode-pppp-pcap.py`,
  `documentation/printer-findings.md`.
- [`viewpoints/architecture.md`](../../docs/reviews/agy-audit/viewpoints/architecture.md): ARCH-06
  (`commandType` literals vs the `.stf` spec), addressed in phase 6.
- [`viewpoints/features.md`](../../docs/reviews/agy-audit/viewpoints/features.md): FEAT-08 (M5/M5C parity,
  phase 2).

## Sprints

- [ ] **19.1 Scope confirmation:** which models people run; what M5C differences are known.
- [ ] **19.2 Tooling:** a PPPP/MQTT capture decoder in the repo, with documentation and tests built
      from recorded captures (no secrets in fixtures).
- [ ] **19.3 Model support:** capability profiles per model, tested against recorded traffic.
- [ ] **19.4 Release v2.7.0.**
