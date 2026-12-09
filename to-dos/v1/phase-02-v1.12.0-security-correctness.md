# Phase 2: v1.12.0, security and correctness

**Release:** v1.12.0 (minor). Also the **first public release of OctoPrint-RPi**.
**Goal:** close every high-severity security and correctness finding, and adopt the cheap,
verified fixes from sibling forks.
**Entry criteria:** v1.11.2 released.

Security findings are listed by ID and a neutral summary. Full write-ups are held back until
the fix ships (see [`SECURITY.md`](../../SECURITY.md)).

**Compatibility rule for this phase:** fixes that would change a default someone may rely on
(for example the configuration precedence in OPS-10) ship with a warning or an opt-in here, and
flip their default in v2.0.0 (phase 12).

## Two tracks: security work stays private until coordinated release

The fork is public, and a fix reveals what it fixes: its diff, its pull request and the `agy`
reviewer's comments are all readable by anyone. The same defects affect upstream
(`Django1982/ankermake-m5-protocol`), so this phase runs two tracks:

- **Private track (sprints 2.1, 2.2 and every ticket marked *private*).** All SEC- findings plus
  the security-relevant OPS-04, 05, 12, 14, 16, 19, 24, BUG-19, BUG-21 and QUAL-05. Developed in
  a **GitHub temporary private fork** created from a draft security advisory on the fork
  (Security → Advisories → New draft → "Start a temporary private fork"), or on local branches
  that are never pushed. Temporary private forks do not run GitHub Actions, so these changes
  are reviewed locally: run the test gate locally, and review with `agy --model gemini-4-neon
  --effort high` on the diff in a local session, never through a public PR.
- **Public track (the remaining tickets of sprints 2.3 to 2.6).** Ordinary correctness fixes
  and fork adoptions, through normal pull requests with the `agy` reviewer.

Order: private fixes complete → reported to upstream with the patches (sprint 2.7) →
coordinated release, merging the private fork into `main` and publishing the advisories when
upstream has its fix or the agreed date passes (sprint 2.8). Nothing from the private track is
pushed to a public branch before then.

## Sources

- **Original report**: [`original/report-as-written.md`](../../docs/reviews/agy-audit/original/report-as-written.md),
  Viewpoint 3 in full (exploit paths, reproduction, evidence) and Viewpoint 2.
- **Security**: [`viewpoints/security.md`](../../docs/reviews/agy-audit/viewpoints/security.md)
  (SEC-01 to SEC-18, with the route-by-route auth table) and
  [`evidence/security/`](../../docs/reviews/agy-audit/evidence/security/) (bandit, osv-scanner, pip-audit, route dumps).
- **Correctness:** [`viewpoints/correctness.md`](../../docs/reviews/agy-audit/viewpoints/correctness.md)
  (BUG-03 to BUG-24: deadlock traces, race windows, reproduction steps).
- **Configuration and logging:** [`viewpoints/operations.md`](../../docs/reviews/agy-audit/viewpoints/operations.md)
  (OPS-04, OPS-05, OPS-07 to OPS-11, OPS-16, and its environment-variable matrix).
- **Fork adoptions:** [`fork-survey`](../../docs/reviews/fork-survey/index.md) (FORK-01, 02, 04
  to 08, 11, 13, 14: commit links, apply status, attribution);
  [`viewpoints/features.md`](../../docs/reviews/agy-audit/viewpoints/features.md) (FEAT-01, 02, 03, 08).
- **Calibration:** [`viewpoints/adversarial-review.md`](../../docs/reviews/agy-audit/viewpoints/adversarial-review.md)
  (for example SEC-01 Critical → High, SEC-07 High → Medium, and the refuted `file://` claim).

## Sprint 2.1: web security, high severity (private track)

- [x] **T-02.1-01** SEC-01: output encoding in the web UI, and stop exposing a secret through
      a settings response.
- [x] **T-02.1-02** SEC-02: cross-site request protections suitable for a reverse-proxied,
      tailnet-hosted deployment, reviewed together with the session lifetime.
- [x] **T-02.1-03** SEC-03: outbound request validation (scheme and destination allowlists).
- [x] **T-02.1-04** SEC-04: validate and confine configurable output paths.
- [x] **T-02.1-05** SEC-05: authentication coverage for every route that exposes printer or
      account data. *Accept:* a route-by-route auth table test (enumerate `app.url_map`).
