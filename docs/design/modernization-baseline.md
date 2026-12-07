# Modernization baseline (2026-11-28)

Measured inventory for the version-migration phase. Fork at `2d176d6`.

## Python compatibility (workstation, x86_64)

| Python | `requirements.txt` | `requirements-dev.txt` | Test suite |
|---|---|---|---|
| 3.11 (CI, Pi) | installs | installs | 525 passed, 15 skipped |
| 3.12 | installs | not run | not run |
| 3.13 | installs | installs | 525 passed, 15 skipped |
| 3.14 | installs | installs | 525 passed, 15 skipped |

- A one-off build failure (`configparser.SafeConfigParser` missing) occurred earlier the same day
  in a fresh venv on the workstation's default interpreter. It did **not reproduce** on 3.13 or
  3.14 with the same requirement files, so it is not treated as a blocker. Record the package
  if it recurs.
- Declared support: `pyproject.toml` `requires-python = ">=3.10"`. Docker build stage
  `python:3.11-bullseye` (Debian 11), runtime `python:3.11-slim`, CI matrix and release workflow
  on 3.11. Debian 11 and Python 3.10 are both near or past end of life.

## Python packages behind latest (workstation venv, Python 3.14)

| Package | Pinned | Latest | Note |
|---|---|---|---|
| click | 8.4.2 | 8.5.1 | minor |
| paho-mqtt | 2.1.0 | 2.2.0 | minor; Home Assistant service still uses `CallbackAPIVersion.VERSION1` (deprecation warning in tests) |
| pip | 26.2.1 | 26.3 | |
| platformdirs | 4.11.3 | 4.14.9 | |
| pycryptodomex | 3.23.0 | 3.24.2 | crypto, so review changelog |
| pytest | 9.1.1 | 9.2.0 | dev |
| setuptools | 84.0.0 | 84.2.1 | |
| tqdm | 4.70.0 | 4.70.1 | |
| transwarp | 0.12.0 | 1.0.2 | **major**; installed from git with no pin (`git+https://github.com/chrivers/transwarp.git`). It generates `libflagship` from `specification/`, so pin it and diff the generated output |

Unpinned in `requirements.txt`: `Werkzeug<3.2` (range), `tinyec==0.4.0` and `crcmod==1.7`
(both long unmaintained, so check for replacements), `user-agents==2.2.0`.

## Pi 3B deployed environment (`/home/pi/ankerctl/.venv`)

- OS: Raspbian GNU/Linux 12 (bookworm), kernel 6.12.115+rpt-rpi-v7, armv7l. 869 MB RAM
  (670 MB available), 29 GB SD card (16% used). `apt list --upgradable`: 1 package.
- Python 3.11.2 (system). Caddy v2.11.9. Tailscale 1.104.7. **Mosquitto: not installed.**
- Outdated in the venv: certifi, charset-normalizer, click, idna, **markdown-it-py 2.2.0 → 4.3.0
  (major)**, MarkupSafe, packaging, paho-mqtt, pip, platformdirs, pycryptodomex,
  **python-dotenv 1.0.1 → 1.2.4**, setuptools, tqdm, ua-parser-builtins, urllib3, Werkzeug
  3.1.8 → 3.1.9.

## Front-end vendored libraries (`static/vendor/`)

| Library | Vendored | Note |
|---|---|---|
| Bootstrap | **5.3.0-alpha3** | pre-release; move to the current 5.3.x stable |
| Bootstrap Icons | 1.10.5 | old |
| Chart.js | 4.4.4 | |
| jmuxer, cash | unknown (no version banner) | record versions via checksum or upstream comparison |

## GitHub Actions (all pinned to major tags)

`actions/checkout@v7` (8), `actions/setup-python@v7`, `actions/upload-artifact@v7`,
`actions/download-artifact@v8`, `docker/*` (setup-qemu 4.2.0, setup-buildx 4.3.0,
metadata 6.2.0, login 4.6.0, build-push 7.3.0), `softprops/action-gh-release@v3`. None are pinned
to a commit SHA.

## Pi upgrade paths (route decided 2026-12-06; wheel coverage still to verify in T-04.4-02)

Decided on 2026-12-06: ankerctl v1.14.0 requires Python 3.13 and the Pi is rebuilt on trixie in
that release ([ADR 0007](adr/0007-python-313-and-trixie-in-v1.14.md)). The options below were the
input to that decision.

- Raspberry Pi OS **trixie** (Debian 13) ships Python 3.13. The Raspberry Pi Foundation
  recommends a fresh image over an in-place bookworm → trixie upgrade. Weigh that against the
  provisioning script, which can rebuild the host.
- Alternatively keep bookworm and run ankerctl on a uv-managed CPython 3.13/3.14 (armv7 builds
  exist upstream). Check wheel availability for `pycryptodomex` and `MarkupSafe` on armv7
  (piwheels targets the system Python), and measure source-build time on the Pi.
