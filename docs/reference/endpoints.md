# Endpoints and ports

## What listens where

| Port | Process | Bound to | Reachable from |
|---|---|---|---|
| 22 | sshd | all interfaces | LAN and tailnet (key authentication) |
| 80 | Caddy | all interfaces | redirects to HTTPS |
| 443 | Caddy | all interfaces | the tailnet (HTTPS for `<pi-host>.<tailnet>.ts.net`) |
| 4470 | ankerctl | `127.0.0.1` | Caddy only |
| 5000 | OctoPrint | `127.0.0.1` | nothing while disabled; Caddy on its own HTTPS port after phase 9b (v1.20.0) |
| 2019 | Caddy admin API | `127.0.0.1` | local only |
| UDP, OS-assigned per session (1.11.2+) | ankerctl PPPP, to the printer's UDP 32108 | LAN | the printer |

## The slicer-facing API (OctoPrint-compatible)

| Method and path | Auth | Purpose |
|---|---|---|
| `GET /api/version` | none (exempt from Caddy's prompt) | connection test; returns an OctoPrint-style version banner |
| `POST /api/files/local` | `X-Api-Key` (exempt from Caddy's prompt) | upload G-code; `print=true` starts it |

Everything else is behind Caddy's password prompt **and** ankerctl's API key or browser session.
The complete OctoPrint-compatible API arrives in v1.19.0
([design](../design/octoprint-api.md)); the full route reference will be generated from the code
once the web layer is split into Blueprints (v1.16.0).

## Example requests

```sh
# Connection test, as a slicer does it
curl -s https://<pi-host>.<tailnet>.ts.net/api/version

# Upload without starting the print (the key comes from a variable, never typed into history)
curl -s -H "X-Api-Key: $ANKERCTL_API_KEY" -F "file=@part.gcode" -F print=false \
  https://<pi-host>.<tailnet>.ts.net/api/files/local
```
