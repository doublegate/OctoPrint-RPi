# Architecture

The system has three layers, each with one job:

| Layer | Runs on | Job |
|---|---|---|
| **Access** | Tailscale + Caddy on the Pi | who can reach the printer host, and over what |
| **Control** | ankerctl on the Pi | speak the printer's protocols; serve the web UI and APIs |
| **Printer** | AnkerMake M5 | print; publish status; accept files and commands |

![Deployment topology](../assets/diagrams/deployment.svg){ .diagram }

- [Components](components.md): every process, file and port, and who owns it.
- [Request and data flows](data-flows.md): a browser session, a slicer upload, a live status update.
- [Security model](security-model.md): trust boundaries and the defenses at each.

## Design principles

1. **The Pi is the server; everything else is a client.** Desktop apps, slicers and (after
   phase 9b, v1.20.0) OctoPrint talk to the Pi; nothing duplicates its job ([ADR 0001](../design/adr/0001-pi-stays-the-server.md)).
2. **Nothing listens on the network that does not have to.** ankerctl binds to loopback; only
   Caddy (HTTPS) and SSH face the tailnet.
3. **Two locks on the door.** Caddy's password protects the whole site; ankerctl's API key
   protects every write. The two slicer paths that skip the first lock still need the second.
4. **The repository is the source of truth.** The provisioning script renders every unit and
   config file; the host is never edited by hand without the script learning the change.
5. **Bounded resources on 1 GB.** Memory limits, an upload cap, a RAM journal and a hardware
   watchdog keep one runaway from taking the Pi down.