- [x] **T-02.1-06** SEC-06: request-size and resource limits on the upload endpoint, before
      authentication and after it (pairs with phase 1).
- [x] **T-02.1-07** SEC-08 + OPS-04: keep secrets out of logs, the console-log endpoint and
      process arguments. *Accept:* a test greps captured logs for a planted key.

## Sprint 2.2: web security, medium and low (private track)

- [x] **T-02.2-01** SEC-09 + OPS-05 (cookie part): `Secure` session cookie behind HTTPS,
      with correct documentation. Depends on reverse-proxy support (FEAT-03, T-02.2-02).
- [x] **T-02.2-02** FEAT-03: first-class reverse-proxy support (`ProxyFix`, an
      `ANKERCTL_PUBLIC_URL`, cookie settings). Verify against the Caddy deployment.
- [x] **T-02.2-03** SEC-10: credential handling in request logging (complements the Caddy log
      redaction already live).
- [x] **T-02.2-04** SEC-11 + OPS-24: remove or gate server-side file-opener actions on
      headless hosts.
- [x] **T-02.2-05** SEC-12: no state changes on GET; consistent auth ordering.
- [x] **T-02.2-06** SEC-13: G-code motion safety guard while printing.
- [x] **T-02.2-07** SEC-14: notification template hardening and credential masking.
- [x] **T-02.2-08** SEC-07: Windows launcher input handling.
- [x] **T-02.2-09** SEC-16 + SEC-17: secret-file permissions, log-viewer path checks,
      exception-detail leakage.
- [x] **T-02.2-10** SEC-18: keep the verified positive controls as regression tests.
- SEC-15 (dependency advisories and the pre-release Bootstrap) moves to phase 4, which upgrades
  dependencies. Any advisory with a known exploit path is patched here instead.

### Sprint 2.2, continued: security parts of later-phase findings (private track)

These findings are scheduled for later phases, but their security-relevant part must be fixed
before the audit is published at v1.12.0. Only the minimum security fix lands here; the
broader work stays in its phase.

- [x] **T-02.2-11** *(private)* OPS-12: safe network-binding behavior in the Docker image (the
      full packaging work stays in T-07.3-02; the default change stays in T-12.1-04).
- [x] **T-02.2-12** *(private)* OPS-14: least privilege and secret masking in the Home Assistant
      add-on (the rest stays in T-07.3-03).
- [x] **T-02.2-13** *(private)* OPS-19: harden the offline Mosquitto stack's listener and key
      handling (the local-broker work stays in phase 8).

## Sprint 2.3: concurrency and service lifecycle

- [x] **T-02.3-01** BUG-03, BUG-04: no blocking work (timelapse locks, `ffmpeg` assembly) under
      `MqttQueue._state_lock`.
- [x] **T-02.3-02** BUG-05: guard every Home Assistant and timelapse call from `MqttQueue`.
- [x] **T-02.3-03** BUG-07 + FORK-06: `AnkerPPPPBaseApi.run()` always sets `stopped`; close the
      UDP socket on connect failure; disconnect MQTT cleanly in `worker_stop()`.
- [x] **T-02.3-04** BUG-08: Home Assistant service lock ordering and non-blocking connect.
- [x] **T-02.3-05** BUG-11: service start/stop wake-up races and `ServiceManager` replacement.
- [x] **T-02.3-06** BUG-14: MQTT disconnect detection (no 90 s blindness, no 100 Hz spin),
      guarded JSON parsing.
- [x] **T-02.3-07** BUG-15: `CyclicU16` wraparound window and `Channel` lock races. Note the
      fork survey rejected Gentoshi's `wrap=0x8000` change as a regression.
- [x] **T-02.3-08** BUG-23: `VideoQueue`, `AppriseNotifier`, `FileTransferService` cross-thread
      state.
- [x] **T-02.3-09** FORK-11: websocket stream thread leak on quiet disconnect, PPPP broadcast
      fallback and a `connecting` state.

## Sprint 2.4: configuration and data integrity

- [x] **T-02.4-01** BUG-09 + OPS-08: `ExitOnExceptionHandler` must not abort corrupt-config
      recovery or kill request threads.
