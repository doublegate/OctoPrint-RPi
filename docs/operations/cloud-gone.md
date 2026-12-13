# The AnkerMake cloud is gone: what to do

ankerctl needs Anker's cloud for exactly two things: **getting your printer's keys** the first
time, and **relaying status and commands** through Anker's MQTT broker. This page is for the
day the cloud is down for good, or your account stops working.

## Do this now, while the cloud still works

1. **Export a backup** (keys, print history, filament profiles):

   ```sh
   ankerctl config export --encrypt -o ankerctl-backup.zip
   ```

   or **Setup -> Account -> Backup and Restore -> Export** in the web UI (always encrypted;
   it needs an API key to be set). Keep a copy off the Pi. Without `--encrypt` the file holds
   the printer keys in clear. The passphrase can also come from `ANKERCTL_BACKUP_PASSPHRASE`.
2. Note your printer's serial number and LAN address (Setup page).
3. **Export again whenever the printer's key changes.** Setting the printer up again through the
   Anker app (for example to join the [local broker's](local-mqtt-broker.md) access point)
   re-binds it and rotates its MQTT key; ankerctl then logs "Failed to decode mqtt message" /
   "Padding is incorrect" until you fetch the configuration again in the Setup tab. A backup
   taken before that holds the old, useless key: fetch, then export a new one and replace the
   old copy.

Once the cloud is gone, **there is no way to get the keys again**: the backup is the only copy.

## What keeps working without the cloud

Measured on a Raspberry Pi 3B with an AnkerMake M5 on 2026-12-06, with the Pi's access to the
cloud blocked (a 1.13.0 test build):

| Feature | Without the cloud | Why |
|---|---|---|
| Camera (live view, snapshots) | Works | Direct to the printer (PPPP on your LAN) |
| Printer light | Works | Direct |
| Sending files from OrcaSlicer / the web UI | Works as upload-only; the print is started on the printer's screen | Direct transfer; the automatic start needs the broker |
| Temperatures, progress, status | Stops (shows the last values) | Through Anker's MQTT broker |
| Controls (home, moves, temperatures, G-code) | Stop | Through Anker's MQTT broker |
| Print history, filament profiles | Work | Local |

Since ankerctl 1.12.0, requests that need the broker answer 503 ("MQTT unavailable") within
5 seconds instead of hanging, and an upload with "print" asks you to upload without printing
and start the print on the printer
([Django1982#133](https://github.com/Django1982/ankermake-m5-protocol/issues/133)).
The printer itself also talks to Anker's broker; full independence needs a local broker:
v1.18.0 adds one, opt-in ([Local MQTT broker](local-mqtt-broker.md)). The reference Pi runs the
printer on it since 2026-12-12; a print with the cloud blocked is the test still to come
before the release.

## Set up a new or rebuilt host without the cloud

From your backup:

```sh
ankerctl config import --input ankerctl-backup.zip
```

or **Setup -> Account -> Backup and Restore -> Restore**. It makes no network call. The current
configuration, if any, is archived to `backups/pre-import-<time>.zip` first.
Then restart ankerctl (or Setup -> Reload Services).

Without an export, but with an old copy of `~/.config/ankerctl/default.json` (it holds the
keys) or the keys written down:

```sh
ankerctl config manual
```

It prompts for the serial number, PPPP DUID, LAN address, region, model, name, MQTT key and
PPPP key; the keys are never echoed. The web UI has the same form under **Setup -> Account ->
Offline / manual**.

## If things look wrong

- **"requires the AnkerMake cloud"** on Setup: expected. Re-importing from the cloud is the
  one thing that cannot work; use the backup instead.
- **Camera or uploads fail:** check the printer's LAN address in Setup (DHCP may have moved
  it); give the printer a fixed address in your router.
- **Status frozen:** expected without the broker; the values shown are the last ones received.
