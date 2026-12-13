# Performance

Before and after numbers for the v1.15.0 performance phase ([phase 5](https://github.com/doublegate/OctoPrint-RPi/blob/main/to-dos/v1/phase-05-v1.15.0-performance.md)).
Every change was measured on the fork's `dev/v1.15` branch with a benchmark that lives in the
fork, so the numbers can be reproduced:

```sh
python benchmarks/bench_pppp_hotpath.py     # PPPP packets, channels, a simulated 720p stream
python benchmarks/bench_web_requests.py     # web routes and config reads per request
python benchmarks/bench_history.py          # print history pages, counts, prune, WAL
```

The numbers below come from a desktop workstation, with logging at `WARNING` as in production. A
Raspberry Pi 3B is roughly ten times slower per core; the Pi's own figures are added during the
v1.15.0 staging run with the printer on.

## PPPP and video (sprint 5.1)

| Measure | Before | After |
|---|---|---|
| 720p stream: CPU per received packet | 40.5 µs | 18.1 µs |
| `send` of a 1 KB DRW packet | 12.9 µs | 5.1 µs |
| `send` of an ACK | 10.2 µs | 5.2 µs |
| `recv` of a 1 KB DRW packet | 8.7 µs | 4.8 µs |
| idle `poll` (8 channels) | 8.1 µs | 2.8 µs |
| draining a 10 MiB channel backlog | 67 ms | 39 ms |
| draining a 50 MiB channel backlog | 489 ms | 201 ms |

What changed: no re-parse of every sent packet; packet logging built only when DEBUG is on; idle
channels skip their lock and clock; writers are woken by the ACK that frees them instead of by
every poll; deque and heap queues. A retransmission burst after a stall (each overdue packet sent
about 20 times in one poll) was fixed on the way.

## Web requests (sprint 5.2)

| Measure | Before | After |
|---|---|---|
| `GET /api/settings/camera` | 707 µs, 2 config reads | 457 µs, 0 reads |
| `GET /api/settings/filament-service` | 737 µs, 2 reads | 505 µs, 0 reads |
| `GET /api/printers` | 455 µs, 1 read | 335 µs, 0 reads |
| `GET /` (page) | 1,507 µs | 1,351 µs (the rest is template rendering) |
| idle console-log poll (2,000 lines kept) | 50 µs | 1 µs |
| `ankerctl --help` | ~0.28 s | ~0.22 s |
| memory held after a failed 20 MB upload | 21.3 MB until the next GC | 0.4 MB |
| hidden browser tab: requests in 6 s | 5 | 0 (2 at once when shown again) |

What changed: the configuration is parsed once per change of `default.json` and copied out; log and
alert polls take only new entries; the ffmpeg lookup is cached; CLI commands no longer import Flask;
background browser tabs stop polling; the upload route no longer keeps a failed upload in memory.

## Print history (sprint 5.3)

| Measure | 500 rows | 5,000 rows |
|---|---|---|
| history page, one printer | 1.19 → 0.30 ms | 2.36 → 0.32 ms |
| third page | 1.21 → 0.31 ms | 3.02 → 0.33 ms |
| all printers | 1.15 → 0.34 ms | 1.18 → 0.36 ms |
| count | 0.017 → 0.010 ms | 0.15 → 0.06 ms |
| no-op prune | 0.62 → 0.50 ms | 10.6 → 6.8 ms |
| WAL written per print | 32 → 36 KiB | 33 → 37 KiB |

What changed: one `lstat()` per archive instead of four `realpath()` calls and two `exists()`; pages
read in order from a `(printer_index, id)` index instead of a sort over every matching row; a page
and its counts read from one snapshot; the prune cut-off is one index seek. Writes per print grew
by one index page (about 4 KiB); dropping the `(printer_index, status)` index instead would have cut
them to 28 KiB but made the active-print check 70x slower, so it stays.

## Threads, cameras and timelapse (sprint 5.4)

| Measure | Before | After |
|---|---|---|
| ffmpeg processes for 3 viewers of one camera | 3 | 1 |
| wake-ups of one stopped service in 0.5 s | 5 | at most 1 |
| timelapse encoder | x264 `medium`, every core, 120 s limit | `veryfast`, 2 threads, 600 s limit |

What changed: one shared transcode per camera stream, stopped 5 s after the last viewer; stopped
services sleep until started; timelapse assembly settings suited to a Pi 3B and configurable
(`TIMELAPSE_FFMPEG_PRESET`, `TIMELAPSE_FFMPEG_THREADS`, `TIMELAPSE_ASSEMBLY_TIMEOUT_SEC`).

## On the Pi

Measured on the reference Raspberry Pi 3B (Raspberry Pi OS trixie, Python 3.13.5) on 2026-12-09,
with the same benchmark scripts at `nice 10`, while the ankerctl service ran idle beside them.
"Before" is ankerctl v1.14.0-rc.1 and "after" is the fork's `dev/v1.15` at `fc78394`, so the
comparison isolates phase 5. A Pi 3B core is 3 to 13 times slower than the workstation above,
depending on the operation.

| Measure | v1.14.0-rc.1 | v1.15 | Factor |
|---|---|---|---|
| 720p stream: CPU per received packet | 510 µs | 250 µs | 2.0× |
| `send` of a 1 KB DRW packet | 173 µs | 54 µs | 3.2× |
| `send` of an ACK | 133 µs | 57 µs | 2.3× |
| `recv` of a 1 KB DRW packet | 155 µs | 93 µs | 1.7× |
| idle `poll` (8 channels) | 153 µs | 54 µs | 2.8× |
| draining a 10 MiB channel backlog | 1.37 s | 0.74 s | 1.8× |
| draining a 50 MiB channel backlog | 16.3 s | 3.7 s | 4.4× |
| history page 1, 500 rows | 22.9 ms | 6.1 ms | 3.7× |
| history page 1, 5,000 rows | 48.9 ms | 6.2 ms | 7.9× |
| history page 3, 5,000 rows | 64.1 ms | 6.3 ms | 10× |
| no-op prune, 5,000 rows | 149 ms | 116 ms | 1.3× |
| `GET /api/printers` | 5.5 ms | 3.9 ms | 1.4× |
| `GET /api/settings/camera` | 8.3 ms | 5.4 ms | 1.5× |
| `GET /api/settings/filament-service` | 9.0 ms | 6.3 ms | 1.4× |
| `GET /` | 23.7 ms | 20.9 ms | 1.1× |
| config-file reads per settings request | 2 | 0 | |

The backlog drain also shows the retransmission-burst fix: before it, the 50 MiB backlog put
793,984 packets on the wire for 51,200 packets of data; after it, 51,200. History pages no longer
grow with the history (one index-ordered search instead of a sort of every matching row), and a
history write costs slightly more WAL (1.7 to 1.9 MiB per 50 prints), as on the workstation.

### With the printer on (v1.14.0-rc.1, 2026-12-11)

The "before" numbers for the v1.15.0 staging run. The Pi on Ethernet; ankerctl's own CPU, as a
share of one of the Pi's four cores, sampled every 15 s:

| Situation | ankerctl CPU | ankerctl RSS |
|---|---|---|
| idle, printer on | 1–3 % | 53 MB |
| one HD viewer, not printing | about 47 % | 44 MB |
| printing with timelapse, no viewer | 34–41 % | 45 MB |
| printing with timelapse and one HD viewer | 46–54 % (about 48 %) | 45 MB |
| timelapse assembly, 64 frames (x264 `medium`, every core) | 87 s; ffmpeg about 3.5 cores, up to 275 MB | 52 MB |

The live view passes the camera's H.264 through, with no ffmpeg. Each timelapse frame is one
short ffmpeg run (about 1 s of CPU, 41 MB), every 34 s or so. The timelapse keeps the camera feed
open for the whole print, which is most of the printing cost (T-05.4-04). SD writes during the
print: about 8 KB/s.

Still to be measured in the v1.15.0 staging run, against these: the same camera and timelapse
figures, three viewers, and the SD card's write rate over a day (`/proc/diskstats`, sectors
written to `mmcblk0`).

### v1.17.0 under gunicorn (2026-12-12, printer on, not printing)

ankerctl v1.17.0 runs under gunicorn: a master process and one `gthread` worker with 32 threads
(one worker by design: the printer sessions live in one process). The worker's figures, with the
master's beside them where it matters:

| Situation | CPU | RSS |
|---|---|---|
| idle, printer on | 2.6 % (worker) | about 45 MB worker + 38 MB master |
| one HD viewer for 90 s | 39.4 % | 43–44 MB; first frame after 1.0 s, 361 kB/s |
| 50 MiB upload only, through Caddy over Tailscale HTTPS | | peak 96 MB; HTTP 200 after 156 s |

One HD viewer costs about 39 % of a core against about 47 % on v1.14.0-rc.1 (table above).

The fork's `benchmarks/bench_web_server.py` on the same Pi, gunicorn against werkzeug
(fork [#105](https://github.com/doublegate/ankermake-m5-protocol/pull/105) made it count the
master and worker on kernels without `/proc/<pid>/task/<tid>/children`; the first run counted the
master only):

| Measure | gunicorn | werkzeug |
|---|---|---|
| processes | 2 | 1 |
| RSS | 71.0 MiB | 37.8 MiB |
| PSS (shared pages split) | 37.3 MiB | 27.4 MiB |
| start to first answer | 3.04 s | 3.40 s |
| SIGTERM to exit | 1.17 s | 0.47 s |
| WebSocket echo, median / p95 | 994 / 1,358 µs | 960 / 1,081 µs |
| upload throughput | 43 MiB/s | 69 MiB/s |

gunicorn costs about 10 MiB of real memory (PSS) for the master; latency is the same, and the
upload figure, far above what the printer link or Wi-Fi carries, does not limit real uploads.
Still to measure: the same during a print (timelapse, with and without a viewer).
