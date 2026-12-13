# Rebuilding the Pi on trixie

ankerctl v1.14.0 needs Python 3.13, which only Raspberry Pi OS **trixie** (Debian 13) ships, so the
Pi moves to a new SD card with a fresh trixie install
([ADR 0007](../design/adr/0007-python-313-and-trixie-in-v1.14.md)). The old card is not touched:
it stays in a drawer as an instant rollback.

The rebuild is plug and play by design. Three tools do the work:

| Step | Tool | Carries |
|---|---|---|
| Flash | Raspberry Pi Imager (OS customisation) | hostname, the `pi` login, Wi-Fi, your SSH key, time zone |
| Restore | [`pi_state_transplant.py`](state-transplant.md) | every secret and all data from the old card |
| Build | [`provision_ankerctl_host.py`](../infrastructure/provisioning.md) | ankerctl itself, Caddy, the hardened unit, logging, watchdog, firewall, Tailscale |

## What you need

- A new microSD card, 16 GB or more, A1 or A2 rated.
- Raspberry Pi Imager on your desktop.
- `deploy/pi_state_transplant.py` and `deploy/provision_ankerctl_host.py` from this repository.
- About an hour, with the printer idle.

## Which image

Choose **Raspberry Pi OS Lite (32-bit)**, trixie. On a 1 GB Pi 3B the 32-bit (`armhf`) userland
uses less memory, and every Python package ankerctl needs is available prebuilt for it from
piwheels (checked for the v1.14.0 dependency set: `crcmod`, `MarkupSafe` and `pycryptodomex`
are the compiled ones, and all three have `cp313` `linux_armv7l` wheels). On the 64-bit image,
`tinyec` and `crcmod` have no prebuilt wheels and would be built on the Pi.

## 1. On the old card: export

Follow [Moving to a new SD card](state-transplant.md): run the export with `--list` first, then
for real, and copy the archive off the Pi. If the timelapses and G-code archive are large, use
`--no-media` and copy `~pi/.config/ankerctl/captures` separately (or leave them on the old card).

Also note the details the new card must repeat:

- the hostname (`hostname`), the Wi-Fi country, the time zone (`timedatectl`);
- the provisioning options you used (`--hostname <pi-host>.<tailnet>.ts.net`, `--captures-dir`,
  `--backup-dir`, `--enable-firewall`, `--install-tailscale`).

Then shut the old card down (`poweroff`) and take it out. **From here on the old card must stay
off**: the new card takes over its Tailscale identity.

## 2. Flash the new card

In Raspberry Pi Imager choose the Pi 3, the image above and the card, then **Edit settings**:

- hostname: the old card's hostname;
- user `pi` with a password (the import later restores the old password hash);
- Wi-Fi: SSID, password and the Wi-Fi country;
- locale: your time zone and keyboard layout;
- Services: enable SSH with your public key. Whether password logins stay available is decided
  in step 4: `--ssh-password-fallback` keeps them as a fallback, whatever Imager set.

On trixie, Imager writes this as cloud-init configuration on the boot partition; the first boot
applies it. Put the card in the Pi and power it on. The first boot takes a few minutes.

## 3. Restore the secrets and data

