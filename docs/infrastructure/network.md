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
<pi-host>.<tailnet>.ts.net {
	# Slicers send only X-Api-Key and cannot answer basic auth; these two paths skip it.
	@protected not path /api/version /api/files/local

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

UFW allows inbound SSH and HTTPS and the PPPP UDP traffic the printer sends back to the Pi
(PPPP uses UDP/32108 on the LAN; dropping those replies makes video and file transfer fail
silently). Enabling UFW is opt-in (`--enable-firewall`) because doing it remotely can lock you
out.

## The printer on the LAN

ankerctl reaches the printer two ways:

- **PPPP over UDP**, directly on the LAN: video, file transfer, discovery (`ankerctl pppp lan-search`).
- **MQTT over TLS**, through the AnkerMake cloud's broker today (a local broker on the Pi after
  phase 8): status and commands.

Give the printer a DHCP reservation so `<printer-lan-ip>` does not change.
