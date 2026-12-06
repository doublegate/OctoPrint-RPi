# Upgrades and rollback

## ankerctl

```sh
cd ~/ankerctl
git pull --ff-only                       # the fork's main branch
.venv/bin/pip install -r requirements.txt
sudo systemctl restart ankerctl
```

ankerctl **v1.14.0 needs Python 3.13**: do not install it on the bookworm host (Python 3.11).
It goes onto the trixie card built in sprint 4.4
([ADR 0007](../design/adr/0007-python-313-and-trixie-in-v1.14.md)).

Rollback: `git -C ~/ankerctl checkout <previous-tag>`, reinstall requirements, restart. Each
release's notes name any configuration migration and how to reverse it.

## OctoPrint

OctoPrint lives in its own virtualenv (`/opt/octopi/oprint`, owned by `pi`). It was upgraded from
1.11.8 to **2.0.2** on 2026-11-28 after backing up `~/.octoprint` and the package list:

```sh
B=~/octoprint-backup-$(date +%F); mkdir -p $B
tar -C ~ -czf $B/dot-octoprint.tar.gz .octoprint
/opt/octopi/oprint/bin/pip freeze > $B/oprint-freeze.txt
/opt/octopi/oprint/bin/pip install --upgrade "OctoPrint==<version>"
/opt/octopi/oprint/bin/pip check
```

Rollback: reinstall the version from the freeze file and restore the `~/.octoprint` archive.
OctoPrint stays disabled until the connector plugin exists (phase 9).

## The OS

Minor updates: `sudo apt update && sudo apt full-upgrade`, then reboot when the kernel changed.

Major upgrade (bookworm → trixie, v1.14.0): **not in place**. Build a new SD card, provision it
with the script, restore the backup, verify, and keep the old card as an instant rollback
([ADR 0003](../design/adr/0003-rebuild-pi-on-trixie.md), timing in
[ADR 0007](../design/adr/0007-python-313-and-trixie-in-v1.14.md)).

## This repository's scripts and templates

1. Change the repository copy (for example `deploy/provision_ankerctl_host.py`).
2. Copy it to the Pi and preview: `python3 provision_ankerctl_host.py --dry-run --only <task> ...`.
3. Apply with `sudo ... --yes --only <task>`; restart the affected service if a unit changed.
4. Confirm the host matches the repository (the script reports "already up to date" on a re-run).

## Release staging

Every release is staged on the Pi before it is tagged: provision, smoke test (web UI, slicer
upload under the cap, camera, MQTT state), and a 24-hour soak for minor releases or a one-week
soak for release candidates. See the [roadmap](../roadmap.md).
