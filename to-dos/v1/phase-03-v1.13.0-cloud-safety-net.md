# Phase 3: v1.13.0, cloud-independence safety net

**Release:** v1.13.0 (minor)
**Goal:** make sure the printer stays usable if the AnkerMake cloud disappears. Everything the
cloud issued at setup gets backed up, restored and entered by hand, with no cloud call.
**Why now:** Anker has stopped making 3D printers. The cloud login and config fetch could stop
working at any time, and they are the only way ankerctl gets the printer's keys today.
**Entry criteria:** v1.12.0 released (config saves are atomic and preserve preferences, T-02.4-02).

## Sources

- **Original report**: [`original/report-as-written.md`](../../docs/reviews/agy-audit/original/report-as-written.md)
  (Viewpoint 6 backup gaps, Viewpoint 7 FEAT-12).
- [`viewpoints/operations.md`](../../docs/reviews/agy-audit/viewpoints/operations.md): OPS-18 (no
  backup/export path, SQLite WAL hot-copy hazards).
- [`viewpoints/features.md`](../../docs/reviews/agy-audit/viewpoints/features.md): FEAT-12 (backup /
  export / restore API and CLI).
- [`fork-survey`](../../docs/reviews/fork-survey/index.md) §5 item 4: bigminer's
  `ankerctl config manual` (commits `3546ef9`, `32105bb`, `348f419`).
- What the config holds today: `docs/reference/` (written in this phase) and the fork's
  `cli/model.py` (`Account`, `Printer`: `sn`, `mqtt_key`, `p2p_duid`, `p2p_key`, `api_hosts`,
  `p2p_hosts`, `ip_addr`).

## Sprint 3.1: inventory and immediate backup

- [x] **T-03.1-01** Document exactly which values come from the cloud, which are needed for LAN
      operation (MQTT key, PPPP DUID and key, printer IP), and which only the cloud uses.
      Output: `docs/reference/cloud-issued-credentials.md` (field names and purpose, no values).
- [x] **T-03.1-02** **Before any code:** make an encrypted offline backup of the Pi's current
      `~/.config/ankerctl/default.json` (maintainer task: `age` or `gpg` symmetric, stored off
      the Pi). This protects the keys even if every later sprint slips. *Accept:* the backup
      decrypts on another machine; values never printed in a log or transcript.

## Sprint 3.2: export and restore (FEAT-12, OPS-18)

- [x] **T-03.2-01** FEAT-12 + OPS-18: `ankerctl config export --output <file>`: config plus `history.db` and
      `filament.db` taken with the SQLite online backup API (not a file copy of a live WAL
      database), as one archive; optional passphrase encryption. *Accept:* export while
      printing produces a consistent restore (test with a writer thread).
- [x] **T-03.2-02** `ankerctl config import --input <file>` and a matching restore in the web
      UI's Setup tab, with no cloud call. Refuses to overwrite without confirmation; keeps the old
      config as a backup.
- [x] **T-03.2-03** Authenticated API endpoints for export and import (`POST`, CSRF-protected,
      following phase 2's rules); never echo secret values back.

## Sprint 3.3: manual configuration (no cloud)

- [x] **T-03.3-01** `ankerctl config manual`: enter printer SN, MQTT key, PPPP DUID and key,
      and LAN IP directly. Review bigminer's implementation, adopt or reimplement with
      attribution. Input validation for each field's format.
- [x] **T-03.3-02** The same in the Setup tab, as an "Offline / manual" option next to "Log in"
      and "Import".
- [x] **T-03.3-03** Behavior without a cloud account: every feature that does not need the cloud
      works, and the ones that do (firmware updates, cloud login, remote access) show a clear
      "requires the AnkerMake cloud" state instead of an error.

## Sprint 3.4: verify offline operation

- [x] **T-03.4-01** Test on the Pi with outbound access to the AnkerMake cloud blocked (temporary
      `nftables` rule): restore from the export, then check printing from OrcaSlicer, camera,
      status and controls. Record what works and what does not in
      `docs/operations/cloud-independence.md`. The printer itself still talks to Anker's MQTT
      broker until phase 8; this test covers ankerctl's side.
- [x] **T-03.4-02** *(Published: [The AnkerMake cloud is gone](../../docs/operations/cloud-gone.md).)* Runbook: "AnkerMake cloud is gone: what to do" in `docs/operations/`.

## Sprint 3.5: release v1.13.0

- [x] Release ceremony from [`../README.md`](../README.md#release-ceremony-every-release-sprint).
