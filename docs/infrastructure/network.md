# Network and access

## Addresses

| Name | Example | Where it is used |
|---|---|---|
| `<pi-host>.<tailnet>.ts.net` | `printer.example-tailnet.ts.net` | the only URL clients use; Caddy's site name; the HTTPS certificate |
| `<pi-lan-ip>` | `192.0.2.10` | SSH from the LAN; never used for the web UI |
| `<printer-lan-ip>` | `192.0.2.20` | ankerctl's PPPP connection to the printer (from its config) |

Keep real values in a git-ignored `site.local.env` (see `deploy/site.local.env.example`).

## Tailscale

The Pi joins the tailnet as a tagged device. MagicDNS gives it the `ts.net` name, and Caddy obtains
a **publicly trusted** certificate for that name from the local `tailscaled` automatically, so no
`tls` directive or private CA is needed. Nothing is port-forwarded on the home router.

## Caddy

```caddyfile
{
	servers {
		timeouts {
			read_header 10s
			idle 2m
		}
	}
}

<pi-host>.<tailnet>.ts.net {
	# /api/version skips basic auth; uploads skip it only with an X-Api-Key header (ADR 0008).
	@protected {
		not path /api/version
		not {
			path /api/files/local
			header X-Api-Key *
		}
	}
	request_body /api/files/local {
		max_size 105MB
	}

	basic_auth @protected {
		printer <bcrypt hash>
	}

	reverse_proxy 127.0.0.1:4470 {
		flush_interval -1
	}

	encode zstd gzip
	log {
		output stderr
		# The ankerctl API key never reaches the log.
		format filter {
			wrap json
			request>uri query {
				replace apikey REDACTED
			}
			request>headers>X-Api-Key replace REDACTED
		}
	}
}
```

The provisioning script renders this exactly, reusing the existing password hash. See
[Caddy and slicer access](../operations/caddy-and-slicer-access.md) for the reasoning and the
verification results.

## Firewall

UFW allows inbound SSH, HTTPS, and UDP from each printer's address, from any source port, to
the kernel's ephemeral port range (`/proc/sys/net/ipv4/ip_local_port_range`, usually
32768–60999).

Since ankerctl 1.11.2 every PPPP session and discovery probe uses its own OS-assigned local
port. The printer does not answer only from its UDP/32108: on the reference Pi its session
replies came from other, changing source ports (10583, 11838, 13868 and 15744 on 2026-12-11).
Connection tracking does not match those, and an earlier rule that required source port 32108
dropped every one of them: status kept working (it comes over MQTT), but the camera never
connected and ankerctl logged `Saved printer IP … is unreachable` every 20 s or so.

The provisioning script's `firewall` task:

- reads the printer addresses from ankerctl's config and accepts only RFC 1918 host addresses
  (the file belongs to the service user, while the task runs as root), walking each directory
  without following symlinks, checking ownership, and reading only a regular file of at most
  1 MiB;
- denies tailscaled's fixed UDP 41641, which lies inside the range, ahead of each allow, and
  fails closed if the deny cannot be added;
- removes its own earlier rules for printers that moved (DHCP) or were removed, and for a
  changed port range, so a device later given an old address inherits nothing;
- removes the pre-1.11.2 destination-port-32108 rule, any "any host, source port 32108" rule,
  and its own earlier per-printer rules that required source port 32108;
- adds no PPPP rule at all until a printer is configured.

One limit remains: other system sockets bound to random ports inside the range are reachable by
a host that spoofs a printer's address. Binding PPPP to a small dedicated range
(T-02.5-10, v1.12.0) will let the rule name it exactly.

**Give each printer a DHCP reservation.** The rule names the printer's address. If the printer
gets a new one, its replies are dropped again, and ankerctl's LAN search cannot recover because
the search replies are dropped too. After an address change, update the printer's address in
ankerctl (Setup) and re-run the task.

Enabling UFW is opt-in (`--enable-firewall`) because doing it remotely can lock you out.

With the local broker (`--local-broker`), the `printer-firewall` task adds rules for the
printer's access point on `wlan0`, all with the comment `ankerctl printer-ap`: DHCP (UDP 67),
DNS (53), NTP (UDP 123), MQTT (TCP 8789) and PPPP (UDP to the ephemeral range, tailscaled's
41641 denied first) from the AP subnet, then `deny` for SSH and for everything else inbound on
`wlan0`, all inserted ahead of the global SSH and HTTPS allows so those never reach the AP;
and `route deny` in and out of `wlan0`, so nothing is routed between the AP and the LAN or the
internet. The task adds no SSH rule of its own: with `--enable-firewall` it turns ufw
on only once the `firewall` task's SSH rule exists, and otherwise leaves that to the `firewall`
task, so enabling ufw cannot lock you out. `--cloud-broker` deletes them again
([Local MQTT broker](../operations/local-mqtt-broker.md)).

## The printer on the LAN

ankerctl reaches the printer two ways:

- **PPPP over UDP**, directly on the LAN: video, file transfer, discovery (`ankerctl pppp lan-search`).
- **MQTT over TLS**: status and commands, through the AnkerMake cloud's broker by default, or
  (opt-in since v1.18.0) through Mosquitto on the Pi, with the printer on a Pi-hosted access
  point ([ADR 0011](../design/adr/0011-printer-access-point-for-the-local-broker.md),
  [Local MQTT broker](../operations/local-mqtt-broker.md)).

Give the printer a DHCP reservation so `<printer-lan-ip>` does not change.
