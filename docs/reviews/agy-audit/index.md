# Multi-viewpoint audit of the ankerctl fork: summary

**Audited:** `doublegate/ankermake-m5-protocol` at commit `2d176d6` (2026-11-28)
**Status:** published in full with v1.12.0 (2026-12-08). Every security finding is fixed in
ankerctl 1.12.0 (this fork and upstream). Read the [full report](report.md), the seven
viewpoint sub-reports ([architecture](viewpoints/architecture.md),
[correctness](viewpoints/correctness.md), [security](viewpoints/security.md),
[performance](viewpoints/performance.md), [quality](viewpoints/quality.md),
[operations](viewpoints/operations.md), [features](viewpoints/features.md)), the
[adversarial review](viewpoints/adversarial-review.md) and the raw
[evidence](https://github.com/doublegate/OctoPrint-RPi/tree/main/docs/reviews/agy-audit/evidence).
Host names, addresses, paths and key material were replaced with placeholders before
publication; nothing else was changed.

## Scope and method

An exhaustive review of the whole fork (Python/Flask web UI, the `libflagship` protocol
library for MQTT, PPPP over UDP and the AnkerMake cloud API, packaging, CI and deployment),
weighted for the target deployment: a Raspberry Pi 3B (armv7l, 1 GB RAM, Python 3.11) behind
Caddy with basic auth, reached over Tailscale.

- **Tooling:** Antigravity CLI (`agy`) on Gemini 4 Neon at extra-high effort, coordinating
  **seven parallel sub-agents**, one per viewpoint. A separate **adversarial pass** then tried to
  refute every critical and high finding before the severities were calibrated.
- **Measured, not guessed:** the full test suite (repeated to detect flakiness), coverage,
  `ruff`, `radon`, `bandit`, `semgrep`, `osv-scanner`, `pip-audit`, `gitleaks`, `shellcheck`,
  import-time profiling, `hyperfine`, `tracemalloc` and micro-benchmarks of the protocol hot
  paths, all in an isolated copy of the code with no network access to printers, the cloud or
  the home network.
- **Evidence rule:** every finding cites `file:line`, a command and its output, or a source URL,
  and is marked CONFIRMED (reproduced) or SUSPECTED (reasoned).
- **Companion review:** a [fork survey](../fork-survey/index.md) of the upstream and sibling
  forks for commits worth adopting (14 recommended, others rejected with reasons).

## Results (after adversarial calibration)

| Viewpoint | Critical | High | Medium | Low | Info | Total |
|---|---:|---:|---:|---:|---:|---:|
| 1. Architecture and completeness (`ARCH-`) | 0 | 1 | 8 | 1 | 1 | 11 |
| 2. Correctness and bugs (`BUG-`) | 2 | 11 | 10 | 1 | 0 | 24 |
| 3. Security (`SEC-`) | 0 | 7 | 8 | 2 | 1 | 18 |
| 4. Performance and profiling (`PERF-`) | 2 | 1 | 8 | 3 | 0 | 14 |
| 5. Code quality and maintainability (`QUAL-`) | 0 | 0 | 10 | 5 | 1 | 16 |
| 6. Operations and deployment (`OPS-`) | 2 | 8 | 10 | 3 | 1 | 24 |
| 7. Feature enhancements (`FEAT-`) | n/a | n/a | n/a | n/a | n/a | 15 proposals |
| **Total** | **6** | **28** | **54** | **15** | **4** | **107 + 15 proposals = 122** |

Several entries describe one root cause from more than one viewpoint. After de-duplication there
are **3 distinct critical root causes** and **23 distinct high ones**. The adversarial pass
downgraded 17 findings, raised 1 for consistency, and refuted 3 factual sub-claims.

### The three critical root causes

All three are scheduled for the **v1.11.2** patch release
([phase 1](https://github.com/doublegate/OctoPrint-RPi/blob/main/to-dos/v1/phase-01-v1.11.2-critical-fixes.md)):

1. **Upload handling uses too much time and memory.** G-code uploads are processed with
   quadratic copying and several times the file size in memory, enough to exhaust a 1 GB
   Pi 3B. Interim mitigation on the reference deployment: the upload size is capped.
2. **Database recovery can delete valid data.** The print-history and filament stores can
   discard their database on transient errors, not only on real corruption.
3. **PPPP sockets can intercept each other's traffic.** A shared fixed UDP port lets one
   connection receive another's packets, which breaks multi-printer setups and LAN search
   during video.

## Every finding, and where it is fixed

The full list of findings, each with its severity, a neutral one-line summary, the ticket that
fixes it and the target release, is in
[`to-dos/traceability.md`](https://github.com/doublegate/OctoPrint-RPi/blob/main/to-dos/traceability.md). The audit's original finding
titles, before any were neutralised for the disclosure period, are in
[`findings/findings-original.tsv`](https://github.com/doublegate/OctoPrint-RPi/blob/main/docs/reviews/agy-audit/findings/findings-original.tsv).

## Resolutions

- [SEC-15: resolution](sec-15-resolution.md): dependencies, front-end libraries and container
  hardening in ankerctl 1.14.0, and the residual risk with its tickets.

## Publication

The security findings were reported privately to the upstream maintainer on 2026-11-29
(GHSA-x4qf-467w-vfcp). Upstream released the fixes in its ankerctl 1.12.0 on 2026-12-07, and
this fork's 1.12.0 followed on 2026-12-08, which released this report
([phase 2, sprint 2.8](https://github.com/doublegate/OctoPrint-RPi/blob/main/to-dos/v1/phase-02-v1.12.0-security-correctness.md)).