- [x] **T-02.4-02** *(private)* BUG-10 + OPS-09 + OPS-16: atomic, thread-safe config saves (unique temp
      file, `fsync`, `0600` from creation); re-login preserves user preferences. *(Saves in
      v1.12.0; the preferences part in v1.13.0.)*
- [x] **T-02.4-03** OPS-10: report when the config file shadows an environment variable, and
      add an opt-in `ANKERCTL_ENV_OVERRIDES_CONFIG=1`. Default flips in v2.0.0.
- [x] **T-02.4-04** OPS-11: guarded integer and float environment parsing (no HTTP 500 on an
      empty value).
- [x] **T-02.4-05** BUG-18: server reload re-registers services correctly.
- [x] **T-02.4-06** BUG-21 *(fixed in fork PR #30 for v1.14.0: in-memory fallback when a database cannot open, 503 for a missing MQTT service, `/ws/ctrl` object check, camera source URLs)*: second database error path, missing `mqtt` guards, dead camera URLs.

## Sprint 2.5: printer safety, resources and correctness

- [x] **T-02.5-01** BUG-12: the filament-swap wizard always cools the nozzle on timeout or
      error, and cannot be started twice. *Accept:* tests assert `M104 S0` on every exit path.
- [x] **T-02.5-02** BUG-13: camera and snapshot resource leaks (bounded MJPEG buffer, `ffmpeg`
      reaped).
- [x] **T-02.5-03** OPS-07: `GET /api/snapshot` must not modify disk or evict timelapse
      collections.
- [x] **T-02.5-04** BUG-17: PPPP, bed-leveling MQTT and `PacketWriter` resource leaks.
- [x] **T-02.5-05** BUG-19 *(fixed in fork PR #30 for v1.14.0: one filename sanitizer, 120-byte UTF-8 cap, videos newest first by mtime)*: filename and path handling (`..`, long UTF-8 names, backslashes).
- [x] **T-02.5-06** BUG-20: time zone, DST and wall-clock handling (monotonic clocks for
      intervals).
- [x] **T-02.5-07** BUG-16 + FORK-07: protocol parsing edge cases; connect timeouts in
      `guess_region()` and `_measure_host_connect_time()`.
- [x] **T-02.5-08** BUG-22 + FORK-05: Home Assistant forwarding logic; no phantom finish events
      before a print; keep pre-print state across MQTT reconnects.
- [x] **T-02.5-09** BUG-24 (CLI bugs part): `ankerctl.py` `UnboundLocalError` and `None` reads.
      The paho callback API is migrated in phase 4.
- [x] **T-02.5-10** Dedicated PPPP port range: since 1.11.2 every PPPP socket binds an
      OS-assigned port, so the host firewall must open the whole ephemeral range to each printer
      (source 32108), which also covers unrelated randomly bound UDP sockets. Add an optional
      `PPPP_LOCAL_PORT_RANGE` (for example `32109-32140`) that `_configure_udp_socket` binds
      within, keeping per-session ports, and have the provisioning script allow exactly that
      range. *Accept:* concurrent sessions still get distinct ports; the firewall rule names only
      the configured range; default behaviour unchanged when unset.

## Sprint 2.6: fork adoptions and small UX fixes

- [x] **T-02.6-01** FEAT-02: adopt Django1982 reliability PRs #124, #126, #128, #114 (review
      each diff; credit upstream).
- [x] **T-02.6-02** FORK-01, FORK-02: Home Assistant bridge stays online across watchdog
      restarts; connectivity sensors report correctly.
- [x] **T-02.6-03** FORK-08: pass `packet_type` and `packet_num` through `make_mqtt_pkt()`.
- [x] **T-02.6-04** FORK-13: IPv6 literal hosts in `app_root()`.
- [x] **T-02.6-05** FORK-14: `M73` remaining-time fallback and `;LAYER_COUNT:` injection.
- [x] **T-02.6-06** FEAT-01 + ARCH-11 + QUAL-08 (error-display part): show the server's JSON
      `error` instead of the blank HTTP/2 `statusText` (the cause of the original
      "HTTP Error 401: " confusion).
- [x] **T-02.6-07** FORK-04: translate the remaining German auto-leveling label.
- [x] **T-02.6-08** FEAT-08: M5/M5C capability parity and the Home-tab nozzle temperature limit.

## Sprint 2.7: coordinated disclosure to upstream (Django1982), before anything is public

The fork inherited these defects from `Django1982/ankermake-m5-protocol`, so they almost
certainly affect upstream users too. Upstream has no `SECURITY.md` or `CONTRIBUTING.md`; its
README sends bugs to GitHub Issues and welcomes pull requests, and **GitHub private
vulnerability reporting is enabled** on the repository (checked 2026-11-28).

- [x] **T-02.7-01** For each security-relevant finding fixed in this phase (all SEC- items, plus
      OPS-04, 05, 12, 14, 16, 19, 24, BUG-19, BUG-21, QUAL-05), confirm it reproduces on
      upstream's current `master`; drop any upstream has already fixed.
- [x] **T-02.7-02** File **private vulnerability reports** (GitHub Security Advisories) on
      upstream, grouped by root cause: description, affected versions, reproduction, impact,
      CVSS estimate, and the fix as a patch or a link to a private fork branch. Credit the
      audit as the source.
      *(Done 2026-11-29 as one combined report, GHSA-x4qf-467w-vfcp; upstream merged the fixes
      and shipped them in its 1.12.0 on 2026-12-07.)*
- [x] **T-02.7-03** For the non-security fixes worth upstreaming (phase 1's critical fixes
      first, then BUG- and fork adoptions that apply upstream), open **Issues with linked pull
      requests**, as upstream's README asks.
- [x] **T-02.7-04** Agree a disclosure date with upstream (30 days from the report,
      or upstream's fixed release, whichever comes first) and record it in `SECURITY.md`.
- [x] **T-02.7-05** Track each report's status in `private/reviews/disclosure-log.md`
      (maintainer-only). *(Tracked in the maintainer's release notes instead.)*

## Sprint 2.8: release v1.12.0 and publish the audit

- [x] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint).
- [x] **Coordinated release:** merge the private fork into `main`, publish the fork's security
      advisories, and tag v1.12.0 on the agreed date (or when upstream has released its fix).
- [x] **Publish the full audit** once v1.12.0 is released and upstream has a fix or the agreed
      disclosure date has passed: move `private/reviews/agy-audit/` (`index.md`, `viewpoints/`,
      `evidence/`) back into `docs/reviews/agy-audit/`. Before moving, apply the placeholders
      (tailnet name, LAN IPs, local paths), run `gitleaks` on it, and confirm every SEC- finding
      in it is fixed or listed in `SECURITY.md` as still embargoed.
- [x] First public release of OctoPrint-RPi: run `scripts/gh-repo-setup.sh` (maintainer),
      publish the documentation site.

## Sprint 2.9: follow-ups found at the v1.12.0 release

Raised by the release reviews (fork PR #24's bots and the automated security review of the
release push). None is remotely exploitable without the API key; each gets a test first.

- [x] **T-02.9-01** *(Fork PR #30: a masked or omitted secret with a changed destination answers 400 in the settings saves and the notification test.)* Masked secrets and changed destinations: when a settings save changes a
      destination (Apprise `server_url`, Home Assistant base URL, MQTT host) and keeps a masked
      secret, drop the stored secret or require it again, so a key holder cannot send it to a
      new host.
- [x] **T-02.9-02** *(Fork PRs #30 and #32: one single-use token per ffmpeg reader, 60 s expiry, a fresh one per snapshot attempt, redacted from logs.)* The internal video token reaches ffmpeg on its command line, readable by
      other local users through `/proc`: pass it another way (pipe, header file, or a
      single-use token), and register it with the log redactor.
- [x] **T-02.9-03** *(Proposed upstream as [Django1982#142](https://github.com/Django1982/ankermake-m5-protocol/issues/142), 2026-12-09: keep the four reserved suffixes by default, the rest through `ANKERCTL_ALLOWED_HOSTS`.)* DNS-rebinding host list (from upstream 1.13.0): `.fritz.box`, `.lan` and
      `.home` are not reserved names; propose to upstream that only `.local`, `.localhost`,
      `.home.arpa` and `.internal` pass by default, the rest through `ANKERCTL_ALLOWED_HOSTS`.
- [x] **T-02.9-04** *(Asked on upstream PR #141, 2026-12-08, alongside the reporter's own request on the advisory; publication is the maintainer's.)* Ask upstream to publish GHSA-x4qf-467w-vfcp with patched version 1.12.0
      (closed by mistake on 2026-12-08 before publication; a reporter cannot reopen it).
