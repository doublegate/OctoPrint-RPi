# Disk space

The G-code archive (for reprinting), the timelapse videos and frames, and the databases share the
SD card, and a full card breaks the databases. ankerctl 1.17 bounds them; the limits are opt-in,
so an upgrade deletes nothing.

| Variable | ankerctl's default | Provisioning flag | Effect |
|---|---|---|---|
| `ANKERCTL_MIN_FREE_MB` | 64 | `--min-free-mb MB` | below this much free space ankerctl stops archiving uploads and writing timelapse frames, videos and saved snapshots (logged once); `0`: no floor |
| `PRINT_HISTORY_MAX_ARCHIVE_MB` | 0 (no quota) | `--history-archive-max-mb MB` | most MB of uploaded G-code kept; over it the oldest prints lose their stored G-code (their history entries stay); checked when a print starts |
| `TIMELAPSE_MAX_STORAGE_MB` | 0 (no quota) | `--timelapse-max-storage-mb MB` | most MB of timelapse media per printer; the oldest go first, never the newest video, the newest snapshots or a capture in progress |
| `TIMELAPSE_KEEP_RAW_FRAMES` | `true` | `--timelapse-keep-raw-frames true\|false` | `false` deletes a print's frames once its video exists |

## Setting them

The provisioning script writes them to `/etc/ankerctl.env` only when given, and later runs keep
them:

```sh
sudo python3 provision_ankerctl_host.py --yes --only ankerctl-env,ankerctl-service \
  --history-archive-max-mb 2048 --timelapse-max-storage-mb 4096
```

The `ankerctl-service` task restarts ankerctl, which reads the file at start. To change one limit,
pass only that flag; to drop them all, pass `--no-disk-quotas`. Megabyte values are whole numbers
from 0; anything else stops the run before a task starts. Releases before 1.17 ignore the
variables.

Size the quotas from the card: a 32 GB card with the OS and ankerctl on it has room for a few GB of
each. With `--captures-dir` on a NAS mount, `TIMELAPSE_MAX_STORAGE_MB` bounds the share instead of
the card.

## Watching it

`/api/health/details` and `/metrics` report free and total bytes for the `config` and `captures`
filesystems ([Monitoring](monitoring.md)); on the Pi, `df -h /` answers the same for the card.