This card has new SSH host keys until the import puts the old ones back, so your client would
refuse it. Leave your `known_hosts` entry alone and log in once without it:
`ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null pi@<pi-address>` (the same
options work for `scp`). Copy the two scripts
and the archive over, then run the import with `--dry-run` first and then for real, as described
in [Moving to a new SD card](state-transplant.md#use). Add `--skip wifi`: Imager has already
written the Wi-Fi profile, and the old card's profiles would sit next to it as duplicates. After
the import, SSH presents the old host key again, so the existing entry (and any `ssh` alias)
works unchanged. `sudo` asks for the old card's password from then on.

## 4. Build the host

Install ankerctl at the release (or, before the release, the commit) you are deploying, plus
everything around it:

```sh
sudo python3 provision_ankerctl_host.py --dry-run --yes --install-ankerctl --ankerctl-ref <ref> \
    --install-tailscale --enable-firewall --ssh-password-fallback --hostname <pi-host>.<tailnet>.ts.net
sudo python3 provision_ankerctl_host.py --yes --install-ankerctl --ankerctl-ref <ref> \
    --install-tailscale --enable-firewall --ssh-password-fallback --hostname <pi-host>.<tailnet>.ts.net
sudo reboot   # the cgroup flag on the kernel command line takes effect
```

`--ssh-password-fallback` keeps SSH password logins as a fallback for when no key is at hand.
Leave it out for key-only SSH; then password logins follow what Imager set. Later runs keep the
choice recorded in `/etc/ssh/sshd_config.d/10-ankerctl.conf` when they pass neither flag;
`--no-ssh-password-fallback` removes the fallback.

Add `--captures-dir` and `--backup-dir` if the old card used them. The Tailscale state came with
the import, so `tailscaled` comes up as the old node: no `tailscale up` is needed.

## 5. Verify

| Check | How | Expected |
|---|---|---|
| Release | `grep VERSION_CODENAME /etc/os-release`; `python3 --version` | `trixie`; Python 3.13 |
| ankerctl | `systemctl status ankerctl` | active, no restarts |
| Web UI | `https://<pi-host>.<tailnet>.ts.net/` | basic auth, then the UI with the printer connected |
| Slicer upload | upload a small file from OrcaSlicer | arrives, and prints if asked to |
| Camera | the UI's camera view | live picture |
| MQTT | the UI's status (temperatures, progress) | updates every few seconds |
| Tailscale | `tailscale status` | the old node name and IP, no new device in the admin console |
| Caddy | `systemctl status caddy`; `grep TS_PERMIT_CERT_UID /etc/default/tailscaled` | active; the certificate is valid; exactly one line, `=caddy`. The first HTTPS request after provisioning can fail (curl exit 35) while Caddy fetches the certificate from `tailscaled`; retry after a few seconds |
| SSH | `sudo sshd -T \| grep -E 'permitrootlogin\|x11forwarding\|passwordauthentication'` | `no`, `no`, and `yes` with `--ssh-password-fallback` (else Imager's choice) |
| Wi-Fi power saving | `grep -r powersave /etc/NetworkManager/conf.d/` (Lite has no `iw`) | `wifi.powersave = 2` in `90-ankerctl-wifi-powersave.conf`; the profile itself says `default`, which defers to it |
| Memory limits | `systemctl show ankerctl -p MemoryHigh -p MemoryMax` and `cat /sys/fs/cgroup/system.slice/ankerctl.service/memory.max` | 448M, 640M, and the cgroup file shows a number, not `max` |
| Watchdog | `systemctl show -p RuntimeWatchdogUSec` | 15s |
| Logs in RAM | `findmnt /var/log`; `ls /run/log/journal /var/log/journal` | `/var/log` is the log2ram mount; the journal exists only under `/run` |
| Sysctl | `cat /proc/sys/vm/min_free_kbytes` (`sysctl` is not on a normal user's `PATH`) | 16384 |
| Firewall | `sudo ufw status verbose` | `Status: active` (the old card had the rules staged but UFW off), SSH, HTTPS and the printer's PPPP rule |
| Secrets | `sudo sh -c 'k=$(sed -n "s/^ANKERCTL_API_KEY=//p" /etc/ankerctl.env); [ ${#k} -ge 16 ] && journalctl -b --no-pager \| grep -cF "$k"'` (prints a count, never the key) | 0 |

Then keep an eye on it for a week (sprint 4.4's soak): CPU, memory, temperature and SD-card
writes, compared with the old card.

## Rollback

Power the new card off, put the old card back, power on. Nothing on the old card changed, so it
comes back exactly as it was, running the previous release.

Tailscale may have rotated the node's key while the new card ran. If the old card then shows as
logged out (`tailscale status`), run `tailscale up` on it once; the LAN and the printer work
regardless.

## What is deliberately not carried over

The old card was built from an OctoPi image. These parts of it are left behind on purpose:

- OctoPrint and its helpers (`octoprint`, `webcamd`, `ffmpeg_hls`, `gencert`, the network check
  timer, HAProxy and nginx): ankerctl and Caddy replace them. OctoPrint returns only as the
  optional bridge in phase 9b (v1.20.0).
- The swap file: trixie uses compressed RAM swap (zram) by default, which suits a 1 GB board
  without wearing the card.
- `/etc/rc.local` and anything else not listed in [the transplant's categories](state-transplant.md#what-it-carries):
  check your own additions on the old card before retiring it.
