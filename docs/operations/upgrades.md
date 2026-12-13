# Upgrades and rollback

## ankerctl

Through the provisioning script (copy the repository's current script to the Pi first), which
checks out the release as the service user, installs from the release's lock (hash-checked from
1.17), renders the unit for that release and restarts ankerctl:

```sh
sudo python3 provision_ankerctl_host.py --yes --install-ankerctl --ankerctl-ref <tag> \
  --only ankerctl-install,ankerctl-env,ankerctl-service
```

By hand, the equivalent from 1.17 on is:

```sh
cd ~/ankerctl
git fetch --tags && git checkout --detach <tag>
.venv/bin/pip install --only-binary=:all: --require-hashes \
  --index-url https://www.piwheels.org/simple --extra-index-url https://pypi.org/simple \
  -r requirements.lock
sudo systemctl restart ankerctl
```

then re-run the script's `ankerctl-service` task, since 1.17 needs the gunicorn unit
([Web server and stopping](web-server.md)).

ankerctl **v1.14.0 needs Python 3.13**: do not install it on the bookworm host (Python 3.11).
It goes onto the trixie card built in sprint 4.4
([ADR 0007](../design/adr/0007-python-313-and-trixie-in-v1.14.md)).

Rollback: `git -C ~/ankerctl checkout <previous-tag>`, reinstall requirements, restart. Each
release's notes name any configuration migration and how to reverse it.

## OctoPrint

OctoPrint is **not installed** on the current trixie card; v1.20.0 installs it fresh with the
connector plugin. On the bookworm card (kept as rollback) it lives in `/opt/octopi/oprint`, owned
by `pi`, and was upgraded from 1.11.8 to **2.0.2** on 2026-11-28 after backing up `~/.octoprint`
and the package list. An upgrade there goes like this:

```sh
B=~/octoprint-backup-$(date +%F); mkdir -p $B
tar -C ~ -czf $B/dot-octoprint.tar.gz .octoprint
/opt/octopi/oprint/bin/pip freeze > $B/oprint-freeze.txt
/opt/octopi/oprint/bin/pip install --upgrade "OctoPrint==<version>"
/opt/octopi/oprint/bin/pip check
```

Rollback: reinstall the version from the freeze file and restore the `~/.octoprint` archive.
OctoPrint stays disabled until the connector plugin exists (phase 9b, v1.20.0).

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
