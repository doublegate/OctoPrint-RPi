# Web server and stopping

From ankerctl 1.17 the unit runs ankerctl under **gunicorn**: one process with one worker and a
pool of 32 request threads (`ANKERCTL_WEB_THREADS`). Every open websocket and camera stream holds
one thread; a browser tab holds five. Releases before 1.17 run Flask's development server
(Werkzeug), which logs `WARNING: This is a development server`. The choice is the fork's
[ADR 0001](https://github.com/doublegate/ankermake-m5-protocol/blob/main/docs/agents/adr/0001-production-web-server.md).

The [provisioning script](../infrastructure/provisioning.md#the-unit-by-ankerctl-version) picks the
unit from the checkout's version, so re-running its `ankerctl-service` task after an upgrade is
enough.

## Which server is running

```sh
systemctl show ankerctl -p ExecStart -p KillSignal -p KillMode -p TimeoutStopUSec
systemd-cgls --no-pager -u ankerctl.service      # gunicorn: two python processes (master, worker)
```

`--server gunicorn` in `ExecStart`, `KillSignal=15` (SIGTERM) and `KillMode=mixed` mean the 1.17
unit is in place. A 1.17 checkout under an older unit still runs gunicorn (ankerctl picks it when
it is installed) but is stopped with SIGINT, gunicorn's quick shutdown; re-run the
`ankerctl-service` task.

## How a stop works

| Step | ankerctl 1.17+ (gunicorn) | Before 1.17 |
|---|---|---|
| Signal | `SIGTERM` to gunicorn's master only (`KillMode=mixed`) | `SIGINT` to every process |
| Shutdown | the worker stops the services, PPPP last (at most 10 s), closes open websockets and exits; gunicorn waits up to 15 s for it | `KeyboardInterrupt` runs the normal teardown |
| Deadline | `TimeoutStopSec=30`, then systemd kills what is left (an `ffmpeg` child, say) | `TimeoutStopSec=20` |

The printer's PPPP session is closed rather than left to time out, and MQTT and Home Assistant
disconnect cleanly.

A stop that runs into the deadline ends in `State 'stop-sigterm' timed out. Killing.` in
`journalctl -u ankerctl`: note what was running (a timelapse assembly, an upload) and report it
with the lines before it.

## Access log

Under gunicorn ankerctl keeps no access log; Caddy's (redacted, see
[Logging and redaction](logging.md)) is the only one.
